// First-version boot DMA manifest: three fixed, disjoint Linux image windows.
// The host supplies exact stored-byte lengths; zero bytes inside those lengths
// are explicit image content and participate in the later SDRAM digest.
module n2l_boot_dma_manifest_check (
    input  logic [31:0] firmware_addr,
    input  logic [31:0] firmware_len,
    input  logic [31:0] kernel_addr,
    input  logic [31:0] kernel_len,
    input  logic [31:0] dtb_addr,
    input  logic [31:0] dtb_len,
    input  logic [31:0] entry_addr,
    input  logic [31:0] dtb_ptr,
    output logic        valid
);
    // Equality to the product map makes overlap and wraparound impossible.
    // A zero length has no stored bytes to verify and cannot be an image role.
    assign valid =
        (firmware_addr == n2l_pkg::N2L_FIRMWARE_BASE_ADDR) &&
        (firmware_len != 32'b0) &&
        (firmware_len <= n2l_pkg::N2L_FIRMWARE_SIZE_BYTES) &&
        (kernel_addr == n2l_pkg::N2L_KERNEL_BASE_ADDR) &&
        (kernel_len != 32'b0) &&
        (kernel_len <= n2l_pkg::N2L_KERNEL_SIZE_BYTES) &&
        (dtb_addr == n2l_pkg::N2L_DTB_BASE_ADDR) &&
        (dtb_len != 32'b0) &&
        (dtb_len <= n2l_pkg::N2L_DTB_SIZE_BYTES) &&
        (entry_addr == n2l_pkg::N2L_FIRMWARE_BASE_ADDR) &&
        (dtb_ptr == n2l_pkg::N2L_DTB_BASE_ADDR);
endmodule
