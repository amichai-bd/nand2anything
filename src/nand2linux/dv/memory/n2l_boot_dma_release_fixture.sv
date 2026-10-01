// Accelerated final-handoff fixture; output constants pin the shared package.
module n2l_boot_dma_release_fixture (
    input  logic        clk, rst, start_g, start_c, rx_valid, rx_idle,
    input  logic [7:0]  rx_byte,
    input  logic [15:0] rx_errors,
    input  logic        link_fault, manifest_valid, verified,
    input  logic [31:0] generation, verified_generation,
    input  logic [1:0]  credits,
    input  logic        writes_drained, earlier_replies_drained,
    input  logic        sdram_idle, dma_drained,
    input  logic [31:0] entry_addr, dtb_addr,
    output logic        ready_g, ready_c, rx_done, tx_valid,
    output logic [7:0]  tx_byte,
    input  logic        tx_ready, tx_drained,
    output logic        busy, fault, verified_release, record_valid,
    output logic [31:0] record_generation, record_entry, record_dtb,
    output logic [31:0] chunk_bytes, line_bytes, sdram_bytes
);
    assign chunk_bytes = 32'(n2l_boot_dma_pkg::CHUNK_BYTES);
    assign line_bytes = 32'(n2l_boot_dma_pkg::LINE_BYTES);
    assign sdram_bytes = 32'(n2l_boot_dma_pkg::SDRAM_BYTES);
    n2l_boot_dma_release #(
        .RX_GAP_CYCLES(60), .DRAIN_TIMEOUT_CYCLES(60),
        .WAIT_COMMIT_CYCLES(100), .TX_STALL_CYCLES(60), .QUIET_CYCLES(80)
    ) u_release (.*);
endmodule
