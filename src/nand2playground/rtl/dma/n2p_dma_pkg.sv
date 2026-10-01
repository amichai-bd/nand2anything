package n2p_dma_pkg;
    localparam int FRAME_BYTES = 256;
    localparam int LINE_BYTES = 16;
    localparam int SDRAM_BYTES = 64 * 1024 * 1024;

    function automatic logic [31:0] crc_byte(input logic [31:0] crc, input logic [7:0] value);
        logic [31:0] result;
        result = crc ^ {24'b0, value};
        for (int bit_index = 0; bit_index < 8; bit_index++)
            result = result[0] ? ((result >> 1) ^ 32'hedb88320) : (result >> 1);
        return result;
    endfunction

    // Experimental CRC128-N2P. Polynomial x^128+x^7+x^2+x+1,
    // init=0, no reflection, xorout=0. This is an accidental-error
    // detector, not authentication. The host uses an independent model.
    function automatic logic [127:0] crc128_byte(input logic [127:0] crc,
                                                 input logic [7:0] value);
        logic [127:0] result;
        result = crc ^ {value, 120'b0};
        for (int bit_index = 0; bit_index < 8; bit_index++)
            result = result[127] ? ((result << 1) ^ 128'h87) : (result << 1);
        return result;
    endfunction
endpackage
