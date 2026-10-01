module n2l_boot_dma_status_fixture (
    input  logic        clk,
    input  logic        rst,
    input  logic        start,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    input  logic [15:0] rx_errors,
    input  logic        link_fault,
    input  logic        manifest_valid,
    input  logic [31:0] generation,
    input  logic [31:0] committed_next_sequence,
    input  logic [1:0]  committed_next_role,
    input  logic [31:0] committed_next_offset,
    input  logic [1:0]  credits,
    input  logic        writes_drained,
    input  logic        earlier_replies_drained,
    input  logic        sdram_idle,
    input  logic        uart_rx_idle,
    output logic        ready,
    output logic        rx_done,
    output logic        tx_valid,
    output logic [7:0]  tx_byte,
    input  logic        tx_ready,
    output logic        tx_done,
    output logic        busy,
    output logic        fault,
    output logic [31:0] chunk_bytes,
    output logic [31:0] line_bytes,
    output logic [31:0] sdram_bytes
);
    assign chunk_bytes = 32'(n2l_boot_dma_pkg::CHUNK_BYTES);
    assign line_bytes = 32'(n2l_boot_dma_pkg::LINE_BYTES);
    assign sdram_bytes = 32'(n2l_boot_dma_pkg::SDRAM_BYTES);
    n2l_boot_dma_status #(
        .RX_GAP_CYCLES(16),
        .DRAIN_TIMEOUT_CYCLES(24),
        .TX_STALL_CYCLES(16)
    ) u_status (
        .clk(clk), .rst(rst), .start(start), .rx_valid(rx_valid),
        .rx_byte(rx_byte), .rx_errors(rx_errors), .link_fault(link_fault),
        .manifest_valid(manifest_valid), .generation(generation),
        .committed_next_sequence(committed_next_sequence),
        .committed_next_role(committed_next_role),
        .committed_next_offset(committed_next_offset),
        .credits(credits), .writes_drained(writes_drained),
        .earlier_replies_drained(earlier_replies_drained),
        .sdram_idle(sdram_idle), .uart_rx_idle(uart_rx_idle),
        .ready(ready), .rx_done(rx_done), .tx_valid(tx_valid),
        .tx_byte(tx_byte), .tx_ready(tx_ready), .tx_done(tx_done),
        .busy(busy), .fault(fault)
    );
endmodule
