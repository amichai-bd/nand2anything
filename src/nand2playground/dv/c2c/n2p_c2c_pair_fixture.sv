// Two identical c2c nodes on independent clocks joined by the jumper model.
// Node A (ID 1) has the host UART; node B (ID 2) has its UART idle, as on the
// bench where only the DE2-115 console cable is attached.
module n2p_c2c_pair_fixture #(
    parameter int unsigned CLKS_PER_BIT = 16,
    parameter int unsigned TIMEOUT_CYCLES = 16384
) (
    input  logic        clk_a,
    input  logic        rst_a,
    input  logic        clk_b,
    input  logic        rst_b,
    input  logic        absent_b,
    input  logic        uart_rx,
    output logic        uart_tx,
    output logic [31:0] led_a,
    output logic [31:0] led_b,
    output logic        link_up_a,
    output logic        link_up_b
);
    logic       a_ready_n, a_tx_req, a_rx_ack, a_peer_ready_n, a_rx_req, a_tx_ack;
    logic [3:0] a_tx_d, a_rx_d;
    logic       b_ready_n, b_tx_req, b_rx_ack, b_peer_ready_n, b_rx_req, b_tx_ack;
    logic [3:0] b_tx_d, b_rx_d;
    logic       unused_uart_tx_b;

    n2p_c2c_node #(.NODE_ID(4'd1), .CLKS_PER_BIT(CLKS_PER_BIT),
                   .TIMEOUT_CYCLES(TIMEOUT_CYCLES)) u_a (
        .clk(clk_a), .rst(rst_a), .uart_rx_i(uart_rx), .uart_tx_o(uart_tx),
        .led_o(led_a), .link_up_o(link_up_a),
        .c2c_ready_n_o(a_ready_n), .c2c_tx_req_o(a_tx_req), .c2c_tx_d_o(a_tx_d),
        .c2c_rx_ack_o(a_rx_ack), .c2c_peer_ready_n_i(a_peer_ready_n),
        .c2c_rx_req_i(a_rx_req), .c2c_rx_d_i(a_rx_d), .c2c_tx_ack_i(a_tx_ack)
    );
    n2p_c2c_node #(.NODE_ID(4'd2), .CLKS_PER_BIT(CLKS_PER_BIT),
                   .TIMEOUT_CYCLES(TIMEOUT_CYCLES)) u_b (
        .clk(clk_b), .rst(rst_b), .uart_rx_i(1'b1), .uart_tx_o(unused_uart_tx_b),
        .led_o(led_b), .link_up_o(link_up_b),
        .c2c_ready_n_o(b_ready_n), .c2c_tx_req_o(b_tx_req), .c2c_tx_d_o(b_tx_d),
        .c2c_rx_ack_o(b_rx_ack), .c2c_peer_ready_n_i(b_peer_ready_n),
        .c2c_rx_req_i(b_rx_req), .c2c_rx_d_i(b_rx_d), .c2c_tx_ack_i(b_tx_ack)
    );
    n2p_c2c_wires u_wires (
        .a_absent(1'b0), .b_absent(absent_b),
        .a_ready_n_o(a_ready_n), .a_tx_req_o(a_tx_req), .a_rx_ack_o(a_rx_ack),
        .a_tx_d_o(a_tx_d), .a_peer_ready_n_i(a_peer_ready_n),
        .a_rx_req_i(a_rx_req), .a_tx_ack_i(a_tx_ack), .a_rx_d_i(a_rx_d),
        .b_ready_n_o(b_ready_n), .b_tx_req_o(b_tx_req), .b_rx_ack_o(b_rx_ack),
        .b_tx_d_o(b_tx_d), .b_peer_ready_n_i(b_peer_ready_n),
        .b_rx_req_i(b_rx_req), .b_tx_ack_i(b_tx_ack), .b_rx_d_i(b_rx_d)
    );
endmodule
