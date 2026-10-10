// Intel backend of the nand2mario DE10-Lite Virtual JTAG scan contract: the
// common board wrapper n2a_jtag_virtual (sld_virtual_jtag, manual instance 0,
// two-bit IR) presents the USB-Blaster hub's scan ports to the keyboard
// endpoint in the board top (wiki/src/nand2mario/fpga/MAS.md).
//
// This file and n2m_de10_lite_jtag_portable.sv define the same module name.
// Only the Quartus source list selects this file; simulation targets list
// the portable file. The board top never selects a backend itself.
/* verilator lint_off DECLFILENAME */
module n2m_de10_lite_jtag (
  output logic       tck_o,
  output logic       tdi_o,
  output logic       capture_o,
  output logic       shift_o,
  output logic       update_o,
  output logic       update_ir_o,
  output logic [1:0] ir_o,
  input  logic       tdo_i
);
  n2a_jtag_virtual u_virtual (
    .tck_o, .tdi_o, .capture_o, .shift_o, .update_o, .update_ir_o, .ir_o,
    .tdo_i
  );
endmodule
/* verilator lint_on DECLFILENAME */
