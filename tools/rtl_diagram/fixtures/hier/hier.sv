package hp_pkg;
  localparam int W = 4;
endpackage

module leaf #(parameter int WIDTH = 4) (input logic clk, input logic [WIDTH-1:0] d, output logic [WIDTH-1:0] q);
  always_ff @(posedge clk) q <= d;
endmodule

module mid (input logic clk, input logic [3:0] d, output logic [3:0] q);
  logic [3:0] t;
  leaf #(.WIDTH(4)) u_a (.clk, .d, .q(t));
  leaf #(.WIDTH(4)) u_b (.clk, .d(t), .q);
endmodule

module opaque_vendor (input logic a, output logic y);
  assign y = a;
endmodule

module top #(parameter bit USE_ALT = 0) (input logic clk, input logic [3:0] d, output logic [3:0] q, output logic [7:0] w);
  import hp_pkg::*;
  mid u_mid0 (.clk, .d, .q);
  mid u_mid1 (.clk, .d, .q());
  leaf #(.WIDTH(8)) u_wide (.clk, .d({d,d}), .q(w));
  for (genvar i = 0; i < 3; i++) begin : g_rep
    leaf #(.WIDTH(W)) u_l (.clk, .d, .q());
  end
  if (USE_ALT) begin : g_alt
    leaf u_alt (.clk, .d, .q());
  end else begin : g_std
    mid u_std (.clk, .d, .q());
  end
  opaque_vendor u_arr [1:0] (.a(d[1:0]), .y());
endmodule

module unreached (input logic a, output logic y);
  assign y = ~a;
endmodule
