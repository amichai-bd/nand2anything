// Simulation-only telemetry primitive; line format in n2l_perf_count.sv.
// A bank of N named counters; inc[i] counts NAMES[i].
module n2l_perf_bank #(
    parameter int    N = 1,
    parameter string NAMES [N] = '{"unnamed"}
) (
    input logic clk,
    input logic en,
    input logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input logic [N-1:0] inc,
    input logic dump,
    input int   fd
);
    longint unsigned count [n2l_perf_pkg::PHASES][N];
    initial foreach (count[p, i]) count[p][i] = 0;
    function automatic void bump();
        for (int i = 0; i < N; i++) if (inc[i]) count[phase][i]++;
    endfunction
    always @(posedge clk) begin
        if (dump) for (int p = 0; p < n2l_perf_pkg::PHASES; p++)
            for (int i = 0; i < N; i++)
                if (count[p][i] != 0) $fwrite(fd, "C %s %0d %0d\n", NAMES[i], p, count[p][i]);
        if (en && inc != '0) bump();
    end
endmodule
