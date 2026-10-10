// Opaque boundary stub for the Intel `sld_virtual_jtag` megafunction.
//
// This file exists only so the RTL diagram generator can elaborate synthesis
// profiles whose Quartus source lists include the board-only Virtual JTAG
// wrapper (`src/common/rtl/n2a_jtag_virtual.sv`). It declares the parameter
// and port names that wrapper binds and nothing else: no TAP, no instruction
// or data register, no timing; a source test pins that every parameter and
// port the wrapper binds is declared here. The diagram marks every instance of
// this module as an opaque vendor boundary whose internals were not
// elaborated. It is never a simulation model and never a build input;
// simulation fixtures drive the neutral scan ports of n2a_jtag_keyboard.
/* verilator lint_off DECLFILENAME */
/* verilator lint_off UNUSEDPARAM */
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */
module sld_virtual_jtag #(
    parameter string sld_auto_instance_index = "YES",
    parameter int    sld_instance_index      = 0,
    parameter int    sld_ir_width            = 1
) (
    output logic                    tck,
    output logic                    tdi,
    input  logic                    tdo,
    output logic [sld_ir_width-1:0] ir_in,
    input  logic [sld_ir_width-1:0] ir_out,
    output logic                    virtual_state_cdr,
    output logic                    virtual_state_sdr,
    output logic                    virtual_state_udr,
    output logic                    virtual_state_uir
);
    // Intentionally empty: vendor internals are not modeled here.
endmodule
/* verilator lint_on UNDRIVEN */
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on DECLFILENAME */
