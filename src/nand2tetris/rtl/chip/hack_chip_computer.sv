`include "src/common/rtl/macros.vh"

// The Hack computer as the ASIC chip composes it (hack_chip): the same
// hack_computer_core as the FPGA build, with
//   - an external program memory: program_address_o carries PC to the
//     program-memory pads and program_data_i, returned combinationally by the
//     external memory, is registered here, so the instruction arrives one
//     edge after its address exactly as from n2a_rom (the Hack ROM32K is a
//     plug-in program memory; the chip holds no ROM);
//   - a 16Kx16 data RAM and an 8Kx16 screen CPU copy as n2a_sync_ram_wt
//     (write-through, native to the IHP 1P macro). The core never consumes a
//     write edge's read word (asserted in hack_computer_core), so this is
//     behaviourally identical to the read-first FPGA memories;
//   - an 8Kx16 screen scan replica as n2a_sdp_ram, written with every screen
//     write and read by the VGA scan, the nand2doom cpu_ram/scan_ram pattern.
//     Both copies take every write, so they always hold the same words.
// The simulation-only dbg_* port and the JTAG scan inject are tied off; the
// UART debug bridge stays the chip's debug and memory access path. The
// source list selects each memory backend (IHP macros for the chip).
module hack_chip_computer #(
    parameter int unsigned UART_CLKS_PER_BIT = 217,
    parameter int unsigned CLOCK_HZ = 25000000
) (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        ps2_clk_i,
    input  logic        ps2_data_i,
    input  logic        uart_rx_i,
    output logic        uart_tx_o,
    output logic [7:0]  vga_r_o,
    output logic [7:0]  vga_g_o,
    output logic [7:0]  vga_b_o,
    output logic        vga_hs_o,
    output logic        vga_vs_o,
    output logic        vga_blank_o,
    output logic [14:0] program_address_o,
    input  logic [15:0] program_data_i
);
    logic [15:0] program_data_q;
    logic [15:0] data_write_data;
    logic        ram_write_enable;
    logic [13:0] ram_address;
    logic [15:0] ram_read_data;
    logic        screen_write_enable;
    logic [12:0] screen_address;
    logic [15:0] screen_read_data;
    logic [12:0] scan_address;
    logic [15:0] scan_data;

    // The registered read of the external program memory.
    `N2A_DFF(program_data_q, program_data_i, clk_i)

    // Tied-off debug and inject ports leave their outputs unused.
    /* verilator lint_off PINCONNECTEMPTY */
    hack_computer_core #(
        .UART_CLKS_PER_BIT(UART_CLKS_PER_BIT),
        .CLOCK_HZ         (CLOCK_HZ)
    ) u_core (
        .clk_i                (clk_i),
        .rst_i                (rst_i),
        .ps2_clk_i            (ps2_clk_i),
        .ps2_data_i           (ps2_data_i),
        .scan_inject_valid_i  (1'b0),
        .scan_inject_byte_i   (8'h00),
        .scan_inject_ready_o  (),
        .uart_rx_i            (uart_rx_i),
        .uart_tx_o            (uart_tx_o),
        .vga_r_o              (vga_r_o),
        .vga_g_o              (vga_g_o),
        .vga_b_o              (vga_b_o),
        .vga_hs_o             (vga_hs_o),
        .vga_vs_o             (vga_vs_o),
        .vga_blank_o          (vga_blank_o),
        .dbg_stall_i          (1'b0),
        .dbg_stalled_o        (),
        .dbg_write_i          (1'b0),
        .dbg_address_i        (15'h0000),
        .dbg_write_data_i     (16'h0000),
        .dbg_read_data_o      (),
        .dbg_tx_valid_i       (1'b0),
        .dbg_tx_byte_i        (8'h00),
        .dbg_tx_ready_o       (),
        .pc_o                 (),
        .rom_address_o        (program_address_o),
        .rom_data_i           (program_data_q),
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
    /* verilator lint_on PINCONNECTEMPTY */

    n2a_sync_ram_wt #(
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

    n2a_sync_ram_wt #(
        .DATA_WIDTH(16),
        .DEPTH     (8192),
        .ADDR_WIDTH(13)
    ) u_screen (
        .clk_i         (clk_i),
        .write_enable_i(screen_write_enable),
        .address_i     (screen_address),
        .write_data_i  (data_write_data),
        .read_data_o   (screen_read_data)
    );

    n2a_sdp_ram #(
        .DATA_WIDTH(16),
        .DEPTH     (8192),
        .ADDR_WIDTH(13)
    ) u_scan (
        .clk_i          (clk_i),
        .write_enable_i (screen_write_enable),
        .write_address_i(screen_address),
        .write_data_i   (data_write_data),
        .read_address_i (scan_address),
        .read_data_o    (scan_data)
    );
endmodule
