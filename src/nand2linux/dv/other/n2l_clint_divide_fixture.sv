// Public-port CLINT: the core write port, mtime and the timer line, at the
// DE2-115's MTIME_DIVIDE (simulation only).
module n2l_clint_divide_fixture #(
    parameter int MTIME_DIVIDE = 2
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        wr_en,
    input  logic [15:0] word_idx,
    input  logic [31:0] wr_word,
    output logic [63:0] mtime,
    output logic        timer_irq
);
    n2l_pkg::t_mem_word_req core_req;
    n2l_pkg::t_mem_word_req host_req;
    logic [31:0] unused_core_word, unused_host_word;
    logic unused_sw_irq;
    always_comb begin
        core_req = '0;
        host_req = '0;
        core_req.wr_en = wr_en;
        core_req.word_idx = n2l_pkg::RV_ADDR_W'(word_idx);
        core_req.lane_wr_en = wr_en ? 4'hf : 4'h0;
        core_req.wr_word = wr_word;
    end
    n2l_clint #(.MTIME_DIVIDE(MTIME_DIVIDE)) u_clint (
        .clk(clk), .rst(rst), .ready_Q103H(1'b1), .retire_valid_Q104H(1'b0),
        .req_Q103H(core_req), .host_req(host_req),
        .rd_word_Q104H(unused_core_word), .host_rd_word(unused_host_word),
        .timer_irq(timer_irq), .sw_irq(unused_sw_irq), .mtime_value(mtime)
    );
    logic unused;
    assign unused = ^{unused_core_word, unused_host_word, unused_sw_irq};
endmodule
