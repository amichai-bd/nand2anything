// Accelerated bounded verification protocol fixture.
module n2l_boot_dma_verify_fixture (
    input  logic         clk,
    input  logic         rst,
    input  logic         start,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_errors,
    input  logic         link_fault,
    input  logic         manifest_valid,
    input  logic [31:0]  generation,
    input  logic         image_complete,
    input  logic [1:0]   credits,
    input  logic         writes_drained,
    input  logic         earlier_replies_drained,
    input  logic         sdram_idle,
    input  logic         uart_rx_idle,
    input  logic         scan_ready,
    output logic         scan_start,
    input  logic         scan_valid,
    output logic         scan_ack,
    input  logic         scan_verified,
    input  logic         scan_fault,
    input  logic [127:0] firmware_actual,
    input  logic [127:0] kernel_actual,
    input  logic [127:0] dtb_actual,
    input  logic [31:0]  write_wait_cycles,
    input  logic [31:0]  scan_wait_cycles,
    output logic         ready,
    output logic         rx_done,
    output logic         tx_valid,
    output logic [7:0]   tx_byte,
    input  logic         tx_ready,
    input  logic         tx_drained,
    output logic         busy,
    output logic         fault,
    output logic [31:0]  chunk_bytes,
    output logic [31:0]  line_bytes,
    output logic [31:0]  sdram_bytes
);
    assign chunk_bytes = 32'(n2l_boot_dma_pkg::CHUNK_BYTES);
    assign line_bytes = 32'(n2l_boot_dma_pkg::LINE_BYTES);
    assign sdram_bytes = 32'(n2l_boot_dma_pkg::SDRAM_BYTES);
    n2l_boot_dma_verify #(
        .RX_GAP_CYCLES(60), .DRAIN_TIMEOUT_CYCLES(60),
        .SCAN_TIMEOUT_CYCLES(600), .TX_STALL_CYCLES(60)
    ) u_verify (.*);
endmodule
