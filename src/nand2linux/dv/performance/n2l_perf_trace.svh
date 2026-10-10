// Simulation-only signatures, RTL counter cross-check values and the optional
// diagnostic streams, included in n2l_perf_fixture's body
// (wiki/src/nand2linux/perf/HAS.md "Signatures" and "Optional streams").
//
// Signatures (both builds): 64-bit FNV-1a over every retired record (content
// only, and content with its cycle) and over every SDRAM pin command with its
// cycle, from reset. Equal signatures in TELEMETRY = 0 and 1 builds prove the
// monitors leave architectural results and request order unchanged.
//   G <name> <count> <hash>
// RTL counters (TELEMETRY = 1): the SoC's own DV-visible counters and the
// SDRAM model's counters, independent oracles for monitor totals:
//   R <name> <value>
// Streams (TELEMETRY = 1, off by default): little-endian u32 records, written
// only while counting and capped at trace_limit records per stream.
//   events.bin  4 words: cycle, {type, phase, 4'b0, id[15:0]}, address, aux
//               (record fields per type: perf/HAS.md "Trace record schema")
//   retire.bin  5 words: cycle, pc, instruction,
//               {priv, trap, mem_valid, mem_write, phase, 21'b0}, mem address

localparam logic [63:0] FNV_OFFSET = 64'hcbf2_9ce4_8422_2325;
localparam logic [63:0] FNV_PRIME = 64'h0000_0100_0000_01b3;

