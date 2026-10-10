package n2p_dma_pkg;
    localparam int FRAME_BYTES = 256;
    localparam int LINE_BYTES = 16;
    localparam int SDRAM_BYTES = 64 * 1024 * 1024;

    // Receive, SDRAM-engine and transmit phases of n2p_dma.
    typedef enum logic [3:0] {
        RX_OP, RX_SEQ, RX_ADDR, RX_LEN, RX_DATA, RX_EXPECT, RX_CRC
    } dma_rx_phase_t;
    typedef enum logic [3:0] {
        ENG_IDLE, ENG_W_RAM, ENG_W_CAPTURE, ENG_W_REQ, ENG_W_WAIT,
        ENG_R_REQ, ENG_R_WAIT, ENG_V_REQ, ENG_V_WAIT, ENG_V_BYTES
    } dma_eng_phase_t;
    typedef enum logic [3:0] {
        TX_IDLE, TX_INIT_COUNT, TX_ACK_SEQ, TX_ACK_CREDIT,
        TX_R_SEQ, TX_R_LEN0, TX_R_LEN1, TX_R_DATA,
        TX_R_CRC0, TX_R_CRC1, TX_R_CRC2, TX_R_CRC3, TX_V_BYTES
    } dma_tx_phase_t;

    // n2p_dma state register except the per-slot fields, whose widths follow
    // the module's SLOT_COUNT parameter and are therefore separate registers
    // in n2p_dma.
    typedef struct packed {
        dma_rx_phase_t rx_phase;
        logic rx_is_write;
        logic rx_is_verify;
        logic [7:0] rx_seq;
        logic [31:0] rx_addr;
        logic [15:0] rx_len;
        logic [31:0] rx_verify_len;
        logic [127:0] rx_verify_expected;
        logic [8:0] rx_count;
        logic [2:0] rx_field;
        logic [31:0] rx_crc;
        logic [31:0] rx_expected;
        logic [7:0] next_write_seq;
        dma_eng_phase_t eng_phase;
        logic [8:0] eng_index;
        logic [127:0] eng_line;
        logic eng_saw_busy;
        logic [31:0] committed_frames;
        logic [31:0] line_writes;
        logic [31:0] line_reads;
        logic [31:0] wait_cycles;
        logic read_pending;
        logic read_active;
        logic [7:0] read_seq;
        logic [25:0] read_addr;
        logic [15:0] read_len;
        logic [15:0] read_sent;
        logic read_line_valid;
        logic [127:0] read_line;
        logic [31:0] read_crc;
        logic verify_pending;
        logic verify_active;
        logic verify_reply;
        logic verified;
        logic [7:0] verify_seq;
        logic [25:0] verify_addr;
        logic [31:0] verify_len;
        logic [31:0] verify_scanned;
        logic [31:0] verify_epoch;
        logic [127:0] verify_expected;
        logic [127:0] verify_digest;
        logic [127:0] verify_line;
        logic [3:0] verify_byte;
        logic [4:0] verify_tx_index;
        logic [31:0] verify_tx_crc;
        dma_tx_phase_t tx_phase;
        logic [15:0] tx_gap;
        logic announced;
        logic fault;
    } dma_state_t;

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
