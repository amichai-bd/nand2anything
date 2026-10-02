`include "src/common/rtl/macros.vh"

// Hack UART_TX memory-mapped transmitter with a shared-TX hook.
//
// The CPU writes one byte into a single holding register; busy_o stays high
// until that byte has been handed to the common n2a_uart_tx and its frame
// has completed. A second requester (the UART debug bridge) uses the
// dbg_tx_* valid/ready pair and always wins arbitration: while
// dbg_tx_valid_i is high the pending CPU byte simply waits, it is never
// dropped. Software must poll busy_o before writing; a write while busy_o is
// high replaces the pending byte (an unsupported software sequence).
module hack_uart_mmio #(
    parameter int unsigned CLKS_PER_BIT = 217
) (
    input  logic       clk_i,
    input  logic       rst_i,
    input  logic       write_i,
    input  logic [7:0] write_data_i,
    output logic       busy_o,
    input  logic       dbg_tx_valid_i,
    input  logic [7:0] dbg_tx_byte_i,
    output logic       dbg_tx_ready_o,
    output logic       tx_o
);
    logic       pending_q;
    logic       pending_d;
    logic [7:0] byte_q;
    logic [7:0] byte_d;
    logic       uart_byte_valid;
    logic       uart_byte_ready;
    logic [7:0] uart_byte;
    logic       uart_busy;
    logic       cpu_accept;

    // Bridge bytes take priority; the CPU byte is accepted only while the
    // bridge is idle and the transmitter is ready.
    assign uart_byte_valid = dbg_tx_valid_i || pending_q;
    assign uart_byte = dbg_tx_valid_i ? dbg_tx_byte_i : byte_q;
    assign cpu_accept = pending_q && !dbg_tx_valid_i && uart_byte_ready;
    assign dbg_tx_ready_o = uart_byte_ready;
    assign busy_o = pending_q || uart_busy;

    always_comb begin
        pending_d = pending_q;
        byte_d = byte_q;
        if (cpu_accept) begin
            pending_d = 1'b0;
        end
        if (write_i) begin
            pending_d = 1'b1;
            byte_d = write_data_i;
        end
    end

    `N2A_DFF_RST(pending_q, pending_d, clk_i, rst_i)
    `N2A_DFF_RST(byte_q, byte_d, clk_i, rst_i)

    // The common transmitter resets asynchronously; rst_i is a synchronous
    // system reset, so its release is already aligned to clk_i.
    n2a_uart_tx #(
        .CLKS_PER_BIT(CLKS_PER_BIT)
    ) u_uart_tx (
        .clk_i       (clk_i),
        .reset_i     (rst_i),
        .byte_valid_i(uart_byte_valid),
        .byte_ready_o(uart_byte_ready),
        .byte_i      (uart_byte),
        .busy_o      (uart_busy),
        .tx_o        (tx_o)
    );
endmodule
