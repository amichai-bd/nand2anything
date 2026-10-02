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
    output logic        VGA_SYNC_N
);
    logic        clk_sys;
    logic        pll_locked;
    logic        rst;
    logic        vga_blank;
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

    hack_computer #(
        .ROM_INIT_FILE(ROM_INIT_FILE)
    ) u_hack_computer (
        .clk_i           (clk_sys),
        .rst_i           (rst),
        .ps2_clk_i       (PS2_CLK),
        .ps2_data_i      (PS2_DAT),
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
endmodule
