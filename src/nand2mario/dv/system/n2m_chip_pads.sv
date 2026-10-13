// Simulation-only behavioral models of the IHP SG13G2 sg13g2_io pad cells
// that n2m_chip instantiates (the ASIC flow uses the PDK cells instead). The
// PDK pad pin is inout; every use is one-directional, so an input pad's pad
// is an input that p2c follows, an output pad's pad an output that follows
// c2p, and the supply pads have no ports. Each model is zero delay, so the
// chip's pins equal its core ports edge for edge.
//
// The cell names are fixed by the PDK, so the filename lint is waived for
// this file only.
/* verilator lint_off DECLFILENAME */
`default_nettype none

module sg13g2_IOPadIn (
  input  logic pad,
  output logic p2c
);
  assign p2c = pad;
endmodule

module sg13g2_IOPadOut4mA (
  output logic pad,
  input  logic c2p
);
  assign pad = c2p;
endmodule

module sg13g2_IOPadVdd;
endmodule

module sg13g2_IOPadVss;
endmodule

module sg13g2_IOPadIOVdd;
endmodule

module sg13g2_IOPadIOVss;
endmodule
/* verilator lint_on DECLFILENAME */
