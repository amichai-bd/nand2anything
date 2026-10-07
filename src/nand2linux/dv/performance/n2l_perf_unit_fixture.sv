// Simulation-only unit composition of the telemetry primitives and the CPI
// classifier (wiki/src/nand2linux/perf/DV.md "Monitor DV"). Every monitor
// input is a top-level port driven by test_perf_monitor.py; the dump writes
// perf_counters.txt with the same open/write/close sequence as n2l_perf_fixture.

module n2l_perf_unit_fixture (
    output bit          clk,
    input  logic        rst,
    input  logic        en,
    input  logic [3:0]  phase,
    input  logic        dump,
    output logic        dumped,
    // primitives
    input  logic        count_inc,
    input  logic        hist_valid,
    input  logic [31:0] hist_value,
    input  logic        burst_cond,
    output logic [31:0] burst_run,
    input  logic        hs_valid,
    input  logic        hs_ready,
    input  logic [31:0] occupancy,
    input  logic [2:0]  bank_inc,
    input  logic        recent_push,
    input  logic [27:0] recent_line,
    output logic        recent_hit,
    output logic        recent_seq,
    // CPI classifier (n2l_perf_cpi ports)
    input  logic valid_Q100H, fetch_advance_Q100H, fetch_redirect_Q100H, redirect_Q100H,
    input  logic fetch_xlate_ready_Q100H, imem_ready_Q101H, debug_halt_req,
    input  logic ic_bypass, ic_inv_busy,
    input  logic [27:0] ic_fetch_line,
    input  logic [2:0] ic_owner_state0, ic_owner_state1,
    input  logic [27:0] ic_owner_line0, ic_owner_line1,
    input  logic instruction_valid_Q101H, ctrl_valid_q_Q102H, ctrl_valid_q_Q103H,
    input  logic ctrl_valid_Q104H, ctrl_valid_Q105H, ready_Q101H, advance_Q102H,
    input  logic next_ctrl_valid_Q103H, pipe_hold, debug_halt_ack, store_quota_hold,
    input  logic flush_Q101H, branch_taken_Q102H, refetch_redirect_Q102H, trap_redirect_Q102H,
    input  logic replay_flush, replay_Q104H, hint_miss, q103_replay, q103_replay_miss,
    input  logic load_use_hazard_Q102H, csr_counter_hazard_Q102H, irq_settle_hazard_Q102H,
    input  logic guard_hazard_Q102H, muldiv_stall_Q102H, walk_hold_Q102H, mmu_stall_Q102H,
    input  logic atomic_stall_Q102H, dmem_stall_Q102H, wfi_stall_Q102H, retire_trap_Q105H,
    input  logic [2:0] fe_sub, admit_sub, dmiss_sub,
    input  logic [3:0] fe_admit_sub, fe_l1_sub, itlb_sub, dwalk_sub, held_sub,
    output logic [5:0] cycle_class,
    output logic [3:0] cycle_sub,
    output logic [63:0] mismatches
);
    timeunit 1ns;
    timeprecision 1ps;
    initial clk = 0;
    always #20ns clk = ~clk;

    int fd;
    logic dump_open, dump_write, dump_close;
    initial begin
        dump_open = 0; dump_write = 0; dump_close = 0; dumped = 0; fd = 0;
    end
    always @(posedge clk) begin
        dump_write <= dump_open;
        dump_close <= dump_write;
        dumped <= dump_close;
        if (dump && !dump_open && !dump_write && !dump_close) begin
            fd <= $fopen("perf_counters.txt", "w");
            dump_open <= 1'b1;
        end else dump_open <= 1'b0;
        if (dump_close) $fclose(fd);
    end

    logic [31:0] unused_hs_run;
    n2l_perf_count #(.NAME("u.count")) u_count (.clk, .en, .phase, .inc(count_inc), .dump(dump_write), .fd);
    n2l_perf_hist #(.NAME("u.lin"), .BINS(6), .LOG2(1'b0)) u_lin (
        .clk, .en, .phase, .valid(hist_valid), .value(hist_value), .dump(dump_write), .fd);
    n2l_perf_hist #(.NAME("u.log2"), .BINS(33), .LOG2(1'b1)) u_log2 (
        .clk, .en, .phase, .valid(hist_valid), .value(hist_value), .dump(dump_write), .fd);
    n2l_perf_burst #(.NAME("u.burst")) u_burst (
        .clk, .en, .phase, .cond(burst_cond), .dump(dump_write), .fd, .run_length(burst_run));
    n2l_perf_handshake #(.NAME("u.hs")) u_hs (
        .clk, .en, .phase, .valid(hs_valid), .ready(hs_ready), .dump(dump_write), .fd, .blocked_run(unused_hs_run));
    n2l_perf_occupancy #(.NAME("u.occ"), .CAPACITY(4)) u_occ (
        .clk, .en, .phase, .occupancy, .dump(dump_write), .fd);
    localparam string BANK_NAMES [3] = '{"u.bank.a", "u.bank.b", "u.bank.c"};
    n2l_perf_bank #(.N(3), .NAMES(BANK_NAMES)) u_bank (
        .clk, .en, .phase, .inc(bank_inc), .dump(dump_write), .fd);
    n2l_perf_recent #(.DEPTH(4)) u_recent (
        .clk, .rst, .push(recent_push), .line(recent_line), .hit(recent_hit), .seq(recent_seq));

    logic [2:0] owner_state [2];
    logic [27:0] owner_line [2];
    assign owner_state[0] = ic_owner_state0;
    assign owner_state[1] = ic_owner_state1;
    assign owner_line[0] = ic_owner_line0;
    assign owner_line[1] = ic_owner_line1;
    n2l_perf_pkg::t_cpi_class cls;
    assign cycle_class = cls;
    n2l_perf_cpi #(.STRICT(1'b0)) u_cpi (
        .clk, .rst, .en, .phase, .dump(dump_write), .fd,
        .valid_Q100H, .fetch_advance_Q100H, .fetch_redirect_Q100H, .redirect_Q100H,
        .fetch_xlate_ready_Q100H, .imem_ready_Q101H, .debug_halt_req, .ic_bypass, .ic_inv_busy,
        .ic_fetch_line, .ic_owner_state(owner_state), .ic_owner_line(owner_line),
        .instruction_valid_Q101H, .ctrl_valid_q_Q102H, .ctrl_valid_q_Q103H, .ctrl_valid_Q104H,
        .ctrl_valid_Q105H, .ready_Q101H, .advance_Q102H, .next_ctrl_valid_Q103H, .pipe_hold,
        .debug_halt_ack, .store_quota_hold, .flush_Q101H, .branch_taken_Q102H, .refetch_redirect_Q102H,
        .trap_redirect_Q102H, .replay_flush, .replay_Q104H, .hint_miss, .q103_replay, .q103_replay_miss,
        .load_use_hazard_Q102H, .csr_counter_hazard_Q102H, .irq_settle_hazard_Q102H, .guard_hazard_Q102H,
        .muldiv_stall_Q102H, .walk_hold_Q102H, .mmu_stall_Q102H, .atomic_stall_Q102H, .dmem_stall_Q102H,
        .wfi_stall_Q102H, .retire_trap_Q105H, .fe_sub, .fe_admit_sub, .fe_l1_sub, .itlb_sub, .dwalk_sub,
        .held_sub, .admit_sub, .dmiss_sub,
        .cycle_class(cls), .cycle_sub);
    assign mismatches = u_cpi.mismatches;
endmodule
