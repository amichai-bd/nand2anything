`default_nettype none
`include "src/common/rtl/macros.vh"

// Background renderer for one visible line. Tile fetch k (k = 0..20) is
// launched at the dot-enable edge that ends dot 91 + 8k and reads the map
// byte, low plane and high plane from VRAM in the following four system
// cycles, so the tile row is ready before the next dot ends. Pixel x is
// emitted at the edge that ends dot 92 + SCX[2:0] + x, using tile row bit
// 7 - ((dot - 92) mod 8), so the fine scroll latched by the timing block
// skips the first SCX[2:0] columns and lengthens the transfer by that many
// dots. SCY, coarse SCX and the LCDC map/data selects are sampled at each
// fetch launch; BGP and LCDC.0 at each pixel emission. A disabled background
// (LCDC.0 clear) is white, shade 0, regardless of BGP (DMG behavior).
module n2m_ppu_background (
  input  logic                   clk_i,
  input  logic                   reset_i,
  input  logic                   dot_enable_i,
  input  logic                   lcd_enable_i,
  input  n2m_ppu_pkg::dot_t      dot_i,
  input  n2m_ppu_pkg::line_t     ly_i,
  input  logic [2:0]             fine_scroll_i,
  input  logic [7:0]             lcdc_i,
  input  logic [7:0]             scy_i,
  input  logic [4:0]             scx_coarse_i,
  input  logic [7:0]             bgp_i,
  // VRAM read port: one registered read per cycle, data valid the next cycle.
  output logic                   vram_read_o,
  output logic [12:0]            vram_address_o,
  input  logic                   vram_valid_i,
  input  logic [7:0]             vram_data_i,
  // Pixel stream: one-cycle pulses carrying the shade and coordinates.
  output logic                   pixel_valid_o,
  output logic [1:0]             pixel_shade_o,
  output logic [7:0]             pixel_x_o,
  output logic [7:0]             pixel_y_o
);
  import n2m_ppu_pkg::*;

  typedef enum logic [2:0] {
    FETCH_IDLE = 3'd0,
    FETCH_MAP  = 3'd1,  // map read presented
    FETCH_LOW  = 3'd2,  // map byte valid, low-plane read presented
    FETCH_HIGH = 3'd3,  // low byte valid, high-plane read presented
    FETCH_LAST = 3'd4   // high byte valid
  } fetch_state_t;

  fetch_state_t state_q, state_d;
  logic         visible_line, fetch_dot, fetch_launch, fetch_busy;
  logic [7:0]   fetch_offset;
  logic [8:0]   pixel_offset;
  logic [2:0]   fetch_phase;
  logic [4:0]   tile_index, last_tile;
  logic [7:0]   background_y;
  logic [4:0]   map_column;
  logic [12:0]  map_address_d, map_address_q;
  logic [2:0]   tile_row_q, tile_row_d;
  logic         unsigned_ids_q, unsigned_ids_d;
  logic [7:0]   tile_q, row_low_q, row_high_q;
  logic         tile_capture, low_capture, high_capture;
  logic [12:0]  low_address, high_address;
  logic         emit;
  logic [2:0]   bit_index, bit_select;
  logic [1:0]   raw_color, shade;
  logic [7:0]   pixel_x;
  logic         pixel_valid_d;
  logic [1:0]   pixel_shade_d;
  logic [7:0]   pixel_x_d, pixel_y_d;

  assign visible_line = ly_i < line_t'(VISIBLE_LINES);

  // Fetch launch: dots 91, 99, ..., 251 of a visible line, only for tiles
  // with a visible pixel (tile 20 exists only with a nonzero fine scroll).
  // Only dots 91..251 use the offset, so eight bits hold it exactly.
  assign fetch_offset = 8'(dot_i - dot_t'(FETCH_DOT));
  assign tile_index = fetch_offset[7:3];
  assign fetch_phase = fetch_offset[2:0];
  assign last_tile = 5'((9'd159 + 9'(fine_scroll_i)) >> 3);
  assign fetch_dot = (dot_i >= dot_t'(FETCH_DOT)) && (dot_i <= dot_t'(LAST_FETCH_DOT)) &&
                     (fetch_phase == 3'd0) && (tile_index <= last_tile);
  assign fetch_launch = dot_enable_i && lcd_enable_i && visible_line && fetch_dot;

  // Map entry of the launched tile: row (SCY + LY), column SCX[7:3] + k.
  assign background_y = scy_i + ly_i;
  assign map_column = scx_coarse_i + tile_index;
  assign map_address_d = map_offset(lcdc_i[LCDC_BG_MAP_BIT], background_y[7:3], map_column);

  always_comb begin
    state_d = state_q;
    case (state_q)
      FETCH_IDLE: if (fetch_launch) state_d = FETCH_MAP;
      FETCH_MAP:  state_d = FETCH_LOW;
      FETCH_LOW:  state_d = FETCH_HIGH;
      FETCH_HIGH: state_d = FETCH_LAST;
      default:    state_d = FETCH_IDLE;
    endcase
    if (!lcd_enable_i) state_d = FETCH_IDLE;
  end
  `N2A_DFF_RST_VAL(state_q, state_d, clk_i, reset_i, FETCH_IDLE)
  assign fetch_busy = state_q != FETCH_IDLE;

  // Fetch context sampled at launch; plane bytes captured as they return.
  `N2A_DFF_RST_EN(map_address_q, map_address_d, clk_i, fetch_launch, reset_i, 13'd0)
  assign tile_row_d = background_y[2:0];
  assign unsigned_ids_d = lcdc_i[LCDC_TILE_DATA_BIT];
  `N2A_DFF_RST_EN(tile_row_q, tile_row_d, clk_i, fetch_launch, reset_i, 3'd0)
  `N2A_DFF_RST_EN(unsigned_ids_q, unsigned_ids_d, clk_i, fetch_launch, reset_i, 1'b0)

  assign tile_capture = state_q == FETCH_LOW;
  assign low_capture = state_q == FETCH_HIGH;
  assign high_capture = state_q == FETCH_LAST;
  `N2A_DFF_RST_EN(tile_q, vram_data_i, clk_i, tile_capture, reset_i, 8'h00)
  `N2A_DFF_RST_EN(row_low_q, vram_data_i, clk_i, low_capture, reset_i, 8'h00)
  `N2A_DFF_RST_EN(row_high_q, vram_data_i, clk_i, high_capture, reset_i, 8'h00)

  // The low-plane address uses the map byte while it is live on the port;
  // the high-plane address uses the captured copy one cycle later. LCD off
  // aborts a fetch in flight: no read leaves once LCDC.7 is clear.
  assign low_address = tile_offset(unsigned_ids_q, vram_data_i, tile_row_q, 1'b0);
  assign high_address = tile_offset(unsigned_ids_q, tile_q, tile_row_q, 1'b1);
  always_comb begin
    vram_read_o = 1'b0;
    vram_address_o = map_address_q;
    case (state_q)
      FETCH_MAP: begin
        vram_read_o = 1'b1;
        vram_address_o = map_address_q;
      end
      FETCH_LOW: begin
        vram_read_o = 1'b1;
        vram_address_o = low_address;
      end
      FETCH_HIGH: begin
        vram_read_o = 1'b1;
        vram_address_o = high_address;
      end
      default: begin
        vram_read_o = 1'b0;
        vram_address_o = map_address_q;
      end
    endcase
    if (!lcd_enable_i) begin
      vram_read_o = 1'b0;
    end
  end

  // Pixel emission at the end of dots 92 + fine .. 251 + fine.
  assign pixel_offset = dot_i - dot_t'(PIXEL_DOT) - dot_t'(fine_scroll_i);
  assign emit = dot_enable_i && lcd_enable_i && visible_line &&
                (dot_i >= dot_t'(PIXEL_DOT) + dot_t'(fine_scroll_i)) &&
                (pixel_offset < dot_t'(VISIBLE_PIXELS));
  assign pixel_x = pixel_offset[7:0];
  assign bit_index = dot_i[2:0] - 3'(PIXEL_DOT);
  assign bit_select = 3'd7 - bit_index;
  assign raw_color = {row_high_q[bit_select], row_low_q[bit_select]};
  assign shade = lcdc_i[LCDC_BG_ENABLE_BIT] ? palette_shade(bgp_i, raw_color) : 2'd0;

  assign pixel_valid_d = emit;
  assign pixel_shade_d = shade;
  assign pixel_x_d = pixel_x;
  assign pixel_y_d = ly_i;
  `N2A_DFF_RST(pixel_valid_o, pixel_valid_d, clk_i, reset_i)
  `N2A_DFF_RST_EN(pixel_shade_o, pixel_shade_d, clk_i, emit, reset_i, 2'd0)
  `N2A_DFF_RST_EN(pixel_x_o, pixel_x_d, clk_i, emit, reset_i, 8'd0)
  `N2A_DFF_RST_EN(pixel_y_o, pixel_y_d, clk_i, emit, reset_i, 8'd0)

  // A fetch completes within four cycles of its launch; the dot enable must
  // not arrive sooner, and VRAM must answer every read on the next cycle.
  `N2A_ASSERT(fetch_fits_in_dot, clk_i, reset_i, !(dot_enable_i && fetch_busy))
  `N2A_ASSERT(vram_answers_reads, clk_i, reset_i,
      !(tile_capture || low_capture || high_capture) || vram_valid_i)
  `N2A_ASSERT(vram_data_known, clk_i, reset_i,
      !(tile_capture || low_capture || high_capture) || !$isunknown(vram_data_i))
  // The fetch state returns to idle one edge after LCDC.7 falls.
  `N2A_ASSERT(no_fetch_while_lcd_off, clk_i, reset_i,
      lcd_enable_i || $past(lcd_enable_i) || !fetch_busy)
endmodule
