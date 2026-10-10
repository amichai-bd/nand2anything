// nand2linux DE2-115 PLL (wiki/src/nand2linux/fpga/DE2-115.md)
//----------------------------------------------------------
// Related clocks from one VCO: c0 CPU/MC 25 MHz, c1 controller 100 MHz
// aligned with c0, c2 device 100 MHz at -3000 ps. Independent pixel and DAC
// consumers retain c3 25 MHz/0 and c4 25 MHz/20000 ps. The pin phase and
// ratios are checked by n2l_pll_facts; vendor PLL is never simulated.

module n2l_de2_115_pll (
    input  logic ref_clk_50MHz,
    input  logic areset,
    output logic clk_soc,
    output logic clk_mem,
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
        .clk1_multiply_by       (2),
        .clk1_divide_by         (1),
        .clk1_duty_cycle        (50),
        .clk1_phase_shift       ("0"),
        .clk2_multiply_by       (2),
        .clk2_divide_by         (1),
        .clk2_duty_cycle        (50),
        .clk2_phase_shift       ("-3000"),
        .clk3_multiply_by       (1),
        .clk3_divide_by         (2),
        .clk3_duty_cycle        (50),
        .clk3_phase_shift       ("0"),
        .clk4_multiply_by       (1),
        .clk4_divide_by         (2),
        .clk4_duty_cycle        (50),
        .clk4_phase_shift       ("20000"),
        .port_clk0              ("PORT_USED"),
        .port_clk1              ("PORT_USED"),
        .port_clk2              ("PORT_USED"),
        .port_clk3              ("PORT_USED"),
        .port_clk4              ("PORT_USED"),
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
    assign clk_mem     = pll_clocks[1];
    assign clk_sdram   = pll_clocks[2];
    assign clk_vga     = pll_clocks[3];
    assign clk_vga_dac = pll_clocks[4];

endmodule
