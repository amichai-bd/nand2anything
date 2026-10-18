// Public byte/register interface only: no internal FIFO/status observation.
module n2l_uart_oe_fixture (
    input logic clk, rst, ready,
    input logic core_read, host_read, core_write,
    input logic [31:0] write_word,
    input logic [31:0] word_idx,
    input logic [3:0] lanes,
    input logic rx_valid,
    input logic [7:0] rx_byte,
    input logic [15:0] phy_errors, mux_drops,
    output logic [31:0] core_word, host_word,
    output logic tx_valid, irq,
    output logic [7:0] tx_byte,
    output logic [15:0] divisor
);
    n2l_pkg::t_mem_word_req core_req, host_req;
    always_comb begin
        core_req = '0;
        host_req = '0;
        core_req.rd_en = core_read;
        core_req.wr_en = core_write;
        core_req.wr_word = write_word;
        host_req.rd_en = host_read;
        core_req.word_idx = word_idx;
        host_req.word_idx = word_idx;
        core_req.lane_wr_en = lanes;
        host_req.lane_wr_en = lanes;
    end
    n2l_uart16550 uart (
        .tx_ready(1'b1),
        .clk(clk), .rst(rst), .ready_Q103H(ready),
        .req_Q103H(core_req), .host_req(host_req),
        .rd_word_Q104H(core_word), .host_rd_word(host_word),
        .tx_valid(tx_valid), .tx_byte(tx_byte),
        .rx_valid(rx_valid), .rx_byte(rx_byte), .phy_rx_frame_errors(phy_errors), .mux_rx_dropped(mux_drops),
        .uart_irq(irq), .divisor(divisor)
    );
endmodule
