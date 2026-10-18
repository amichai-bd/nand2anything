`include "src/common/rtl/macros.vh"
// nand2linux VGA text-console device window (MAS_vga.md
// "nand2linux platform integration"; the donor character display of
// src/rtl/rv_cpu/rv_vga_subsystem/ behind n2l_bus)
//----------------------------------------------------------
// 1. One 16 KiB window on n2l_bus (N2L_N2L_VGA_BASE_ADDR): word index bits
//    [11:10] select the control registers (+0x0000), the character RAM
//    (+0x1000), the font RAM (+0x2000); +0x3000 is reserved (reads zero,
//    ignores writes).
// 2. Control registers: ctrl (bit 0 scan-out enable), color (foreground
//    [7:4] / background [3:0] IRGB indices), status (read-only raster levels
//    synchronized to clk), geometry (read-only 80 x 30 cells of 8 x 16).
// 3. One bus port serves the core (Q103H request, Q104H word under
//    ready_Q103H) and the host/image-load port (the cycle after its request);
//    n2l_bus backpressures host access while the core owns the port or holds
//    its response. The core-priority selector never receives a collision.
// 4. Two clock domains: the bus side on clk/rst, the scan-out on pix_clk with
//    a reset synchronized from rst; the RAMs are dual-clock, the settings and
//    the status cross through two-flop synchronizers (MAS_vga.md "CDC").
// 5. SCANOUT_ENABLE = 0 leaves the registers and RAMs reachable and ties the
//    display outputs off (sync high, black), for builds without a display.
//----------------------------------------------------------


module n2l_vga #(
    parameter bit SCANOUT_ENABLE = 1'b1
) (
    input  logic                         clk,
    input  logic                         rst,
    input  logic                         ready_Q103H,  // data response advance enable

    // Core word access (window-local word index) and the host port
    input  n2l_pkg::t_mem_word_req        req_Q103H,
    input  n2l_pkg::t_mem_word_req        host_req,
    output logic [n2l_pkg::RV_XLEN-1:0]   rd_word_Q104H,
    output logic [n2l_pkg::RV_XLEN-1:0]   host_rd_word,

    // Pixel domain: the 25.175 MHz (25 MHz in simulation) pixel clock and the
    // 4-bit-per-channel DAC lanes with active-low syncs
    input  logic                         pix_clk,
    output logic                         pixel_reset_ack,
    output logic                         vga_hsync,
    output logic                         vga_vsync,
    output logic [3:0]                   vga_r,
    output logic [3:0]                   vga_g,
    output logic [3:0]                   vga_b
);

    //----------------------------------------------------------
    // Constants
    //----------------------------------------------------------

    // Sub-window select of the window-local word index (4 KiB = 1024 words each)
    localparam int SUB_LSB = n2l_pkg::N2L_VGA_WORD_IDX_W;
    localparam logic [1:0] SUB_CTRL = 2'd0;
    localparam logic [1:0] SUB_TEXT = 2'd1;
    localparam logic [1:0] SUB_FONT = 2'd2;
    // Register words inside the control sub-window
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] CTRL_WORD     = n2l_pkg::N2L_VGA_CTRL_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] COLOR_WORD    = n2l_pkg::N2L_VGA_COLOR_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] STATUS_WORD   = n2l_pkg::N2L_VGA_STATUS_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] GEOMETRY_WORD = n2l_pkg::N2L_VGA_GEOMETRY_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_XLEN-1:0] GEOMETRY_VALUE =
        (n2l_pkg::RV_XLEN'(n2l_pkg::N2L_VGA_TEXT_COLS)    << n2l_pkg::N2L_VGA_GEOMETRY_COLUMNS_LSB) |
        (n2l_pkg::RV_XLEN'(n2l_pkg::N2L_VGA_TEXT_ROWS)    << n2l_pkg::N2L_VGA_GEOMETRY_ROWS_LSB) |
        (n2l_pkg::RV_XLEN'(n2l_pkg::N2L_VGA_GLYPH_WIDTH)  << n2l_pkg::N2L_VGA_GEOMETRY_GLYPH_WIDTH_LSB) |
        (n2l_pkg::RV_XLEN'(n2l_pkg::N2L_VGA_GLYPH_HEIGHT) << n2l_pkg::N2L_VGA_GEOMETRY_GLYPH_HEIGHT_LSB);

    //----------------------------------------------------------
    // Bus port arbitration: core first, host when the core is idle
    //----------------------------------------------------------

    logic                       core_access_Q103H;
    logic                       host_access;
    n2l_pkg::t_mem_word_req      sel_req;
    logic                       sel_advance;
    logic [1:0]                 sel_sub;
    logic [1:0]                 sub_Q104H;
    logic                       ctrl_write;
    logic                       text_write;
    logic                       font_write;
    logic                       text_read;
    logic                       font_read;
    logic                       reg_read;
    logic [n2l_pkg::RV_XLEN-1:0] reg_word_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0] reg_word_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0] text_rd_word;
    logic [n2l_pkg::RV_XLEN-1:0] font_rd_word;
    // Named nets for the instance connections (no package-scoped part-select
    // in a port expression: Quartus would create an implicit 1-bit net)
    logic [n2l_pkg::N2L_VGA_WORD_IDX_W-1:0] ram_word_idx;
    logic                       scanout_enable;

    assign core_access_Q103H = req_Q103H.rd_en || req_Q103H.wr_en;
    assign host_access       = (host_req.rd_en || host_req.wr_en) && !core_access_Q103H;
    assign sel_req           = core_access_Q103H ? req_Q103H : host_req;
    // The core's word lands and its Q104H word advances only under ready; a
    // host access completes in its own cycle
    assign sel_advance       = core_access_Q103H ? ready_Q103H : host_access;
    assign sel_sub           = sel_req.word_idx[SUB_LSB +: 2];
    assign ram_word_idx      = sel_req.word_idx[n2l_pkg::N2L_VGA_WORD_IDX_W-1:0];

    assign ctrl_write = sel_advance && sel_req.wr_en && (sel_sub == SUB_CTRL);
    assign text_write = sel_advance && sel_req.wr_en && (sel_sub == SUB_TEXT);
    assign font_write = sel_advance && sel_req.wr_en && (sel_sub == SUB_FONT);
    assign reg_read   = sel_advance && sel_req.rd_en && (sel_sub == SUB_CTRL);
    assign text_read  = sel_advance && sel_req.rd_en && (sel_sub == SUB_TEXT);
    assign font_read  = sel_advance && sel_req.rd_en && (sel_sub == SUB_FONT);

    //----------------------------------------------------------
    // Control registers
    //----------------------------------------------------------

    logic [n2l_pkg::RV_XLEN-1:0] ctrl;
    logic [n2l_pkg::RV_XLEN-1:0] next_ctrl;
    logic [n2l_pkg::RV_XLEN-1:0] color;
    logic [n2l_pkg::RV_XLEN-1:0] next_color;
    n2l_pkg::t_vga_status        pix_status;
    (* ASYNC_REG = "TRUE" *) n2l_pkg::t_vga_status status_meta_Q1H;
    (* ASYNC_REG = "TRUE" *) n2l_pkg::t_vga_status status_sync_Q2H;

    // Lane-merged writes under the write masks; the read-only words ignore writes
    assign next_ctrl  = (ctrl_write && (sel_req.word_idx[SUB_LSB-1:0] == CTRL_WORD[SUB_LSB-1:0])) ?
                        (n2l_pkg::mmio_merge_word(ctrl, sel_req.wr_word, sel_req.lane_wr_en) &
                         n2l_pkg::N2L_VGA_CTRL_WR_MASK) : ctrl;
    assign next_color = (ctrl_write && (sel_req.word_idx[SUB_LSB-1:0] == COLOR_WORD[SUB_LSB-1:0])) ?
                        (n2l_pkg::mmio_merge_word(color, sel_req.wr_word, sel_req.lane_wr_en) &
                         n2l_pkg::N2L_VGA_COLOR_WR_MASK) : color;

    // Register read word (unmapped words of the control sub-window read zero)
    always_comb begin
        reg_word_Q103H = '0;
        if (sel_req.word_idx[SUB_LSB-1:0] == CTRL_WORD[SUB_LSB-1:0])          reg_word_Q103H = ctrl;
        else if (sel_req.word_idx[SUB_LSB-1:0] == COLOR_WORD[SUB_LSB-1:0])    reg_word_Q103H = color;
        else if (sel_req.word_idx[SUB_LSB-1:0] == STATUS_WORD[SUB_LSB-1:0])   reg_word_Q103H = n2l_pkg::RV_XLEN'(status_sync_Q2H) & n2l_pkg::N2L_VGA_STATUS_RD_MASK;
        else if (sel_req.word_idx[SUB_LSB-1:0] == GEOMETRY_WORD[SUB_LSB-1:0]) reg_word_Q103H = GEOMETRY_VALUE;
    end

    assign scanout_enable = ctrl[n2l_pkg::N2L_VGA_CTRL_ENABLE_BIT];

    `N2A_DFF_RST_VAL(ctrl, next_ctrl, clk, rst, n2l_pkg::N2L_VGA_CTRL_RESET)
    `N2A_DFF_RST_VAL(color, next_color, clk, rst, n2l_pkg::N2L_VGA_COLOR_RESET)
    // Q103H -> Q104H: the register word and the sub-window that answers
    `N2A_DFF_RST_EN(reg_word_Q104H, reg_word_Q103H, clk, reg_read, rst, '0)
    logic sub_Q104H_update_enable;
    assign sub_Q104H_update_enable = sel_advance && sel_req.rd_en;
    `N2A_DFF_RST_EN(sub_Q104H, sel_sub, clk, sub_Q104H_update_enable, rst, SUB_CTRL)

    // Raster status levels into the bus domain (two flops, levels only)
    // CDC: two-stage synchronizer of the pixel-domain
    // level signals visible/hblank/vblank (MAS_vga.md "CDC").
    `N2A_DFF_RST(status_meta_Q1H, pix_status, clk, rst)
    `N2A_DFF_RST(status_sync_Q2H, status_meta_Q1H, clk, rst)

    // Response word: the sub-window that was read answers
    assign rd_word_Q104H = (sub_Q104H == SUB_CTRL) ? reg_word_Q104H :
                           (sub_Q104H == SUB_TEXT) ? text_rd_word :
                           (sub_Q104H == SUB_FONT) ? font_rd_word : '0;
    assign host_rd_word  = rd_word_Q104H;

    //----------------------------------------------------------
    // Character and font RAM (dual-clock byte lanes)
    //----------------------------------------------------------

    logic [n2l_pkg::N2L_VGA_BYTE_IDX_W-1:0] text_byte_addr;
    logic [n2l_pkg::N2L_VGA_BYTE_IDX_W-1:0] font_byte_addr;
    logic [7:0] text_char_code;
    logic [7:0] font_row;

    n2l_vga_ram u_n2l_vga_ram_text (
        .clk           (clk),
        .rst           (rst),
        .wr_en         (text_write),
        .word_idx      (ram_word_idx),
        .lane_wr_en    (sel_req.lane_wr_en),
        .wr_word       (sel_req.wr_word),
        .rd_en         (text_read),
        .rd_word       (text_rd_word),
        .pix_clk       (pix_clk),
        .pix_byte_addr (text_byte_addr),
        .pix_byte      (text_char_code)
    );

    n2l_vga_ram u_n2l_vga_ram_font (
        .clk           (clk),
        .rst           (rst),
        .wr_en         (font_write),
        .word_idx      (ram_word_idx),
        .lane_wr_en    (sel_req.lane_wr_en),
        .wr_word       (sel_req.wr_word),
        .rd_en         (font_read),
        .rd_word       (font_rd_word),
        .pix_clk       (pix_clk),
        .pix_byte_addr (font_byte_addr),
        .pix_byte      (font_row)
    );

    //----------------------------------------------------------
    // Pixel domain: reset synchronizer, raster timing, glyph engine
    //----------------------------------------------------------

    (* ASYNC_REG = "TRUE" *) logic pix_rst_meta_Q1H;
    (* ASYNC_REG = "TRUE" *) logic pix_rst_sync_Q2H;
    logic       pix_rst;
    logic [9:0] pixel_x;
    logic [9:0] pixel_y;
    logic       raw_hsync;
    logic       raw_vsync;
    n2l_pkg::t_vga_status raw_status;

    // CDC: the bus-domain reset level sampled into the
    // pixel domain through two flops (asserted by the bus domain for many
    // cycles, released synchronously here; MAS_vga.md "CDC").
    `N2A_DFF(pix_rst_meta_Q1H, rst, pix_clk)
    `N2A_DFF(pix_rst_sync_Q2H, pix_rst_meta_Q1H, pix_clk)
    assign pix_rst = pix_rst_sync_Q2H;
    assign pixel_reset_ack = pix_rst;

    generate
        if (SCANOUT_ENABLE) begin : gen_scanout
            n2l_vga_sync_gen u_n2l_vga_sync_gen (
                .pix_clk  (pix_clk),
                .pix_rst  (pix_rst),
                .pixel_x  (pixel_x),
                .pixel_y  (pixel_y),
                .hsync    (raw_hsync),
                .vsync    (raw_vsync),
                .status   (raw_status)
            );

            n2l_vga_engine u_n2l_vga_engine (
                .pix_clk        (pix_clk),
                .pix_rst        (pix_rst),
                .pixel_x        (pixel_x),
                .pixel_y        (pixel_y),
                .hsync_in       (raw_hsync),
                .vsync_in       (raw_vsync),
                .status_in      (raw_status),
                .text_char_code (text_char_code),
                .font_row       (font_row),
                .enable         (scanout_enable),
                .text_color     (color[7:0]),
                .text_byte_addr (text_byte_addr),
                .font_byte_addr (font_byte_addr),
                .hsync          (vga_hsync),
                .vsync          (vga_vsync),
                .red            (vga_r),
                .green          (vga_g),
                .blue           (vga_b),
                .status         (pix_status)
            );
        end else begin : gen_no_scanout
            assign pixel_x        = '0;
            assign pixel_y        = '0;
            assign raw_hsync      = 1'b1;
            assign raw_vsync      = 1'b1;
            assign raw_status     = '0;
            assign text_byte_addr = '0;
            assign font_byte_addr = '0;
            assign vga_hsync      = 1'b1;
            assign vga_vsync      = 1'b1;
            assign vga_r          = '0;
            assign vga_g          = '0;
            assign vga_b          = '0;
            assign pix_status     = '0;
        end
    endgenerate

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    // n2l_bus must arbitrate before asserting a host request; a collision
    // here would discard that host access and expose a stale held word.
    `N2A_ASSERT_ERROR_NEVER(n2l_vga_host_core_collision, clk, rst,
                       core_access_Q103H && (host_req.rd_en || host_req.wr_en))
    // A window-local index never leaves the 16 KiB window
    `N2A_ASSERT_ERROR(n2l_vga_word_idx_in_window, clk, rst,
                 (core_access_Q103H || host_access) |->
                     (sel_req.word_idx[n2l_pkg::RV_ADDR_W-1:SUB_LSB+2] == '0))
    `N2A_ASSERT_ERROR_KNOWN(n2l_vga_bus_controls_known, clk, rst,
                       {req_Q103H.rd_en, req_Q103H.wr_en, host_req.rd_en, host_req.wr_en})
    `N2A_ASSERT_ERROR(n2l_vga_ctrl_masked, clk, rst, (ctrl & ~n2l_pkg::N2L_VGA_CTRL_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(n2l_vga_color_masked, clk, rst, (color & ~n2l_pkg::N2L_VGA_COLOR_WR_MASK) == '0)

endmodule
