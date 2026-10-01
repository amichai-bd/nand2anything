// Board-frequency contract, using the same fixture and public-pin oracle.
module n2a_ps2_rx_12m5_fixture (
  input logic clk_i, reset_i, enable_i, abort_i,
  input logic ps2_clk_i, ps2_data_i,
  output logic byte_valid_o,
  output logic [7:0] byte_o,
  output logic parity_error_o, frame_error_o, timeout_o, activity_o,
  output logic [31:0] configured_clock_hz_o
);
  n2a_ps2_rx_fixture #(.CLOCK_HZ(12500000)) fixture (
    .clk_i(clk_i), .reset_i(reset_i), .enable_i(enable_i), .abort_i(abort_i),
    .ps2_clk_i(ps2_clk_i), .ps2_data_i(ps2_data_i),
    .byte_valid_o(byte_valid_o), .byte_o(byte_o),
    .parity_error_o(parity_error_o), .frame_error_o(frame_error_o),
    .timeout_o(timeout_o), .activity_o(activity_o),
    .configured_clock_hz_o(configured_clock_hz_o)
  );
endmodule
