// Type-only package of the nand2tetris system block
// (wiki/src/nand2tetris/system/). It holds no constants or functions, so a
// block compiled on its own (hack_ps2_keys, hack_uart_bridge) lists it
// without unused-parameter lint.
package hack_system_pkg;
    // hack_computer: which data-space region answers the registered read.
    typedef enum logic [1:0] {
        SOURCE_RAM,
        SOURCE_SCREEN,
        SOURCE_IO
    } computer_read_source_t;

    // hack_ps2_keys decoder state.
    typedef struct packed {
        logic       break_pending;
        logic       extended_pending;
        logic       shift_left;
        logic       shift_right;
        logic       held_extended;
        logic [7:0] held_scan;
    } ps2_keys_decoder_t;

    // hack_uart_bridge command state.
    typedef enum logic [3:0] {
        IDLE,     // waiting for 'R', 'W' or 'B'
        ADDR_HI,
        ADDR_LO,
        DATA_HI,  // 'W' data or 'B' count
        DATA_LO,  // 'W' data or 'B' count
        ACCESS,   // stall requested; the access lands once stalled
        CAPTURE,  // read only: the read word is on read_data_i
        SEND_HI,  // data_hi, or 'K' for a write
        SEND_LO   // data_lo; a block then returns to ACCESS for the next word
    } uart_bridge_state_t;

    // hack_uart_bridge state: one struct register, one owner. The
    // parameter-sized idle counter is a separate register in the bridge.
    typedef struct packed {
        uart_bridge_state_t    state;
        logic                  is_write;
        logic                  is_block;
        logic [14:0]           address;
        logic [15:0]           word;   // write data, then the read word
        logic [15:0]           count;  // block words still to send
    } uart_bridge_t;
endpackage
