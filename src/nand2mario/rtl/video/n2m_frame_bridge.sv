`default_nettype none
`include "src/common/rtl/macros.vh"

// Frame bridge between the PPU pixel stream and the VGA scanout, all in the
// 25 MHz domain. Every pixel pulse is written into the writing bank at its
// row-major index. The three banks rotate through the roles writing, ready
// and displayed: the pixel that completes a frame (159, 143) makes the
// writing bank the ready bank (a ready frame nobody displayed yet is dropped
// in favour of the newer one); the raster origin of the VGA frame then
// swaps the ready bank into display when it holds a fresh complete frame,
// otherwise the displayed frame repeats. Swaps happen only at the origin,
// so a frame is never torn, and the PPU never writes the bank being scanned.
// With the LCD off no ready frame can be fresh and the first raster origin
// blanks the display, which stays blank until the next complete frame after
// the LCD is on again. Before the first complete frame the display is blank.
module n2m_frame_bridge (
  input  logic                           clk_i,
  input  logic                           reset_i,
  input  logic                           lcd_enable_i,
  // PPU pixel stream: one-cycle pulses with the shade and coordinates.
  input  logic                           pixel_valid_i,
  input  n2m_display_pkg::shade_t        pixel_shade_i,
  input  logic [7:0]                     pixel_x_i,
  input  logic [7:0]                     pixel_y_i,
  // Raster origin (0, 0) of the VGA timing, one cycle per VGA frame.
  input  logic                           vga_frame_start_i,
  // Frame store write port.
  output logic                           write_enable_o,
  output n2m_display_pkg::bank_t         write_bank_o,
  output n2m_display_pkg::frame_index_t  write_index_o,
  output n2m_display_pkg::shade_t        write_shade_o,
  // Bank the scanout reads and whether it holds a complete frame to show.
  output n2m_display_pkg::bank_t         display_bank_o,
  output logic                           display_valid_o,
  // One-cycle observation pulses of the bank policy, registered: each is
  // high in the cycle after the edge that applied the event.
  output logic                           frame_complete_o,
  output logic                           frame_swapped_o,
  output logic                           frame_dropped_o,
  output logic                           frame_repeated_o
);
  import n2m_display_pkg::*;

  typedef struct packed {
    bank_t write_bank;
    bank_t ready_bank;
    bank_t display_bank;
    logic  ready_fresh;     // the ready bank holds a complete frame not yet displayed
    logic  display_valid;   // the displayed bank holds a complete frame
  } state_t;
  localparam state_t STATE_RESET = '{write_bank: 2'd0, ready_bank: 2'd1, display_bank: 2'd2,
                                     ready_fresh: 1'b0, display_valid: 1'b0};
  state_t state_q, state_d;
  logic   complete, swapped, dropped, repeated;

  assign complete = pixel_valid_i && (pixel_x_i == 8'(FRAME_WIDTH - 1)) &&
                    (pixel_y_i == 8'(FRAME_HEIGHT - 1));

  assign write_enable_o = pixel_valid_i;
  assign write_bank_o = state_q.write_bank;
  assign write_index_o = frame_index(pixel_x_i, pixel_y_i);
  assign write_shade_o = pixel_shade_i;
  assign display_bank_o = state_q.display_bank;
  assign display_valid_o = state_q.display_valid;

  // A completion is applied before a same-cycle raster origin, so the frame
  // that completes exactly at the origin is displayed by that VGA frame.
  // LCD-off invalidation is applied after the completion: a frame that
  // completes while the LCD is off is never fresh, even if the LCD is
  // enabled on the very next cycle.
  always_comb begin
    state_d = state_q;
    swapped = 1'b0;
    dropped = 1'b0;
    repeated = 1'b0;
    if (complete) begin
      dropped = state_q.ready_fresh;
      state_d.ready_bank = state_q.write_bank;
      state_d.write_bank = state_q.ready_bank;
      state_d.ready_fresh = 1'b1;
    end
    if (!lcd_enable_i) state_d.ready_fresh = 1'b0;
    if (vga_frame_start_i) begin
      if (!lcd_enable_i) begin
        state_d.display_valid = 1'b0;
      end else if (state_d.ready_fresh) begin
        state_d.display_bank = state_d.ready_bank;
        state_d.ready_bank = state_q.display_bank;
        state_d.ready_fresh = 1'b0;
        state_d.display_valid = 1'b1;
        swapped = 1'b1;
      end else begin
        repeated = state_q.display_valid;
      end
    end
  end

  `N2A_DFF_RST_VAL(state_q, state_d, clk_i, reset_i, STATE_RESET)
  `N2A_DFF_RST(frame_complete_o, complete, clk_i, reset_i)
  `N2A_DFF_RST(frame_swapped_o, swapped, clk_i, reset_i)
  `N2A_DFF_RST(frame_dropped_o, dropped, clk_i, reset_i)
  `N2A_DFF_RST(frame_repeated_o, repeated, clk_i, reset_i)

  // The three roles always name three distinct banks, the scanned bank
  // changes only at the raster origin and no pixel lands outside the frame.
  `N2A_ASSERT(banks_are_distinct, clk_i, reset_i,
      (state_q.write_bank != state_q.ready_bank) && (state_q.ready_bank != state_q.display_bank) &&
      (state_q.display_bank != state_q.write_bank))
  `N2A_ASSERT(display_bank_changes_at_origin, clk_i, reset_i,
      (state_d.display_bank == state_q.display_bank) || vga_frame_start_i)
  `N2A_ASSERT(write_never_hits_display, clk_i, reset_i,
      !write_enable_o || (write_bank_o != display_bank_o))
  `N2A_ASSERT(pixel_in_frame, clk_i, reset_i,
      !pixel_valid_i || ((pixel_x_i < 8'(FRAME_WIDTH)) && (pixel_y_i < 8'(FRAME_HEIGHT))))
  `N2A_ASSERT_KNOWN(pixel_control_known, clk_i, reset_i, {pixel_valid_i, lcd_enable_i, vga_frame_start_i})
endmodule
