// Simulation-only telemetry primitive; line format in n2l_perf_count.sv.
// Occupancy of a structure of CAPACITY entries: an exact linear histogram over
// 0..CAPACITY (every enabled cycle is one sample), plus full-cycle runs.
module n2l_perf_occupancy #(
    parameter string NAME = "unnamed",
    parameter int    CAPACITY = 4
) (
    input logic        clk,
    input logic        en,
    input logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input logic [31:0] occupancy,
    input logic        dump,
    input int          fd
);
    logic [31:0] unused_run;
    n2l_perf_hist #(.NAME({NAME, ".occ"}), .BINS(CAPACITY + 2), .LOG2(1'b0)) u_occ (
        .clk, .en, .phase, .valid(1'b1), .value(occupancy), .dump, .fd);
    n2l_perf_burst #(.NAME({NAME, ".full"})) u_full (
        .clk, .en, .phase, .cond(occupancy >= 32'(CAPACITY)), .dump, .fd, .run_length(unused_run));
endmodule
