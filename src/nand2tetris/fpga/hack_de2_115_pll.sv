// nand2tetris DE2-115 PLL (wiki/src/nand2tetris/fpga/DE2-115.md)
//----------------------------------------------------------
// One Cyclone IV E altpll from the 50 MHz CLOCK_50 oscillator:
//   c0  25 MHz, 0 degrees     the system clock of hack_computer (CPU, memories,
//                             VGA raster, PS/2, UART): one clock domain
//   c1  25 MHz, 180 degrees   the ADV7123 DAC clock on VGA_CLK: the DAC
//                             latches RGB half a pixel after the raster edge
// The parameter set follows the reviewed n2l_de2_115_pll c2/c3 outputs.
// Vendor primitive: this file is board-only; Verilator lints it against the
// port stub in src/nand2tetris/dv/fpga/altpll_lint_stub.sv.
//----------------------------------------------------------

module hack_de2_115_pll (
    input  logic ref_clk_50MHz,
    input  logic areset,
    output logic clk_sys,
    output logic clk_vga_dac,
    output logic locked
);

    logic [4:0] pll_clocks;
    logic [2:0] unused_pll_clocks;

    altpll #(
        .intended_device_family ("Cyclone IV E"),
        .lpm_type               ("altpll"),
        .operation_mode         ("NORMAL"),
        .pll_type               ("AUTO"),
        .compensate_clock       ("CLK0"),
        .inclk0_input_frequency (20000),
        .bandwidth_type         ("AUTO"),
        .clk0_multiply_by       (1),
        .clk0_divide_by         (2),
        .clk0_duty_cycle        (50),
        .clk0_phase_shift       ("0"),
        .clk1_multiply_by       (1),
        .clk1_divide_by         (2),
        .clk1_duty_cycle        (50),
        .clk1_phase_shift       ("20000"),
        .port_clk0              ("PORT_USED"),
        .port_clk1              ("PORT_USED"),
        .port_clk2              ("PORT_UNUSED"),
        .port_clk3              ("PORT_UNUSED"),
        .port_clk4              ("PORT_UNUSED"),
        .port_locked            ("PORT_USED"),
        .port_areset            ("PORT_USED"),
        .port_inclk0            ("PORT_USED"),
        .port_inclk1            ("PORT_UNUSED"),
        .width_clock            (5)
    ) u_altpll (
        .inclk     ({1'b0, ref_clk_50MHz}),
        .areset    (areset),
        .clk       (pll_clocks),
        .locked    (locked),
        .clkena    (6'b111111),
        .extclkena (4'b1111),
        .pfdena    (1'b1),
        .pllena    (1'b1)
    );

    assign clk_sys     = pll_clocks[0];
    assign clk_vga_dac = pll_clocks[1];
    assign unused_pll_clocks = pll_clocks[4:2];

endmodule
