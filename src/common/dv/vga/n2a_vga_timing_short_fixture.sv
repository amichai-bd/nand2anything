module n2a_vga_timing_short_fixture (
  input  logic       clk_i,
  input  logic       reset_i,
  output logic [2:0] pixel_x_o,
  output logic [2:0] pixel_y_o,
  output logic       visible_o,
  output logic       hsync_o,
  output logic       vsync_o,
  output logic       line_start_o,
  output logic       line_end_o,
  output logic       frame_start_o,
  output logic       frame_end_o
);
  n2a_vga_timing #(
    .H_VISIBLE(4),
    .H_FRONT_PORCH(1),
    .H_SYNC(2),
    .H_BACK_PORCH(1),
    .V_VISIBLE(3),
    .V_FRONT_PORCH(1),
    .V_SYNC(1),
    .V_BACK_PORCH(1),
    .H_SYNC_ACTIVE(1'b1),
    .V_SYNC_ACTIVE(1'b0)
  ) dut (
    .clk_i,
    .reset_i,
    .pixel_x_o,
    .pixel_y_o,
    .visible_o,
    .hsync_o,
    .vsync_o,
    .line_start_o,
    .line_end_o,
    .frame_start_o,
    .frame_end_o
  );
endmodule
