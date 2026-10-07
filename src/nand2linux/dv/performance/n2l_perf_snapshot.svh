// Simulation-only architectural snapshot capture and restore loading, included
// in n2l_perf_fixture's body (wiki/src/nand2linux/perf/HAS.md "Snapshots").
// Capture and the post-restore verification dump read DUT state through
// read-only hierarchical references; loading writes only the SDRAM model
// through its DV backdoor. Nothing here drives a SoC signal.
//
// A clean boundary is a cycle with Q103..Q105 empty, no pipe hold or pending
// replay kill, no atomic sequence, an idle D-cache pipeline and TQ, no fill
// in flight, an idle UART (empty FIFOs, nothing transmitting, no interrupt),
// no PLIC source pending or claimed, and a non-machine privilege. The next
// instruction is then the Q102 slot (else Q101, else the fetch PC), no younger
// side effect has landed, and every older store is in SDRAM, the MC write
// buffer / in-flight write, or a dirty D-cache line.
//
// Files (cwd): snap_<n>.state  text "key hex-value" lines
//              snap_<n>.mem    little-endian u32 records (oldest first):
//                RUN    0x52554e00, byte offset, n, then n data words
//                MASKED 0x4d534b00 | mask, byte offset, data
// Overlays follow the storage runs in age order: the in-flight SDRAM write,
// MC write-buffer entries head to tail, then dirty D-cache lines.