function automatic logic [63:0] fnv(input logic [63:0] hash, input logic [31:0] word);
    logic [63:0] h;
    h = hash;
    for (int b = 0; b < 4; b++) h = (h ^ 64'(word[8*b +: 8])) * FNV_PRIME;
    return h;
endfunction

logic [63:0] sig_retire_hash, sig_timed_hash, sig_sdram_hash, sig_sdram_count;
always @(posedge clk) begin
    if (rst) begin
        sig_retire_hash <= FNV_OFFSET;
        sig_timed_hash <= FNV_OFFSET;
        sig_sdram_hash <= FNV_OFFSET;
        sig_sdram_count <= 0;
    end else begin
        if (retire_valid) begin
            logic [63:0] h;
            h = fnv(fnv(fnv(fnv(sig_retire_hash, retire.pc), retire.instruction),
                        {26'd0, retire.rf_write_en, retire.rf_rd}), retire.rf_write_en ? retire.rf_data : 32'd0);
            h = fnv(fnv(h, {27'd0, retire.trap, retire.mem_valid, retire.mem_write, retire.priv}),
                    retire.mem_valid ? retire.mem_addr : 32'd0);
            sig_retire_hash <= h;
            sig_timed_hash <= fnv(fnv(sig_timed_hash, cycles[31:0]), h[31:0]);
        end
        if (!sdram_pin_cs_n && sdram_pin_command != 3'b111) begin
            sig_sdram_hash <= fnv(fnv(sig_sdram_hash, cycles[31:0]),
                                  {14'd0, sdram_pin_command, sdram_pin_bank, sdram_pin_address});
            sig_sdram_count <= sig_sdram_count + 1;
        end
    end
    if (dump_write) begin
        $fwrite(fd, "G retire %0d %h\nG retire_timed %0d %h\nG sdram %0d %h\n",
                retire_count, sig_retire_hash, retire_count, sig_timed_hash, sig_sdram_count, sig_sdram_hash);
        $fwrite(fd, "R cycles %0d\nR retire_count %0d\n", cycles, retire_count);
    end
end

if (TELEMETRY) begin : g_trace
    always @(posedge clk) begin
        if (dump_write) begin
            $fwrite(fd, "R icache.hit_count %0d\nR icache.miss_count %0d\nR icache.fill_count %0d\n",
                    `N2L_PERF_IC.hit_count, `N2L_PERF_IC.miss_count, `N2L_PERF_IC.fill_count);
            $fwrite(fd, "R icache.prefetch_fill_count %0d\nR icache.prefetch_hit_count %0d\n",
                    `N2L_PERF_IC.prefetch_fill_count, `N2L_PERF_IC.prefetch_hit_count);
            $fwrite(fd, "R icache.demand_wait_count %0d\nR icache.invalidate_count %0d\n",
                    `N2L_PERF_IC.demand_wait_count, `N2L_PERF_IC.invalidate_count);
            $fwrite(fd, "R dcache.evict_count %0d\nR dcache.fill_count %0d\nR dcache.write_miss_count %0d\n",
                    `N2L_PERF_DC.evict_count, `N2L_PERF_DC.fill_count, `N2L_PERF_DC.write_miss_count);
            $fwrite(fd, "R mc.fetch_read_count %0d\nR mc.data_read_count %0d\nR mc.fill_read_count %0d\n",
                    `N2L_PERF_MC.fetch_read_count, `N2L_PERF_MC.data_read_count, `N2L_PERF_MC.fill_read_count);
            $fwrite(fd, "R mc.write_count %0d\nR mc.line_write_count %0d\nR mc.write_merge_count %0d\n",
                    `N2L_PERF_MC.write_count, `N2L_PERF_MC.line_write_count, `N2L_PERF_MC.write_merge_count);
            $fwrite(fd, "R sdram.refresh_count %0d\nR model.refreshes %0d\nR model.reads %0d\nR model.writes %0d\n",
                    `N2L_PERF_SD.refresh_count, model_refreshes, model_reads, model_writes);
        end
    end

    // Optional streams
    int efd, rfd;
    longint unsigned events_written, events_dropped, retires_written, retires_dropped;
    logic [31:0] hold_len;
    logic prev_hold;
    logic [3:0] prev_phase;
    logic [2:0] prev_mmu_state;
    logic [7:0] tq_busy_q;
    logic [1:0] ic_used_q, ic_demand_q;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] ic_line_q [2];
    logic fence_open;
    logic [31:0] fence_target;
    // Page-reference stream of each TLB (0: I, 1: D): a lookup is recorded
    // only when its page differs from that side's last recorded one (or the
    // first after a flush), which loses nothing for an LRU or round-robin
    // replay of the reference stream (n2l_perf_trace.py / n2l_tlb_sweep.py)
    logic [n2l_pkg::SV32_VPN_W-1:0] tlb_last_vpn [2];
    logic tlb_last_valid [2];
    // A data walk's lookup is its own captured address (the D-TLB lookup
    // port shows the Q103 slot then)
    logic tlb_ref [2];
    logic [n2l_pkg::SV32_VPN_W-1:0] tlb_ref_vpn [2];
    logic data_walk_accept;
    logic [n2l_pkg::SV32_VPN_W-1:0] data_walk_vpn;
    assign data_walk_accept = `N2L_PERF_MMU.mmu_start_Q102H && `N2L_PERF_MMU.data_walk_start_Q102H;
    assign data_walk_vpn = `N2L_PERF_MMU.next_captured_vaddr_Q102H[n2l_pkg::RV_ADDR_W-1:n2l_pkg::SV32_PAGE_SHIFT];
    assign tlb_ref[0] = `N2L_PERF_MMU.itlb_lookup_event_Q100H;
    assign tlb_ref_vpn[0] = `N2L_PERF_MMU.itlb_lookup_vpn_Q100H;
    assign tlb_ref[1] = `N2L_PERF_MMU.dtlb_lookup_event_Q102H;
    assign tlb_ref_vpn[1] = data_walk_accept ? data_walk_vpn : `N2L_PERF_MMU.dtlb_lookup_vpn_Q102H;
    initial begin
        efd = 0; rfd = 0; events_written = 0; events_dropped = 0; retires_written = 0; retires_dropped = 0;
        fence_open = 1'b0;
    end
    function automatic void event_record(input logic [7:0] kind, input logic [15:0] id,
                                         input logic [31:0] address, input logic [31:0] aux);
        if (events_written + events_dropped >= longint'(trace_limit)) begin
            events_dropped++;
            return;
        end
        $fwrite(efd, "%u%u%u%u", cycles[31:0], {kind, perf_phase, 4'd0, id}, address, aux);
        events_written++;
    endfunction
    // Stream handles and record counts change immediately inside functions:
    // several records may be written in one cycle, in order.
    function automatic void open_streams();
        if (trace_events && efd == 0) efd = $fopen("events.bin", "wb");
        if (trace_retire && rfd == 0) rfd = $fopen("retire.bin", "wb");
    endfunction
    function automatic void retire_record();
        if (retires_written + retires_dropped >= longint'(trace_limit)) retires_dropped++;
        else begin
            $fwrite(rfd, "%u%u%u%u%u", cycles[31:0], retire.pc, retire.instruction,
                    {retire.priv, retire.trap, retire.mem_valid, retire.mem_write, perf_phase, 21'd0},
                    retire.mem_addr);
            retires_written++;
        end
    endfunction
    function automatic void close_streams();
        if (efd != 0) $fclose(efd);
        if (rfd != 0) $fclose(rfd);
        efd = 0;
        rfd = 0;
    endfunction
    always @(posedge clk) begin
        logic [7:0] tq_busy;
        for (int i = 0; i < 8; i++) tq_busy[i] = !`N2L_PERF_DTQ.free_entries[i];
        if (en) open_streams();
        if (efd != 0 && en) begin
            if (`N2L_PERF_IC.demand_issue)
                event_record(n2l_perf_pkg::EV_IBUF_MISS, 16'(`N2L_PERF_IC.free_owner), {`N2L_PERF_IC.fetch_line, 4'd0}, 0);
            if (`N2L_PERF_IC.demand_hit_now)
                event_record(n2l_perf_pkg::EV_IC_HIT, 0, {`N2L_PERF_IC.iss_line_Q3H, 4'd0}, 0);
            if (`N2L_PERF_IC.pmon_events.icache_demand_miss)
                event_record(n2l_perf_pkg::EV_IC_MISS, 0, {`N2L_PERF_IC.iss_line_Q3H, 4'd0}, 0);
            if (`N2L_PERF_IC.fill_lands)
                event_record(n2l_perf_pkg::EV_IC_REFILL, 16'(`N2L_PERF_IC.fill_is_prefetch),
                             {`N2L_PERF_IC.fill_line, 4'd0}, 0);
            if (`N2L_PERF_IC.prefetch_issue)
                event_record(n2l_perf_pkg::EV_PF_ISSUE, 0, {`N2L_PERF_IC.prefetch_line_sel, 4'd0}, 0);
            if (`N2L_PERF_IC.count_prefetch_hit)
                event_record(n2l_perf_pkg::EV_PF_USE, 0, {`N2L_PERF_IC.fetch_line, 4'd0}, 0);
            if (`N2L_PERF_IC.buf_write && !`N2L_PERF_IC.buf_write_match &&
                `N2L_PERF_IC.buf_valid_Q1H[`N2L_PERF_IC.buf_write_slot] &&
                `N2L_PERF_IC.buf_prefetched_Q1H[`N2L_PERF_IC.buf_write_slot])
                event_record(n2l_perf_pkg::EV_PF_EVICT_UNUSED, 16'(`N2L_PERF_IC.buf_write_slot),
                             {`N2L_PERF_IC.buf_line_Q1H[`N2L_PERF_IC.buf_write_slot], 4'd0}, 0);
            if (`N2L_PERF_CPU.pmon_events.itlb_miss)
                event_record(n2l_perf_pkg::EV_TLB_MISS, 0, `N2L_PERF_IF.fetch_vaddr_Q100H, 0);
            if (`N2L_PERF_CPU.pmon_events.dtlb_miss)
                event_record(n2l_perf_pkg::EV_TLB_MISS, 1, 0, 0);
            if (`N2L_PERF_MMU.mmu_start_Q102H)
                event_record(n2l_perf_pkg::EV_WALK_START, 16'(!`N2L_PERF_MMU.data_walk_start_Q102H), 0, 0);
            if (prev_mmu_state != 3'd0 && `N2L_PERF_MMU.mmu_state_Q102H == 3'd0)
                event_record(n2l_perf_pkg::EV_WALK_END, 0, 0, 32'(prev_mmu_state));
            if (`N2L_PERF_DC.answered_Q3H && `N2L_PERF_DC.pipe_miss_Q3H &&
                (`N2L_PERF_DC.iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_CORE || `N2L_PERF_DC.iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_PTE))
                event_record(n2l_perf_pkg::EV_DC_MISS, {13'd0, `N2L_PERF_DC.iss_tag_Q3H},
                             {`N2L_PERF_DC.iss_line_Q3H, 4'd0}, {31'd0, `N2L_PERF_DC.iss_write_Q3H});
            for (int i = 0; i < 8; i++) begin
                if (tq_busy[i] && !tq_busy_q[i])
                    event_record(n2l_perf_pkg::EV_TQ_ALLOC, 16'(i), {`N2L_PERF_DTQ.tq_entry[i].cl_address, 4'd0},
                                 {30'd0, `N2L_PERF_DTQ.tq_entry[i].rd_indication, `N2L_PERF_DTQ.tq_entry[i].wr_indication});
                if (!tq_busy[i] && tq_busy_q[i])
                    event_record(n2l_perf_pkg::EV_TQ_FREE, 16'(i), 0, 0);
            end
            // Fetch enqueue aux: [31] demand, [30] speculative origin (prefetch),
            // derived passively from the I-cache owner (id[0]); [1:0] queue count.
            // The demand bit moves to the MC fetch-queue tag once #268 adds it.
            if (`N2L_PERF_MC.fetch_line_req.valid && `N2L_PERF_MC.fetch_req_ready)
                event_record(n2l_perf_pkg::EV_MC_ENQ, {8'd1, 5'd0, `N2L_PERF_MC.fetch_req_id},
                             {`N2L_PERF_MC.fetch_line_req.line_addr, 4'd0},
                             {`N2L_PERF_IC.owner_Q1H[`N2L_PERF_MC.fetch_req_id[0]].demand,
                              `N2L_PERF_IC.owner_Q1H[`N2L_PERF_MC.fetch_req_id[0]].speculative,
                              28'd0, `N2L_PERF_MC.unused_fetch_count});
            if (`N2L_PERF_MC.fill_line_req.valid && `N2L_PERF_MC.fill_req_ready)
                event_record(n2l_perf_pkg::EV_MC_ENQ, {8'd3, 5'd0, `N2L_PERF_MC.fill_req_id},
                             {`N2L_PERF_MC.fill_line_req.line_addr, 4'd0}, 32'(`N2L_PERF_MC.unused_fill_count));
            if (`N2L_PERF_MC.data_line_req.valid && `N2L_PERF_MC.data_req_ready)
                event_record(n2l_perf_pkg::EV_MC_ENQ, {8'd2, 8'd0}, {`N2L_PERF_MC.data_line_req.line_addr, 4'd0}, 0);
            if (`N2L_PERF_MC.accept)
                event_record(n2l_perf_pkg::EV_MC_GRANT, {6'd0, `N2L_PERF_MC.pick_write, `N2L_PERF_MC.pick_fill,
                             `N2L_PERF_MC.pick_data, `N2L_PERF_MC.pick_fetch, 3'd0, `N2L_PERF_MC.pick_id},
                             {`N2L_PERF_MC.pick_addr, 4'd0}, 32'(`N2L_PERF_MC.wb_count_Q1H));
            if (`N2L_PERF_MC.late_valid_Q1H)
                event_record(n2l_perf_pkg::EV_MC_DONE, {6'd0, `N2L_PERF_MC.late_owner_Q1H, 5'd0, `N2L_PERF_MC.late_id_Q1H},
                             {`N2L_PERF_MC.late_addr_Q1H, 4'd0}, 0);
            if (!sdram_pin_cs_n && sdram_pin_command != 3'b111)
                event_record(n2l_perf_pkg::EV_SDRAM_CMD, {5'd0, sdram_pin_command, 6'd0, sdram_pin_bank},
                             32'(sdram_pin_address), 0);
            if (prev_hold && !`N2L_PERF_CTRL.pipe_hold)
                event_record(n2l_perf_pkg::EV_CPU_RESUME, 0, {`N2L_PERF_DC.hold_line_Q1H, 4'd0}, hold_len);
            // Fetch redirect: id = {predict, refetch, trap, branch target,
            // debug reset}, address = the redirect target PC (predict: a
            // decode-stage branch prediction or stale-entry refetch)
            if (`N2L_PERF_IF.fetch_redirect_Q100H)
                event_record(n2l_perf_pkg::EV_FETCH_REDIRECT,
                             {11'd0, `N2L_PERF_IF.predict_redirect_Q100H,
                              `N2L_PERF_CTRL.refetch_redirect_Q102H, `N2L_PERF_IF.ctrl.trap_redirect_Q102H,
                              `N2L_PERF_IF.ctrl.sel_next_pc_branch_target_Q102H, `N2L_PERF_IF.debug_pc_rst},
                             `N2L_PERF_IF.next_pc_Q100H, 0);
            // A speculative (prefetch) I-cache owner promoted to demand: the same
            // owner and line stay allocated while its demand bit rises (a freed
            // owner reallocated to a new demand line is not a promotion)
            for (int i = 0; i < 2; i++)
                if (`N2L_PERF_IC.owner_used[i] && `N2L_PERF_IC.owner_Q1H[i].demand && ic_used_q[i] && !ic_demand_q[i] &&
                    `N2L_PERF_IC.owner_Q1H[i].speculative && `N2L_PERF_IC.owner_Q1H[i].line == ic_line_q[i])
                    event_record(n2l_perf_pkg::EV_IC_PROMOTE, 16'(i), {`N2L_PERF_IC.owner_Q1H[i].line, 4'd0}, 0);
            // fence.i: id 0 at the fence (its refetch redirect), id 1 when the
            // refetched instruction (the redirect target) retires; address and aux
            // carry the D-cache eviction and I-cache invalidation counts, so the
            // reader reports the span, lines cleaned and invalidations per fence
            if (`N2L_PERF_CTRL.fence_i_Q102H) begin
                event_record(n2l_perf_pkg::EV_FENCE_I, 0, `N2L_PERF_DC.evict_count, `N2L_PERF_IC.invalidate_count);
                fence_open <= 1'b1;
                fence_target <= `N2L_PERF_IF.next_pc_Q100H;
            end else if (fence_open && retire_valid && retire.pc == fence_target) begin
                event_record(n2l_perf_pkg::EV_FENCE_I, 1, `N2L_PERF_DC.evict_count, `N2L_PERF_IC.invalidate_count);
                fence_open <= 1'b0;
            end
            if (perf_phase != prev_phase)
                event_record(n2l_perf_pkg::EV_PHASE, 16'(perf_phase), 0, 32'(prev_phase));
            for (int s = 0; s < 2; s++) begin
                logic hit, mega;
                // A walk acceptance is that side's miss; any other counted lookup hit
                hit = (s == 0) ? !`N2L_PERF_MMU.mmu_start_Q102H || `N2L_PERF_MMU.data_walk_start_Q102H
                               : !data_walk_accept;
                mega = (s == 0) ? `N2L_PERF_MMU.itlb_Q100H.megapage : `N2L_PERF_MMU.dtlb_Q102H.megapage;
                if (tlb_ref[s] && !(tlb_last_valid[s] && tlb_last_vpn[s] == tlb_ref_vpn[s]))
                    event_record(n2l_perf_pkg::EV_TLB_REF,
                                 {10'd0, `N2L_PERF_CPU.u_rv_csr.csr_state.priv, 1'b0, mega && hit, hit, 1'(s)},
                                 {tlb_ref_vpn[s], 12'd0}, 0);
            end
            if (`N2L_PERF_MMU.itlb_fill_Q100H || `N2L_PERF_MMU.dtlb_fill_Q102H)
                event_record(n2l_perf_pkg::EV_TLB_FILL,
                             {13'd0, `N2L_PERF_MMU.fill_entry_Q102H.pte_flags[5], `N2L_PERF_MMU.fill_entry_Q102H.megapage,
                              `N2L_PERF_MMU.dtlb_fill_Q102H},
                             {`N2L_PERF_MMU.fill_entry_Q102H.vpn, 12'd0}, 32'(`N2L_PERF_MMU.fill_entry_Q102H.ppn));
            if (g_telemetry.xlate_flush_event)
                event_record(n2l_perf_pkg::EV_TLB_FLUSH, 16'(g_telemetry.xlate_flush_form),
                             `N2L_PERF_CPU.u_rv_exe.fwd_rs1_data_Q102H, `N2L_PERF_CPU.u_rv_exe.fwd_rs2_data_Q102H);
        end
        if (rfd != 0 && en && retire_valid) retire_record();
        hold_len <= `N2L_PERF_CTRL.pipe_hold ? hold_len + 1 : 0;
        prev_hold <= `N2L_PERF_CTRL.pipe_hold;
        prev_phase <= perf_phase;
        prev_mmu_state <= `N2L_PERF_MMU.mmu_state_Q102H;
        for (int s = 0; s < 2; s++) begin
            if (rst || g_telemetry.u_xlate.flush) tlb_last_valid[s] <= 1'b0;
            else if (tlb_ref[s]) begin
                tlb_last_valid[s] <= 1'b1;
                tlb_last_vpn[s] <= tlb_ref_vpn[s];
            end
        end
        tq_busy_q <= tq_busy;
        ic_used_q <= `N2L_PERF_IC.owner_used;
        for (int i = 0; i < 2; i++) begin
            ic_demand_q[i] <= `N2L_PERF_IC.owner_Q1H[i].demand;
            ic_line_q[i] <= `N2L_PERF_IC.owner_Q1H[i].line;
        end
        if (dump_write)
            $fwrite(fd, "T events %0d %0d\nT retire %0d %0d\n", events_written, events_dropped,
                    retires_written, retires_dropped);
        if (dump_close) close_streams();
    end
end
