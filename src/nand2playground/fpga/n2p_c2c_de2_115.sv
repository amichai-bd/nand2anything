`include "src/common/rtl/macros.vh"

// de2_115: c2c node 1, 25 MHz, pins owned by c2c/HAS.md.
module n2p_c2c_de2_115 (
    input  logic       CLOCK_50,
    input  logic       KEY0_N,
    input  logic       UART_RX,
    output logic       UART_TX,
    output logic [17:0] LEDR,
    output logic       LINK_LED,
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
    n2p_c2c_board #(.NODE_ID(4'd1)) u_board (
        .clock_50_i(CLOCK_50), .key0_n_i(KEY0_N),
        .uart_rx_i(UART_RX), .uart_tx_o(UART_TX),
        .led_o(led), .link_up_o(LINK_LED),
        .c2c_ready_n_o(C2C_READY_N), .c2c_tx_req_o(C2C_TX_REQ),
        .c2c_tx_d_o(C2C_TX_D), .c2c_rx_ack_o(C2C_RX_ACK),
        .c2c_peer_ready_n_i(C2C_PEER_READY_N), .c2c_rx_req_i(C2C_RX_REQ),
        .c2c_rx_d_i(C2C_RX_D), .c2c_tx_ack_i(C2C_TX_ACK)
    );
    assign LEDR = led[17:0];
    `N2A_UNUSED_BITS(unused_led, led[31:18])
endmodule
