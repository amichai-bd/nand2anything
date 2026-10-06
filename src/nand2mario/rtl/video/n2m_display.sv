`default_nettype none
`include "src/common/rtl/macros.vh"

// nand2mario display tier: the frame bridge writes the PPU pixel stream into
// the three-bank frame store and owns the bank roles; the VGA scanout reads
// the displayed bank through the common raster timing and drives 4:4:4 RGB
// with active-low syncs. Everything is in the 25 MHz system domain; there
// is no clock-domain crossing. The observation pulses expose the bank
// policy to the tests and the later board top.
module n2m_display (
  input  logic                        clk_i,
  input  logic                        reset_i,
  // PPU LCD enable (LCDC.7) and pixel stream.
  input  logic                        lcd_enable_i,
  input  logic                        pixel_valid_i,
  input  n2m_display_pkg::shade_t     pixel_shade_i,
  input  logic [7:0]                  pixel_x_i,
  input  logic [7:0]                  pixel_y_i,
  // VGA output, aligned with pixel_start_o.
  output logic [3:0]                  vga_red_o,
  output logic [3:0]                  vga_green_o,
  output logic [3:0]                  vga_blue_o,
  output logic                        vga_hsync_o,
  output logic                        vga_vsync_o,
  output logic                        pixel_start_o,
  // Bank policy observation: one-cycle pulses and the display state.
  output logic                        frame_complete_o,
  output logic                        frame_swapped_o,
  output logic                        frame_dropped_o,
  output logic                        frame_repeated_o,
  output logic                        display_valid_o
);
  logic                          vga_frame_start;
  logic                          write_enable;
  n2m_display_pkg::bank_t        write_bank, display_bank, read_bank;
  n2m_display_pkg::frame_index_t write_index, read_index;
  n2m_display_pkg::shade_t       write_shade, read_shade;

  n2m_frame_bridge u_bridge (
    .clk_i             (clk_i),
    .reset_i           (reset_i),
    .lcd_enable_i      (lcd_enable_i),
    .pixel_valid_i     (pixel_valid_i),
    .pixel_shade_i     (pixel_shade_i),
    .pixel_x_i         (pixel_x_i),
    .pixel_y_i         (pixel_y_i),
    .vga_frame_start_i (vga_frame_start),
    .write_enable_o    (write_enable),
    .write_bank_o      (write_bank),
    .write_index_o     (write_index),
    .write_shade_o     (write_shade),
    .display_bank_o    (display_bank),
    .display_valid_o   (display_valid_o),
    .frame_complete_o  (frame_complete_o),
    .frame_swapped_o   (frame_swapped_o),
    .frame_dropped_o   (frame_dropped_o),
    .frame_repeated_o  (frame_repeated_o)
  );

  n2m_frame_ram u_frame_ram (
    .clk_i          (clk_i),
    .reset_i        (reset_i),
    .write_enable_i (write_enable),
    .write_bank_i   (write_bank),
    .write_index_i  (write_index),
    .write_shade_i  (write_shade),
    .read_bank_i    (read_bank),
    .read_index_i   (read_index),
    .read_shade_o   (read_shade)
  );

  n2m_vga_scanout u_scanout (
    .clk_i             (clk_i),
    .reset_i           (reset_i),
    .display_bank_i    (display_bank),
    .display_valid_i   (display_valid_o),
    .read_bank_o       (read_bank),
    .read_index_o      (read_index),
    .read_shade_i      (read_shade),
    .vga_frame_start_o (vga_frame_start),
    .vga_red_o         (vga_red_o),
    .vga_green_o       (vga_green_o),
    .vga_blue_o        (vga_blue_o),
    .vga_hsync_o       (vga_hsync_o),
    .vga_vsync_o       (vga_vsync_o),
    .pixel_start_o     (pixel_start_o)
  );

  // The scanned bank is never the written bank: the store's read path and
  // write path never meet on one bank.
  `N2A_ASSERT(scan_and_write_banks_differ, clk_i, reset_i,
      !write_enable || (write_bank != read_bank))
endmodule
