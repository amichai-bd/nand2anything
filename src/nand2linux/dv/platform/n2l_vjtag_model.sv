// Simulation-only stand-in for the Intel sld_virtual_jtag primitive as
// src/common/rtl/n2a_jtag_virtual.sv instantiates it (platform/DV.md "ASIC
// top equivalence"): the hub's scan outputs come from n2l_jtag_scan_stim,
// the same deterministic waveform the ASIC top's scan ports receive.
/* verilator lint_off DECLFILENAME */
/* verilator lint_off UNUSEDPARAM */
/* verilator lint_off UNUSEDSIGNAL */
module sld_virtual_jtag #(
    parameter string sld_auto_instance_index = "YES",
    parameter int    sld_instance_index      = 0,
    parameter int    sld_ir_width            = 2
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
    n2l_jtag_scan_stim u_stim (
        .tck(tck), .tdi(tdi), .ir(ir_in), .capture(virtual_state_cdr),
        .shift(virtual_state_sdr), .update(virtual_state_udr),
        .update_ir(virtual_state_uir));
endmodule
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
