// 640x480 VGA timing generator (issue #74, adapted unchanged from
// src/rtl/rv_cpu/rv_vga_subsystem/rv_vga_sync_gen.sv)
//----------------------------------------------------------
// Own the pixel-domain horizontal/vertical counters and active-low sync pulses.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_vga_sync_gen
(
    input  logic                 pix_clk,
    input  logic                 pix_rst,

    output logic [9:0]           pixel_x,
    output logic [9:0]           pixel_y,
    output logic                 hsync,
    output logic                 vsync,
    output n2l_pkg::t_vga_status  status
);

    logic [9:0] next_pixel_x;
    logic [9:0] next_pixel_y;
    // The 10-bit unsigned counters compared with the package's 32-bit timing
    // constants (800/525 totals, 640/480 visible, porch sums; all below 1024):
    // widened explicitly by zero extension, never the constants narrowed.
    // The comparisons keep the values the implicit extension produced.
    logic [31:0] pixel_x_w;
    logic [31:0] pixel_y_w;

    assign pixel_x_w = 32'(pixel_x);
    assign pixel_y_w = 32'(pixel_y);

    // 800 clocks per line, 525 lines per frame
    assign next_pixel_x = pixel_x_w == n2l_pkg::N2L_VGA_H_TOTAL - 1 ? '0 : pixel_x + 1'b1;
    assign next_pixel_y = pixel_x_w != n2l_pkg::N2L_VGA_H_TOTAL - 1 ? pixel_y :
                          pixel_y_w == n2l_pkg::N2L_VGA_V_TOTAL - 1 ? '0 : pixel_y + 1'b1;

    assign status.visible = (pixel_x_w < n2l_pkg::N2L_VGA_H_VISIBLE) &&
                            (pixel_y_w < n2l_pkg::N2L_VGA_V_VISIBLE);
    assign status.hblank = pixel_x_w >= n2l_pkg::N2L_VGA_H_VISIBLE;
    assign status.vblank = pixel_y_w >= n2l_pkg::N2L_VGA_V_VISIBLE;

    // Active-low sync inside the sync interval of each porch
    assign hsync = !((pixel_x_w >= n2l_pkg::N2L_VGA_H_VISIBLE + n2l_pkg::N2L_VGA_H_FRONT_PORCH) &&
                     (pixel_x_w < n2l_pkg::N2L_VGA_H_VISIBLE + n2l_pkg::N2L_VGA_H_FRONT_PORCH +
                                  n2l_pkg::N2L_VGA_H_SYNC));
    assign vsync = !((pixel_y_w >= n2l_pkg::N2L_VGA_V_VISIBLE + n2l_pkg::N2L_VGA_V_FRONT_PORCH) &&
                     (pixel_y_w < n2l_pkg::N2L_VGA_V_VISIBLE + n2l_pkg::N2L_VGA_V_FRONT_PORCH +
                                  n2l_pkg::N2L_VGA_V_SYNC));

    `N2A_DFF_RST_VAL(pixel_x, next_pixel_x, pix_clk, pix_rst, '0)
    `N2A_DFF_RST_VAL(pixel_y, next_pixel_y, pix_clk, pix_rst, '0)

    `N2A_ASSERT_ERROR(vga_sync_h_count_in_range, pix_clk, pix_rst,
                 pixel_x_w < n2l_pkg::N2L_VGA_H_TOTAL)
    `N2A_ASSERT_ERROR(vga_sync_v_count_in_range, pix_clk, pix_rst,
                 pixel_y_w < n2l_pkg::N2L_VGA_V_TOTAL)

endmodule
