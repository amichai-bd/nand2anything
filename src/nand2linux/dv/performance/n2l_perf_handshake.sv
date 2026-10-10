// Simulation-only telemetry primitive; line format in n2l_perf_count.sv.
// Ready/valid boundary: valid cycles, backpressured cycles (valid && !ready),
// accepted handshakes, and the backpressure run lengths.
module n2l_perf_handshake #(
    parameter string NAME = "unnamed"
) (
    input logic clk,
    input logic en,
    input logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input logic valid,
    input logic ready,
    input logic dump,
    input int   fd,
    output logic [31:0] blocked_run
);
    n2l_perf_count #(.NAME({NAME, ".valid"})) u_valid (
        .clk, .en, .phase, .inc(valid), .dump, .fd);
    n2l_perf_count #(.NAME({NAME, ".accept"})) u_accept (
        .clk, .en, .phase, .inc(valid && ready), .dump, .fd);
    n2l_perf_count #(.NAME({NAME, ".ready_idle"})) u_idle (
        .clk, .en, .phase, .inc(!valid && ready), .dump, .fd);
    n2l_perf_burst #(.NAME({NAME, ".blocked"})) u_blocked (
        .clk, .en, .phase, .cond(valid && !ready), .dump, .fd, .run_length(blocked_run));
endmodule
