// Lint-only port stub for the Intel sld_virtual_jtag primitive as instantiated
// by src/common/rtl/n2a_jtag_virtual.sv. It declares exactly the parameters
// and ports that wrapper uses so Verilator can lint a board top; it drives
// nothing and is never a simulation or synthesis input.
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
endmodule
/* verilator lint_on UNDRIVEN */
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
