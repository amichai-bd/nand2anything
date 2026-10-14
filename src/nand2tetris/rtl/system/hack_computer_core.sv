`include "src/common/rtl/macros.vh"

// Hack computer logic without its memories: CPU, data-space decode and read
// mux, PS/2 keyboard, UART_TX register, FRAME counter, VGA scan-out and the
// UART debug bridge (host peek/poke over uart_rx_i / uart_tx_o). Each
// composition supplies the memories through the ports below:
//   rom_*     program memory, word at rom_address_o one edge later;
//   ram_*     16Kx16 data RAM, one-edge read of ram_address_o every edge;
//   screen_*  8Kx16 screen, CPU side, one-edge read every edge;
//   scan_*    8Kx16 screen, VGA side, one-edge read every edge;
//   data_write_data_o  the word a ram/screen write stores.
// hack_computer composes the FPGA/simulation memories (n2a_rom,
// n2a_sync_ram, n2a_tdp_ram); hack_chip_computer composes the ASIC ones.
// The read word a memory returns for a write edge is never consumed here
// (asserted below), so a read-first and a write-through memory are
// indistinguishable to this logic.
//
// scan_inject_* offers one PS/2 set-2 scan byte per cycle into the keyboard
// decoder beside the physical receiver (the board top drives it from the
// JTAG keyboard endpoint); a simulation top may tie it off.
//
// Address map (data space, 15-bit word address):
//   0x0000-0x3FFF RAM      0x4000-0x5FFF SCREEN
//   0x6000 KBD (read)      0x6001 UART_TX (write byte / read bit 0 = busy)
//   0x6002 FRAME (read)    other I/O words read 0 and ignore writes
//
// Timing: two clocks per instruction. In phase 0 the ROM reads PC and the
// data memory reads A; in phase 1 (step) the instruction executes, writes
// land and PC/A/D update. Every data read, from the CPU or the debug port,
// returns the word selected at one edge on the following cycle.
//
// Debug hook: a stall request holds the CPU in phase 0 between
// instructions; dbg_stalled_o reports when it is held. While dbg_stalled_o
// is high the data port belongs to the debug side: its address is read
// every edge (dbg_read_data_o one cycle later) and its write lands there,
// through the same decode as the CPU. The debug transmit pair shares the
// UART transmitter with priority over CPU prints. Two requesters use the
// hook: the internal UART bridge and the external dbg_* port group (an
// observation port for simulation). The bridge has priority: while it
// requests, the data port and the transmit pair are its; dbg_tx_ready_o is
// low meanwhile.
//
// rst_i is the synchronous system reset. The common PS/2 and UART blocks
// assert it asynchronously by their own contracts; because rst_i is a
// registered system signal its release is already synchronous to clk_i, so
// the mixed use is intended (same waiver as the Doom system top).
/* verilator lint_off SYNCASYNCNET */
module hack_computer_core #(
    parameter int unsigned UART_CLKS_PER_BIT = 217,
    parameter int unsigned CLOCK_HZ = 25000000
) (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        ps2_clk_i,
    input  logic        ps2_data_i,
    input  logic        scan_inject_valid_i,
    input  logic [7:0]  scan_inject_byte_i,
    output logic        scan_inject_ready_o,
    input  logic        uart_rx_i,
    output logic        uart_tx_o,
    output logic [7:0]  vga_r_o,
    output logic [7:0]  vga_g_o,
    output logic [7:0]  vga_b_o,
    output logic        vga_hs_o,
    output logic        vga_vs_o,
    output logic        vga_blank_o,
    input  logic        dbg_stall_i,
    output logic        dbg_stalled_o,
    input  logic        dbg_write_i,
    input  logic [14:0] dbg_address_i,
    input  logic [15:0] dbg_write_data_i,
    output logic [15:0] dbg_read_data_o,
    input  logic        dbg_tx_valid_i,
    input  logic [7:0]  dbg_tx_byte_i,
    output logic        dbg_tx_ready_o,
    output logic [14:0] pc_o,
    output logic [14:0] rom_address_o,
    input  logic [15:0] rom_data_i,
    output logic [15:0] data_write_data_o,
    output logic        ram_write_enable_o,
    output logic [13:0] ram_address_o,
    input  logic [15:0] ram_read_data_i,
    output logic        screen_write_enable_o,
    output logic [12:0] screen_address_o,
    input  logic [15:0] screen_read_data_i,
    output logic [12:0] scan_address_o,
    input  logic [15:0] scan_data_i
);
    import hack_system_pkg::*;

    localparam logic [12:0] IO_KBD = 13'd0;
    localparam logic [12:0] IO_UART_TX = 13'd1;
    localparam logic [12:0] IO_FRAME = 13'd2;

    // Instruction phase.
    logic        phase_q;
    logic        phase_d;
    logic        cpu_step;

    // Debug hook requesters: the UART bridge wins over the external port.
    logic        bridge_stall;
    logic        bridge_write;
    logic [14:0] bridge_address;
    logic [15:0] bridge_write_data;
    logic        bridge_tx_valid;
    logic [7:0]  bridge_tx_byte;
    logic        stall_request;
    logic        dbg_write;
    logic [14:0] dbg_address;
    logic [15:0] dbg_write_data;
    logic        dbg_tx_valid;
    logic [7:0]  dbg_tx_byte;
    logic        dbg_tx_ready;

    // CPU.
    logic [14:0] pc;
    logic [15:0] instruction;
    logic [14:0] cpu_address;
    logic [15:0] cpu_write_data;
    logic        cpu_write_enable;

    // Shared data port (CPU or debug).
    logic [14:0] data_address;
    logic [15:0] data_write_data;
    logic        data_write_enable;
    logic        select_ram;
    logic        select_screen;
    logic        select_io;
    logic        ram_write_enable;
    logic        screen_write_enable;
    logic        uart_write;
    logic [13:0] ram_address;
    logic [12:0] screen_address;
    logic [7:0]  uart_write_byte;

    // Read path, one cycle after the address.
    logic [15:0]  ram_read_data;
    logic [15:0]  screen_read_data;
    logic [15:0]  io_read_value;
    logic [15:0]  io_read_q;
    computer_read_source_t read_source;
    computer_read_source_t read_source_q;
    logic [15:0]  read_data;

    // Write-edge read-word consumption check.
    logic        data_write_q;
    logic        bridge_read_edge;
    logic        bridge_read_q;

    // Peripherals.
    logic [7:0]  key_code;
    logic        uart_busy;
    logic [15:0] frame;
    logic [12:0] vga_screen_address;
    logic [15:0] vga_screen_data;

    // Phase 0 waits while stalled; phase 1 always returns to phase 0.
    assign stall_request = bridge_stall || dbg_stall_i;
    assign phase_d = phase_q ? 1'b0 : !stall_request;
    assign cpu_step = phase_q;
    assign dbg_stalled_o = !phase_q && stall_request;
    `N2A_DFF_RST(phase_q, phase_d, clk_i, rst_i)

    assign dbg_write = bridge_stall ? bridge_write : dbg_write_i;
    assign dbg_address = bridge_stall ? bridge_address : dbg_address_i;
    assign dbg_write_data = bridge_stall ? bridge_write_data : dbg_write_data_i;
    assign dbg_tx_valid = bridge_tx_valid || dbg_tx_valid_i;
    assign dbg_tx_byte = bridge_tx_valid ? bridge_tx_byte : dbg_tx_byte_i;
    assign dbg_tx_ready_o = dbg_tx_ready && !bridge_tx_valid;

    hack_uart_bridge #(
        .CLKS_PER_BIT(UART_CLKS_PER_BIT)
    ) u_bridge (
        .clk_i       (clk_i),
        .rst_i       (rst_i),
        .uart_rx_i   (uart_rx_i),
        .stall_o     (bridge_stall),
        .stalled_i   (dbg_stalled_o),
        .write_o     (bridge_write),
        .address_o   (bridge_address),
        .write_data_o(bridge_write_data),
        .read_data_i (read_data),
        .tx_valid_o  (bridge_tx_valid),
        .tx_byte_o   (bridge_tx_byte),
        .tx_ready_i  (dbg_tx_ready)
    );

    // Architectural A/D are observable through the debug port and tests of
    // hack_cpu itself; the composition does not consume them.
    /* verilator lint_off PINCONNECTEMPTY */
    hack_cpu u_cpu (
        .clk_i                (clk_i),
        .rst_i                (rst_i),
        .step_i               (cpu_step),
        .instruction_i        (instruction),
        .memory_read_data_i   (read_data),
        .instruction_address_o(pc),
        .memory_address_o     (cpu_address),
        .memory_write_data_o  (cpu_write_data),
        .memory_write_enable_o(cpu_write_enable),
        .a_o                  (),
        .d_o                  ()
    );
    /* verilator lint_on PINCONNECTEMPTY */
    assign pc_o = pc;
    assign rom_address_o = pc;
    assign instruction = rom_data_i;

    // Data port ownership and decode.
    assign data_address = dbg_stalled_o ? dbg_address : cpu_address;
    assign data_write_data = dbg_stalled_o ? dbg_write_data : cpu_write_data;
    // Reset suppresses every memory write, from the CPU (already gated in
    // hack_cpu) and from the debug side, which may hold stall through reset.
    assign data_write_enable =
        !rst_i && (dbg_stalled_o ? dbg_write : cpu_write_enable);
    assign select_ram = !data_address[14];
    assign select_screen = data_address[14:13] == 2'b10;
    assign select_io = data_address[14:13] == 2'b11;
    assign ram_address = data_address[13:0];
    assign screen_address = data_address[12:0];
    assign ram_write_enable = data_write_enable && select_ram;
    assign screen_write_enable = data_write_enable && select_screen;
    assign uart_write =
        data_write_enable && select_io && data_address[12:0] == IO_UART_TX;
    assign uart_write_byte = data_write_data[7:0];

    // Memory ports (the compositions own the arrays).
    assign data_write_data_o = data_write_data;
    assign ram_write_enable_o = ram_write_enable;
    assign ram_address_o = ram_address;
    assign ram_read_data = ram_read_data_i;
    assign screen_write_enable_o = screen_write_enable;
    assign screen_address_o = screen_address;
    assign screen_read_data = screen_read_data_i;
    assign scan_address_o = vga_screen_address;
    assign vga_screen_data = scan_data_i;

    always_comb begin
        unique case (data_address[12:0])
            IO_KBD:     io_read_value = {8'h00, key_code};
            IO_UART_TX: io_read_value = {15'h0000, uart_busy};
            IO_FRAME:   io_read_value = frame;
            default:    io_read_value = 16'h0000;
        endcase
    end

    always_comb begin
        read_source = SOURCE_IO;
        if (select_ram) begin
            read_source = SOURCE_RAM;
        end else if (select_screen) begin
            read_source = SOURCE_SCREEN;
        end
    end

    `N2A_DFF_RST_VAL(read_source_q, read_source, clk_i, rst_i, SOURCE_RAM)
    `N2A_DFF_RST(io_read_q, io_read_value, clk_i, rst_i)

    always_comb begin
        unique case (read_source_q)
            SOURCE_RAM:    read_data = ram_read_data;
            SOURCE_SCREEN: read_data = screen_read_data;
            default:       read_data = io_read_q;
        endcase
    end
    assign dbg_read_data_o = read_data;

    hack_ps2_keys #(
        .CLOCK_HZ(CLOCK_HZ)
    ) u_keys (
        .clk_i     (clk_i),
        .rst_i     (rst_i),
        .ps2_clk_i (ps2_clk_i),
        .ps2_data_i(ps2_data_i),
        .inject_valid_i(scan_inject_valid_i),
        .inject_byte_i (scan_inject_byte_i),
        .inject_ready_o(scan_inject_ready_o),
        .key_code_o(key_code)
    );

    hack_uart_mmio #(
        .CLKS_PER_BIT(UART_CLKS_PER_BIT)
    ) u_uart (
        .clk_i         (clk_i),
        .rst_i         (rst_i),
        .write_i       (uart_write),
        .write_data_i  (uart_write_byte),
        .busy_o        (uart_busy),
        .dbg_tx_valid_i(dbg_tx_valid),
        .dbg_tx_byte_i (dbg_tx_byte),
        .dbg_tx_ready_o(dbg_tx_ready),
        .tx_o          (uart_tx_o)
    );

    hack_vga u_vga (
        .clk_i           (clk_i),
        .rst_i           (rst_i),
        .screen_address_o(vga_screen_address),
        .screen_data_i   (vga_screen_data),
        .vga_r_o         (vga_r_o),
        .vga_g_o         (vga_g_o),
        .vga_b_o         (vga_b_o),
        .vga_hs_o        (vga_hs_o),
        .vga_vs_o        (vga_vs_o),
        .vga_blank_o     (vga_blank_o),
        .frame_o         (frame)
    );

    // The word a memory returns for a write edge is never consumed: every
    // write edge (CPU in phase 1, debug only while stalled in phase 0) is
    // followed by a phase-0 cycle, where the CPU does not step, and the
    // bridge captures only the word of its own read edge, which never
    // writes. So read-first and write-through memories behave identically
    // here (wiki/src/common/memory/HAS.md, write-through contract).
    `N2A_DFF_RST(data_write_q, data_write_enable, clk_i, rst_i)
    assign bridge_read_edge = bridge_stall && dbg_stalled_o && !bridge_write;
    `N2A_DFF_RST(bridge_read_q, bridge_read_edge, clk_i, rst_i)
    `N2A_ASSERT_NEVER(write_edge_word_reaches_cpu, clk_i, rst_i,
        data_write_q && cpu_step)
    `N2A_ASSERT_NEVER(write_edge_word_reaches_bridge, clk_i, rst_i,
        data_write_q && bridge_read_q)

    `N2A_ASSERT_NEVER(cpu_write_while_stalled, clk_i, rst_i,
        dbg_stalled_o && cpu_write_enable)
    `N2A_ASSERT_KNOWN(debug_stall_known, clk_i, rst_i, dbg_stall_i)
endmodule
/* verilator lint_on SYNCASYNCNET */
