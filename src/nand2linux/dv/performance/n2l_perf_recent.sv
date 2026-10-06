// Simulation-only telemetry primitive; line format in n2l_perf_count.sv.
// Recent-line history: hit is set when line matches one of the last DEPTH
// pushed lines (a re-request of recently transferred data); seq when it is the
// successor of the previous pushed line. Both are combinational on push.
module n2l_perf_recent #(
    parameter int DEPTH = 32
) (
    input  logic clk,
    input  logic rst,
    input  logic push,
    input  logic [27:0] line,
    output logic hit,
    output logic seq
);
    logic [27:0] lines [DEPTH];
    logic [DEPTH-1:0] valid;
    logic [27:0] last;
    logic last_valid;
    always_comb begin
        hit = 1'b0;
        for (int i = 0; i < DEPTH; i++) if (valid[i] && lines[i] == line) hit = 1'b1;
        seq = last_valid && (line == last + 28'd1);
    end
    always @(posedge clk) begin
        if (rst) begin
            valid <= '0;
            last_valid <= 1'b0;
        end else if (push) begin
            for (int i = DEPTH - 1; i > 0; i--) begin
                lines[i] <= lines[i - 1];
                valid[i] <= valid[i - 1];
            end
            lines[0] <= line;
            valid[0] <= 1'b1;
            last <= line;
            last_valid <= 1'b1;
        end
    end
endmodule
