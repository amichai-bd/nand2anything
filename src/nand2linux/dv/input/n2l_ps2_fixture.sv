module n2l_ps2_fixture #(
  parameter int unsigned CLOCK_HZ = 25000000
) (
  input logic clk_i, reset_i, ps2_clk_i, ps2_data_i,
  input logic request_valid_i, request_write_i,
  input logic [1:0] request_register_i,
  input logic [31:0] request_data_i,
  input logic [3:0] request_strobe_i,
  output logic request_ready_o,
  output logic response_valid_o, response_error_o,
  output logic [31:0] response_data_o,
  input logic response_ready_i,
  output logic data_pending_o,
  output logic [31:0] configured_clock_hz_o
);
  assign configured_clock_hz_o = CLOCK_HZ;
  n2l_ps2 #(.CLOCK_HZ(CLOCK_HZ)) dut (
    .clk_i(clk_i),
    .reset_i(reset_i),
    .ps2_clk_i(ps2_clk_i),
    .ps2_data_i(ps2_data_i),
    .request_valid_i(request_valid_i),
    .request_write_i(request_write_i),
    .request_register_i(request_register_i),
    .request_data_i(request_data_i),
    .request_strobe_i(request_strobe_i),
    .request_ready_o(request_ready_o),
    .response_valid_o(response_valid_o),
    .response_error_o(response_error_o),
    .response_data_o(response_data_o),
    .response_ready_i(response_ready_i),
    .data_pending_o(data_pending_o),
    .inject_valid_i(1'b0),
    .inject_byte_i(8'h00),
    .inject_ready_o(inject_ready_unused)
  );
  logic inject_ready_unused;   // no host bridge in this fixture (#161)
endmodule
