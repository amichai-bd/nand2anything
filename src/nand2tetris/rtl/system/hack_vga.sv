`include "src/common/rtl/macros.vh"

// Hack 512x256 one-bit screen scanned out as 640x480 VGA, letterboxed with
// its top-left pixel at VGA (64, 112). Screen word w holds pixels
// x = 16*(w mod 32) .. +15 of row y = w / 32; bit 0 is the leftmost pixel.
// A set bit is a white pixel (R=G=B=255), everything else is black.
//
// Pipeline: the raster position selects one screen word per pixel clock
// through the registered read port (screen_address_o -> screen_data_i one
// edge later); position and sync are delayed to match, and the RGB, sync
// and blank outputs are registered once more, so every output is two clocks
// behind the raster counter and mutually aligned. frame_o counts completed
// VGA frames since reset and is the Hack FRAME register.
module hack_vga (
    input  logic        clk_i,
    input  logic        rst_i,
    output logic [12:0] screen_address_o,
    input  logic [15:0] screen_data_i,
    output logic [7:0]  vga_r_o,
    output logic [7:0]  vga_g_o,
    output logic [7:0]  vga_b_o,
    output logic        vga_hs_o,
    output logic        vga_vs_o,
    output logic        vga_blank_o,
    output logic [15:0] frame_o
);
    localparam logic [9:0] BOX_LEFT = 10'd64;
    localparam logic [9:0] BOX_RIGHT = 10'd576;   // exclusive
    localparam logic [9:0] BOX_TOP = 10'd112;
    localparam logic [9:0] BOX_BOTTOM = 10'd368;  // exclusive

    logic [9:0]  pixel_x;
    logic [9:0]  pixel_y;
    logic        visible;
    logic        hsync;
    logic        vsync;
    logic        frame_end;
    logic        in_box;
    logic [8:0]  box_x;
    logic [7:0]  box_y;

    // Stage 1: word fetch in flight.
    logic        in_box_q;
    logic        visible_q;
    logic        hsync_q;
    logic        vsync_q;
    logic [3:0]  bit_index_q;
    logic [3:0]  bit_index_d;
    logic        pixel_set;
    logic [7:0]  pixel_level;

    // Stage 2: registered outputs.
    logic [7:0]  level_q;
    logic        hsync_out_q;
    logic        vsync_out_q;
    logic        blank_q;
    logic        blank_d;

    logic [15:0] frame_q;
    logic [15:0] frame_d;

    // Line and frame-start events are not needed; only frame_end counts.
    /* verilator lint_off PINCONNECTEMPTY */
    n2a_vga_timing u_timing (
        .clk_i        (clk_i),
        .reset_i      (rst_i),
        .pixel_x_o    (pixel_x),
        .pixel_y_o    (pixel_y),
        .visible_o    (visible),
        .hsync_o      (hsync),
        .vsync_o      (vsync),
        .line_start_o (),
        .line_end_o   (),
        .frame_start_o(),
        .frame_end_o  (frame_end)
    );
    /* verilator lint_on PINCONNECTEMPTY */

    assign in_box = visible &&
        pixel_x >= BOX_LEFT && pixel_x < BOX_RIGHT &&
        pixel_y >= BOX_TOP && pixel_y < BOX_BOTTOM;
    // Box coordinates are only meaningful while in_box (0..511, 0..255).
    assign box_x = 9'(pixel_x - BOX_LEFT);
    assign box_y = 8'(pixel_y - BOX_TOP);
    // word = row * 32 + column / 16.
    assign screen_address_o = {box_y, box_x[8:4]};
    assign bit_index_d = box_x[3:0];

    `N2A_DFF_RST(in_box_q, in_box, clk_i, rst_i)
    `N2A_DFF_RST(visible_q, visible, clk_i, rst_i)
    `N2A_DFF_RST_VAL(hsync_q, hsync, clk_i, rst_i, 1'b1)
    `N2A_DFF_RST_VAL(vsync_q, vsync, clk_i, rst_i, 1'b1)
    `N2A_DFF_RST(bit_index_q, bit_index_d, clk_i, rst_i)

    assign pixel_set = in_box_q && screen_data_i[bit_index_q];
    assign pixel_level = pixel_set ? 8'hFF : 8'h00;
    assign blank_d = !visible_q;

    `N2A_DFF_RST(level_q, pixel_level, clk_i, rst_i)
    `N2A_DFF_RST_VAL(hsync_out_q, hsync_q, clk_i, rst_i, 1'b1)
    `N2A_DFF_RST_VAL(vsync_out_q, vsync_q, clk_i, rst_i, 1'b1)
    `N2A_DFF_RST_VAL(blank_q, blank_d, clk_i, rst_i, 1'b1)

    assign vga_r_o = level_q;
    assign vga_g_o = level_q;
    assign vga_b_o = level_q;
    assign vga_hs_o = hsync_out_q;
    assign vga_vs_o = vsync_out_q;
    assign vga_blank_o = blank_q;

    assign frame_d = frame_q + 16'd1;
    `N2A_DFF_RST_EN(frame_q, frame_d, clk_i, frame_end, rst_i, '0)
    assign frame_o = frame_q;

    `N2A_ASSERT_NEVER(white_pixel_while_blank, clk_i, rst_i,
        blank_q && level_q != 8'h00)
endmodule
