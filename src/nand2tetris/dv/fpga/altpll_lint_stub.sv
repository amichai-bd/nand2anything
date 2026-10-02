// Lint-only port stub for the Intel altpll megafunction as instantiated by
// src/nand2tetris/fpga/hack_de2_115_pll.sv. It declares exactly the
// parameters and ports that wrapper uses so Verilator can lint the board
// top; it generates no clocks and is never a simulation or synthesis input.
/* verilator lint_off UNUSEDPARAM */
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */
module altpll #(
    parameter string intended_device_family = "",
    parameter string lpm_type               = "",
    parameter string operation_mode         = "",
    parameter string pll_type               = "",
    parameter string compensate_clock       = "",
    parameter int    inclk0_input_frequency = 0,
    parameter string bandwidth_type         = "",
    parameter int    clk0_multiply_by       = 0,
    parameter int    clk0_divide_by         = 0,
    parameter int    clk0_duty_cycle        = 0,
    parameter string clk0_phase_shift       = "",
    parameter int    clk1_multiply_by       = 0,
    parameter int    clk1_divide_by         = 0,
    parameter int    clk1_duty_cycle        = 0,
    parameter string clk1_phase_shift       = "",
    parameter string port_clk0              = "",
    parameter string port_clk1              = "",
    parameter string port_clk2              = "",
    parameter string port_clk3              = "",
    parameter string port_clk4              = "",
    parameter string port_locked            = "",
    parameter string port_areset            = "",
    parameter string port_inclk0            = "",
    parameter string port_inclk1            = "",
    parameter int    width_clock            = 5
) (
    input  logic [1:0]             inclk,
    input  logic                   areset,
    input  logic [5:0]             clkena,
    input  logic [3:0]             extclkena,
    input  logic                   pfdena,
    input  logic                   pllena,
    output logic [width_clock-1:0] clk,
    output logic                   locked
);
endmodule
/* verilator lint_on UNDRIVEN */
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
