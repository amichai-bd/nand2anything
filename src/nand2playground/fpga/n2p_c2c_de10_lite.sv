`include "src/common/rtl/macros.vh"

// de10_lite: c2c node 2, 25 MHz, pins owned by c2c/HAS.md.
module n2p_c2c_de10_lite (
    input  logic       CLOCK_50,
    input  logic       KEY0_N,
    output logic [9:0] LEDR,
    output logic       C2C_READY_N,
    output logic       C2C_TX_REQ,
    output logic [3:0] C2C_TX_D,
    output logic       C2C_RX_ACK,
    input  logic       C2C_PEER_READY_N,
    input  logic       C2C_RX_REQ,
    input  logic [3:0] C2C_RX_D,
    input  logic       C2C_TX_ACK
);
    logic [31:0] led;
    logic unused_uart_tx;
    n2p_c2c_board #(.NODE_ID(4'd2)) u_board (
        .clock_50_i(CLOCK_50), .key0_n_i(KEY0_N),
        .uart_rx_i(1'b1), .uart_tx_o(unused_uart_tx),
        .led_o(led), .link_up_o(LEDR[9]),
        .c2c_ready_n_o(C2C_READY_N), .c2c_tx_req_o(C2C_TX_REQ),
        .c2c_tx_d_o(C2C_TX_D), .c2c_rx_ack_o(C2C_RX_ACK),
        .c2c_peer_ready_n_i(C2C_PEER_READY_N), .c2c_rx_req_i(C2C_RX_REQ),
        .c2c_rx_d_i(C2C_RX_D), .c2c_tx_ack_i(C2C_TX_ACK)
    );
    assign LEDR[8:0] = led[8:0];
    `N2A_UNUSED_BITS(unused_led, led[31:9])
endmodule
