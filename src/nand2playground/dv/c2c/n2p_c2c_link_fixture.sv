// Two crossed n2p_c2c_link instances on independent clocks. The cocotb test
// drives both byte streams and both resets.
module n2p_c2c_link_fixture (
    input  logic       clk_a,
    input  logic       rst_a,
    input  logic       clk_b,
    input  logic       rst_b,
    input  logic       absent_a,
    input  logic       absent_b,
    input  logic       tx_valid_a,
    input  logic [7:0] tx_byte_a,
    output logic       tx_ready_a,
    output logic       rx_valid_a,
    output logic [7:0] rx_byte_a,
    input  logic       rx_ready_a,
    output logic       link_up_a,
    input  logic       tx_valid_b,
    input  logic [7:0] tx_byte_b,
    output logic       tx_ready_b,
    output logic       rx_valid_b,
    output logic [7:0] rx_byte_b,
    input  logic       rx_ready_b,
    output logic       link_up_b
);
    logic       a_ready_n, a_tx_req, a_rx_ack, a_peer_ready_n, a_rx_req, a_tx_ack;
    logic [3:0] a_tx_d, a_rx_d;
    logic       b_ready_n, b_tx_req, b_rx_ack, b_peer_ready_n, b_rx_req, b_tx_ack;
    logic [3:0] b_tx_d, b_rx_d;
    logic       unused_peer_ready_a, unused_peer_ready_b;

    n2p_c2c_link u_a (
        .clk(clk_a), .rst(rst_a),
        .tx_valid_i(tx_valid_a), .tx_byte_i(tx_byte_a), .tx_ready_o(tx_ready_a),
        .rx_valid_o(rx_valid_a), .rx_byte_o(rx_byte_a), .rx_ready_i(rx_ready_a),
        .link_up_o(link_up_a), .peer_ready_o(unused_peer_ready_a),
        .c2c_ready_n_o(a_ready_n), .c2c_tx_req_o(a_tx_req), .c2c_tx_d_o(a_tx_d),
        .c2c_rx_ack_o(a_rx_ack), .c2c_peer_ready_n_i(a_peer_ready_n),
        .c2c_rx_req_i(a_rx_req), .c2c_rx_d_i(a_rx_d), .c2c_tx_ack_i(a_tx_ack)
    );
    n2p_c2c_link u_b (
        .clk(clk_b), .rst(rst_b),
        .tx_valid_i(tx_valid_b), .tx_byte_i(tx_byte_b), .tx_ready_o(tx_ready_b),
        .rx_valid_o(rx_valid_b), .rx_byte_o(rx_byte_b), .rx_ready_i(rx_ready_b),
        .link_up_o(link_up_b), .peer_ready_o(unused_peer_ready_b),
        .c2c_ready_n_o(b_ready_n), .c2c_tx_req_o(b_tx_req), .c2c_tx_d_o(b_tx_d),
        .c2c_rx_ack_o(b_rx_ack), .c2c_peer_ready_n_i(b_peer_ready_n),
        .c2c_rx_req_i(b_rx_req), .c2c_rx_d_i(b_rx_d), .c2c_tx_ack_i(b_tx_ack)
    );
    n2p_c2c_wires u_wires (
        .a_absent(absent_a), .b_absent(absent_b),
        .a_ready_n_o(a_ready_n), .a_tx_req_o(a_tx_req), .a_rx_ack_o(a_rx_ack),
        .a_tx_d_o(a_tx_d), .a_peer_ready_n_i(a_peer_ready_n),
        .a_rx_req_i(a_rx_req), .a_tx_ack_i(a_tx_ack), .a_rx_d_i(a_rx_d),
        .b_ready_n_o(b_ready_n), .b_tx_req_o(b_tx_req), .b_rx_ack_o(b_rx_ack),
        .b_tx_d_o(b_tx_d), .b_peer_ready_n_i(b_peer_ready_n),
        .b_rx_req_i(b_rx_req), .b_tx_ack_i(b_tx_ack), .b_rx_d_i(b_rx_d)
    );
endmodule
