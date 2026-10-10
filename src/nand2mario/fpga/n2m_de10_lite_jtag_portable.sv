// Portable backend of the nand2mario DE10-Lite Virtual JTAG scan contract:
// a TAP with no vendor model whose scan ports come from bench-owned
// variables. Nothing in the design drives them, so without a bench they hold
// their power-up zero: TCK never toggles, every strobe stays low and the
// keyboard endpoint's scan domain stays in reset, as with the cable unused.
// The board smoke (src/nand2mario/dv/fpga/test_de10_lite.py) deposits scan
// sequences into these variables to play the host side of the hub.
//
// This file and n2m_de10_lite_jtag_intel.sv define the same module name.
// Simulation targets list this file; the Quartus source list selects the
// Intel file. The board top never selects a backend itself.
/* verilator lint_off DECLFILENAME */
module n2m_de10_lite_jtag (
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
  // Bench-driven scan state; no RTL driver by design.
  /* verilator lint_off UNDRIVEN */
  logic       tck_q, tdi_q, capture_q, shift_q, update_q, update_ir_q;
  logic [1:0] ir_q;
  /* verilator lint_on UNDRIVEN */
  assign tck_o = tck_q;
  assign tdi_o = tdi_q;
  assign capture_o = capture_q;
  assign shift_o = shift_q;
  assign update_o = update_q;
  assign update_ir_o = update_ir_q;
  assign ir_o = ir_q;
endmodule
/* verilator lint_on DECLFILENAME */
