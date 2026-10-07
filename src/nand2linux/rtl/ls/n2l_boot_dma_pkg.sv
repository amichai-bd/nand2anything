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

    // Sequencer records of the boot DMA blocks: one per module, declared here
    // because product types live in packages (RTL BKM)

    // n2l_boot_dma_dispatch
    typedef enum logic [2:0] {
        ROUTE_IDLE, ROUTE_MANIFEST, ROUTE_WRITE, ROUTE_STATUS,
        ROUTE_VERIFY, ROUTE_READ, ROUTE_RELEASE, ROUTE_COMMIT
    } t_boot_dma_route;

    // n2l_boot_dma_epoch
    typedef struct packed {
        logic         active;
        logic         fault;
        logic [31:0]  generation;
        logic [31:0]  firmware_len;
        logic [31:0]  kernel_len;
        logic [31:0]  dtb_len;
        logic [127:0] firmware_crc;
        logic [127:0] kernel_crc;
        logic [127:0] dtb_crc;
        logic [1:0]   admit_role;
        logic [31:0]  admit_offset;
        logic [16:0]  admit_seq;
        logic [1:0]   store_role;
        logic [31:0]  store_offset;
        logic [16:0]  store_seq;
    } t_boot_dma_epoch_state;

    // n2l_boot_dma_manifest_rx
    typedef struct packed {
        logic         receiving;
        logic [6:0]   index;
        logic [24:0]  gap_cycles;
        logic [31:0]  crc_state;
        logic [31:0]  received_crc;
        logic [7:0]   version;
        logic [31:0]  firmware_addr;
        logic [31:0]  firmware_len;
        logic [127:0] firmware_crc;
        logic [31:0]  kernel_addr;
        logic [31:0]  kernel_len;
        logic [127:0] kernel_crc;
        logic [31:0]  dtb_addr;
        logic [31:0]  dtb_len;
        logic [127:0] dtb_crc;
        logic [31:0]  entry_addr;
        logic [31:0]  dtb_ptr;
        logic         fault;
    } t_boot_dma_manifest_rx_state;

    // n2l_boot_dma_readback
    typedef enum logic [2:0] {
        RD_IDLE, RD_RECEIVE, RD_DRAIN, RD_READ_REQ, RD_READ_WAIT,
        RD_SEND, RD_TX_DRAIN, RD_FAULT
    } t_boot_dma_readback_phase;
    typedef struct packed {
        t_boot_dma_readback_phase phase;
        logic [4:0] rx_index;
        logic [12:0] tx_index;
        logic [31:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] tx_crc;
        logic [31:0] request_generation;
        logic [1:0] role;
        logic role_reserved;
        logic [31:0] offset;
        logic [15:0] length;
        logic [127:0] line;
    } t_boot_dma_readback_state;

    // n2l_boot_dma_release
    typedef enum logic [3:0] {
        RL_IDLE, RL_G_RX, RL_G_DRAIN, RL_G_TX, RL_G_TX_DRAIN,
        RL_WAIT_C, RL_C_RX, RL_QUIET, RL_RELEASED, RL_FAULT
    } t_boot_dma_release_phase;
    typedef struct packed {
        t_boot_dma_release_phase phase;
        logic [3:0] rx_index;
        logic [3:0] tx_index;
        logic [31:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] command_generation;
        logic [31:0] entry;
        logic [31:0] dtb;
    } t_boot_dma_release_state;

    // n2l_boot_dma_replies
    typedef enum logic [2:0] {
        TX_IDLE, TX_MANIFEST, TX_WRITE, TX_DRAIN_MANIFEST,
        TX_DRAIN_WRITE
    } t_boot_dma_replies_tx_phase;
    typedef struct packed {
        logic        complete;
        logic        accepted;
        logic        ready;
        logic        reject_cleared;
        logic [15:0] seq_num;
        logic [31:0] generation;
    } t_boot_dma_replies_entry;
    typedef struct packed {
        t_boot_dma_replies_entry [1:0] entry;
        logic        head;
        logic        tail;
        logic        rx_slot;
        logic        rx_busy;
        logic [1:0]  count;
        logic [1:0]  credits;
        logic        manifest_pending;
        logic        manifest_accepted;
        logic [31:0] manifest_generation;
        t_boot_dma_replies_tx_phase   tx_phase;
        logic [3:0]  tx_index;
        logic [31:0] tx_crc;
        logic [24:0] tx_age;
        logic        fault;
    } t_boot_dma_replies_state;

    // n2l_boot_dma_rx
    typedef enum logic [2:0] {
        RX_IDLE, RX_HEADER, RX_CHECK_HEADER, RX_PAYLOAD, RX_CRC
    } t_boot_dma_rx_phase;
    typedef struct packed {
        t_boot_dma_rx_phase phase;
        logic [1:0] free_slot;
        logic [1:0] pending;
        logic rx_slot;
        logic [3:0] header_index;
        logic [12:0] payload_count;
        logic [1:0] crc_index;
        logic [31:0] crc_state;
        logic [31:0] received_crc;
        logic [1:0] role;
        logic [5:0] role_high;
        logic [15:0] seq_num;
        logic [31:0] generation;
        logic [31:0] offset;
        logic [15:0] length;
        logic [15:0] reserved;
        logic header_good;
        logic [31:0] checked_address;
        logic [1:0][1:0] slot_role;
        logic [1:0][15:0] slot_seq_num;
        logic [1:0][31:0] slot_generation;
        logic [1:0][31:0] slot_address;
        logic [1:0][15:0] slot_length;
        logic reject_valid;
        logic [15:0] reject_seq_num;
        logic [24:0] gap_cycles;
        logic fault;
    } t_boot_dma_rx_state;

    // n2l_boot_dma_scan
    typedef enum logic [2:0] {
        SC_IDLE, SC_REQ, SC_WAIT, SC_BYTES, SC_DONE
    } t_boot_dma_scan_phase;
    typedef struct packed {
        t_boot_dma_scan_phase phase;
        logic [1:0] role;
        logic [31:0] offset;
        logic [31:0] epoch;
        logic [2:0][31:0] lengths;
        logic [2:0][127:0] expected;
        logic [2:0][127:0] actual;
        logic [127:0] crc;
        logic [127:0] line_data;
        logic [4:0] line_count;
        logic [4:0] byte_index;
        logic all_match;
        logic verified;
        logic [17:0] wait_age;
        logic [31:0] line_reads;
        logic [31:0] wait_cycles;
        logic fault;
    } t_boot_dma_scan_state;

    // n2l_boot_dma_status
    typedef enum logic [2:0] {ST_IDLE, ST_RECEIVE, ST_DRAIN, ST_SEND, ST_FAULT} t_boot_dma_status_phase;
    typedef struct packed {
        t_boot_dma_status_phase phase;
        logic [3:0] rx_index;
        logic [4:0] tx_index;
        logic [24:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] query_generation;
        logic [31:0] reply_generation;
        logic [31:0] reply_sequence;
        logic [1:0]  reply_role;
        logic [31:0] reply_offset;
        logic [31:0] tx_crc;
    } t_boot_dma_status_state;

    // n2l_boot_dma_verify
    typedef enum logic [2:0] {
        VF_IDLE, VF_RECEIVE, VF_DRAIN, VF_SCAN, VF_SEND, VF_TX_DRAIN, VF_FAULT
    } t_boot_dma_verify_phase;
    typedef struct packed {
        t_boot_dma_verify_phase phase;
        logic [3:0] rx_index;
        logic [6:0] tx_index;
        logic [31:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] query_generation;
        logic [527:0] reply_payload;
        logic [31:0] tx_crc;
    } t_boot_dma_verify_state;

    // n2l_boot_dma_writer
    typedef enum logic [2:0] {
        WR_IDLE, WR_RAM, WR_CAPTURE, WR_REQ, WR_WAIT, WR_COMMIT
    } t_boot_dma_writer_phase;
    typedef struct packed {
        t_boot_dma_writer_phase phase;
        logic slot;
        logic [1:0] role;
        logic [15:0] seq_num;
        logic [31:0] generation;
        logic [31:0] address;
        logic [15:0] length;
        logic [12:0] byte_index;
        logic [12:0] line_start;
        logic [3:0] lane;
        logic [127:0] line_data;
        logic [15:0] line_mask;
        logic saw_busy;
        logic current_write_admitted;
        logic [17:0] wait_age;
        logic [31:0] line_writes;
        logic [31:0] wait_cycles;
        logic fault;
    } t_boot_dma_writer_state;

    // n2l_boot_sdram_mux
    typedef enum logic [1:0] {
        BOOT_DMA,
        BOOT_DRAIN,
        BOOT_CPU,
        BOOT_FAULT
    } t_boot_sdram_owner;

    // n2l_boot_uart_handoff
    typedef enum logic [2:0] {
        WAIT_I, SEND_ID, WAIT_B, SEND_ACK, WAIT_DRAIN, FAST, FAILED
    } t_boot_uart_handoff_state;
endpackage
