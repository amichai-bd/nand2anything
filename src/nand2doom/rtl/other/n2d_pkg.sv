// nand2doom project package: debug-interface port structs, host debug
// protocol constants and pure combinational helpers shared by the UART
// debug engine, bulk framing and the platform. No state, no timing.
package n2d_pkg;

    // ---------------------------------------------------------------------
    // n2d_uart_debug / n2d_uart_debug_engine port groups. Each struct holds
    // one direction only; the ready of the input-event request stays a
    // scalar input because it is the only opposite-direction signal.
    // ---------------------------------------------------------------------

    // Engine -> platform control (halt request level, resume invalidation
    // pulse, reset-PC pulse with its value).
    typedef struct packed {
        logic        halt_req;
        logic        cache_invalidate;
        logic        reset_pc_valid;
        logic [31:0] reset_pc;
    } n2d_debug_control_t;

    // Platform -> engine status (halt acknowledged, cache maintenance done).
    typedef struct packed {
        logic halt_ack;
        logic cache_maint_done;
    } n2d_debug_status_t;

    // Engine -> keyboard injected Set-2 event request (valid level, code).
    typedef struct packed {
        logic       valid;
        logic [9:0] code;
    } n2d_input_event_t;

    // Engine -> memory arbitration request level and transaction pulses.
    typedef struct packed {
        logic arb_req;
        logic txn_begin;
        logic txn_commit;
        logic txn_abort;
    } n2d_debug_txn_req_t;

    // Memory -> engine arbitration grant level and transaction completion.
    typedef struct packed {
        logic arb_grant;
        logic txn_done;
        logic txn_error;
    } n2d_debug_txn_status_t;

    // Engine -> memory word request.
    typedef struct packed {
        logic        valid;
        logic        write;
        logic [31:0] addr;
        logic [31:0] wdata;
        logic [3:0]  wstrb;
    } n2d_debug_mem_req_t;

    // Memory -> engine request handshake and word response.
    typedef struct packed {
        logic        ready;
        logic        rsp_valid;
        logic [31:0] rdata;
        logic        rsp_error;
    } n2d_debug_mem_rsp_t;

    // ---------------------------------------------------------------------
    // Host debug protocol constants (io/MAS.md). Compositions that elaborate
    // n2d_uart_bulk without the debug engine (the bulk-router fixture) use
    // none of the engine-only framing/status values, so they are exempt from
    // the unused-parameter rule here; their values are still checked by the
    // engine's own tests.
    // ---------------------------------------------------------------------
    /* verilator lint_off UNUSEDPARAM */
    localparam logic [7:0] N2D_DEBUG_REQUEST_SOF  = 8'ha5;
    localparam logic [7:0] N2D_DEBUG_RESPONSE_SOF = 8'h5a;
    localparam logic [7:0] N2D_DEBUG_VERSION      = 8'h01;

    localparam logic [7:0] N2D_CMD_PING     = 8'h01;
    localparam logic [7:0] N2D_CMD_HALT     = 8'h02;
    localparam logic [7:0] N2D_CMD_RESUME   = 8'h03;
    localparam logic [7:0] N2D_CMD_RESET_PC = 8'h04;
    localparam logic [7:0] N2D_CMD_CAPS     = 8'h05;
    localparam logic [7:0] N2D_CMD_PEEK     = 8'h10;
    localparam logic [7:0] N2D_CMD_POKE     = 8'h11;
    localparam logic [7:0] N2D_CMD_LOAD     = 8'h12;
    localparam logic [7:0] N2D_CMD_INPUT    = 8'h20;
    localparam logic [31:0] N2D_DEBUG_INPUT_ADDRESS = 32'h2000_200c;

    localparam logic [7:0] N2D_ST_OK          = 8'h00;
    localparam logic [7:0] N2D_ST_VERSION     = 8'h01;
    localparam logic [7:0] N2D_ST_COMMAND     = 8'h02;
    localparam logic [7:0] N2D_ST_CHECKSUM    = 8'h03;
    localparam logic [7:0] N2D_ST_ALIGNMENT   = 8'h04;
    localparam logic [7:0] N2D_ST_RANGE       = 8'h05;
    localparam logic [7:0] N2D_ST_LENGTH      = 8'h06;
    localparam logic [7:0] N2D_ST_NOT_HALTED  = 8'h07;
    localparam logic [7:0] N2D_ST_TIMEOUT     = 8'h08;
    localparam logic [7:0] N2D_ST_MEMORY      = 8'h09;
    localparam logic [7:0] N2D_ST_FRAMING     = 8'h0a;
    localparam logic [7:0] N2D_ST_GRANT       = 8'h0b;
    localparam logic [7:0] N2D_ST_BUSY        = 8'h0c;
    /* verilator lint_on UNUSEDPARAM */

    // ---------------------------------------------------------------------
    // Pure combinational helpers shared by n2d_uart_bulk and
    // n2d_uart_debug_engine.
    // ---------------------------------------------------------------------

    // CRC-8, polynomial 0x07, MSB first, one byte per call.
    function automatic logic [7:0] n2d_crc8_byte(
        input logic [7:0] crc, input logic [7:0] data
    );
        logic [7:0] value;
        value = crc ^ data;
        for (int i = 0; i < 8; i++)
            value = value[7] ? (value << 1) ^ 8'h07 : value << 1;
        return value;
    endfunction

    // Reflected CRC-32 (0xEDB88320), one byte per call; caller inverts.
    function automatic logic [31:0] n2d_crc32_byte(
        input logic [31:0] crc, input logic [7:0] data
    );
        logic [31:0] value;
        value = crc ^ {24'b0, data};
        for (int i = 0; i < 8; i++)
            value = value[0] ? (value >> 1) ^ 32'hedb8_8320 : value >> 1;
        return value;
    endfunction

    // Bulk transfer window: SDRAM for both directions, framebuffer+palette
    // shadow window for READ only.
    function automatic logic n2d_bulk_range_valid(
        input logic [31:0] address, input logic [15:0] length,
        input logic is_read
    );
        logic [32:0] end_address;
        end_address = {1'b0, address} + {17'b0, length};
        return ((address < 32'h0400_0000) &&
                (end_address <= 33'h00400_0000)) ||
               (is_read && (address >= 32'h1000_0000) &&
                (end_address <= 33'h01001_0000));
    endfunction

    // Word-burst window for PEEK/POKE/LOAD: SDRAM, framebuffer or palette.
    function automatic logic n2d_debug_address_range_valid(
        input logic [31:0] address,
        input logic [7:0] count
    );
        logic [32:0] last_address;
        logic in_sdram;
        logic in_framebuffer;
        logic in_palette;
        last_address = {1'b0, address} + ({25'b0, count} << 2) - 1'b1;
        in_sdram = (address <= 32'h03ff_fffc) &&
                   (last_address <= 33'h0_03ff_ffff);
        in_framebuffer = (address >= 32'h1000_0000) &&
                         (last_address <= 33'h0_1000_ffff);
        in_palette = (address >= 32'h1001_0000) &&
                     (last_address <= 33'h0_1001_0fff);
        return (count != 0) && (in_sdram || in_framebuffer || in_palette);
    endfunction

    function automatic logic n2d_debug_command_supported(input logic [7:0] command);
        return (command == N2D_CMD_PING) || (command == N2D_CMD_HALT) ||
               (command == N2D_CMD_RESUME) || (command == N2D_CMD_RESET_PC) ||
               (command == N2D_CMD_PEEK) || (command == N2D_CMD_POKE) ||
               (command == N2D_CMD_LOAD) || (command == N2D_CMD_INPUT) ||
               (command == N2D_CMD_CAPS);
    endfunction

    function automatic logic n2d_debug_command_has_payload(input logic [7:0] command);
        return (command == N2D_CMD_POKE) || (command == N2D_CMD_LOAD) ||
               (command == N2D_CMD_INPUT);
    endfunction

endpackage
