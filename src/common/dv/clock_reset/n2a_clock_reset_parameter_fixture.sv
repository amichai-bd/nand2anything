module n2a_clock_reset_parameter_fixture (
  input  logic clk_i,
  input  logic reset_i,
  input  logic async_i,
  output logic reset_three_o,
  output logic sync_three_o
);
  n2a_reset_sync #(
    .STAGES(3)
  ) u_reset_three (
    .clk_i(clk_i),
    .async_reset_i(reset_i),
    .reset_o(reset_three_o)
  );

  n2a_cdc_bit_sync #(
    .STAGES(3),
    .RESET_VALUE(1'b1)
  ) u_sync_three (
    .clk_i(clk_i),
    .reset_i(reset_i),
    .async_i(async_i),
    .sync_o(sync_three_o)
  );
endmodule
