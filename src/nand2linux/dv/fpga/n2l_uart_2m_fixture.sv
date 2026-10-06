// Public pin/byte interface with the board's exact-rate divisor-6 policy.
module n2l_uart_2m_fixture #(
    // Quarter-clocks per exact 2 Mbaud bit: 25 at 12.5 MHz, 50 at 25 MHz
    parameter int EXACT_2M_QUARTERS = 25
) (
    input  logic        clk,
    input  logic        rst,
    input  logic [19:0] bit_clks,
    input  logic        tx_valid,
    input  logic [7:0]  tx_byte,
    output logic        rx_valid,
    output logic [7:0]  rx_byte,
    input  logic        rx,
    output logic        tx,
    output logic        tx_busy,
    output logic        tx_ready,
    output logic        tx_drained,
    output logic        rx_busy,
    output logic [15:0] rx_frame_errors
);
    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1), .EXACT_2M_QUARTERS(EXACT_2M_QUARTERS)) u_phy (.*);
endmodule
