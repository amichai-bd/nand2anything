`default_nettype none
`include "src/common/rtl/macros.vh"

// DMG picture processor, background layer: composes the LCD register file,
// the mode/LY timing and the background renderer. It consumes the dot
// enable from the timebase, answers its LCD registers on the peripheral
// port, reads VRAM through one read port, tells the memory map when CPU
// VRAM/OAM access is blocked, emits the 160x144 two-bit pixel stream with
// line/frame markers and raises the VBlank and STAT interrupt pulses.
// Window, objects and OAM DMA are later subsystems.
module n2m_ppu (
  input  logic                                clk_i,
  input  logic                                reset_i,
  input  logic                                dot_enable_i,
  // LCD registers on the peripheral port.
  input  n2m_interfaces_pkg::bus_request_t    io_request_i,
  output n2m_interfaces_pkg::bus_response_t   io_response_o,
  output logic                                io_selected_o,
  // VRAM read port into the memory map's VRAM store.
  output logic                                vram_read_o,
  output logic [12:0]                         vram_address_o,
  input  logic                                vram_valid_i,
  input  logic [7:0]                          vram_data_i,
  // CPU access blocking levels consumed by the memory map.
  output logic                                vram_blocked_o,
  output logic                                oam_blocked_o,
  // Interrupt sources: one-cycle pulses for the IF register.
  output logic                                vblank_irq_o,
  output logic                                stat_irq_o,
  // Pixel stream and markers.
  output logic                                pixel_valid_o,
  output logic [1:0]                          pixel_shade_o,
  output logic [7:0]                          pixel_x_o,
  output logic [7:0]                          pixel_y_o,
  output logic                                line_start_o,
  output logic                                frame_start_o,
  // Observation of the raster state.
  output n2m_ppu_pkg::dot_t                   dot_o,
  output n2m_ppu_pkg::line_t                  ly_o,
  output n2m_ppu_pkg::mode_t                  mode_o
);
  import n2m_ppu_pkg::*;

  logic [7:0] lcdc, scy, scx, lyc, bgp;
  logic [3:0] stat_enables;
  logic       lcd_enable, coincidence;
  logic [2:0] scx_fine, fine_scroll;
  logic [4:0] scx_coarse;
  dot_t       dot;
  line_t      ly;
  mode_t      mode;

  assign lcd_enable = lcdc[LCDC_ENABLE_BIT];
  assign scx_fine = scx[2:0];
  assign scx_coarse = scx[7:3];

  n2m_ppu_registers u_registers (
    .clk_i          (clk_i),
    .reset_i        (reset_i),
    .io_request_i   (io_request_i),
    .io_response_o  (io_response_o),
    .io_selected_o  (io_selected_o),
    .mode_i         (mode),
    .coincidence_i  (coincidence),
    .ly_i           (ly),
    .lcdc_o         (lcdc),
    .stat_enables_o (stat_enables),
    .scy_o          (scy),
    .scx_o          (scx),
    .lyc_o          (lyc),
    .bgp_o          (bgp)
  );

  n2m_ppu_timing u_timing (
    .clk_i          (clk_i),
    .reset_i        (reset_i),
    .dot_enable_i   (dot_enable_i),
    .lcd_enable_i   (lcd_enable),
    .scx_fine_i     (scx_fine),
    .lyc_i          (lyc),
    .stat_enables_i (stat_enables),
    .dot_o          (dot),
    .ly_o           (ly),
    .mode_o         (mode),
    .fine_scroll_o  (fine_scroll),
    .coincidence_o  (coincidence),
    .vblank_irq_o   (vblank_irq_o),
    .stat_irq_o     (stat_irq_o),
    .vram_blocked_o (vram_blocked_o),
    .oam_blocked_o  (oam_blocked_o)
  );

  n2m_ppu_background u_background (
    .clk_i          (clk_i),
    .reset_i        (reset_i),
    .dot_enable_i   (dot_enable_i),
    .lcd_enable_i   (lcd_enable),
    .dot_i          (dot),
    .ly_i           (ly),
    .fine_scroll_i  (fine_scroll),
    .lcdc_i         (lcdc),
    .scy_i          (scy),
    .scx_coarse_i   (scx_coarse),
    .bgp_i          (bgp),
    .vram_read_o    (vram_read_o),
    .vram_address_o (vram_address_o),
    .vram_valid_i   (vram_valid_i),
    .vram_data_i    (vram_data_i),
    .pixel_valid_o  (pixel_valid_o),
    .pixel_shade_o  (pixel_shade_o),
    .pixel_x_o      (pixel_x_o),
    .pixel_y_o      (pixel_y_o)
  );

  assign line_start_o = pixel_valid_o && (pixel_x_o == 8'd0);
  assign frame_start_o = line_start_o && (pixel_y_o == 8'd0);
  assign dot_o = dot;
  assign ly_o = ly;
  assign mode_o = mode;

  // The renderer touches VRAM only while the CPU is blocked from it.
  `N2A_ASSERT(vram_reads_in_mode3, clk_i, reset_i, !vram_read_o || vram_blocked_o)
  `N2A_ASSERT(pixels_in_frame, clk_i, reset_i,
      !pixel_valid_o || ((pixel_x_o < 8'd160) && (pixel_y_o < 8'd144)))
endmodule
