// Simulation-only CPU, translation and stall-causality telemetry
// (wiki/src/nand2linux/perf/HAS.md groups 1, 6.1 and 9). All 35 PMON event
// sources are counted concurrently under their catalog names (pmon.*), next to
// privilege splits, trap causes, walker outcomes and the backpressure chain of
// each CPU-visible memory stall cycle. Read-only observations only.

module n2l_perf_core (
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input  logic dump,
    input  int   fd,
    input  n2l_pkg::t_pmon_events pmon,
    input  n2l_perf_pkg::t_cpi_class cycle_class,
    input  logic [2:0] cycle_sub,         // causality sub-tag of this cycle's class
    // retirement and traps
    input  logic retire_valid,
    input  logic retire_trap,
    input  logic [1:0] priv,              // executing privilege (t_priv)
    input  logic trap_take,               // trap_Q102H
    input  logic [31:0] trap_cause,
    input  logic replay_taken,            // a Q103 slot replayed this edge
    input  logic replay_miss,
    input  logic refetch_redirect,
    // fetch and data handshakes
    input  logic fetch_valid,             // imem_rd_en_Q100H
    input  logic fetch_ready,             // imem_ready_Q101H
    input  logic dmem_slot,
    input  logic dmem_ready,
    input  logic ic_line_valid,
    input  logic ic_line_ready,
    input  logic dc_fill_valid,
    input  logic dc_fill_ready,
    input  logic dc_data_valid,
    input  logic dc_data_ready,
    // walker
    input  logic [2:0] mmu_state,         // t_mmu_state
    input  logic mmu_start,
    input  logic mmu_capture_fetch,
    input  logic walk_drop,
    input  logic pte_leaf,
    input  logic pte_pointer,
    // stall causality: where the critical line is
    input  logic [27:0] d_hold_line,
    input  logic [27:0] d_offer_line [5],
    input  logic [2:0] d_offer_read,
    input  logic [2:0] d_offer_count,
    input  logic [27:0] mc_fill_line [5],
    input  logic [2:0] mc_fill_count,
    input  logic [27:0] mc_fetch_line [2],
    input  logic [1:0] mc_fetch_count,
    input  logic mc_inflight,
    input  logic mc_inflight_write,
    input  logic [1:0] mc_owner,          // t_mc_owner of the operation in flight
    input  logic [27:0] mc_active_line,
    input  logic mc_held,
    input  logic sdram_refreshing,
    input  logic [27:0] i_fetch_line,
    input  logic [2:0] i_owner_state [2],
    input  logic [27:0] i_owner_line [2],
    output logic [2:0] d_stage,           // current D-miss chain stage (for the classifier)
    output logic [2:0] f_stage            // current fetch chain stage (for the classifier)
);
    import n2l_perf_pkg::*;
    localparam logic [2:0] MMU_IDLE = 3'd0, MMU_PTE1_READ = 3'd1, MMU_PTE1_WAIT = 3'd2, MMU_PTE1_CHECK = 3'd3,
        MMU_PTE0_WAIT = 3'd4, MMU_PTE0_CHECK = 3'd5, MMU_PTE1_EVAL = 3'd6, MMU_PTE0_EVAL = 3'd7;
    localparam logic [1:0] OWN_FETCH = 2'd1, OWN_FILL = 2'd3;
    localparam logic [2:0] IOWN_WAIT_RAM = 3'd4;

    localparam int NP = 35;
    localparam string PMON_NAMES [NP] = '{
        "pmon.CYCLES", "pmon.INSTRET", "pmon.IFETCH_WAIT", "pmon.DATA_HOLD", "pmon.LOAD_USE_HOLD",
        "pmon.MULDIV_HOLD", "pmon.ATOMIC_HOLD", "pmon.DATA_ADMISSION_HOLD", "pmon.BRANCH_REDIRECT",
        "pmon.TRAP_ENTRY", "pmon.INTERRUPT_ENTRY", "pmon.ICACHE_DEMAND_ACCESS", "pmon.ICACHE_DEMAND_MISS",
        "pmon.ICACHE_REFILL", "pmon.DCACHE_READ_ACCESS", "pmon.DCACHE_READ_MISS", "pmon.DCACHE_WRITE_MISS",
        "pmon.DCACHE_REFILL", "pmon.DCACHE_WRITEBACK", "pmon.ITLB_ACCESS", "pmon.ITLB_MISS",
        "pmon.DTLB_ACCESS", "pmon.DTLB_MISS", "pmon.WALK_ATTEMPT", "pmon.WALK_ACTIVE", "pmon.PTE_RETRY",
        "pmon.ICACHE_QUEUE_BLOCKED", "pmon.DCACHE_FILL_BLOCKED", "pmon.MEM_FETCH_READ",
        "pmon.MEM_DATA_READ", "pmon.MEM_FILL_READ", "pmon.MEM_WRITE", "pmon.MEM_BACKPRESSURE",
        "pmon.MEM_READ_SERVICE", "pmon.MEM_WRITE_PENDING"
    };
    logic [NP-1:0] pmon_inc;
    // The packed struct lists CYCLES first, i.e. in its most significant bit.
    always_comb for (int i = 0; i < NP; i++) pmon_inc[i] = pmon[NP - 1 - i];
    n2l_perf_bank #(.N(NP), .NAMES(PMON_NAMES)) u_pmon (.clk, .en, .phase, .inc(pmon_inc), .dump, .fd);

    localparam int NB = 45;
    localparam string NAMES [NB] = '{
        "core.cycles.m", "core.cycles.s", "core.cycles.u",
        "core.instret.m", "core.instret.s", "core.instret.u",
        "core.replay", "core.replay_tlb_miss", "core.refetch",
        "mmu.walk.fetch", "mmu.walk.data", "mmu.walk.drop",
        "mmu.state.pte1", "mmu.state.pte0", "mmu.state.eval",
        "mmu.eval1.leaf_megapage", "mmu.eval1.pointer", "mmu.eval1.fault",
        "mmu.eval0.leaf_page", "mmu.eval0.fault",
        "chain.dmiss.dc_offer", "chain.dmiss.mc_queue.behind_write", "chain.dmiss.mc_queue.behind_read",
        "chain.dmiss.mc_queue.refresh", "chain.dmiss.mc_queue.arbitration", "chain.dmiss.sdram",
        "chain.dmiss.return",
        "chain.fetch.ic_offer", "chain.fetch.mc_queue.behind_write", "chain.fetch.mc_queue.behind_read",
        "chain.fetch.mc_queue.refresh", "chain.fetch.mc_queue.arbitration", "chain.fetch.sdram",
        "chain.fetch.return",
        "chain.admit.pipeline_credit", "chain.admit.tq_not_ready", "chain.admit.tq_free",
        "chain.admit.miss_hold", "chain.admit.store_hold", "chain.admit.fill_drain",
        "chain.admit.atomic_warm", "chain.admit.other",
        "chain.multi_block.dmiss", "core.trap.interrupt", "core.trap.exception"
    };

    // Stage of the critical line: offered (not yet accepted by the MC),
    // queued in the MC, in SDRAM service, or returning/installing.
    function automatic logic [2:0] queue_stage(input logic offered, input logic queued,
                                               input logic in_service);
        if (in_service) return 3'd5;
        if (queued) begin
            if (mc_inflight && mc_inflight_write) return 3'd1;
            if (mc_inflight) return 3'd2;
            if (mc_held || sdram_refreshing) return 3'd3;
            return 3'd4;
        end
        if (offered) return 3'd0;
        return 3'd6;
    endfunction

    logic unused_trap_cause_bits;
    assign unused_trap_cause_bits = ^trap_cause[30:4];
    logic [NB-1:0] inc;
    logic d_offered, d_queued, f_offered, f_queued, d_multi;
    always_comb begin
        d_offered = 1'b0;
        for (int k = 0; k < 5; k++)
            if (k < int'(d_offer_count) && d_offer_line[(int'(d_offer_read) + k) % 5] == d_hold_line) d_offered = 1'b1;
        d_queued = 1'b0;
        for (int k = 0; k < 5; k++) if (k < int'(mc_fill_count) && mc_fill_line[k] == d_hold_line) d_queued = 1'b1;
        f_queued = 1'b0;
        for (int k = 0; k < 2; k++) if (k < int'(mc_fetch_count) && mc_fetch_line[k] == i_fetch_line) f_queued = 1'b1;
        f_offered = 1'b0;
        for (int k = 0; k < 2; k++)
            if (i_owner_state[k] == IOWN_WAIT_RAM && i_owner_line[k] == i_fetch_line) f_offered = 1'b1;
        d_stage = queue_stage(d_offered, d_queued,
                              mc_inflight && !mc_inflight_write && mc_owner == OWN_FILL && mc_active_line == d_hold_line);
        f_stage = queue_stage(f_offered, f_queued,
                              mc_inflight && !mc_inflight_write && mc_owner == OWN_FETCH && mc_active_line == i_fetch_line);
        // More than one downstream condition blocking a frozen pipe at once
        // (the chain stage picks one; this counts the overlap)
        d_multi = (d_offered || d_queued) && (mc_inflight || mc_held || sdram_refreshing);
        inc = '0;
        inc[0] = priv == 2'd3;
        inc[1] = priv == 2'd1;
        inc[2] = priv == 2'd0;
        inc[3] = retire_valid && !retire_trap && priv == 2'd3;
        inc[4] = retire_valid && !retire_trap && priv == 2'd1;
        inc[5] = retire_valid && !retire_trap && priv == 2'd0;
        inc[6] = replay_taken;
        inc[7] = replay_taken && replay_miss;
        inc[8] = refetch_redirect;
        inc[9] = mmu_start && mmu_capture_fetch;
        inc[10] = mmu_start && !mmu_capture_fetch;
        inc[11] = walk_drop && mmu_state != MMU_IDLE;
        inc[12] = mmu_state inside {MMU_PTE1_READ, MMU_PTE1_WAIT, MMU_PTE1_CHECK};
        inc[13] = mmu_state inside {MMU_PTE0_WAIT, MMU_PTE0_CHECK};
        inc[14] = mmu_state inside {MMU_PTE1_EVAL, MMU_PTE0_EVAL};
        inc[15] = mmu_state == MMU_PTE1_EVAL && !walk_drop && pte_leaf;
        inc[16] = mmu_state == MMU_PTE1_EVAL && !walk_drop && pte_pointer;
        inc[17] = mmu_state == MMU_PTE1_EVAL && !walk_drop && !pte_leaf && !pte_pointer;
        inc[18] = mmu_state == MMU_PTE0_EVAL && !walk_drop && pte_leaf;
        inc[19] = mmu_state == MMU_PTE0_EVAL && !walk_drop && !pte_leaf;
        for (int s = 0; s < 7; s++) inc[20 + s] = cycle_class == CPI_DCACHE_MISS && cycle_sub == 3'(s);
        for (int s = 0; s < 7; s++) inc[27 + s] = cycle_class == CPI_FE_MEM && cycle_sub == 3'(s);
        for (int r = 0; r < 8; r++) inc[34 + r] = cycle_class == CPI_MEM_ADMIT && cycle_sub == 3'(r);
        inc[42] = cycle_class == CPI_DCACHE_MISS && d_multi;
        inc[43] = trap_take && trap_cause[31];
        inc[44] = trap_take && !trap_cause[31];
    end
    n2l_perf_bank #(.N(NB), .NAMES(NAMES)) u_bank (.clk, .en, .phase, .inc, .dump, .fd);

    // Trap causes: exceptions in bins 0..15, interrupts in 16..31.
    n2l_perf_hist #(.NAME("core.trap_cause"), .BINS(32), .LOG2(1'b0)) u_cause (
        .clk, .en, .phase, .valid(trap_take),
        .value({27'd0, trap_cause[31], trap_cause[3:0]}), .dump, .fd);
    // Walk latency: start to the return to IDLE, split by the requesting side.
    logic [31:0] walk_len;
    logic walk_fetch, walk_ends;
    assign walk_ends = (walk_len != 0) && mmu_state == MMU_IDLE;
    always @(posedge clk) begin
        if (rst) begin
            walk_len <= 0;
            walk_fetch <= 1'b0;
        end else begin
            walk_len <= (mmu_state == MMU_IDLE) ? 0 : walk_len + 1;
            if (mmu_start) walk_fetch <= mmu_capture_fetch;
        end
    end
    n2l_perf_hist #(.NAME("mmu.walk_latency.fetch"), .BINS(130), .LOG2(1'b0)) u_wf (
        .clk, .en, .phase, .valid(walk_ends && walk_fetch), .value(walk_len), .dump, .fd);
    n2l_perf_hist #(.NAME("mmu.walk_latency.data"), .BINS(130), .LOG2(1'b0)) u_wd (
        .clk, .en, .phase, .valid(walk_ends && !walk_fetch), .value(walk_len), .dump, .fd);
    // CPU-visible producer/consumer boundaries.
    logic [31:0] unused_r0, unused_r1, unused_r2, unused_r3, unused_r4, unused_r5;
    n2l_perf_handshake #(.NAME("bp.cpu_fetch")) u_hs_fetch (
        .clk, .en, .phase, .valid(fetch_valid), .ready(fetch_ready), .dump, .fd, .blocked_run(unused_r0));
    n2l_perf_handshake #(.NAME("bp.cpu_dcache")) u_hs_dmem (
        .clk, .en, .phase, .valid(dmem_slot), .ready(dmem_ready), .dump, .fd, .blocked_run(unused_r1));
    // bp.icache_probe: the I-cache probe boundary was retired by #242; kept
    // at 0 for comparable summaries
    n2l_perf_handshake #(.NAME("bp.icache_probe")) u_hs_probe (
        .clk, .en, .phase, .valid(1'b0), .ready(1'b0), .dump, .fd, .blocked_run(unused_r2));
    n2l_perf_handshake #(.NAME("bp.icache_mc_fetch")) u_hs_ic (
        .clk, .en, .phase, .valid(ic_line_valid), .ready(ic_line_ready), .dump, .fd, .blocked_run(unused_r3));
    n2l_perf_handshake #(.NAME("bp.dcache_mc_fill")) u_hs_fill (
        .clk, .en, .phase, .valid(dc_fill_valid), .ready(dc_fill_ready), .dump, .fd, .blocked_run(unused_r4));
    n2l_perf_handshake #(.NAME("bp.dcache_mc_data")) u_hs_data (
        .clk, .en, .phase, .valid(dc_data_valid), .ready(dc_data_ready), .dump, .fd, .blocked_run(unused_r5));
endmodule
