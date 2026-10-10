// Actual board tops and default UART/timeout values, portable memory backend.
module n2p_c2c_board_fixture (
    input  logic        ref_a,
    input  logic        ref_b,
    input  logic        rst_a,
    input  logic        rst_b,
    input  logic        absent_b,
    input  logic        uart_rx,
    output logic        uart_tx,
    output logic        clk_a,
    output logic [17:0] led_a,
    output logic [8:0]  led_b,
    output logic        link_up_a,
    output logic        link_up_b
);
    logic       a_ready_n, a_tx_req, a_rx_ack, a_peer_ready_n, a_rx_req, a_tx_ack;
    logic [3:0] a_tx_d, a_rx_d;
    logic       b_ready_n, b_tx_req, b_rx_ack, b_peer_ready_n, b_rx_req, b_tx_ack;
    logic [3:0] b_tx_d, b_rx_d;
    logic [9:0] b_ledr;
    n2p_c2c_de2_115 u_a (
        .CLOCK_50(ref_a), .KEY0_N(!rst_a), .UART_RX(uart_rx), .UART_TX(uart_tx),
        .LEDR(led_a), .LINK_LED(link_up_a),
        .C2C_READY_N(a_ready_n), .C2C_TX_REQ(a_tx_req), .C2C_TX_D(a_tx_d),
        .C2C_RX_ACK(a_rx_ack), .C2C_PEER_READY_N(a_peer_ready_n),
        .C2C_RX_REQ(a_rx_req), .C2C_RX_D(a_rx_d), .C2C_TX_ACK(a_tx_ack)
    );
    n2p_c2c_de10_lite u_b (
        .CLOCK_50(ref_b), .KEY0_N(!rst_b), .LEDR(b_ledr),
        .C2C_READY_N(b_ready_n), .C2C_TX_REQ(b_tx_req), .C2C_TX_D(b_tx_d),
        .C2C_RX_ACK(b_rx_ack), .C2C_PEER_READY_N(b_peer_ready_n),
        .C2C_RX_REQ(b_rx_req), .C2C_RX_D(b_rx_d), .C2C_TX_ACK(b_tx_ack)
    );
    assign led_b = b_ledr[8:0];
    assign link_up_b = b_ledr[9];
    // Observation-only alias for the reusable pin-level host's bit timing.
    assign clk_a = u_a.u_board.clk_q;
    n2p_c2c_wires u_wires (
        .a_absent(absent_b), .b_absent(absent_b),
        .a_ready_n_o(a_ready_n), .a_tx_req_o(a_tx_req), .a_rx_ack_o(a_rx_ack),
        .a_tx_d_o(a_tx_d), .a_peer_ready_n_i(a_peer_ready_n),
        .a_rx_req_i(a_rx_req), .a_tx_ack_i(a_tx_ack), .a_rx_d_i(a_rx_d),
        .b_ready_n_o(b_ready_n), .b_tx_req_o(b_tx_req), .b_rx_ack_o(b_rx_ack),
        .b_tx_d_o(b_tx_d), .b_peer_ready_n_i(b_peer_ready_n),
        .b_rx_req_i(b_rx_req), .b_tx_ack_i(b_tx_ack), .b_rx_d_i(b_rx_d)
    );
endmodule
