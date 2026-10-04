// Board-to-board jumper model for the c2c experiment: each node's outputs
// drive the peer's matching inputs. Data wires are slower than REQ by
// DATA_SKEW_NS to model jumper and pad skew against the handshake margin.
// An absent side models an unconfigured FPGA: its pins read as the weak
// pull-up level (1).
module n2p_c2c_wires #(
    parameter int DATA_SKEW_NS = 15
) (
    input  logic       a_absent,
    input  logic       b_absent,
    input  logic       a_ready_n_o, a_tx_req_o, a_rx_ack_o,
    input  logic [3:0] a_tx_d_o,
    output logic       a_peer_ready_n_i, a_rx_req_i, a_tx_ack_i,
    output logic [3:0] a_rx_d_i,
    input  logic       b_ready_n_o, b_tx_req_o, b_rx_ack_o,
    input  logic [3:0] b_tx_d_o,
    output logic       b_peer_ready_n_i, b_rx_req_i, b_tx_ack_i,
    output logic [3:0] b_rx_d_i
);
    assign a_peer_ready_n_i = b_absent ? 1'b1 : b_ready_n_o;
    assign a_rx_req_i = b_absent ? 1'b1 : b_tx_req_o;
    assign a_tx_ack_i = b_absent ? 1'b1 : b_rx_ack_o;
    assign #(DATA_SKEW_NS) a_rx_d_i = b_absent ? 4'hf : b_tx_d_o;
    assign b_peer_ready_n_i = a_absent ? 1'b1 : a_ready_n_o;
    assign b_rx_req_i = a_absent ? 1'b1 : a_tx_req_o;
    assign b_tx_ack_i = a_absent ? 1'b1 : a_rx_ack_o;
    assign #(DATA_SKEW_NS) b_rx_d_i = a_absent ? 4'hf : a_tx_d_o;
endmodule
