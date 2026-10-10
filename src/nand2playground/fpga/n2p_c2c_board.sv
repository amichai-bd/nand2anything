`include "src/common/rtl/macros.vh"

// Board-neutral wiring for the two c2c images. The 50 MHz reference feeds
// one divide-by-two register on a global clock network (constrained in SDC).
// No vendor clock model is needed in simulation. KEY0 asserts reset
// asynchronously; n2a_reset_sync releases the node only on 25 MHz edges.
module n2p_c2c_board #(
    parameter logic [3:0] NODE_ID = 4'd1
) (
    input  logic        clock_50_i,
    input  logic        key0_n_i,
    input  logic        uart_rx_i,
    output logic        uart_tx_o,
    output logic [31:0] led_o,
    output logic        link_up_o,
    output logic        c2c_ready_n_o,
    output logic        c2c_tx_req_o,
    output logic [3:0]  c2c_tx_d_o,
    output logic        c2c_rx_ack_o,
    input  logic        c2c_peer_ready_n_i,
    input  logic        c2c_rx_req_i,
    input  logic [3:0]  c2c_rx_d_i,
    input  logic        c2c_tx_ack_i
);
    logic clk_q, clk_d, async_reset, reset;
    logic ready_n, link_up;
    logic [31:0] led;
    assign async_reset = !key0_n_i;
    assign clk_d = !clk_q;
    `N2A_DFF_ARST_VAL(clk_q, clk_d, clock_50_i, async_reset, 1'b0)
    n2a_reset_sync u_reset (
        .clk_i(clk_q), .async_reset_i(async_reset), .reset_o(reset)
    );
    // The divider stops while the button is held. READY_N must nevertheless
    // advertise reset immediately; otherwise a running peer could wait for
    // a stopped node. Reset release remains guarded by u_reset and UP_DELAY.
    assign c2c_ready_n_o = reset || ready_n;
    assign link_up_o = !reset && link_up;
    assign led_o = reset ? 32'd0 : led;
    n2p_c2c_node #(.NODE_ID(NODE_ID)) u_node (
        .clk(clk_q), .rst(reset), .uart_rx_i(uart_rx_i), .uart_tx_o(uart_tx_o),
        .led_o(led), .link_up_o(link_up),
        .c2c_ready_n_o(ready_n), .c2c_tx_req_o(c2c_tx_req_o),
        .c2c_tx_d_o(c2c_tx_d_o), .c2c_rx_ack_o(c2c_rx_ack_o),
        .c2c_peer_ready_n_i(c2c_peer_ready_n_i), .c2c_rx_req_i(c2c_rx_req_i),
        .c2c_rx_d_i(c2c_rx_d_i), .c2c_tx_ack_i(c2c_tx_ack_i)
    );
endmodule
