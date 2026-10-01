// Bytewise accidental-error checks for the boot-only UART SDRAM protocol.
// The framing CRC and stored-SDRAM digest have deliberately different widths.
package n2l_boot_dma_pkg;
    localparam int CHUNK_BYTES = 4096;
    localparam int LINE_BYTES = 16;
    localparam int SDRAM_BYTES = 64 * 1024 * 1024;

    // IEEE CRC-32, reflected. Call with 32'hffffffff before the first byte,
    // then complement after the last byte. Wire fields are little-endian.
    function automatic logic [31:0] crc32_byte(input logic [31:0] crc,
                                               input logic [7:0] value);
        logic [31:0] result;
        result = crc ^ {24'b0, value};
        for (int bit_index = 0; bit_index < 8; bit_index++)
            result = result[0] ? ((result >> 1) ^ 32'hedb88320) : (result >> 1);
        return result;
    endfunction

    // CRC128-N2P: x^128+x^7+x^2+x+1, init=0, non-reflected, xorout=0.
    // The digest is an accidental-error check, not authentication.
    function automatic logic [127:0] crc128_byte(input logic [127:0] crc,
                                                 input logic [7:0] value);
        logic [127:0] result;
        result = crc ^ {value, 120'b0};
        for (int bit_index = 0; bit_index < 8; bit_index++)
            result = result[127] ? ((result << 1) ^ 128'h87) : (result << 1);
        return result;
    endfunction
endpackage
