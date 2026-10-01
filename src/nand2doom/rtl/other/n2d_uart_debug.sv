`include "src/common/rtl/macros.vh"

module n2d_uart_debug
    import n2d_pkg::*;
#(
    parameter int unsigned CLKS_PER_BIT = 25,
    parameter int unsigned INTERBYTE_TIMEOUT_CYCLES = 512,
    parameter int unsigned OP_TIMEOUT_CYCLES = 1024,
    parameter int unsigned HALT_TIMEOUT_CYCLES = OP_TIMEOUT_CYCLES,
    parameter int unsigned MAX_WORDS = 8
) (
    input  logic                  clk_i,
    input  logic                  reset_i,
    input  logic                  uart_rx_i,
    output logic                  uart_tx_o,

    // Port groups (n2d_pkg), one direction each; see io/MAS.md.
    output n2d_debug_control_t    debug_control_o,
    input  n2d_debug_status_t     debug_status_i,
    output n2d_input_event_t      input_event_o,
    input  logic                  input_event_ready_i,
    output n2d_debug_txn_req_t    txn_req_o,
    input  n2d_debug_txn_status_t txn_status_i,
    output n2d_debug_mem_req_t    mem_req_o,
    input  n2d_debug_mem_rsp_t    mem_rsp_i
);
    logic [7:0] rx_byte, tx_byte, engine_rx_byte, engine_tx_byte;
    logic rx_valid, rx_error, tx_valid, tx_ready, tx_busy;
    // rx_busy feeds only the simulation-only PHY observation below.
    /* verilator lint_off UNUSEDSIGNAL */
    logic rx_busy;
    /* verilator lint_on UNUSEDSIGNAL */
    logic engine_rx_valid, engine_rx_error, engine_tx_valid, engine_tx_ready;
    logic engine_idle, engine_frame_idle;

    n2a_uart_rx #(.CLKS_PER_BIT(CLKS_PER_BIT)) uart_rx (
        .clk_i(clk_i), .reset_i(reset_i), .rx_i(uart_rx_i),
        .byte_o(rx_byte), .byte_valid_o(rx_valid), .busy_o(rx_busy),
        .framing_error_o(rx_error)
    );
    n2a_uart_tx #(.CLKS_PER_BIT(CLKS_PER_BIT)) uart_tx (
        .clk_i(clk_i), .reset_i(reset_i), .byte_valid_i(tx_valid),
        .byte_ready_o(tx_ready), .byte_i(tx_byte), .busy_o(tx_busy),
        .tx_o(uart_tx_o)
    );
    n2d_uart_bulk #(.MAX_WORDS(MAX_WORDS)) u_bulk (
        .clk_i(clk_i), .reset_i(reset_i), .rx_byte_i(rx_byte),
        .rx_valid_i(rx_valid), .rx_error_i(rx_error),
        .tx_byte_o(tx_byte), .tx_valid_o(tx_valid), .tx_ready_i(tx_ready),
        .tx_busy_i(tx_busy), .engine_idle_i(engine_idle),
        .engine_frame_idle_i(engine_frame_idle),
        .engine_rx_byte_o(engine_rx_byte), .engine_rx_valid_o(engine_rx_valid),
        .engine_rx_error_o(engine_rx_error), .engine_tx_byte_i(engine_tx_byte),
        .engine_tx_valid_i(engine_tx_valid), .engine_tx_ready_o(engine_tx_ready)
    );
    n2d_uart_debug_engine #(
        .CLKS_PER_BIT(CLKS_PER_BIT),
        .INTERBYTE_TIMEOUT_CYCLES(INTERBYTE_TIMEOUT_CYCLES),
        .OP_TIMEOUT_CYCLES(OP_TIMEOUT_CYCLES),
        .HALT_TIMEOUT_CYCLES(HALT_TIMEOUT_CYCLES), .MAX_WORDS(MAX_WORDS)
    ) u_engine (
        .rx_byte(engine_rx_byte), .rx_valid(engine_rx_valid),
        .rx_framing_error(engine_rx_error), .tx_byte(engine_tx_byte),
        .tx_valid(engine_tx_valid), .tx_ready(engine_tx_ready), .idle_o(engine_idle),
        .frame_idle_o(engine_frame_idle),
        .clk_i(clk_i),
        .reset_i(reset_i),
        .debug_control_o(debug_control_o),
        .debug_status_i(debug_status_i),
        .input_event_o(input_event_o),
        .input_event_ready_i(input_event_ready_i),
        .txn_req_o(txn_req_o),
        .txn_status_i(txn_status_i),
        .mem_req_o(mem_req_o),
        .mem_rsp_i(mem_rsp_i)
    );
    `N2A_ASSERT_CLOCKED_FATAL(clk_i, reset_i, (!$isunknown({rx_busy, tx_busy})),
        "UART PHY busy status is unknown")
endmodule
