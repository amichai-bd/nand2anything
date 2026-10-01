// Board-frequency contract, using the same local peripheral and FIFO oracle.
module n2l_ps2_12m5_fixture (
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
  n2l_ps2_fixture #(.CLOCK_HZ(12500000)) fixture (
    .clk_i(clk_i), .reset_i(reset_i),
    .ps2_clk_i(ps2_clk_i), .ps2_data_i(ps2_data_i),
    .request_valid_i(request_valid_i), .request_write_i(request_write_i),
    .request_register_i(request_register_i), .request_data_i(request_data_i),
    .request_strobe_i(request_strobe_i), .request_ready_o(request_ready_o),
    .response_valid_o(response_valid_o), .response_error_o(response_error_o),
    .response_data_o(response_data_o), .response_ready_i(response_ready_i),
    .data_pending_o(data_pending_o), .configured_clock_hz_o(configured_clock_hz_o)
  );
endmodule
