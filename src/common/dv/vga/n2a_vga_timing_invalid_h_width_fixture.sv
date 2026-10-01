module n2a_vga_timing_invalid_h_width_fixture;
  logic clk;
  logic reset;
  logic [1:0] pixel_x;
  logic [2:0] pixel_y;
  logic visible;
  logic hsync;
  logic vsync;
  logic line_start;
  logic line_end;
  logic frame_start;
  logic frame_end;

  n2a_vga_timing #(
    .H_VISIBLE(4),
    .H_FRONT_PORCH(1),
    .H_SYNC(2),
    .H_BACK_PORCH(1),
    .V_VISIBLE(3),
    .V_FRONT_PORCH(1),
    .V_SYNC(1),
    .V_BACK_PORCH(1),
    .H_COORD_WIDTH(2)
  ) dut (
    .clk_i(clk), .reset_i(reset), .pixel_x_o(pixel_x), .pixel_y_o(pixel_y),
    .visible_o(visible), .hsync_o(hsync), .vsync_o(vsync),
    .line_start_o(line_start), .line_end_o(line_end),
    .frame_start_o(frame_start), .frame_end_o(frame_end)
  );

  initial begin
    clk = 1'b0;
    reset = 1'b0;
    #100ns;
    $display("unexpected invalid VGA outputs=%0h,%0h,%0b,%0b,%0b,%0b,%0b,%0b,%0b",
             pixel_x, pixel_y, visible, hsync, vsync, line_start, line_end,
             frame_start, frame_end);
    $fatal(1, "invalid horizontal coordinate width was accepted");
  end
endmodule
