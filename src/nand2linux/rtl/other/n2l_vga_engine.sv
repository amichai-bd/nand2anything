`include "src/common/rtl/macros.vh"
// VGA text glyph engine (issue #74, adapted from
// src/rtl/rv_cpu/rv_vga_subsystem/rv_graphics_engine.sv)
//----------------------------------------------------------
// 1. Two-read pipeline: cell = (y >> 4) * 80 + (x >> 3) selects the character
//    byte, {character, y[3:0]} selects the font row, bit x[2:0] (bit 0
//    leftmost) selects foreground or background.
// 2. Sync and status are delayed two pixel clocks with the reads so every
//    output describes the same raster position; RGB is zero outside the
//    visible rectangle.
// 3. The bus-domain {enable, color} pair is sampled through a two-flop
//    synchronizer and committed at the frame start (pixel (0,0)) so one
//    frame never mixes two settings (the documented multi-bit CDC exception
//    of MAS_vga.md); enable low blanks RGB and keeps the sync running.
//----------------------------------------------------------
// Changes against the legacy engine: the enable bit rides along the color
// through the CDC, blanking is applied after the palette lookup, and the
// outputs are plain lanes rather than the t_vga_outputs record.
//----------------------------------------------------------


module n2l_vga_engine
(
    input  logic                       pix_clk,
    input  logic                       pix_rst,
    input  logic [9:0]                 pixel_x,
    input  logic [9:0]                 pixel_y,
    input  logic                       hsync_in,
    input  logic                       vsync_in,
    input  n2l_pkg::t_vga_status        status_in,
    input  logic [7:0]                 text_char_code,
    input  logic [7:0]                 font_row,
    // Bus-domain settings, held stable by software (CDC, see above)
    input  logic                       enable,
    input  logic [7:0]                 text_color,

    output logic [n2l_pkg::N2L_VGA_BYTE_IDX_W-1:0] text_byte_addr,
    output logic [n2l_pkg::N2L_VGA_BYTE_IDX_W-1:0] font_byte_addr,
    output logic                       hsync,
    output logic                       vsync,
    output logic [3:0]                 red,
    output logic [3:0]                 green,
    output logic [3:0]                 blue,
    output n2l_pkg::t_vga_status        status
);

    localparam logic [8:0] SETTINGS_RESET = {n2l_pkg::N2L_VGA_CTRL_RESET[n2l_pkg::N2L_VGA_CTRL_ENABLE_BIT],
                                             n2l_pkg::N2L_VGA_COLOR_RESET[7:0]};

    logic [2:0] glyph_col_Q1H;
    logic [2:0] glyph_col_Q2H;
    logic [3:0] glyph_row_Q1H;
    (* ASYNC_REG = "TRUE" *) logic [8:0] settings_meta_Q1H;
    (* ASYNC_REG = "TRUE" *) logic [8:0] settings_sync_Q2H;
    logic [8:0] active_settings_Q3H;
    logic [8:0] next_active_settings_Q3H;
    logic       hsync_Q1H;
    logic       hsync_Q2H;
    logic       vsync_Q1H;
    logic       vsync_Q2H;
    n2l_pkg::t_vga_status status_Q1H;
    n2l_pkg::t_vga_status status_Q2H;
    n2l_pkg::t_vga_color  foreground_color;
    n2l_pkg::t_vga_color  background_color;
    logic       font_pixel;
    logic       lit;

    // Address one byte per 8x16 text cell; unused window bytes are not scanned.
    // The 10-bit unsigned coordinates are zero-extended to 32 bits before the
    // shift and the multiply by the 32-bit column count (visible: row 0..29,
    // column 0..79, byte 0..2399), then the sum takes the 12-bit index cast.
    assign text_byte_addr = status_in.visible ?
                            n2l_pkg::N2L_VGA_BYTE_IDX_W'((32'(pixel_y) >> 4) * n2l_pkg::N2L_VGA_TEXT_COLS +
                                                         (32'(pixel_x) >> 3)) : '0;
    assign font_byte_addr = {text_char_code, glyph_row_Q1H};

    // Frame-start commit of the synchronized {enable, color} pair
    assign next_active_settings_Q3H = ((pixel_x == '0) && (pixel_y == '0)) ?
                                      settings_sync_Q2H : active_settings_Q3H;
    assign foreground_color = n2l_pkg::vga_color_from_index(active_settings_Q3H[7:4]);
    assign background_color = n2l_pkg::vga_color_from_index(active_settings_Q3H[3:0]);
    assign font_pixel = font_row[glyph_col_Q2H];
    // A pixel is drawn only inside the visible rectangle with scan-out enabled
    assign lit = status_Q2H.visible && active_settings_Q3H[8];

    assign hsync  = pix_rst ? 1'b1 : hsync_Q2H;
    assign vsync  = pix_rst ? 1'b1 : vsync_Q2H;
    assign red    = !lit ? '0 : font_pixel ? foreground_color.r : background_color.r;
    assign green  = !lit ? '0 : font_pixel ? foreground_color.g : background_color.g;
    assign blue   = !lit ? '0 : font_pixel ? foreground_color.b : background_color.b;
    assign status = status_Q2H;

    // Two pixel cycles align the synchronous text and font RAM reads
    logic [2:0] glyph_col_Q1H_next;
    assign glyph_col_Q1H_next = pixel_x[2:0];
    `N2A_DFF_RST_VAL(glyph_col_Q1H, glyph_col_Q1H_next, pix_clk, pix_rst, '0)
    `N2A_DFF_RST_VAL(glyph_col_Q2H, glyph_col_Q1H, pix_clk, pix_rst, '0)
    logic [3:0] glyph_row_Q1H_next;
    assign glyph_row_Q1H_next = pixel_y[3:0];
    `N2A_DFF_RST_VAL(glyph_row_Q1H, glyph_row_Q1H_next, pix_clk, pix_rst, '0)
    `N2A_DFF_RST_VAL(hsync_Q1H, hsync_in, pix_clk, pix_rst, 1'b1)
    `N2A_DFF_RST_VAL(hsync_Q2H, hsync_Q1H, pix_clk, pix_rst, 1'b1)
    `N2A_DFF_RST_VAL(vsync_Q1H, vsync_in, pix_clk, pix_rst, 1'b1)
    `N2A_DFF_RST_VAL(vsync_Q2H, vsync_Q1H, pix_clk, pix_rst, 1'b1)
    `N2A_DFF_RST_VAL(status_Q1H, status_in, pix_clk, pix_rst, '0)
    `N2A_DFF_RST_VAL(status_Q2H, status_Q1H, pix_clk, pix_rst, '0)

    // CDC: software holds the multi-bit {enable, color}
    // setting stable; the direct two-stage sample is committed only at the
    // frame boundary (MAS_vga.md "Color Contract").
    logic [8:0] settings_meta_Q1H_next;
    assign settings_meta_Q1H_next = {enable, text_color};
    `N2A_DFF_RST_VAL(settings_meta_Q1H, settings_meta_Q1H_next, pix_clk, pix_rst, SETTINGS_RESET)
    `N2A_DFF_RST_VAL(settings_sync_Q2H, settings_meta_Q1H, pix_clk, pix_rst, SETTINGS_RESET)
    `N2A_DFF_RST_VAL(active_settings_Q3H, next_active_settings_Q3H, pix_clk, pix_rst, SETTINGS_RESET)

    // The 12-bit addresses are zero-extended to the 32-bit bounds (2400 and
    // 4096); the bounds are never narrowed to 12 bits (4096 would become 0)
    `N2A_ASSERT_ERROR(vga_engine_text_addr_in_range, pix_clk, pix_rst,
                 status_in.visible |-> (32'(text_byte_addr) < n2l_pkg::N2L_VGA_TEXT_VISIBLE_BYTES))
    `N2A_ASSERT_ERROR(vga_engine_font_addr_in_range, pix_clk, pix_rst,
                 32'(font_byte_addr) < n2l_pkg::N2L_VGA_FONT_SIZE_BYTES)
    `N2A_ASSERT_ERROR_KNOWN(vga_engine_outputs_known, pix_clk, pix_rst, {hsync, vsync, red, green, blue})
    // Blanking: nothing is lit outside the visible rectangle or while disabled
    `N2A_ASSERT_ERROR(vga_engine_blanked_is_black, pix_clk, pix_rst,
                 !lit |-> ({red, green, blue} == '0))

endmodule
