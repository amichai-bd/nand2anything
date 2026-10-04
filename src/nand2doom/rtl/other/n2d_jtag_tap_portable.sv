// Portable backend of the nand2doom Virtual JTAG scan contract: an idle TAP
// with no vendor model. TCK never toggles and every scan strobe stays low, so
// the keyboard endpoint's scan domain holds its reset state and offers no
// byte. Simulation drives the endpoint's neutral scan ports through its own
// fixtures (wiki/src/nand2doom/io/DV.md).
//
// This file and n2d_jtag_tap_intel.sv define the same module name.
// Simulation targets list this file; the Quartus source list selects the
// Intel file. n2d_system never selects a backend itself.
/* verilator lint_off DECLFILENAME */
module n2d_jtag_tap (
    output logic       tck_o,
    output logic       tdi_o,
    output logic       capture_o,
    output logic       shift_o,
    output logic       update_o,
    output logic       update_ir_o,
    output logic [1:0] ir_o,
    /* verilator lint_off UNUSEDSIGNAL */
    input  logic       tdo_i
    /* verilator lint_on UNUSEDSIGNAL */
);
    assign tck_o = 1'b0;
    assign tdi_o = 1'b0;
    assign capture_o = 1'b0;
    assign shift_o = 1'b0;
    assign update_o = 1'b0;
    assign update_ir_o = 1'b0;
    assign ir_o = 2'b00;
endmodule
/* verilator lint_on DECLFILENAME */
