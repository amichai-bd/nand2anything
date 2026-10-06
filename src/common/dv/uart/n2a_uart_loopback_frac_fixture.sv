// Fractional-period loopback: 3 Mbaud from 25 MHz, 8 1/3 clocks per bit.
module n2a_uart_loopback_frac_fixture (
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
    n2a_uart_loopback_fixture #(
        .CLKS_PER_BIT(8), .FRAC_NUM(1_000_000), .FRAC_DEN(3_000_000)
    ) u_loopback (
        .clk_i, .reset_i, .tx_byte_valid_i, .tx_byte_ready_o, .tx_byte_i,
        .tx_busy_o, .serial_o, .rx_byte_o, .rx_byte_valid_o, .rx_busy_o,
        .rx_framing_error_o
    );
endmodule
