// Short timeout for deterministic control-frame gap testing.
module n2l_boot_dma_manifest_rx_fixture (
    input  logic         clk,
    input  logic         rst,
    input  logic         start,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_errors,
    output logic         ready,
    output logic         manifest_valid,
    output logic         manifest_rejected,
    output logic         done,
    output logic [31:0]  firmware_addr,
    output logic [31:0]  firmware_len,
    output logic [127:0] firmware_crc,
    output logic [31:0]  kernel_addr,
    output logic [31:0]  kernel_len,
    output logic [127:0] kernel_crc,
    output logic [31:0]  dtb_addr,
    output logic [31:0]  dtb_len,
    output logic [127:0] dtb_crc,
    output logic [31:0]  entry_addr,
    output logic [31:0]  dtb_ptr,
    output logic         fault,
    output logic [31:0]  chunk_bytes,
    output logic [31:0]  line_bytes,
    output logic [31:0]  sdram_bytes
);
    assign chunk_bytes = 32'(n2l_boot_dma_pkg::CHUNK_BYTES);
    assign line_bytes = 32'(n2l_boot_dma_pkg::LINE_BYTES);
    assign sdram_bytes = 32'(n2l_boot_dma_pkg::SDRAM_BYTES);
    n2l_boot_dma_manifest_rx #(.RX_GAP_CYCLES(16)) u_decoder (
        .clk(clk), .rst(rst), .start(start), .rx_valid(rx_valid),
        .rx_byte(rx_byte), .rx_errors(rx_errors), .ready(ready),
        .manifest_valid(manifest_valid),
        .manifest_rejected(manifest_rejected), .done(done),
        .firmware_addr(firmware_addr), .firmware_len(firmware_len),
        .firmware_crc(firmware_crc), .kernel_addr(kernel_addr),
        .kernel_len(kernel_len), .kernel_crc(kernel_crc),
        .dtb_addr(dtb_addr), .dtb_len(dtb_len), .dtb_crc(dtb_crc),
        .entry_addr(entry_addr), .dtb_ptr(dtb_ptr), .fault(fault)
    );
endmodule
