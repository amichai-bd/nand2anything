module n2a_ps2_rx_fixture #(
  parameter int unsigned CLOCK_HZ = 25000000,
  parameter int unsigned TIMEOUT_US = 200
) (
  input logic clk_i, reset_i, enable_i, abort_i,
  input logic ps2_clk_i, ps2_data_i,
  output logic byte_valid_o,
  output logic [7:0] byte_o,
  output logic parity_error_o, frame_error_o, timeout_o, activity_o,
  output logic [31:0] configured_clock_hz_o
);
  assign configured_clock_hz_o = CLOCK_HZ;
  n2a_ps2_rx #(.CLOCK_HZ(CLOCK_HZ), .TIMEOUT_US(TIMEOUT_US)) dut (
    .clk_i(clk_i),
    .reset_i(reset_i),
    .enable_i(enable_i),
    .abort_i(abort_i),
    .ps2_clk_i(ps2_clk_i),
    .ps2_data_i(ps2_data_i),
    .byte_valid_o(byte_valid_o),
    .byte_o(byte_o),
    .parity_error_o(parity_error_o),
    .frame_error_o(frame_error_o),
    .timeout_o(timeout_o),
    .activity_o(activity_o)
  );
endmodule
