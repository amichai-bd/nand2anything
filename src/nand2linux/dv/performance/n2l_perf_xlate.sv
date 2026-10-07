// Simulation-only translation telemetry (wiki/src/nand2linux/perf/HAS.md
// "Translation causes"). Read-only observations of n2l_mmu, its two n2l_tlb
// instances and n2l_ctrl; nothing here reaches the SoC.
//  1. Walker sub-tags for the CPI tracker (n2l_perf_cpi): the walker state of
//     the walk an XLATE_ITLB, XLATE_DWALK or XLATE_HELD bubble waits on, or
//     why that walk has not started, captured when the bubble is created. The
//     charged split xlate.<class>.<sub> therefore sums exactly to
//     cpi.CPI_XLATE_<class> per phase (every 4-bit code is named).
//  2. Miss causes: a shadow history per TLB side records how each
//     translation last left the TLB (evicted by a round-robin fill, dropped
//     by a megapage fill that overlaps it, or invalidated by sfence.vma or a
//     satp write; a satp read invalidates nothing since #323, so its cause
//     stays zero). Each walk that fills is classified by the history
//     of the page (megapage: its 4 MiB region) it fills: never present (cold)
//     or the way it left. Split by the privilege the walk was accepted in.
//  3. Walk outcomes per side: fills (above), faults and drops by reason.
//  4. Invalidations by form (sfence.vma x0/x0, addr, asid, addr+asid; satp
//     write) and the I/D entries each one drops. The request is counted in
//     its Q102 cycle; the RTL applies it one edge later (MAS.md "TLB
//     invalidation"), so the entries it drops are each TLB's kill vector in
//     that cycle (inval_apply), and only they enter the shadow history.
// Counter lines follow n2l_perf_count.sv.

