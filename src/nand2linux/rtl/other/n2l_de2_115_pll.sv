// nand2linux DE2-115 PLL (wiki/src/nand2linux/fpga/DE2-115.md)
//----------------------------------------------------------
// One Cyclone IV E altpll from the 50 MHz CLOCK_50 oscillator. The SoC runs
// at 25 MHz, twice the DE10-Lite's 12.5 MHz (n2l_de10_pll); the board top
// scales the 16550 prescale, the CLINT timebase divide and the boot-DMA
// limits so software, the device tree and the host see the same rates:
//   c0  25 MHz, 0 degrees     the SoC clock (n2l_soc, the 16550, the SDRAM
//                             controller)
//   c1  25 MHz, 180 degrees   the SDRAM device clock on DRAM_CLK: the device
//                             samples half a cycle (20 ns) after the
//                             controller's edge
//   c2  25 MHz, 0 degrees     the VGA pixel clock of n2l_soc's raster
//   c3  25 MHz, 180 degrees   the ADV7123 DAC clock on VGA_CLK: the DAC
//                             latches RGB half a pixel after the raster's edge
// An altpll phase shift is a picosecond count, not an angle: 180 degrees of
// a 25 MHz output is 20000 ps (the DE10-Lite's 40000 ps is 180 degrees of
// its 80 ns period and a whole period here). src/nand2linux/tools/
// n2l_pll_facts.py derives the phases from this file; its unit test pins
// c1 and c3 to half their period, and the board-capture simulation places
// the device edge where this file puts it (platform/DV.md).
// Vendor primitive: this file is board-only, never simulated.
//----------------------------------------------------------

module n2l_de2_115_pll (
    input  logic ref_clk_50MHz,
    input  logic areset,
    output logic clk_soc,
    output logic clk_sdram,
    output logic clk_vga,
    output logic clk_vga_dac,
    output logic locked
);

    logic [4:0] pll_clocks;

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
        .clk2_multiply_by       (1),
        .clk2_divide_by         (2),
        .clk2_duty_cycle        (50),
        .clk2_phase_shift       ("0"),
        .clk3_multiply_by       (1),
        .clk3_divide_by         (2),
        .clk3_duty_cycle        (50),
        .clk3_phase_shift       ("20000"),
        .port_clk0              ("PORT_USED"),
        .port_clk1              ("PORT_USED"),
        .port_clk2              ("PORT_USED"),
        .port_clk3              ("PORT_USED"),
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

    assign clk_soc     = pll_clocks[0];
    assign clk_sdram   = pll_clocks[1];
    assign clk_vga     = pll_clocks[2];
    assign clk_vga_dac = pll_clocks[3];

endmodule
