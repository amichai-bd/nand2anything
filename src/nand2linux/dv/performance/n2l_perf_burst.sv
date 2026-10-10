// Simulation-only telemetry primitive; line format in n2l_perf_count.sv.
// Continuous-run tracker: cycles with cond (NAME.cycles), runs started
// (NAME.runs) and a log2 run-length histogram (NAME.len) recorded in the phase
// where each run ends. A run still open at dump is reported as NAME.open.
module n2l_perf_burst #(
    parameter string NAME = "unnamed"
) (
    input logic clk,
    input logic en,
    input logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input logic cond,
    input logic dump,
    input int   fd,
    output logic [31:0] run_length   // length of the open run including this cycle
);
    logic [31:0] open_q;
    logic ends;
    assign run_length = (en && cond) ? open_q + 1 : 32'd0;
    assign ends = en && !cond && (open_q != 0);
    always @(posedge clk) begin
        if (!en) open_q <= 0;
        else open_q <= cond ? open_q + 1 : 0;
        if (dump && open_q != 0) $fwrite(fd, "C %s.open %0d %0d\n", NAME, phase, open_q);
    end
    n2l_perf_count #(.NAME({NAME, ".cycles"})) u_cycles (
        .clk, .en, .phase, .inc(cond), .dump, .fd);
    n2l_perf_count #(.NAME({NAME, ".runs"})) u_runs (
        .clk, .en, .phase, .inc(cond && open_q == 0), .dump, .fd);
    n2l_perf_hist #(.NAME({NAME, ".len"}), .BINS(33), .LOG2(1'b1)) u_len (
        .clk, .en, .phase, .valid(ends), .value(open_q), .dump, .fd);
endmodule
