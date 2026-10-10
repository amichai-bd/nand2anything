// Simulation-only telemetry primitives (wiki/src/nand2linux/perf/HAS.md).
// Each primitive accumulates exact 64-bit values per phase bank in memory and
// writes them once, on the one-cycle dump pulse, to the shared descriptor fd.
// Nothing is formatted per cycle. Lines (order-independent):
//   C <name> <phase> <count>                 counter
//   K <name> <lin|log2> <bins>               histogram kind
//   H <name> <phase> <bin> <count>           nonzero histogram bin
//   S <name> <phase> <samples> <sum> <max>   histogram sample count, sum, max
// Linear bins hold value v in bin min(v, BINS-1) (the last bin is overflow);
// log2 bins hold 0 in bin 0 and [2^(k-1), 2^k - 1] in bin k.
// `en` gates every accumulation (low during reset and outside a run).

module n2l_perf_count #(
    parameter string NAME = "unnamed"
) (
    input logic clk,
    input logic en,
    input logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input logic inc,
    input logic dump,
    input int   fd
);
    longint unsigned count [n2l_perf_pkg::PHASES];
    initial foreach (count[p]) count[p] = 0;
    // Private accumulators are updated in place (no NBA machinery per cycle).
    function automatic void bump();
        count[phase]++;
    endfunction
    always @(posedge clk) begin
        if (dump) for (int p = 0; p < n2l_perf_pkg::PHASES; p++)
            if (count[p] != 0) $fwrite(fd, "C %s %0d %0d\n", NAME, p, count[p]);
        if (en && inc) bump();
    end
endmodule
