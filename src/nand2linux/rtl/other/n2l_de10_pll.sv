// nand2linux DE10-Lite PLL (issue #52, MAS_fpga_wrappers.md)
//----------------------------------------------------------
// One MAX 10 altpll from the 50 MHz board oscillator:
//   c0  12.5 MHz, 0 degrees   the SoC clock (n2l_soc, the 16550, the SDRAM
//                             controller): the first full compile closed the
//                             SoC clock at 16.3 MHz, not 25 (the D-cache
//                             merge-buffer path, n2l-de10-lite.md "Resource
//                             Fit And Fmax"), so the board runs the next clean
//                             PLL ratio with positive slack
//   c1  12.5 MHz, 180 degrees the SDRAM device clock on DRAM_CLK: the device
//                             samples half a cycle after the controller's edge,
//                             the relationship n2l_sdram_ctrl was written for
//                             (DRAM_CLK = ~clk) and the mem-ctrl smoke settled
//                             the CL2 read capture on
//   c2  25 MHz                the VGA pixel clock for #74 (cfg pixel_clock_hz;
//                             unconnected until the raster arrives)
// SOC_CLK_HZ of n2l_de10_lite is the single value the divisors, the
// SDRAM refresh scheduling, and the manifest's soc_hz follow.
// Vendor primitive: this file is board-only (src/fpga), never simulated.
//----------------------------------------------------------

module n2l_de10_pll (
    input  logic ref_clk_50MHz,
    input  logic areset,
    output logic clk_soc,
    output logic clk_sdram,
    output logic clk_vga,
    output logic locked
);

    logic [4:0] pll_clocks;

    altpll #(
        .intended_device_family ("MAX 10"),
        .lpm_type               ("altpll"),
        .operation_mode         ("NORMAL"),
        .pll_type               ("AUTO"),
        .compensate_clock       ("CLK0"),
        .inclk0_input_frequency (20000),
        .bandwidth_type         ("AUTO"),
        .clk0_multiply_by       (1),
        .clk0_divide_by         (4),
        .clk0_duty_cycle        (50),
        .clk0_phase_shift       ("0"),
        .clk1_multiply_by       (1),
        .clk1_divide_by         (4),
        .clk1_duty_cycle        (50),
        .clk1_phase_shift       ("40000"),
        .clk2_multiply_by       (1),
        .clk2_divide_by         (2),
        .clk2_duty_cycle        (50),
        .clk2_phase_shift       ("0"),
        .port_clk0              ("PORT_USED"),
        .port_clk1              ("PORT_USED"),
        .port_clk2              ("PORT_USED"),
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

    assign clk_soc   = pll_clocks[0];
    assign clk_sdram = pll_clocks[1];
    assign clk_vga   = pll_clocks[2];

endmodule
