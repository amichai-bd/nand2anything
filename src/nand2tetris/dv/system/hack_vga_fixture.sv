`include "src/common/rtl/macros.vh"

// Simulation-only harness for hack_vga: the scanout block over a screen RAM
// the test fills through port A, plus simulation-side frame statistics so
// Python checks whole frames without sampling every pixel clock.
//
// Positions are reconstructed from the DUT's own outputs: visible_x counts
// non-blank clocks within a line, line counts hsync assertions since the
// last vsync assertion, and the first visible line of a frame is line
// V_SYNC + V_BACK_PORCH = 35 relative to that vsync. Each frame's totals
// are published at the frame's vsync assertion edge, so a reader samples
// the previous complete frame.
module hack_vga_fixture (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        screen_write_i,
    input  logic [12:0] screen_address_i,
    input  logic [15:0] screen_data_i,
    output logic [15:0] frame_o,
    output logic [31:0] white_count_o,
    output logic [31:0] visible_count_o,
    output logic [31:0] hsync_low_count_o,
    output logic [31:0] vsync_low_count_o,
    output logic [9:0]  first_white_x_o,
    output logic [9:0]  first_white_y_o,
    output logic [9:0]  last_white_x_o,
    output logic [9:0]  last_white_y_o,
    output logic [31:0] white_x_sum_o,
    output logic [31:0] white_y_sum_o
);
    localparam logic [9:0] FIRST_VISIBLE_LINE = 10'd35;

    logic [12:0] vga_address;
    logic [15:0] vga_data;
    logic [7:0]  r;
    logic [7:0]  g;
    logic [7:0]  b;
    logic        hs;
    logic        vs;
    logic        blank;

    // Port A is write-only for the test; its read data is not observed.
    /* verilator lint_off PINCONNECTEMPTY */
    n2a_tdp_ram #(
        .DATA_WIDTH(16),
        .DEPTH     (8192),
        .ADDR_WIDTH(13)
    ) u_screen (
        .clk_i           (clk_i),
        .a_write_enable_i(screen_write_i),
        .a_address_i     (screen_address_i),
        .a_write_data_i  (screen_data_i),
        .a_read_data_o   (),
        .b_write_enable_i(1'b0),
        .b_address_i     (vga_address),
        .b_write_data_i  (16'h0000),
        .b_read_data_o   (vga_data)
    );
    /* verilator lint_on PINCONNECTEMPTY */

    hack_vga u_vga (
        .clk_i           (clk_i),
        .rst_i           (rst_i),
        .screen_address_o(vga_address),
        .screen_data_i   (vga_data),
        .vga_r_o         (r),
        .vga_g_o         (g),
        .vga_b_o         (b),
        .vga_hs_o        (hs),
        .vga_vs_o        (vs),
        .vga_blank_o     (blank),
        .frame_o         (frame_o)
    );

    // Running statistics for the frame in progress.
    typedef struct packed {
        logic        hs_prev;
        logic        vs_prev;
        logic [9:0]  visible_x;
        logic [9:0]  line;
        logic [31:0] white_count;
        logic [31:0] visible_count;
        logic [31:0] hsync_low_count;
        logic [31:0] vsync_low_count;
        logic [9:0]  first_white_x;
        logic [9:0]  first_white_y;
        logic [9:0]  last_white_x;
        logic [9:0]  last_white_y;
        logic [31:0] white_x_sum;
        logic [31:0] white_y_sum;
    } stats_t;

    localparam stats_t STATS_RESET = '{hs_prev: 1'b1, vs_prev: 1'b1, default: '0};
    localparam stats_t STATS_FRAME_START = '{hs_prev: 1'b1, vs_prev: 1'b0, default: '0};

    stats_t q;
    stats_t d;
    logic   white;
    logic   hs_fall;
    logic   vs_fall;
    logic [9:0] pixel_y;

    assign white = !blank && r == 8'hFF;
    assign hs_fall = q.hs_prev && !hs;
    assign vs_fall = q.vs_prev && !vs;
    assign pixel_y = q.line - FIRST_VISIBLE_LINE;

    always_comb begin
        d = q;
        d.hs_prev = hs;
        d.vs_prev = vs;
        if (vs_fall) begin
            // The assertion clock itself is the new frame's first vsync-low
            // clock, so the restarted count begins at one.
            d = STATS_FRAME_START;
            d.hs_prev = hs;
            d.vsync_low_count = 32'd1;
        end else begin
            if (hs_fall) begin
                d.line = q.line + 10'd1;
            end
            if (!hs) begin
                d.hsync_low_count = q.hsync_low_count + 32'd1;
            end
            if (!vs) begin
                d.vsync_low_count = q.vsync_low_count + 32'd1;
            end
            if (blank) begin
                d.visible_x = '0;
            end else begin
                d.visible_x = q.visible_x + 10'd1;
                d.visible_count = q.visible_count + 32'd1;
            end
            if (white) begin
                if (q.white_count == 32'd0) begin
                    d.first_white_x = q.visible_x;
                    d.first_white_y = pixel_y;
                end
                d.last_white_x = q.visible_x;
                d.last_white_y = pixel_y;
                d.white_count = q.white_count + 32'd1;
                d.white_x_sum = q.white_x_sum + 32'(q.visible_x);
                d.white_y_sum = q.white_y_sum + 32'(pixel_y);
            end
        end
    end

    `N2A_DFF_RST_VAL(q, d, clk_i, rst_i, STATS_RESET)

    // Published totals of the last complete frame.
    stats_t published_q;
    `N2A_DFF_RST_EN(published_q, q, clk_i, vs_fall, rst_i, STATS_RESET)

    assign white_count_o = published_q.white_count;
    assign visible_count_o = published_q.visible_count;
    assign hsync_low_count_o = published_q.hsync_low_count;
    assign vsync_low_count_o = published_q.vsync_low_count;
    assign first_white_x_o = published_q.first_white_x;
    assign first_white_y_o = published_q.first_white_y;
    assign last_white_x_o = published_q.last_white_x;
    assign last_white_y_o = published_q.last_white_y;
    assign white_x_sum_o = published_q.white_x_sum;
    assign white_y_sum_o = published_q.white_y_sum;

    `N2A_ASSERT(rgb_channels_equal, clk_i, rst_i, r == g && g == b)
    `N2A_ASSERT(pixel_is_black_or_white, clk_i, rst_i, r == 8'h00 || r == 8'hFF)
endmodule
