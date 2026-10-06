// Simulation-only telemetry primitive; line format in n2l_perf_count.sv.
module n2l_perf_hist #(
    parameter string NAME = "unnamed",
    parameter int    BINS = 33,
    parameter bit    LOG2 = 1'b1
) (
    input logic        clk,
    input logic        en,
    input logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input logic        valid,
    input logic [31:0] value,
    input logic        dump,
    input int          fd
);
    longint unsigned hbin [n2l_perf_pkg::PHASES][BINS];
    longint unsigned samples [n2l_perf_pkg::PHASES];
    longint unsigned sum [n2l_perf_pkg::PHASES];
    logic [31:0] max_value [n2l_perf_pkg::PHASES];
    initial begin
        foreach (samples[p]) begin
            samples[p] = 0; sum[p] = 0; max_value[p] = 0;
            for (int b = 0; b < BINS; b++) hbin[p][b] = 0;
        end
    end
    // The bin is computed only for an accepted sample (no per-cycle work).
    function automatic int bin_of(input logic [31:0] v);
        int b;
        b = (v == 0) ? 0 : (LOG2 ? $clog2(64'(v) + 64'd1) : ((v >= 32'(BINS - 1)) ? BINS - 1 : int'(v)));
        return (b > BINS - 1) ? BINS - 1 : b;
    endfunction
    function automatic void sample();
        hbin[phase][bin_of(value)]++;
        samples[phase]++;
        sum[phase] += 64'(value);
        if (value > max_value[phase]) max_value[phase] = value;
    endfunction
    always @(posedge clk) begin
        if (dump) begin
            $fwrite(fd, "K %s %s %0d\n", NAME, LOG2 ? "log2" : "lin", BINS);
            for (int p = 0; p < n2l_perf_pkg::PHASES; p++) begin
                if (samples[p] != 0)
                    $fwrite(fd, "S %s %0d %0d %0d %0d\n", NAME, p, samples[p], sum[p], max_value[p]);
                for (int b = 0; b < BINS; b++)
                    if (hbin[p][b] != 0) $fwrite(fd, "H %s %0d %0d %0d\n", NAME, p, b, hbin[p][b]);
            end
        end
        if (en && valid) sample();
    end
endmodule
