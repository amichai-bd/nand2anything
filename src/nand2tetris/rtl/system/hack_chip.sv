`include "src/common/rtl/macros.vh"

// Hack computer ASIC chip top for IHP SG13G2: the sg13g2_io pad ring around
// hack_chip_computer. It only connects pads, the clock and the reset; the
// pad placement (sides and order) is
// src/nand2tetris/asic/openroad/ihp-sg13g2/hack_chip/config.mk and the pin
// list is wiki/src/nand2tetris/system/HAS.md#asic-chip.
//
// 48 pads: 40 signal pads (4 mA outputs, plain inputs) and 2 each of core
// VDD/VSS and IO IOVDD/IOVSS. The 25 MHz clock enters through an input pad;
// rst_pad is an active-high asynchronous reset released synchronously by
// n2a_reset_sync. The program memory is external: prog_addr_pad carries PC
// and prog_data_pad returns the word combinationally (an asynchronous ROM or
// SRAM), registered inside hack_chip_computer. The monochrome video is one
// pad (white when high) with active-low HS/VS; VGA blank is implied (video is
// low whenever blanked).
//
// Pad instance names start with sg13g2_IOPad: the ORFS IHP pad.tcl attaches
// a bond pad to every instance matching that pattern.
//
// The pad cells' pad pins are inout in the PDK; every one here is used in
// one direction only, so the chip ports are plain inputs and outputs.
module hack_chip #(
    parameter int unsigned UART_CLKS_PER_BIT = 217,
    parameter int unsigned CLOCK_HZ = 25000000
) (
    input  logic        clk_pad,
    input  logic        rst_pad,
    input  logic        ps2_clk_pad,
    input  logic        ps2_data_pad,
    input  logic        uart_rx_pad,
    output logic        uart_tx_pad,
    output logic        vga_hs_pad,
    output logic        vga_vs_pad,
    output logic        vga_video_pad,
    output logic [14:0] prog_addr_pad,
    input  logic [15:0] prog_data_pad
);
    logic        clk;
    logic        rst_async;
    logic        rst;
    logic        ps2_clk;
    logic        ps2_data;
    logic        uart_rx;
    logic        uart_tx;
    logic        vga_hs;
    logic        vga_vs;
    logic        vga_video;
    logic [7:0]  vga_r;
    logic [7:0]  vga_g;
    logic [7:0]  vga_b;
    logic        vga_blank;
    logic [14:0] program_address;
    logic [15:0] program_data;

    // Signal pads.
    sg13g2_IOPadIn     sg13g2_IOPad_clk (.pad(clk_pad), .p2c(clk));
    sg13g2_IOPadIn     sg13g2_IOPad_rst (.pad(rst_pad), .p2c(rst_async));
    sg13g2_IOPadIn     sg13g2_IOPad_ps2_clk (.pad(ps2_clk_pad), .p2c(ps2_clk));
    sg13g2_IOPadIn     sg13g2_IOPad_ps2_data (.pad(ps2_data_pad), .p2c(ps2_data));
    sg13g2_IOPadIn     sg13g2_IOPad_uart_rx (.pad(uart_rx_pad), .p2c(uart_rx));
    sg13g2_IOPadOut4mA sg13g2_IOPad_uart_tx (.pad(uart_tx_pad), .c2p(uart_tx));
    sg13g2_IOPadOut4mA sg13g2_IOPad_vga_hs (.pad(vga_hs_pad), .c2p(vga_hs));
    sg13g2_IOPadOut4mA sg13g2_IOPad_vga_vs (.pad(vga_vs_pad), .c2p(vga_vs));
    sg13g2_IOPadOut4mA sg13g2_IOPad_vga_video (.pad(vga_video_pad), .c2p(vga_video));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_0 (.pad(prog_addr_pad[0]), .c2p(program_address[0]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_1 (.pad(prog_addr_pad[1]), .c2p(program_address[1]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_2 (.pad(prog_addr_pad[2]), .c2p(program_address[2]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_3 (.pad(prog_addr_pad[3]), .c2p(program_address[3]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_4 (.pad(prog_addr_pad[4]), .c2p(program_address[4]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_5 (.pad(prog_addr_pad[5]), .c2p(program_address[5]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_6 (.pad(prog_addr_pad[6]), .c2p(program_address[6]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_7 (.pad(prog_addr_pad[7]), .c2p(program_address[7]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_8 (.pad(prog_addr_pad[8]), .c2p(program_address[8]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_9 (.pad(prog_addr_pad[9]), .c2p(program_address[9]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_10 (.pad(prog_addr_pad[10]), .c2p(program_address[10]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_11 (.pad(prog_addr_pad[11]), .c2p(program_address[11]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_12 (.pad(prog_addr_pad[12]), .c2p(program_address[12]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_13 (.pad(prog_addr_pad[13]), .c2p(program_address[13]));
    sg13g2_IOPadOut4mA sg13g2_IOPad_prog_addr_14 (.pad(prog_addr_pad[14]), .c2p(program_address[14]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_0 (.pad(prog_data_pad[0]), .p2c(program_data[0]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_1 (.pad(prog_data_pad[1]), .p2c(program_data[1]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_2 (.pad(prog_data_pad[2]), .p2c(program_data[2]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_3 (.pad(prog_data_pad[3]), .p2c(program_data[3]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_4 (.pad(prog_data_pad[4]), .p2c(program_data[4]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_5 (.pad(prog_data_pad[5]), .p2c(program_data[5]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_6 (.pad(prog_data_pad[6]), .p2c(program_data[6]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_7 (.pad(prog_data_pad[7]), .p2c(program_data[7]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_8 (.pad(prog_data_pad[8]), .p2c(program_data[8]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_9 (.pad(prog_data_pad[9]), .p2c(program_data[9]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_10 (.pad(prog_data_pad[10]), .p2c(program_data[10]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_11 (.pad(prog_data_pad[11]), .p2c(program_data[11]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_12 (.pad(prog_data_pad[12]), .p2c(program_data[12]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_13 (.pad(prog_data_pad[13]), .p2c(program_data[13]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_14 (.pad(prog_data_pad[14]), .p2c(program_data[14]));
    sg13g2_IOPadIn     sg13g2_IOPad_prog_data_15 (.pad(prog_data_pad[15]), .p2c(program_data[15]));

    // Core and IO supply pads (no signal pins; kept through synthesis).
    (* keep *) sg13g2_IOPadVdd   sg13g2_IOPad_vdd_0 ();
    (* keep *) sg13g2_IOPadVss   sg13g2_IOPad_vss_0 ();
    (* keep *) sg13g2_IOPadIOVdd sg13g2_IOPad_iovdd_0 ();
    (* keep *) sg13g2_IOPadIOVss sg13g2_IOPad_iovss_0 ();
    (* keep *) sg13g2_IOPadVdd   sg13g2_IOPad_vdd_1 ();
    (* keep *) sg13g2_IOPadVss   sg13g2_IOPad_vss_1 ();
    (* keep *) sg13g2_IOPadIOVdd sg13g2_IOPad_iovdd_1 ();
    (* keep *) sg13g2_IOPadIOVss sg13g2_IOPad_iovss_1 ();

    n2a_reset_sync u_reset_sync (
        .clk_i        (clk),
        .async_reset_i(rst_async),
        .reset_o      (rst)
    );

    hack_chip_computer #(
        .UART_CLKS_PER_BIT(UART_CLKS_PER_BIT),
        .CLOCK_HZ         (CLOCK_HZ)
    ) u_computer (
        .clk_i            (clk),
        .rst_i            (rst),
        .ps2_clk_i        (ps2_clk),
        .ps2_data_i       (ps2_data),
        .uart_rx_i        (uart_rx),
        .uart_tx_o        (uart_tx),
        .vga_r_o          (vga_r),
        .vga_g_o          (vga_g),
        .vga_b_o          (vga_b),
        .vga_hs_o         (vga_hs),
        .vga_vs_o         (vga_vs),
        .vga_blank_o      (vga_blank),
        .program_address_o(program_address),
        .program_data_i   (program_data)
    );

    // The pixel is white (0xFF on all channels) or black, so one bit carries
    // it; the other channel bits and blank are equal or implied.
    assign vga_video = vga_r[7];
    `N2A_UNUSED_BITS(unused_video, {vga_r[6:0], vga_g, vga_b, vga_blank})
endmodule
