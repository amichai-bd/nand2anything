// Public combinational view of the boot DMA package byte updates.
module n2l_boot_dma_crc_fixture (
    input  logic [31:0]  crc32_state,
    input  logic [127:0] crc128_state,
    input  logic [7:0]   data_byte,
    output logic [31:0]  crc32_next,
    output logic [127:0] crc128_next,
    output logic [31:0]  chunk_bytes,
    output logic [31:0]  line_bytes,
    output logic [31:0]  sdram_bytes
);
    assign crc32_next = n2l_boot_dma_pkg::crc32_byte(crc32_state, data_byte);
    assign crc128_next = n2l_boot_dma_pkg::crc128_byte(crc128_state, data_byte);
    assign chunk_bytes = 32'(n2l_boot_dma_pkg::CHUNK_BYTES);
    assign line_bytes = 32'(n2l_boot_dma_pkg::LINE_BYTES);
    assign sdram_bytes = 32'(n2l_boot_dma_pkg::SDRAM_BYTES);
endmodule
