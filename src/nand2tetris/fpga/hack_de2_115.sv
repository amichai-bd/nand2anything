// nand2tetris board top for the Terasic DE2-115 (EP4CE115F29C7,
// wiki/src/nand2tetris/fpga/DE2-115.md)
//----------------------------------------------------------
// A thin wrapper: everything runs in one 25 MHz domain from the PLL.
// 1. Clock: CLOCK_50 into hack_de2_115_pll; c0 = 25 MHz system clock,
//    c1 = 25 MHz at 180 degrees for the ADV7123 VGA_CLK.
// 2. Reset: KEY[0] (pressed = low) or a PLL that has not locked holds the
//    computer in reset; n2a_reset_sync releases it synchronously.
// 3. UART on JP5 GPIO[0] (RX) and GPIO[1] (TX), 3.3 V, 115200 baud, the
//    same pins as the nand2linux DE2-115 console: software prints plus the
//    hack_uart_bridge peek/poke debug protocol. The simulation-only external
//    dbg_* port is tied off.
// 4. PS/2 from the on-board connector; hack_computer synchronises it.
// 5. VGA: the ADV7123 takes hack_computer's 8-bit channels directly;
//    VGA_BLANK_N follows the raster blank and VGA_SYNC_N is low.
// 6. JTAG keyboard: the common Virtual JTAG endpoint (n2a_jtag_virtual on the
//    USB-Blaster cable, n2a_jtag_keyboard mailbox) offers host scan codes to
//    hack_computer's scan_inject port, beside the physical PS/2 receiver
//    (wiki/src/common/jtag/HAS.md; host side tools/jtag).
// 7. LEDs and 7-segment digits are unused and driven to a defined off state:
//    LEDR and LEDG low, HEX0-HEX7 high (active-low segments, blank).
// The ROM image is a Quartus .mif staged next to the project
// (tools/build/rom_image.py converts the build's hex image).
//----------------------------------------------------------

module hack_de2_115 #(
    parameter ROM_INIT_FILE = "hack_rom.mif"
) (
    input  logic        CLOCK_50,
    input  logic [0:0]  KEY,
    input  logic        UART_RX,
    output logic        UART_TX,
    input  logic        PS2_CLK,
    input  logic        PS2_DAT,
    output logic [7:0]  VGA_R,
    output logic [7:0]  VGA_G,
    output logic [7:0]  VGA_B,
    output logic        VGA_HS,
    output logic        VGA_VS,
    output logic        VGA_CLK,
    output logic        VGA_BLANK_N,
    output logic        VGA_SYNC_N,
    output logic [17:0] LEDR,
    output logic [8:0]  LEDG,
    output logic [6:0]  HEX0,
    output logic [6:0]  HEX1,
    output logic [6:0]  HEX2,
    output logic [6:0]  HEX3,
    output logic [6:0]  HEX4,
    output logic [6:0]  HEX5,
    output logic [6:0]  HEX6,
    output logic [6:0]  HEX7
);
    logic        clk_sys;
    logic        pll_locked;
    logic        rst;
    logic        vga_blank;
    logic        jtag_tck;
    logic        jtag_tdi;
    logic        jtag_tdo;
    logic        jtag_capture;
    logic        jtag_shift;
    logic        jtag_update;
    logic        jtag_update_ir;
    logic [1:0]  jtag_ir;
    logic        scan_inject_valid;
    logic [7:0]  scan_inject_byte;
    logic        scan_inject_ready;
    logic [14:0] unused_pc;
    logic        unused_dbg_stalled;
    logic [15:0] unused_dbg_read_data;
    logic        unused_dbg_tx_ready;

    hack_de2_115_pll u_hack_de2_115_pll (
        .ref_clk_50MHz(CLOCK_50),
        .areset       (1'b0),
        .clk_sys      (clk_sys),
        .clk_vga_dac  (VGA_CLK),
        .locked       (pll_locked)
    );

    n2a_reset_sync u_reset_sync (
        .clk_i        (clk_sys),
        .async_reset_i(!KEY[0] || !pll_locked),
        .reset_o      (rst)
    );

    n2a_jtag_virtual u_jtag_virtual (
        .tck_o        (jtag_tck),
        .tdi_o        (jtag_tdi),
        .tdo_i        (jtag_tdo),
        .ir_o         (jtag_ir),
        .capture_o    (jtag_capture),
        .shift_o      (jtag_shift),
        .update_o     (jtag_update),
        .update_ir_o  (jtag_update_ir)
    );

    // The endpoint resynchronises rst into its own system and TCK domains.
    n2a_jtag_keyboard u_jtag_keyboard (
        .clk_i         (clk_sys),
        .reset_i       (rst),
        .tck_i         (jtag_tck),
        .ir_i          (jtag_ir),
        .capture_i     (jtag_capture),
        .shift_i       (jtag_shift),
        .update_i      (jtag_update),
        .update_ir_i   (jtag_update_ir),
        .tdi_i         (jtag_tdi),
        .tdo_o         (jtag_tdo),
        .inject_valid_o(scan_inject_valid),
        .inject_byte_o (scan_inject_byte),
        .inject_ready_i(scan_inject_ready)
    );

    hack_computer #(
        .ROM_INIT_FILE(ROM_INIT_FILE)
    ) u_hack_computer (
        .clk_i           (clk_sys),
        .rst_i           (rst),
        .ps2_clk_i       (PS2_CLK),
        .ps2_data_i      (PS2_DAT),
        .scan_inject_valid_i(scan_inject_valid),
        .scan_inject_byte_i (scan_inject_byte),
        .scan_inject_ready_o(scan_inject_ready),
        .uart_rx_i       (UART_RX),
        .uart_tx_o       (UART_TX),
        .vga_r_o         (VGA_R),
        .vga_g_o         (VGA_G),
        .vga_b_o         (VGA_B),
        .vga_hs_o        (VGA_HS),
        .vga_vs_o        (VGA_VS),
        .vga_blank_o     (vga_blank),
        .dbg_stall_i     (1'b0),
        .dbg_stalled_o   (unused_dbg_stalled),
        .dbg_write_i     (1'b0),
        .dbg_address_i   (15'd0),
        .dbg_write_data_i(16'd0),
        .dbg_read_data_o (unused_dbg_read_data),
        .dbg_tx_valid_i  (1'b0),
        .dbg_tx_byte_i   (8'd0),
        .dbg_tx_ready_o  (unused_dbg_tx_ready),
        .pc_o            (unused_pc)
    );

    assign VGA_BLANK_N = !vga_blank;
    assign VGA_SYNC_N = 1'b0;

    // Unused LEDs off and digits blank (segments are active low)
    assign LEDR = '0;
    assign LEDG = '0;
    assign HEX0 = '1;
    assign HEX1 = '1;
    assign HEX2 = '1;
    assign HEX3 = '1;
    assign HEX4 = '1;
    assign HEX5 = '1;
    assign HEX6 = '1;
    assign HEX7 = '1;
endmodule