`define N2L_SNAP_SOC u_fixture.u_n2l_soc
`define N2L_SNAP_MODEL u_fixture.u_n2l_sdram_model
`define N2L_SNAP_CSR u_fixture.u_n2l_soc.u_rv_cpu.u_rv_csr
`define N2L_SNAP_DWRAP u_fixture.u_n2l_soc.u_rv_dcache.u_rv_cache_top.u_rv_cache_pipe_wrap
// The snapshot walks the D-cache tag array (four ways, the record layout of
// the D-side pipe)
localparam int SNAP_TAG_W = n2l_cache_pkg::CACHE_CL_ADRS_WIDTH - DCACHE_SET_ADRS_WIDTH;
localparam int SNAP_SETS = 1 << DCACHE_SET_ADRS_WIDTH;
`N2A_ASSERT_PARAM(g_snapshot_dcache_four_ways, DCACHE_WAY_WIDTH == 2,
    "n2l_perf_snapshot: the D-cache snapshot record supports four ways only")
localparam logic [31:0] SNAP_RUN = 32'h5255_4e00;
localparam logic [31:0] SNAP_MASKED = 32'h4d53_4b00;

logic snap_clean;
logic [31:0] snap_next_pc;
logic [1:0] snap_next_src;
always_comb begin
    snap_clean = !rst && !`N2L_PERF_CTRL.ctrl_valid_q_Q103H && !`N2L_PERF_CTRL.ctrl_valid_Q104H &&
        !`N2L_PERF_CTRL.ctrl_valid_Q105H && !`N2L_PERF_CTRL.pipe_hold && !`N2L_PERF_CTRL.replay_Q104H &&
        !`N2L_PERF_CTRL.atomic_busy_Q102H &&
        !`N2L_PERF_DC.iss_valid_Q2H && !`N2L_PERF_DC.iss_valid_Q3H && !`N2L_PERF_DC.fill_installing_Q3H &&
        !`N2L_PERF_DC.evict_request && (`N2L_PERF_DTQ.free_entries == '1) && (`N2L_PERF_DC.fill_owned == '0) &&
        (`N2L_PERF_DC.fill_q_count == '0) && !`N2L_PERF_DC.fm_buf_valid_Q1H && !`N2L_PERF_DC.hold_wait_Q1H &&
        !`N2L_PERF_DC.store_hold &&
        (`N2L_SNAP_SOC.u_rv_uart16550.tx_count_q == '0) && !`N2L_SNAP_SOC.u_rv_uart16550.tx_active_q &&
        (`N2L_SNAP_SOC.u_rv_uart16550.rx_count_q == '0) && !`N2L_SNAP_SOC.u_rv_uart16550.irq_now &&
        (`N2L_SNAP_SOC.u_rv_plic.claimed_q == '0) && (`N2L_SNAP_SOC.u_rv_plic.pending == '0) &&
        (`N2L_SNAP_CSR.csr_state.priv != n2l_pkg::PRIV_MACHINE) &&
        (`N2L_PERF_CTRL.ctrl_valid_q_Q102H || `N2L_PERF_CTRL.ctrl_valid_Q101H || `N2L_PERF_IF.valid_Q100H);
    if (`N2L_PERF_CTRL.ctrl_valid_q_Q102H) begin
        snap_next_pc = `N2L_PERF_CPU.pc_Q102H;
        snap_next_src = 2'd2;
    end else if (`N2L_PERF_CTRL.ctrl_valid_Q101H) begin
        snap_next_pc = `N2L_PERF_CPU.pc_Q101H;
        snap_next_src = 2'd1;
    end else begin
        snap_next_pc = `N2L_PERF_IF.pc_Q100H;
        snap_next_src = 2'd0;
    end
end

function automatic void snap_word(input int sfd, input logic [31:0] value);
    $fwrite(sfd, "%u", value);
endfunction

function automatic void snap_masked(input int sfd, input logic [31:0] offset, input logic [31:0] data,
                                    input logic [3:0] mask);
    if (mask != 0) begin
        snap_word(sfd, SNAP_MASKED | 32'(mask));
        snap_word(sfd, offset);
        snap_word(sfd, data);
    end
endfunction

// A RAM line (absolute line address) with a 16-bit byte mask as four masked words.
function automatic void snap_line(input int sfd, input logic [27:0] line, input logic [127:0] data,
                                  input logic [15:0] mask);
    logic [31:0] base;
    base = {line, 4'b0} - n2l_pkg::N2L_RAM_BASE_ADDR;
    for (int w = 0; w < 4; w++) snap_masked(sfd, base + 32'(4 * w), data[32*w +: 32], mask[4*w +: 4]);
endfunction

function automatic void snap_state(input string path, input logic [31:0] pc, input logic [1:0] src);
    int sfd;
    sfd = $fopen(path, "w");
    if (sfd == 0) $fatal(1, "n2l_perf_fixture: cannot open %s", path);
    $fwrite(sfd, "cycle %h\nretire_count %h\npc %h\npc_source %h\npriv %h\n",
            cycles, retire_count, pc, src, `N2L_SNAP_CSR.csr_state.priv);
    for (int r = 1; r < 32; r++)
        $fwrite(sfd, "x%0d %h\n", r, `N2L_PERF_CPU.u_rv_dec.u_rv_regfile.rf[r]);
    $fwrite(sfd, "csr.mstatus %h\ncsr.mie %h\ncsr.mip %h\ncsr.medeleg %h\ncsr.mideleg %h\n",
            `N2L_SNAP_CSR.csr_state.mstatus, `N2L_SNAP_CSR.csr_state.mie, `N2L_SNAP_CSR.csr_state.mip,
            `N2L_SNAP_CSR.csr_state.medeleg, `N2L_SNAP_CSR.csr_state.mideleg);
    $fwrite(sfd, "csr.mcounteren %h\ncsr.scounteren %h\ncsr.stvec %h\ncsr.sscratch %h\ncsr.sepc %h\n",
            `N2L_SNAP_CSR.csr_state.mcounteren, `N2L_SNAP_CSR.csr_state.scounteren,
            `N2L_SNAP_CSR.csr_state.stvec, `N2L_SNAP_CSR.csr_state.sscratch, `N2L_SNAP_CSR.csr_state.sepc);
    $fwrite(sfd, "csr.scause %h\ncsr.stval %h\ncsr.satp %h\ncsr.mcycle %h\ncsr.mcycleh %h\n",
            `N2L_SNAP_CSR.csr_state.scause, `N2L_SNAP_CSR.csr_state.stval, `N2L_SNAP_CSR.csr_state.satp,
            `N2L_SNAP_CSR.csr_state.mcycle, `N2L_SNAP_CSR.csr_state.mcycleh);
    $fwrite(sfd, "csr.minstret %h\ncsr.minstreth %h\ncsr.mcountinhibit %h\ncsr.n2l_lfsr %h\ncsr.mtvec %h\n",
            `N2L_SNAP_CSR.csr_state.minstret, `N2L_SNAP_CSR.csr_state.minstreth,
            `N2L_SNAP_CSR.csr_state.mcountinhibit, `N2L_SNAP_CSR.csr_state.n2l_lfsr,
            `N2L_SNAP_CSR.csr_state.mtvec);
    $fwrite(sfd, "csr.mscratch %h\ncsr.mepc %h\ncsr.mcause %h\ncsr.mtval %h\n",
            `N2L_SNAP_CSR.csr_state.mscratch, `N2L_SNAP_CSR.csr_state.mepc,
            `N2L_SNAP_CSR.csr_state.mcause, `N2L_SNAP_CSR.csr_state.mtval);
    for (int i = 0; i < 4; i++)
        $fwrite(sfd, "pmon.count%0d %h\npmon.event%0d %h\n", i, `N2L_SNAP_CSR.hpm_count[i],
                i, `N2L_SNAP_CSR.pmon_cfg[i].event_sel);
    $fwrite(sfd, "clint.msip %h\nclint.mtimecmp %h\nclint.mtime %h\n",
            `N2L_SNAP_SOC.u_rv_clint.msip, `N2L_SNAP_SOC.u_rv_clint.mtimecmp, `N2L_SNAP_SOC.u_rv_clint.mtime);
    for (int s = 1; s <= n2l_pkg::PLIC_SOURCE_COUNT; s++)
        $fwrite(sfd, "plic.priority%0d %h\n", s, `N2L_SNAP_SOC.u_rv_plic.priority_q[s]);
    for (int c = 0; c < n2l_pkg::PLIC_CONTEXT_COUNT; c++)
        $fwrite(sfd, "plic.enable%0d %h\nplic.threshold%0d %h\n", c, `N2L_SNAP_SOC.u_rv_plic.enable_q[c],
                c, `N2L_SNAP_SOC.u_rv_plic.threshold_q[c]);
    $fwrite(sfd, "uart.ier %h\nuart.lcr %h\nuart.mcr %h\nuart.scr %h\nuart.dll %h\nuart.dlm %h\n",
            `N2L_SNAP_SOC.u_rv_uart16550.ier_q, `N2L_SNAP_SOC.u_rv_uart16550.lcr_q,
            `N2L_SNAP_SOC.u_rv_uart16550.mcr_q, `N2L_SNAP_SOC.u_rv_uart16550.scr_q,
            `N2L_SNAP_SOC.u_rv_uart16550.dll_q, `N2L_SNAP_SOC.u_rv_uart16550.dlm_q);
    $fwrite(sfd, "uart.fifo_en %h\nuart.rx_trigger %h\nuart.thre_int %h\nuart.oe %h\n",
            `N2L_SNAP_SOC.u_rv_uart16550.fifo_en_q, `N2L_SNAP_SOC.u_rv_uart16550.rx_trigger_q,
            `N2L_SNAP_SOC.u_rv_uart16550.thre_int_q, `N2L_SNAP_SOC.u_rv_uart16550.oe_q);
    $fwrite(sfd, "atomic.reservation %h\n", `N2L_PERF_CPU.u_rv_ma.u_rv_atomic.reservation_valid);
    $fclose(sfd);
endfunction

function automatic void snap_memory(input string path);
    int sfd;
    logic [n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:0] key;
    logic [31:0] run [$];
    logic [31:0] run_base, offset, word;
    logic [SNAP_TAG_W*4+11:0] set_word;
    sfd = $fopen(path, "wb");
    if (sfd == 0) $fatal(1, "n2l_perf_fixture: cannot open %s", path);
    run_base = 0;
    // Storage: whole written words extend the current run; a word with one
    // written halfword is a masked record. Unwritten words are skipped 16 at
    // a time through the model's written bits.
    for (int w = 0; w < `N2L_SNAP_MODEL.HALVES / 32; w++) begin
        logic [31:0] bits;
        bits = `N2L_SNAP_MODEL.written[w];
        if (bits == 0) continue;
        for (int pair = 0; pair < 16; pair++) begin
            logic [1:0] present;
            present = bits[2*pair +: 2];
            if (present == 0) continue;
            key = n2l_sdram_pkg::SDRAM_HALF_ADDR_W'(32 * w + 2 * pair);
            offset = {6'd0, key, 1'b0};
            if (present == 2'b11) begin
                word = {`N2L_SNAP_MODEL.storage[key + 1'b1], `N2L_SNAP_MODEL.storage[key]};
                if (run.size() != 0 && run_base + 32'(4 * run.size()) != offset) begin
                    snap_word(sfd, SNAP_RUN); snap_word(sfd, run_base); snap_word(sfd, 32'(run.size()));
                    foreach (run[i]) snap_word(sfd, run[i]);
                    run.delete();
                end
                if (run.size() == 0) run_base = offset;
                run.push_back(word);
            end else if (present == 2'b01)
                snap_masked(sfd, offset, {16'd0, `N2L_SNAP_MODEL.storage[key]}, 4'b0011);
            else
                snap_masked(sfd, offset, {`N2L_SNAP_MODEL.storage[key + 1'b1], 16'd0}, 4'b1100);
        end
    end
    if (run.size() != 0) begin
        snap_word(sfd, SNAP_RUN); snap_word(sfd, run_base); snap_word(sfd, 32'(run.size()));
        foreach (run[i]) snap_word(sfd, run[i]);
    end
    // The SDRAM write in flight (its beats may be partly in the model).
    if (`N2L_PERF_MC.inflight_Q1H && `N2L_PERF_MC.inflight_write_Q1H)
        snap_line(sfd, 28'(({6'd0, `N2L_PERF_SD.state_Q1H.address} + n2l_pkg::N2L_RAM_BASE_ADDR) >> 4),
                  `N2L_PERF_SD.state_Q1H.write_data, `N2L_PERF_SD.state_Q1H.mask);
    // Buffered posted writes, oldest first.
    for (int i = 0; i < int'(`N2L_PERF_MC.wb_count_Q1H); i++) begin
        int e;
        e = (int'(`N2L_PERF_MC.wb_head_Q1H) + i) % n2l_sdram_pkg::MC_WB_DEPTH;
        snap_line(sfd, `N2L_PERF_MC.wb_Q1H[e].line_addr, `N2L_PERF_MC.wb_Q1H[e].line, `N2L_PERF_MC.wb_Q1H[e].mask);
    end
    // Dirty D-cache lines supersede memory and the buffer (a refill merges buffered bytes).
    for (int s = 0; s < SNAP_SETS; s++) begin
        set_word = `N2L_SNAP_DWRAP.u_rv_cache_array_tag.u_ram.memory[s];
        for (int w = 0; w < 4; w++)
            if (set_word[8 + w] && set_word[4 + w])
                snap_line(sfd, {set_word[12 + w*SNAP_TAG_W +: SNAP_TAG_W], DCACHE_SET_ADRS_WIDTH'(s)},
                          `N2L_SNAP_DWRAP.u_rv_cache_array_data.u_ram.memory[s*4 + w], 16'hffff);
    end
    $fclose(sfd);
endfunction

// Restore loading: apply a record file to the model, under reset only.
function automatic logic [31:0] snap_read(input int sfd);
    logic [31:0] raw;
    if ($fread(raw, sfd) != 4) return 32'hffff_ffff;
    return {raw[7:0], raw[15:8], raw[23:16], raw[31:24]};
endfunction

function automatic int snap_apply(input string path);
    int sfd, records;
    logic [31:0] tag, offset, count, data, old, merged;
    sfd = $fopen(path, "rb");
    if (sfd == 0) $fatal(1, "n2l_perf_fixture: cannot open snapshot %s", path);
    records = 0;
    while (1) begin
        tag = snap_read(sfd);
        if (tag == 32'hffff_ffff) break;
        offset = snap_read(sfd);
        if (tag == SNAP_RUN) begin
            count = snap_read(sfd);
            for (int i = 0; i < int'(count); i++)
                `N2L_SNAP_MODEL.backdoor_write_word(n2l_sdram_pkg::SDRAM_ADDR_W'(offset + 32'(4 * i)), snap_read(sfd));
        end else if ((tag & 32'hffff_ff00) == SNAP_MASKED) begin
            data = snap_read(sfd);
            old = `N2L_SNAP_MODEL.backdoor_read_word(n2l_sdram_pkg::SDRAM_ADDR_W'(offset));
            for (int b = 0; b < 4; b++) merged[8*b +: 8] = tag[b] ? data[8*b +: 8] : old[8*b +: 8];
            `N2L_SNAP_MODEL.backdoor_write_word(n2l_sdram_pkg::SDRAM_ADDR_W'(offset), merged);
        end else $fatal(1, "n2l_perf_fixture: bad snapshot record %h in %s", tag, path);
        records++;
    end
    $fclose(sfd);
    return records;
endfunction

logic snap_taken, verify_taken;
initial begin
    snap_taken = 0; verify_taken = 0; snap_done = 0; restore_checked = 0;
    snap_cycle = 0; snap_records = 0;
end
always @(posedge clk) begin
    if (snap_load) begin
        if (!rst) $fatal(1, "snapshot load requires reset");
        snap_records <= snap_apply(string'(image_path));
    end
    if (snap_req && !snap_taken && snap_clean) begin
        snap_state($sformatf("snap_%0d.state", snap_index), snap_next_pc, snap_next_src);
        snap_memory($sformatf("snap_%0d.mem", snap_index));
        snap_taken <= 1'b1;
        snap_done <= 1'b1;
        snap_cycle <= cycles;
    end
    if (!snap_req) begin
        snap_taken <= 1'b0;
        snap_done <= 1'b0;
    end
    // After a restore: the first clean boundary in the restored privilege is
    // dumped for the continuity check (no restored instruction has executed).
    if (restore_arm && !verify_taken && snap_clean && `N2L_SNAP_CSR.csr_state.priv == restore_priv) begin
        snap_state("restored.state", snap_next_pc, snap_next_src);
        verify_taken <= 1'b1;
        restore_checked <= 1'b1;
        snap_cycle <= cycles;
    end
end
