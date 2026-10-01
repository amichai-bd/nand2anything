// The same unit contract with the board's character pacing (issue #161,
// hostbridge/DV.md "Unit contract"): n2l_hostbridge_fixture with PACED = 1, so
// the mux emits and drains one byte per 20 clocks (bit_clks = 2) and the test
// scales its waits by char_clks_o. Identical ports; no logic of its own.
module n2l_hostbridge_paced_fixture #(
    parameter int TOKEN_TIMEOUT_CYCLES = 4000
) (
    input  logic        clk_i,
    input  logic        reset_i,
    input  logic        tx_hold_i,
    input  logic        mem_error_i,
    input  logic        wire_rx_valid_i,
    input  logic [7:0]  wire_rx_byte_i,
    output logic        wire_tx_valid_o,
    output logic [7:0]  wire_tx_byte_o,
    input  logic        con_tx_valid_i,
    input  logic [7:0]  con_tx_byte_i,
    output logic        con_rx_valid_o,
    output logic [7:0]  con_rx_byte_o,
    input  logic        mem_wr_valid_i,
    input  logic [9:0]  mem_wr_index_i,
    input  logic [31:0] mem_wr_data_i,
    output logic        owned_o,
    output logic [31:0] token_o,
    output logic [15:0] con_tx_dropped_o,
    output logic [15:0] con_rx_dropped_o,
    output logic [23:0] char_clks_o,
    output logic [7:0]  host_status_o,
    output logic        pkt_rx_flush_o,
    output logic        mailbox_irq_o
);
    n2l_hostbridge_fixture #(.TOKEN_TIMEOUT_CYCLES (TOKEN_TIMEOUT_CYCLES), .PACED (1'b1)) u_fixture (.*);
endmodule
