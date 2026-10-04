module n2a_uart_loopback_fixture #(
    parameter int unsigned CLKS_PER_BIT = 217,
    parameter int unsigned FRAC_NUM = 0,
    parameter int unsigned FRAC_DEN = 1
) (
    input  logic       clk_i,
    input  logic       reset_i,
    input  logic       tx_byte_valid_i,
    output logic       tx_byte_ready_o,
    input  logic [7:0] tx_byte_i,
    output logic       tx_busy_o,
    output logic       serial_o,
    output logic [7:0] rx_byte_o,
    output logic       rx_byte_valid_o,
    output logic       rx_busy_o,
    output logic       rx_framing_error_o
);
    n2a_uart_tx #(
        .CLKS_PER_BIT(CLKS_PER_BIT), .FRAC_NUM(FRAC_NUM), .FRAC_DEN(FRAC_DEN)
    ) transmitter (
        .clk_i(clk_i),
        .reset_i(reset_i),
        .byte_valid_i(tx_byte_valid_i),
        .byte_ready_o(tx_byte_ready_o),
        .byte_i(tx_byte_i),
        .busy_o(tx_busy_o),
        .tx_o(serial_o)
    );

    n2a_uart_rx #(
        .CLKS_PER_BIT(CLKS_PER_BIT), .FRAC_NUM(FRAC_NUM), .FRAC_DEN(FRAC_DEN)
    ) receiver (
        .clk_i(clk_i),
        .reset_i(reset_i),
        .rx_i(serial_o),
        .byte_o(rx_byte_o),
        .byte_valid_o(rx_byte_valid_o),
        .busy_o(rx_busy_o),
        .framing_error_o(rx_framing_error_o)
    );
endmodule