module n2l_perf_xlate #(
    parameter int ENTRIES = n2l_pkg::TLB_ENTRIES,
    localparam int IW = (ENTRIES > 1) ? $clog2(ENTRIES) : 1
) (
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input  logic dump,
    input  int   fd,
    input  n2l_perf_pkg::t_cpi_class cycle_class,
    input  logic [3:0] cycle_sub,
    input  logic [1:0] priv,              // current privilege (t_priv: M 3, S 1, U 0)
    input  logic [1:0] data_eff_priv,     // effective data privilege (MPRV applied)
    // walker
    input  logic [2:0] mmu_state,         // t_mmu_state
    input  logic mmu_start,
    input  logic data_walk_start,         // the accepted walk is the data side's
    input  logic captured_fetch,          // the walk in flight serves the fetch
    input  logic [1:0] xs_state,          // held-slot translation state
    input  logic walk_drop,
    input  logic fetch_kill,              // a redirect drops the fetch walk (else a
                                          // flush, else a PTE the D-cache cannot answer)
    input  logic walk_ends,
    input  logic walk_fault,
    // why a fetch walk has not been granted (n2l_ctrl mmu_fetch_req_valid_Q100H terms)
    input  logic older_in_flight,         // an older slot or data access is still in the pipe
    input  logic dmem_busy,
    // TLB invalidation request (mmu_ctrl.inval_Q102H) and the Q102
    // instruction that caused it; the cycle it is applied (tlb_inval_Q103H)
    // and the entries each TLB drops then (n2l_tlb kill_vec)
    input  logic flush,
    input  logic inval_apply,
    input  logic is_sfence,
    input  logic [4:0] rs1,
    input  logic [4:0] rs2,
    input  logic [1:0] csr_op,            // t_csr_op
    input  logic csr_imm_en,
    input  logic [4:0] csr_imm,
    // the two TLBs (index 0: I-TLB, 1: D-TLB) and the walker's fill entry
    input  logic [ENTRIES-1:0] tlb_valid [2],
    input  logic [ENTRIES-1:0] tlb_kill [2],
    input  logic [ENTRIES-1:0] tlb_overlap [2],
    input  logic [n2l_pkg::SV32_VPN_W-1:0] tlb_vpn [2][ENTRIES],
    input  logic tlb_mega [2][ENTRIES],
    input  logic [IW-1:0] tlb_victim [2],
    input  logic tlb_fill [2],
    input  logic [n2l_pkg::SV32_VPN_W-1:0] fill_vpn,
    input  logic fill_mega,
    output logic [3:0] itlb_sub,
    output logic [3:0] dwalk_sub,
    output logic [3:0] held_sub,
    output logic flush_event,             // first cycle of a flush
    output logic [2:0] flush_form
);
    import n2l_perf_pkg::*;
    localparam logic [2:0] MMU_IDLE = 3'd0;
    // Walker sub-tags 1..7 are the t_mmu_state code of the walk itself
    localparam logic [3:0] SUB_ACCEPT = 4'd0, SUB_OTHER_WALK = 4'd8;
    localparam logic [3:0] SUB_I_DRAIN = 4'd9, SUB_I_DCACHE = 4'd10, SUB_I_NOT_GRANTED = 4'd11;
    localparam logic [3:0] SUB_D_NOT_STARTED = 4'd9;
    localparam logic [3:0] SUB_H_XS = 4'd9;           // + xs_state
    // History codes and miss causes
    localparam int CAUSES = 6;
    localparam byte unsigned H_EVICT = 1, H_OVERLAP = 2, H_SFENCE = 3, H_SATP_WRITE = 4, H_SATP_READ = 5;
    localparam int FORMS = 6;
    localparam logic [2:0] F_SATP_WRITE = 3'd4, F_SATP_READ = 3'd5;

    //----------------------------------------------------------
    // 1. Walker sub-tags (combinational, sampled by n2l_perf_cpi)
    //----------------------------------------------------------
    always_comb begin
        if (mmu_state != MMU_IDLE) itlb_sub = captured_fetch ? 4'(mmu_state) : SUB_OTHER_WALK;
        else if (mmu_start) itlb_sub = data_walk_start ? SUB_OTHER_WALK : SUB_ACCEPT;
        else if (older_in_flight) itlb_sub = SUB_I_DRAIN;
        else if (dmem_busy) itlb_sub = SUB_I_DCACHE;
        else itlb_sub = SUB_I_NOT_GRANTED;
        if (mmu_state != MMU_IDLE) dwalk_sub = captured_fetch ? SUB_OTHER_WALK : 4'(mmu_state);
        else if (mmu_start && data_walk_start) dwalk_sub = SUB_ACCEPT;
        else dwalk_sub = SUB_D_NOT_STARTED;
        if (mmu_state != MMU_IDLE) held_sub = captured_fetch ? SUB_OTHER_WALK : 4'(mmu_state);
        else if (mmu_start && data_walk_start) held_sub = SUB_ACCEPT;
        else held_sub = SUB_H_XS + 4'(xs_state);
    end

    //----------------------------------------------------------
    // Charged split: one bank, each XLATE cycle counts once in its class's
    // sub-tag row and once in its class's privilege row
    //----------------------------------------------------------
    localparam int NQ = 4 * 16 + 4 * 3;
    localparam string QNAMES [NQ] = '{
        "xlate.itlb.accept", "xlate.itlb.pte1_read", "xlate.itlb.pte1_wait", "xlate.itlb.pte1_check",
        "xlate.itlb.pte0_wait", "xlate.itlb.pte0_check", "xlate.itlb.pte1_eval", "xlate.itlb.pte0_eval",
        "xlate.itlb.busy_data_walk", "xlate.itlb.drain", "xlate.itlb.dcache_busy", "xlate.itlb.not_granted",
        "xlate.itlb.s12", "xlate.itlb.s13", "xlate.itlb.s14", "xlate.itlb.s15",
        "xlate.dwalk.accept", "xlate.dwalk.pte1_read", "xlate.dwalk.pte1_wait", "xlate.dwalk.pte1_check",
        "xlate.dwalk.pte0_wait", "xlate.dwalk.pte0_check", "xlate.dwalk.pte1_eval", "xlate.dwalk.pte0_eval",
        "xlate.dwalk.busy_fetch_walk", "xlate.dwalk.not_started", "xlate.dwalk.s10", "xlate.dwalk.s11",
        "xlate.dwalk.s12", "xlate.dwalk.s13", "xlate.dwalk.s14", "xlate.dwalk.s15",
        "xlate.held.accept", "xlate.held.pte1_read", "xlate.held.pte1_wait", "xlate.held.pte1_check",
        "xlate.held.pte0_wait", "xlate.held.pte0_check", "xlate.held.pte1_eval", "xlate.held.pte0_eval",
        "xlate.held.busy_fetch_walk", "xlate.held.xs_capture", "xlate.held.xs_lookup", "xlate.held.xs_walk_wait",
        "xlate.held.xs_result", "xlate.held.s13", "xlate.held.s14", "xlate.held.s15",
        "xlate.replay.slot", "xlate.replay.refetch", "xlate.replay.killed", "xlate.replay.s3",
        "xlate.replay.s4", "xlate.replay.s5", "xlate.replay.s6", "xlate.replay.s7",
        "xlate.replay.s8", "xlate.replay.s9", "xlate.replay.s10", "xlate.replay.s11",
        "xlate.replay.s12", "xlate.replay.s13", "xlate.replay.s14", "xlate.replay.s15",
        "xlate.priv.itlb.u", "xlate.priv.itlb.s", "xlate.priv.itlb.m",
        "xlate.priv.dwalk.u", "xlate.priv.dwalk.s", "xlate.priv.dwalk.m",
        "xlate.priv.held.u", "xlate.priv.held.s", "xlate.priv.held.m",
        "xlate.priv.replay.u", "xlate.priv.replay.s", "xlate.priv.replay.m"
    };
    function automatic int priv_index(input logic [1:0] p);
        return (p == 2'd3) ? 2 : ((p == 2'd1) ? 1 : 0);
    endfunction
    logic [NQ-1:0] q_inc;
    always_comb begin
        int row;
        row = -1;
        case (cycle_class)
            CPI_XLATE_ITLB:   row = 0;
            CPI_XLATE_DWALK:  row = 1;
            CPI_XLATE_HELD:   row = 2;
            CPI_XLATE_REPLAY: row = 3;
            default:          row = -1;
        endcase
        q_inc = '0;
        if (row >= 0) begin
            q_inc[row * 16 + int'(cycle_sub)] = 1'b1;
            q_inc[64 + row * 3 + priv_index(priv)] = 1'b1;
        end
    end
    n2l_perf_bank #(.N(NQ), .NAMES(QNAMES)) u_charged (.clk, .en, .phase, .inc(q_inc), .dump, .fd);

    //----------------------------------------------------------
    // 3. Walk outcomes: faults by side and privilege, drops by side and reason
    //----------------------------------------------------------
    logic [1:0] walk_priv;                // privilege the walk in flight was accepted in
    always @(posedge clk) begin
        if (rst) walk_priv <= 2'd3;
        else if (mmu_start) walk_priv <= data_walk_start ? data_eff_priv : priv;
    end
    localparam int NW = 12;
    localparam string WNAMES [NW] = '{
        "xlate.fault.i.u", "xlate.fault.i.s", "xlate.fault.i.m",
        "xlate.fault.d.u", "xlate.fault.d.s", "xlate.fault.d.m",
        "xlate.drop.i.flush", "xlate.drop.i.redirect", "xlate.drop.i.pte_retry",
        "xlate.drop.d.flush", "xlate.drop.d.redirect", "xlate.drop.d.pte_retry"
    };
    logic [NW-1:0] w_inc;
    always_comb begin
        int side;
        side = captured_fetch ? 0 : 1;
        w_inc = '0;
        if (walk_ends && walk_fault) w_inc[side * 3 + priv_index(walk_priv)] = 1'b1;
        if (walk_drop && mmu_state != MMU_IDLE)
            w_inc[6 + side * 3 + (flush ? 0 : (fetch_kill ? 1 : 2))] = 1'b1;
    end
    n2l_perf_bank #(.N(NW), .NAMES(WNAMES)) u_walks (.clk, .en, .phase, .inc(w_inc), .dump, .fd);

    //----------------------------------------------------------
    // 4. Flush form and the entries it drops
    //----------------------------------------------------------
    logic flush_q;
    logic satp_writes;
    // A satp access writes for csrrw/csrrwi, and for csrrs/csrrc(i) with a
    // nonzero source (Zicsr: rs1 = x0 / uimm = 0 does not write)
    assign satp_writes = csr_op == 2'd1 || (csr_op != 2'd0 && (csr_imm_en ? csr_imm != 5'd0 : rs1 != 5'd0));
    assign flush_form = is_sfence ? {1'b0, rs2 != 5'd0, rs1 != 5'd0} : (satp_writes ? F_SATP_WRITE : F_SATP_READ);
    assign flush_event = flush && !flush_q;
    always @(posedge clk) flush_q <= !rst && flush;
    byte unsigned flush_code;
    assign flush_code = is_sfence ? H_SFENCE : (satp_writes ? H_SATP_WRITE : H_SATP_READ);
    // The request's form and history code, held for the cycle it is applied
    logic [2:0] apply_form;
    byte unsigned apply_code;
    always @(posedge clk) if (flush) begin
        apply_form <= flush_form;
        apply_code <= flush_code;
    end
    logic [$clog2(ENTRIES + 1)-1:0] lost [2];
    always_comb for (int s = 0; s < 2; s++) lost[s] = $countones(tlb_kill[s]);
    localparam string FORM_NAMES [FORMS] = '{"sfence_all", "sfence_addr", "sfence_asid", "sfence_addr_asid",
                                             "satp_write", "satp_read"};
    longint unsigned flushes [PHASES][FORMS];
    longint unsigned flush_lost [PHASES][FORMS][2];
    initial begin
        foreach (flushes[p, f]) flushes[p][f] = 0;
        foreach (flush_lost[p, f, s]) flush_lost[p][f][s] = 0;
    end
    // Private accumulators are updated in place (n2l_perf_count.sv)
    function automatic void count_flush();
        if (flush_event) flushes[phase][flush_form]++;
    endfunction
    function automatic void count_lost();
        flush_lost[phase][apply_form][0] += longint'(lost[0]);
        flush_lost[phase][apply_form][1] += longint'(lost[1]);
    endfunction
    always @(posedge clk) begin
        if (dump) for (int p = 0; p < PHASES; p++) for (int f = 0; f < FORMS; f++) begin
            if (flushes[p][f] != 0) $fwrite(fd, "C xlate.flush.%s %0d %0d\n", FORM_NAMES[f], p, flushes[p][f]);
            if (flush_lost[p][f][0] != 0)
                $fwrite(fd, "C xlate.flush.%s.lost_i %0d %0d\n", FORM_NAMES[f], p, flush_lost[p][f][0]);
            if (flush_lost[p][f][1] != 0)
                $fwrite(fd, "C xlate.flush.%s.lost_d %0d %0d\n", FORM_NAMES[f], p, flush_lost[p][f][1]);
        end
        if (en && flush) count_flush();
        if (en && inval_apply) count_lost();
    end
    n2l_perf_hist #(.NAME("xlate.flush.lost"), .BINS(2 * ENTRIES + 1), .LOG2(1'b0)) u_lost (
        .clk, .en, .phase, .valid(inval_apply), .value(32'(lost[0]) + 32'(lost[1])), .dump, .fd);

    //----------------------------------------------------------
    // 2. Miss causes from a shadow history per side
    //----------------------------------------------------------
    // History key: a 4 KiB page by its VPN, a megapage by its VPN[1] (bit 20 set)
    function automatic int unsigned page_key(input logic [n2l_pkg::SV32_VPN_W-1:0] vpn, input logic mega);
        return mega ? (32'h0010_0000 | 32'(vpn[n2l_pkg::SV32_VPN_W-1:n2l_pkg::SV32_VPN0_W])) : 32'(vpn);
    endfunction
    localparam string SIDE_NAMES [2] = '{"i", "d"};
    localparam string CAUSE_NAMES [CAUSES] = '{"cold", "capacity", "overlap", "sfence", "satp_write", "satp_read"};
    localparam string PRIV_NAMES [3] = '{"u", "s", "m"};
    for (genvar s = 0; s < 2; s++) begin : g_side
        byte unsigned history [int unsigned];
        longint unsigned misses [PHASES][CAUSES][3];
        initial foreach (misses[p, c, v]) misses[p][c][v] = 0;
        // The history and the accumulators are private and updated in place
        function automatic void record_flush();
            // Only the entries the request drops; an invalidation wins over a
            // fill in the same cycle (n2l_tlb, and rv_mmu never fills then)
            for (int e = 0; e < ENTRIES; e++)
                if (tlb_kill[s][e]) history[page_key(tlb_vpn[s][e], tlb_mega[s][e])] = apply_code;
        endfunction
        function automatic void record_fill();
            int unsigned key;
            logic [2:0] cause;
            key = page_key(fill_vpn, fill_mega);
            cause = history.exists(key) ? 3'(history[key]) : 3'd0;
            if (en) misses[phase][cause][priv_index(walk_priv)]++;
            // The victim is replaced (an eviction unless it overlaps the
            // fill: then it is the same translation updated in place);
            // every other overlapping entry is dropped
            for (int e = 0; e < ENTRIES; e++) begin
                if (!tlb_valid[s][e]) continue;
                if (IW'(e) == tlb_victim[s] && !tlb_overlap[s][e])
                    history[page_key(tlb_vpn[s][e], tlb_mega[s][e])] = H_EVICT;
                else if (IW'(e) != tlb_victim[s] && tlb_overlap[s][e])
                    history[page_key(tlb_vpn[s][e], tlb_mega[s][e])] = H_OVERLAP;
            end
        endfunction
        always @(posedge clk) begin
            if (dump) for (int p = 0; p < PHASES; p++) for (int c = 0; c < CAUSES; c++) for (int v = 0; v < 3; v++)
                if (misses[p][c][v] != 0)
                    $fwrite(fd, "C xlate.miss.%s.%s.%s %0d %0d\n", SIDE_NAMES[s], CAUSE_NAMES[c], PRIV_NAMES[v], p,
                            misses[p][c][v]);
            if (rst) history.delete();
            else if (inval_apply) record_flush();
            else if (tlb_fill[s]) record_fill();
        end
    end
endmodule
