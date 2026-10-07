// Deliberately non-conforming module for the style checker's CLI test.
// synthesis prose that Quartus would read as a malformed pragma
// Verilator prose that would be a BADVLTPRAGMA metacomment
// Every rule below must be reported when this file is checked as product.
`include "src/common/rtl/macros.vh"
module adverse_product (input wire clk, input logic rst, output reg [7:0] q);
  typedef logic [7:0] byte_t;  // module-local type: belongs in a package
  logic [7:0] d;
  function automatic logic [7:0] bump(input logic [7:0] x); return x + 1; endfunction
  assign d = bump(q);
`ifndef SYNTHESIS
  initial assert (1);
`endif
  always_ff @(posedge clk) begin
    if (rst) q <= 8'h00;
    else `N2A_NBA(q, d);
  end
  `FROG_ASSERT(legacy, clk, rst, 1'b1)
endmodule
