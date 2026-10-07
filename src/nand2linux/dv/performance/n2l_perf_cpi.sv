// Simulation-only exclusive CPI classifier (wiki/src/nand2linux/perf/HAS.md
// "Exclusive CPI stack"). A passive bubble-provenance tracker: every slot of
// the six-stage pipeline (Q101..Q105) carries a tag, CPI_VALID for an
// instruction or the class of the event that created the bubble. Tags advance
// with exactly the enables and kills of the n2l_ctrl/n2l_if slot registers, so
// each cycle is charged once:
//   pipe_hold            -> CPI_HALTED (debug ack), CPI_STORE_QUOTA or CPI_DCACHE_MISS
//   Q105 holds a slot    -> CPI_RETIRE / CPI_TRAP_RETIRE
//   otherwise            -> the tag of the Q105 bubble.
// A tag is VALID iff the mirrored RTL valid bit is set; every cycle checks it
// (cpi.tracker_mismatch must stay zero) and the class counters sum to the
// enabled cycles by construction. All inputs are read-only observations.

module n2l_perf_cpi #(
    // 1: a mismatch is also a simulation error (0 only counts it: unit DV injection)
    parameter bit STRICT = 1'b1
) (
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input  logic dump,
    input  int   fd,
    // n2l_if
    input  logic valid_Q100H,
    input  logic fetch_advance_Q100H,
    input  logic fetch_redirect_Q100H,
    input  logic redirect_Q100H,
    input  logic fetch_xlate_ready_Q100H,
    input  logic imem_ready_Q101H,
    input  logic debug_halt_req,
    // n2l_icache state for front-end sub-classes
    input  logic ic_bypass,
    input  logic ic_inv_busy,
    input  logic [27:0] ic_fetch_line,
    input  logic [2:0] ic_owner_state [2],
    input  logic [27:0] ic_owner_line [2],
    // n2l_ctrl slot registers, enables and kills
    input  logic instruction_valid_Q101H,
    input  logic ctrl_valid_q_Q102H,
    input  logic ctrl_valid_q_Q103H,
    input  logic ctrl_valid_Q104H,
    input  logic ctrl_valid_Q105H,
    input  logic ready_Q101H,
    input  logic advance_Q102H,
    input  logic next_ctrl_valid_Q103H,
    input  logic pipe_hold,
    input  logic debug_halt_ack,
    input  logic store_quota_hold,
    input  logic flush_Q101H,
    input  logic branch_taken_Q102H,
    input  logic refetch_redirect_Q102H,
    input  logic trap_redirect_Q102H,
    input  logic replay_flush,
    input  logic replay_Q104H,
    input  logic hint_miss,
    input  logic q103_replay,
    input  logic q103_replay_miss,
    input  logic load_use_hazard_Q102H,
    input  logic csr_counter_hazard_Q102H,
    input  logic irq_settle_hazard_Q102H,
    input  logic guard_hazard_Q102H,
    input  logic muldiv_stall_Q102H,
    input  logic walk_hold_Q102H,
    input  logic mmu_stall_Q102H,
    input  logic atomic_stall_Q102H,
    input  logic dmem_stall_Q102H,
    input  logic wfi_stall_Q102H,
    input  logic retire_trap_Q105H,
    // Causality sub-tags captured when a bubble is created: the fetch stall
    // chain stage of an FE_MEM bubble, the I-side admission reason of an
    // FE_ADMIT bubble, the lookup stage of an FE_L1 bubble, the walker state
    // of an XLATE_ITLB, XLATE_DWALK or XLATE_HELD bubble (n2l_perf_xlate) and
    // the D-cache admission reason of a MEM_ADMIT bubble; a frozen pipe uses
    // the current D-miss chain stage. XLATE_REPLAY bubbles are tagged here by
    // where the replay made them (SUB_REPLAY_*).
    input  logic [2:0] fe_sub,
    input  logic [3:0] fe_admit_sub,
    input  logic [3:0] fe_l1_sub,
    input  logic [3:0] itlb_sub,
    input  logic [3:0] dwalk_sub,
    input  logic [3:0] held_sub,
    input  logic [2:0] admit_sub,
    input  logic [2:0] dmiss_sub,
    output n2l_perf_pkg::t_cpi_class cycle_class,
    output logic [3:0] cycle_sub
);
    import n2l_perf_pkg::*;
    // n2l_icache owner states (t_fetch_owner_state); codes 2 and 3 (the
    // D-cache probe states) were retired by #242
    localparam logic [2:0] OWN_FREE = 3'd0, OWN_LOOKUP = 3'd1;
    // XLATE_REPLAY sub-tags: the replayed Q103 slot, the refetch bubble the
    // replay redirect inserts at Q101, and a younger Q102/Q103 slot it kills
    localparam logic [3:0] SUB_REPLAY_SLOT = 4'd0, SUB_REPLAY_REFETCH = 4'd1, SUB_REPLAY_KILLED = 4'd2;

    t_cpi_class t101, t102, t103, t104, t105;
    t_cpi_class n101, n102, n103, n104, n105;
    t_cpi_class redirect_cause, flush_cause, fetch_cause, stall_cause, replay_cause, kill_cause;
    t_cpi_class t102_eff, t103_eff;
    logic [3:0] s101, s102, s103, s104, s105, n101s, n102s, n103s, n104s, n105s, s102_eff, s103_eff;
    logic [3:0] kill_sub, flush_sub;
    logic ctrl_valid_Q102H, ctrl_valid_Q103H, pipe_advance;
    longint unsigned count [PHASES][CPI_CLASSES];
    longint unsigned mismatches;
    string class_names [CPI_CLASSES];

    assign pipe_advance = !pipe_hold;
    assign ctrl_valid_Q102H = ctrl_valid_q_Q102H && !replay_Q104H;
    assign ctrl_valid_Q103H = ctrl_valid_q_Q103H && !replay_Q104H;
    // The replay that kills the younger slots: its record says whether it
    // was a D-TLB miss (translation) or another replay.
    assign kill_cause = hint_miss ? CPI_XLATE_REPLAY : CPI_REPLAY_OTHER;
    assign replay_cause = q103_replay_miss ? CPI_XLATE_REPLAY : CPI_REPLAY_OTHER;
    assign kill_sub = (kill_cause == CPI_XLATE_REPLAY) ? SUB_REPLAY_KILLED : 4'd0;

    // Redirect priority follows n2l_ctrl: the replay refetch is oldest.
    always_comb begin
        if (replay_flush) redirect_cause = kill_cause;
        else if (trap_redirect_Q102H) redirect_cause = CPI_REDIRECT_TRAP;
        else if (branch_taken_Q102H) redirect_cause = CPI_REDIRECT_BRANCH;
        else if (refetch_redirect_Q102H) redirect_cause = CPI_REDIRECT_REFETCH;
        else redirect_cause = CPI_OTHER;           // debug PC reset
        flush_cause = redirect_cause;
        flush_sub = (replay_flush && kill_cause == CPI_XLATE_REPLAY) ? SUB_REPLAY_KILLED : 4'd0;
    end

    // Why the fetch did not deliver a word this cycle.
    always_comb begin
        logic matched;
        logic [2:0] state;
        matched = 1'b0;
        state = OWN_FREE;
        for (int i = 0; i < 2; i++)
            if (ic_owner_state[i] != OWN_FREE && ic_owner_line[i] == ic_fetch_line) begin
                matched = 1'b1;
                state = ic_owner_state[i];
            end
        if (!valid_Q100H) fetch_cause = CPI_STARTUP;
        else if (debug_halt_req) fetch_cause = CPI_HALTED;
        else if (!fetch_xlate_ready_Q100H) fetch_cause = CPI_XLATE_ITLB;
        else if (ic_bypass) fetch_cause = CPI_FE_UNCACHED;
        else if (ic_inv_busy) fetch_cause = CPI_FE_FENCE;
        else if (!matched) fetch_cause = CPI_FE_ADMIT;
        else if (state == OWN_LOOKUP) fetch_cause = CPI_FE_L1;
        // (CPI_FE_PROBE is never assigned: the D-cache probe was retired by
        // #242; the class stays in the schema at 0 for comparable summaries)
        else fetch_cause = CPI_FE_MEM;
        if (imem_ready_Q101H && fetch_xlate_ready_Q100H && valid_Q100H && !debug_halt_req)
            fetch_cause = CPI_OTHER;               // word ready but not advanced
    end

    // Primary Q102 stall: replay reasons first (they suppress the others).
    always_comb begin
        if (load_use_hazard_Q102H) stall_cause = CPI_LOAD_USE;
        else if (csr_counter_hazard_Q102H) stall_cause = CPI_SERIAL_CSR;
        else if (irq_settle_hazard_Q102H) stall_cause = CPI_SERIAL_IRQ;
        else if (guard_hazard_Q102H) stall_cause = CPI_SERIAL_GUARD;
        else if (muldiv_stall_Q102H) stall_cause = CPI_MULDIV;
        else if (walk_hold_Q102H) stall_cause = CPI_XLATE_DWALK;
        else if (mmu_stall_Q102H) stall_cause = CPI_XLATE_HELD;
        else if (atomic_stall_Q102H) stall_cause = CPI_ATOMIC;
        else if (dmem_stall_Q102H) stall_cause = CPI_MEM_ADMIT;
        else if (wfi_stall_Q102H) stall_cause = CPI_WFI;
        else stall_cause = CPI_OTHER;
    end

    assign t102_eff = (t102 == CPI_VALID && replay_Q104H) ? kill_cause : t102;
    assign t103_eff = (t103 == CPI_VALID && replay_Q104H) ? kill_cause : t103;
    assign s102_eff = (t102 == CPI_VALID && replay_Q104H) ? kill_sub : s102;
    assign s103_eff = (t103 == CPI_VALID && replay_Q104H) ? kill_sub : s103;

    always_comb begin
        // Q101: decode_reset (redirect) wins over the ready_Q101H enable.
        n101 = t101;
        n101s = s101;
        if (fetch_redirect_Q100H) begin
            n101 = redirect_Q100H ? redirect_cause : CPI_OTHER;
            n101s = (redirect_Q100H && redirect_cause == CPI_XLATE_REPLAY) ? SUB_REPLAY_REFETCH : 4'd0;
        end else if (ready_Q101H) begin
            n101 = fetch_advance_Q100H ? CPI_VALID : fetch_cause;
            n101s = 4'd0;
            if (!fetch_advance_Q100H)
                case (fetch_cause)
                    CPI_FE_MEM:     n101s = 4'(fe_sub);
                    CPI_FE_ADMIT:   n101s = fe_admit_sub;
                    CPI_FE_L1:      n101s = fe_l1_sub;
                    CPI_XLATE_ITLB: n101s = itlb_sub;
                    default:        n101s = 4'd0;
                endcase
        end
        // Q102 advances on advance_Q102H; a flush kills the Q101 word.
        n102 = t102;
        n102s = s102;
        if (advance_Q102H) begin
            n102 = flush_Q101H ? flush_cause : (instruction_valid_Q101H ? CPI_VALID : t101);
            n102s = flush_Q101H ? flush_sub : (instruction_valid_Q101H ? 4'd0 : s101);
        end
        // Q103..Q105 advance together unless the pipe is held.
        n103 = t103; n104 = t104; n105 = t105;
        n103s = s103; n104s = s104; n105s = s105;
        if (pipe_advance) begin
            n103 = next_ctrl_valid_Q103H ? CPI_VALID : (ctrl_valid_Q102H ? stall_cause : t102_eff);
            n103s = next_ctrl_valid_Q103H ? 4'd0 : (ctrl_valid_Q102H ? 4'd0 : s102_eff);
            if (!next_ctrl_valid_Q103H && ctrl_valid_Q102H)
                case (stall_cause)
                    CPI_MEM_ADMIT:   n103s = 4'(admit_sub);
                    CPI_XLATE_DWALK: n103s = dwalk_sub;
                    CPI_XLATE_HELD:  n103s = held_sub;
                    default:         n103s = 4'd0;
                endcase
            n104 = (ctrl_valid_Q103H && !q103_replay) ? CPI_VALID :
                   (ctrl_valid_Q103H ? replay_cause : t103_eff);
            n104s = ctrl_valid_Q103H ? SUB_REPLAY_SLOT : s103_eff;
            n105 = ctrl_valid_Q104H ? CPI_VALID : t104;
            n105s = ctrl_valid_Q104H ? 4'd0 : s104;
        end
        cycle_sub = 4'd0;
        if (pipe_hold) begin
            cycle_class = debug_halt_ack ? CPI_HALTED :
                          (store_quota_hold ? CPI_STORE_QUOTA : CPI_DCACHE_MISS);
            cycle_sub = 4'(dmiss_sub);
        end else if (ctrl_valid_Q105H) cycle_class = retire_trap_Q105H ? CPI_TRAP_RETIRE : CPI_RETIRE;
        else begin
            cycle_class = t105;
            cycle_sub = s105;
        end
    end

    initial begin
        t_cpi_class name_of;
        for (int c = 0; c < CPI_CLASSES; c++) begin
            name_of = t_cpi_class'(c);
            class_names[c] = name_of.name();
        end
        mismatches = 0;
        foreach (count[p, c]) count[p][c] = 0;
    end
    function automatic void bump();
        count[phase][int'(cycle_class)]++;
    endfunction
    logic mismatch;
    assign mismatch = ((t101 == CPI_VALID) != instruction_valid_Q101H) ||
                      ((t102 == CPI_VALID) != ctrl_valid_q_Q102H) ||
                      ((t103 == CPI_VALID) != ctrl_valid_q_Q103H) ||
                      ((t104 == CPI_VALID) != ctrl_valid_Q104H) ||
                      ((t105 == CPI_VALID) != ctrl_valid_Q105H) ||
                      (cycle_class == CPI_VALID);
    always @(posedge clk) begin
        // Dump first: pre-edge values, like the RTL counters it is checked against.
        if (dump) begin
            $fwrite(fd, "C cpi.tracker_mismatch 0 %0d\n", mismatches);
            for (int p = 0; p < PHASES; p++)
                for (int c = 0; c < CPI_CLASSES; c++)
                    if (count[p][c] != 0)
                        $fwrite(fd, "C cpi.%s %0d %0d\n", class_names[c], p, count[p][c]);
        end
        if (rst) begin
            t101 <= CPI_STARTUP; t102 <= CPI_STARTUP; t103 <= CPI_STARTUP;
            t104 <= CPI_STARTUP; t105 <= CPI_STARTUP;
            s101 <= 0; s102 <= 0; s103 <= 0; s104 <= 0; s105 <= 0;
        end else begin
            t101 <= n101; t102 <= n102; t103 <= n103; t104 <= n104; t105 <= n105;
            s101 <= n101s; s102 <= n102s; s103 <= n103s; s104 <= n104s; s105 <= n105s;
            if (en) begin
                bump();
                if (mismatch) begin
                    mismatches <= mismatches + 1;
                    if (STRICT) $error("n2l_perf_cpi: tracker/RTL slot valid mismatch tags=%0d/%0d/%0d/%0d/%0d valid=%b%b%b%b%b",
                           t101, t102, t103, t104, t105, instruction_valid_Q101H, ctrl_valid_q_Q102H,
                           ctrl_valid_q_Q103H, ctrl_valid_Q104H, ctrl_valid_Q105H);
                end
            end
        end
    end
endmodule
