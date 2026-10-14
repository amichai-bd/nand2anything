`include "src/common/rtl/macros.vh"

// Complete Hack computer: hack_computer_core (CPU, decode, PS/2 keyboard,
// UART_TX register, FRAME counter, VGA scan-out, UART debug bridge) with its
// memories as common contracts: a 32Kx16 n2a_rom loaded from ROM_INIT_FILE,
// a 16Kx16 n2a_sync_ram and an 8Kx16 n2a_tdp_ram screen whose port B feeds
// the VGA scan. This is the FPGA and simulation composition; the source list
// selects each memory backend. The ASIC chip composes the same core with
// other memories (hack_chip_computer). Ports, address map and timing are in
// hack_computer_core and wiki/src/nand2tetris/system/HAS.md.
module hack_computer #(
    parameter ROM_INIT_FILE = "hack_rom.hex",
    parameter ROM_INIT_PLUSARG_FORMAT = "",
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
    output logic [14:0] pc_o
);
    logic [14:0] rom_address;
    logic [15:0] rom_data;
    logic [15:0] data_write_data;
    logic        ram_write_enable;
    logic [13:0] ram_address;
    logic [15:0] ram_read_data;
    logic        screen_write_enable;
    logic [12:0] screen_address;
    logic [15:0] screen_read_data;
    logic [12:0] scan_address;
    logic [15:0] scan_data;

    hack_computer_core #(
        .UART_CLKS_PER_BIT(UART_CLKS_PER_BIT),
        .CLOCK_HZ         (CLOCK_HZ)
    ) u_core (
        .clk_i                (clk_i),
        .rst_i                (rst_i),
        .ps2_clk_i            (ps2_clk_i),
        .ps2_data_i           (ps2_data_i),
        .scan_inject_valid_i  (scan_inject_valid_i),
        .scan_inject_byte_i   (scan_inject_byte_i),
        .scan_inject_ready_o  (scan_inject_ready_o),
        .uart_rx_i            (uart_rx_i),
        .uart_tx_o            (uart_tx_o),
        .vga_r_o              (vga_r_o),
        .vga_g_o              (vga_g_o),
        .vga_b_o              (vga_b_o),
        .vga_hs_o             (vga_hs_o),
        .vga_vs_o             (vga_vs_o),
        .vga_blank_o          (vga_blank_o),
        .dbg_stall_i          (dbg_stall_i),
        .dbg_stalled_o        (dbg_stalled_o),
        .dbg_write_i          (dbg_write_i),
        .dbg_address_i        (dbg_address_i),
        .dbg_write_data_i     (dbg_write_data_i),
        .dbg_read_data_o      (dbg_read_data_o),
        .dbg_tx_valid_i       (dbg_tx_valid_i),
        .dbg_tx_byte_i        (dbg_tx_byte_i),
        .dbg_tx_ready_o       (dbg_tx_ready_o),
        .pc_o                 (pc_o),
        .rom_address_o        (rom_address),
        .rom_data_i           (rom_data),
        .data_write_data_o    (data_write_data),
        .ram_write_enable_o   (ram_write_enable),
        .ram_address_o        (ram_address),
        .ram_read_data_i      (ram_read_data),
        .screen_write_enable_o(screen_write_enable),
        .screen_address_o     (screen_address),
        .screen_read_data_i   (screen_read_data),
        .scan_address_o       (scan_address),
        .scan_data_i          (scan_data)
    );

    n2a_rom #(
        .DATA_WIDTH        (16),
        .DEPTH             (32768),
        .ADDR_WIDTH        (15),
        .INIT_FILE         (ROM_INIT_FILE),
        .INIT_PLUSARG_FORMAT(ROM_INIT_PLUSARG_FORMAT)
    ) u_rom (
        .clk_i      (clk_i),
        .address_i  (rom_address),
        .read_data_o(rom_data)
    );

    n2a_sync_ram #(
        .DATA_WIDTH(16),
        .DEPTH     (16384),
        .ADDR_WIDTH(14)
    ) u_ram (
        .clk_i         (clk_i),
        .write_enable_i(ram_write_enable),
        .address_i     (ram_address),
        .write_data_i  (data_write_data),
        .read_data_o   (ram_read_data)
    );

    // Port A is the CPU/debug data port, port B the read-only VGA scan.
    n2a_tdp_ram #(
        .DATA_WIDTH(16),
        .DEPTH     (8192),
        .ADDR_WIDTH(13)
    ) u_screen (
        .clk_i           (clk_i),
        .a_write_enable_i(screen_write_enable),
        .a_address_i     (screen_address),
        .a_write_data_i  (data_write_data),
        .a_read_data_o   (screen_read_data),
        .b_write_enable_i(1'b0),
        .b_address_i     (scan_address),
        .b_write_data_i  (16'h0000),
        .b_read_data_o   (scan_data)
    );
endmodule
