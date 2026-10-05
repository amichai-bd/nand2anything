`default_nettype none

// DMG picture-processor facts owned by the nand2mario video subsystem: the
// LCD register addresses the PPU claims inside the peripheral window, raster
// geometry in dots and lines, the STAT mode encoding, LCDC/STAT bit positions
// and the pure background addressing/palette helpers shared by the renderer.
package n2m_ppu_pkg;
  // LCD registers served by the PPU; every other $FF00-$FF7F address keeps
  // the system's default responder.
  localparam logic [15:0] LCDC_ADDRESS = 16'hFF40;
  localparam logic [15:0] STAT_ADDRESS = 16'hFF41;
  localparam logic [15:0] SCY_ADDRESS  = 16'hFF42;
  localparam logic [15:0] SCX_ADDRESS  = 16'hFF43;
  localparam logic [15:0] LY_ADDRESS   = 16'hFF44;
  localparam logic [15:0] LYC_ADDRESS  = 16'hFF45;
  localparam logic [15:0] BGP_ADDRESS  = 16'hFF47;

  // Raster geometry. A dot is one 4,194,304 Hz interval.
  localparam int unsigned DOTS_PER_LINE   = 456;
  localparam int unsigned LINES_PER_FRAME = 154;
  localparam int unsigned VISIBLE_LINES   = 144;
  localparam int unsigned VISIBLE_PIXELS  = 160;
  localparam int unsigned MODE2_DOTS      = 80;   // dots 0..79 of a visible line
  localparam int unsigned MODE3_BASE_DOTS = 172;  // transfer length before the SCX[2:0] penalty
  localparam int unsigned FETCH_DOT       = 91;   // the end of this dot launches tile fetch 0
  localparam int unsigned PIXEL_DOT       = 92;   // the end of dot 92 + SCX[2:0] emits pixel 0
  localparam int unsigned LAST_FETCH_DOT  = 251;  // tile fetch 20 (only when SCX[2:0] != 0)

  typedef logic [8:0] dot_t;   // 0..455
  typedef logic [7:0] line_t;  // 0..153

  // STAT[1:0] mode encoding.
  typedef enum logic [1:0] {
    MODE_HBLANK   = 2'd0,
    MODE_VBLANK   = 2'd1,
    MODE_OAM_SCAN = 2'd2,
    MODE_TRANSFER = 2'd3
  } mode_t;

  // LCDC bit positions used by the background renderer.
  localparam int unsigned LCDC_ENABLE_BIT    = 7;
  localparam int unsigned LCDC_TILE_DATA_BIT = 4;  // 1: $8000 unsigned ids, 0: $8800 signed ids
  localparam int unsigned LCDC_BG_MAP_BIT    = 3;  // 0: map at $9800, 1: map at $9C00
  localparam int unsigned LCDC_BG_ENABLE_BIT = 0;

  // STAT interrupt enables as stored (STAT[6:3]) and indexed in the enables
  // vector: bit 3 LYC, bit 2 mode 2, bit 1 mode 1, bit 0 mode 0.
  localparam int unsigned STAT_LYC_ENABLE   = 3;
  localparam int unsigned STAT_MODE2_ENABLE = 2;
  localparam int unsigned STAT_MODE1_ENABLE = 1;
  localparam int unsigned STAT_MODE0_ENABLE = 0;

  // Shade of one 2-bit color through a DMG palette byte.
  function automatic logic [1:0] palette_shade(input logic [7:0] palette,
                                               input logic [1:0] color);
    logic [1:0] shade;
    case (color)
      2'd0: shade = palette[1:0];
      2'd1: shade = palette[3:2];
      2'd2: shade = palette[5:4];
      default: shade = palette[7:6];
    endcase
    return shade;
  endfunction

  // VRAM offset ($8000-relative) of one tile-map entry: $1800 or $1C00 plus
  // row * 32 + column.
  function automatic logic [12:0] map_offset(input logic map_select,
                                             input logic [4:0] row,
                                             input logic [4:0] column);
    return {2'b11, map_select, row, column};
  endfunction

  // VRAM offset of one tile-row plane byte. Unsigned addressing places tile
  // id at $8000 + id * 16; signed addressing places ids 0..127 at $9000 and
  // 128..255 at $8800. The low plane is byte 0 of the row, the high plane 1.
  function automatic logic [12:0] tile_offset(input logic unsigned_ids,
                                              input logic [7:0] tile,
                                              input logic [2:0] row,
                                              input logic high_plane);
    logic high_half;
    high_half = unsigned_ids ? 1'b0 : !tile[7];
    return {high_half, tile[7], tile[6:0], row, high_plane};
  endfunction
endpackage
