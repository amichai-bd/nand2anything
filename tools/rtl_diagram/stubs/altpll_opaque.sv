// Opaque boundary stub for the Intel/Altera `altpll` megafunction.
//
// This file exists only so the RTL diagram generator can elaborate synthesis
// profiles whose board tops instantiate the vendor PLL. It declares the
// parameter and port names used by nand2anything callers and nothing else:
// no clock generation, no lock behavior, no timing. The diagram marks every
// instance of this module as an opaque vendor boundary whose internals were
// not elaborated. It is never a simulation model and never a build input.
/* verilator lint_off UNUSEDPARAM */
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */
module altpll #(
    parameter int    width_clock              = 5,
    parameter int    inclk0_input_frequency   = 20000,
    parameter int    clk0_multiply_by         = 1,
    parameter int    clk0_divide_by           = 1,
    parameter int    clk0_duty_cycle          = 50,
    parameter string clk0_phase_shift         = "0",
    parameter int    clk1_multiply_by         = 1,
    parameter int    clk1_divide_by           = 1,
    parameter int    clk1_duty_cycle          = 50,
    parameter string clk1_phase_shift         = "0",
    parameter int    clk2_multiply_by         = 1,
    parameter int    clk2_divide_by           = 1,
    parameter int    clk2_duty_cycle          = 50,
    parameter string clk2_phase_shift         = "0",
    parameter int    clk3_multiply_by         = 1,
    parameter int    clk3_divide_by           = 1,
    parameter int    clk3_duty_cycle          = 50,
    parameter string clk3_phase_shift         = "0",
    parameter int    clk4_multiply_by         = 1,
    parameter int    clk4_divide_by           = 1,
    parameter int    clk4_duty_cycle          = 50,
    parameter string clk4_phase_shift         = "0",
    parameter string compensate_clock         = "CLK0",
    parameter string operation_mode           = "NORMAL",
    parameter string intended_device_family   = "MAX 10",
    parameter string lpm_type                 = "altpll",
    parameter string pll_type                 = "AUTO",
    parameter string bandwidth_type           = "AUTO",
    parameter string port_inclk0              = "PORT_USED",
    parameter string port_inclk1              = "PORT_UNUSED",
    parameter string port_areset              = "PORT_USED",
    parameter string port_locked              = "PORT_USED",
    parameter string port_clk0                = "PORT_USED",
    parameter string port_clk1                = "PORT_UNUSED",
    parameter string port_clk2                = "PORT_UNUSED",
    parameter string port_clk3                = "PORT_UNUSED",
    parameter string port_clk4                = "PORT_UNUSED",
    parameter string port_phasecounterselect  = "PORT_UNUSED",
    parameter string port_phasestep           = "PORT_UNUSED",
    parameter string port_phaseupdown         = "PORT_UNUSED",
    parameter string port_scanclkena          = "PORT_UNUSED"
) (
    input  logic [1:0]             inclk,
    input  logic                   areset,
    input  logic [5:0]             clkena,
    input  logic [3:0]             extclkena,
    input  logic                   pfdena,
    input  logic                   pllena,
    input  logic                   fbin,
    input  logic                   scanaclr,
    input  logic                   scanclk,
    input  logic                   scanread,
    input  logic                   scanwrite,
    input  logic                   scandata,
    input  logic                   configupdate,
    input  logic                   clkswitch,
    output logic [width_clock-1:0] clk,
    output logic                   locked
);
    // Intentionally empty: vendor internals are not modeled here.
endmodule
/* verilator lint_on UNDRIVEN */
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
