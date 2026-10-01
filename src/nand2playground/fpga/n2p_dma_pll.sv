// Adapted from n2l_de10_pll: only the 12.5 MHz logic and 180-degree SDRAM
// clocks used by this standalone experiment are generated.
module n2p_dma_pll (
    input  logic ref_clk_50MHz,
    input  logic areset,
    output logic clk_logic,
    output logic clk_sdram,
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
    assign clk_logic = pll_clocks[0];
    assign clk_sdram = pll_clocks[1];
endmodule
