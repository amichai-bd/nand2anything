// nand2linux UART host bridge protocol (hostbridge/HAS.md).
//----------------------------------------------------------
// One UART carries two streams: the 16550 console bytes and fixed 16-byte
// host packets. A packet starts with the request SOF 0xA5; the console
// escapes a literal 0xA5 as 0xA5 0xA5 in both directions (mux). Requests and
// responses share one 16-byte layout, CRC-16/CCITT-FALSE over bytes 0..13
// (MSB first, init 0xFFFF, poly 0x1021, no xorout) in bytes 14..15:
//
//   [0] SOF   [1] version  [2] opcode|status  [3] seq
//   [4..7] address (little endian)  [8..11] data (little endian)
//   [12] byte_en  [13] burst_len  [14..15] CRC16 (MSB first)
//
// A READ_BURST response with status OK is followed by burst_len words
// (little endian) and a CRC16 over those payload bytes. The constants follow
// the donor uart_ctrl package contract; the byte layout
// and the ownership token are this bridge's own.
//----------------------------------------------------------
package n2l_hostbridge_pkg;

    localparam logic [7:0]  HB_REQ_SOF        = 8'ha5;
    localparam logic [7:0]  HB_RESP_SOF       = 8'h5a;
    localparam logic [7:0]  HB_VERSION        = 8'h01;
    localparam logic [7:0] HB_BULK_VERSION = 8'h02;
    localparam int          HB_PACKET_BYTES   = 16;
    localparam int          HB_CRC_BYTES      = 14;    // CRC covers bytes 0..13
    localparam int          HB_MAX_BURST_WORDS = 64;
    localparam logic [15:0] HB_CRC16_INIT     = 16'hffff;
    localparam logic [15:0] HB_CRC16_POLY     = 16'h1021;

    // Byte indices of the shared layout
    localparam int HB_B_VERSION = 1, HB_B_OPCODE = 2, HB_B_SEQ = 3,   // byte 0 is the SOF
                   HB_B_ADDR = 4, HB_B_DATA = 8, HB_B_BYTE_EN = 12, HB_B_BURST = 13, HB_B_CRC = 14;

    typedef enum logic [7:0] {
        HB_CMD_READ              = 8'h00,
        HB_CMD_WRITE             = 8'h01,
        HB_CMD_READ_BURST        = 8'h02,
        HB_CMD_WRITE_BURST       = 8'h03,
        HB_CMD_FRAME             = 8'h04,
        HB_CMD_FRAME_CANCEL      = 8'h05,
        HB_CMD_HALT              = 8'h10,
        HB_CMD_RESET_PC          = 8'h11,
        HB_CMD_RESUME            = 8'h12,
        HB_CMD_LOAD_IMAGE        = 8'h13,
        HB_CMD_APPLICATION_INPUT = 8'h20,
        HB_CMD_PING              = 8'h7f
    } t_hb_opcode;

    typedef enum logic [7:0] {
        HB_ST_OK                  = 8'h00,
        HB_ST_MALFORMED           = 8'h01,
        HB_ST_UNSUPPORTED_VERSION = 8'h02,
        HB_ST_UNKNOWN_OPCODE      = 8'h03,
        HB_ST_MISALIGNED_ADDR     = 8'h04,
        HB_ST_DECODE_MISS         = 8'h05,   // outside the run-mode filter, or an op this build does not offer
        HB_ST_READ_ONLY_WRITE     = 8'h06,
        HB_ST_ILLEGAL_BYTE_EN     = 8'h07,
        HB_ST_CRC_ERROR           = 8'h08,
        HB_ST_BUSY                = 8'h09,   // another host owns the bridge, or nobody claimed it yet
        HB_ST_HALT_REQUIRED       = 8'h0a,
        HB_ST_BULK_READY          = 8'h0c,
        HB_ST_FRAME_DONE          = 8'h0d,
        HB_ST_FRAME_CANCELLED     = 8'h0e,
        HB_ST_MEMORY_ERROR        = 8'h0b
    } t_hb_status;

    // PING response data: [7:0] version, [15:8] mode (0 run; 1 reserved for the loader),
    // [16] owned by the caller's token, [17] owned by another host
    localparam logic [7:0] HB_MODE_RUN    = 8'h00;

    // CRC-16/CCITT-FALSE, one byte, MSB first
    function automatic logic [15:0] hb_crc16_byte(input logic [15:0] crc, input logic [7:0] data);
        logic [15:0] c;
        c = crc ^ {data, 8'h00};
        for (int i = 0; i < 8; i++) begin
            c = c[15] ? ((c << 1) ^ HB_CRC16_POLY) : (c << 1);
        end
        return c;
    endfunction

    // Response header byte i (0..13) from its fields; little-endian address and data
    function automatic logic [7:0] hb_header_byte(input int i, input logic [7:0] status, input logic [7:0] seq,
                                                  input logic [31:0] address, input logic [31:0] data,
                                                  input logic [7:0] byte_en, input logic [7:0] burst);
        case (i)
            0:  return HB_RESP_SOF;
            1:  return HB_VERSION;
            2:  return status;
            3:  return seq;
            4:  return address[7:0];
            5:  return address[15:8];
            6:  return address[23:16];
            7:  return address[31:24];
            8:  return data[7:0];
            9:  return data[15:8];
            10: return data[23:16];
            11: return data[31:24];
            12: return byte_en;
            13: return burst;
            default: return 8'h00;
        endcase
    endfunction

    // Mailbox read view (n2l_hostwin, hostbridge HAS "Mailbox"): word index inside the block
    function automatic logic [31:0] hb_mailbox_word(input logic [31:0] word_idx, input logic pending, input logic [31:0] seq,
                                                    input logic [31:0] size, input logic [31:0] offset,
                                                    input logic [255:0] name, input logic [255:0] sha);
        logic [31:0] value;
        value = 32'd0;
        if (word_idx == (n2l_pkg::N2L_MAILBOX_CAPABILITY_OFFSET >> 2)) value = n2l_pkg::N2L_MAILBOX_CAPABILITY_VALUE;
        if (word_idx == (n2l_pkg::N2L_MAILBOX_STATUS_OFFSET >> 2))     value = {31'd0, pending};
        if (word_idx == (n2l_pkg::N2L_MAILBOX_SEQ_OFFSET >> 2))        value = seq;
        if (word_idx == (n2l_pkg::N2L_MAILBOX_SIZE_OFFSET >> 2))       value = size;
        if (word_idx == (n2l_pkg::N2L_MAILBOX_OFFSET_OFFSET >> 2))     value = offset;
        for (int i = 0; i < 8; i++) begin
            if (word_idx == (n2l_pkg::N2L_MAILBOX_NAME_OFFSET >> 2) + 32'(i))   value = name[32*i +: 32];
            if (word_idx == (n2l_pkg::N2L_MAILBOX_SHA256_OFFSET >> 2) + 32'(i)) value = sha[32*i +: 32];
        end
        return value;
    endfunction

    // Run-mode address filter (HAS "Operations"): reads see the VGA text
    // memory, the shared window and the mailbox; writes only the latter two
    function automatic logic hb_run_readable(input logic [31:0] address);
        return n2l_pkg::mem_addr_in_region(address, n2l_pkg::N2L_N2L_VGA_TEXT_BASE_ADDR, 32'(n2l_pkg::N2L_N2L_VGA_TEXT_SIZE_BYTES)) ||
               n2l_pkg::bus_addr_is_hostwin(address) || n2l_pkg::bus_addr_is_mailbox(address);
    endfunction

    function automatic logic hb_run_writable(input logic [31:0] address);
        return n2l_pkg::bus_addr_is_hostwin(address) || n2l_pkg::bus_addr_is_mailbox(address);
    endfunction

    // A burst stays inside one window: its last word is readable in the same region as its first
    function automatic logic hb_run_burst_readable(input logic [31:0] address, input logic [7:0] burst);
        logic [32:0] last_addr;
        last_addr = 33'(address) + 33'(burst) * 33'd4 - 33'd4;
        return hb_run_readable(address) && (last_addr[32] == 1'b0) && hb_run_readable(last_addr[31:0]) &&
               (n2l_pkg::bus_addr_is_hostwin(address) == n2l_pkg::bus_addr_is_hostwin(last_addr[31:0])) &&
               (n2l_pkg::bus_addr_is_mailbox(address) == n2l_pkg::bus_addr_is_mailbox(last_addr[31:0]));
    endfunction



    // Sequencer states of the host bridge and UART mux (types live in packages,
    // RTL BKM)

    // n2l_hostbridge
    //------------------------------------------------------------------
    // State
    //------------------------------------------------------------------
    typedef enum logic [3:0] {EX_IDLE, EX_DECODE, EX_MEM_ISSUE, EX_MEM_WAIT, EX_PREP,
                              EX_SEND_HDR, EX_SEND_PAYLOAD, EX_SEND_CRC, EX_RECV, EX_STREAM_NEXT, EX_STREAM_RESUME} t_hb_ex_state;

    // n2l_uart_mux
    typedef enum logic [2:0] {RX_IDLE, RX_HOLD, RX_ADMIT, RX_BULK, RX_QUARANTINE} t_hb_mux_rx_state;
endpackage
