// Real baud-paced 16550 feeding a deliberately small console mux queue.
module n2l_uart_backpressure_fixture (
    input logic clk, rst, wr_valid,
    input logic [31:0] wr_word,
    input logic [3:0] wr_lanes,
    input logic phy_ready,
    output logic tx_valid,
    output logic [7:0] tx_byte,
    output logic console_ready,
    output logic [15:0] dropped
);
    n2l_pkg::t_mem_word_req req, unused_req;
    logic con_valid;
    logic [7:0] con_byte;
    logic [31:0] unused_core_word, unused_host_word;
    logic unused_irq;
    logic [15:0] unused_divisor;
    always_comb begin
        req = '0;
        unused_req = '0;
        req.wr_en = wr_valid;
        req.wr_word = wr_word;
        req.lane_wr_en = wr_lanes;
    end
    n2l_uart16550 #(.SIM_FAST_TX(1'b0), .DIVISOR_PRESCALE(2),
        .EXACT_2M_DIVISOR6(1'b1), .EXACT_2M_QUARTERS(50)) u_uart (
        .clk(clk), .rst(rst), .ready_Q103H(1'b1), .req_Q103H(req), .host_req(unused_req),
        .rd_word_Q104H(unused_core_word), .host_rd_word(unused_host_word),
        .tx_valid(con_valid), .tx_byte(con_byte), .tx_ready(console_ready),
        .rx_valid(1'b0), .rx_byte(8'd0), .phy_rx_frame_errors(16'd0), .mux_rx_dropped(16'd0),
        .uart_irq(unused_irq), .divisor(unused_divisor)
    );
    logic unused_rx_valid, unused_pkt_valid, unused_flush, unused_bulk_valid;
    logic unused_bulk_abort, unused_pkt_ready, unused_idle;
    logic [7:0] unused_rx_byte, unused_bulk_byte, unused_pkt_bytes[0:15];
    logic [15:0] unused_rx_dropped;
    logic [23:0] unused_char_clks;
    n2l_uart_mux #(.TX_FIFO_DEPTH(8), .EXACT_2M_DIVISOR6(1'b1), .EXACT_2M_QUARTERS(50)) u_mux (
        .clk(clk), .rst(rst), .bit_clks(20'd6), .escape_i(1'b0),
        .con_tx_valid(con_valid), .con_tx_byte(con_byte), .con_tx_ready(console_ready),
        .con_rx_valid(unused_rx_valid), .con_rx_byte(unused_rx_byte),
        .phy_tx_valid(tx_valid), .phy_tx_byte(tx_byte), .phy_tx_ready(phy_ready),
        .project_idle(unused_idle), .phy_rx_valid(1'b0), .phy_rx_byte(8'd0),
        .pkt_rx_valid(unused_pkt_valid), .pkt_rx_bytes(unused_pkt_bytes), .pkt_rx_flush(unused_flush),
        .bulk_rx_valid(unused_bulk_valid), .bulk_rx_byte(unused_bulk_byte), .bulk_rx_abort(unused_bulk_abort),
        .bulk_rx_fault(1'b0), .bulk_rx_admit(1'b0), .bulk_rx_cancel(1'b0),
        .pkt_tx_busy(1'b0), .pkt_tx_valid(1'b0), .pkt_tx_byte(8'd0), .pkt_tx_ready(unused_pkt_ready),
        .con_tx_dropped(dropped), .con_rx_dropped(unused_rx_dropped), .char_clks(unused_char_clks)
    );
endmodule
