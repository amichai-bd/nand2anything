`include "src/common/rtl/macros.vh"

module n2d_framebuffer_vga (
  input  logic        clk_i,
  input  logic        reset_i,

  input  logic        framebuffer_request_valid_i,
  output logic        framebuffer_request_ready_o,
  input  logic        framebuffer_request_write_i,
  input  logic [15:0] framebuffer_request_address_i,
  input  logic [31:0] framebuffer_request_write_data_i,
  input  logic [3:0]  framebuffer_request_write_strobe_i,
  output logic        framebuffer_response_valid_o,
  output logic [31:0] framebuffer_response_read_data_o,

  input  logic        palette_request_valid_i,
  output logic        palette_request_ready_o,
  input  logic        palette_request_write_i,
  input  logic [7:0]  palette_request_index_i,
  // Upper write-data bits are architecturally ignored because palette entries
  // expose a 32-bit aperture but store RGB444 in bits 11:0.
  /* verilator lint_off UNUSEDSIGNAL */
  input  logic [31:0] palette_request_write_data_i,
  /* verilator lint_on UNUSEDSIGNAL */
  input  logic [3:0]  palette_request_write_strobe_i,
  output logic        palette_response_valid_o,
  output logic [31:0] palette_response_read_data_o,
  input  logic        palette_commit_i,
  output logic        palette_commit_pending_o,
  output logic        active_palette_bank_o,

  output logic [9:0]  pixel_x_o,
  output logic [9:0]  pixel_y_o,
  output logic        visible_o,
  output logic [3:0]  vga_red_o,
  output logic [3:0]  vga_green_o,
  output logic [3:0]  vga_blue_o,
  output logic        vga_hsync_o,
  output logic        vga_vsync_o,
  output logic        frame_start_o,
  output logic        frame_end_o,
  output logic [31:0] frame_sequence_o
);
  localparam int unsigned ACTIVE_PIXEL_COUNT = 320 * 200;
  localparam int unsigned TOP_BORDER_LINES = 40;
  localparam int unsigned BOTTOM_IMAGE_LINE = TOP_BORDER_LINES + (200 * 2);

  logic [7:0] cpu_bank_q [0:3], scan_bank_q [0:3];
  typedef struct packed {
    logic       response_valid;
    logic [1:0] offset;
    logic [3:0] lane_valid;
    logic [1:0] scan_bank_select;
    logic       scan_fetch;
    logic [7:0] scan_index_hold;
  } cpu_t;
  localparam cpu_t CPU_RESET = '{response_valid: 1'b0, offset: '0, lane_valid: '0,
                                 scan_bank_select: '0, scan_fetch: 1'b0, scan_index_hold: '0};
  cpu_t cpu_q, cpu_d;
  logic [11:0] palette [0:1][0:255];

  logic [9:0] timing_x;
  logic [9:0] timing_y;
  logic       timing_visible;
  logic       timing_hsync;
  logic       timing_vsync;
  logic       timing_frame_start;
  logic       timing_frame_end;
  logic       timing_line_start;
  logic       timing_line_end;

  logic [15:0] scan_address;
  logic [8:0]  source_x;
  logic [7:0]  source_y;
  logic [7:0]  scan_index_q;
  logic        scan_fetch_active;

  // Two-stage pixel pipeline: timing/event delays plus the palette lookup.
  typedef struct packed {
    logic [9:0]  x_q, x_qq;
    logic [9:0]  y_q, y_qq;
    logic        visible_q, visible_qq;
    logic        hsync_q, hsync_qq;
    logic        vsync_q, vsync_qq;
    logic        frame_start_q, frame_start_qq;
    logic        frame_end_q, frame_end_qq;
    logic [11:0] scan_rgb;
  } pipe_t;
  localparam pipe_t PIPE_RESET = '{
    x_q: '0, x_qq: '0, y_q: '0, y_qq: '0, visible_q: 1'b0, visible_qq: 1'b0,
    hsync_q: 1'b1, hsync_qq: 1'b1, vsync_q: 1'b1, vsync_qq: 1'b1,
    frame_start_q: 1'b0, frame_start_qq: 1'b0, frame_end_q: 1'b0,
    frame_end_qq: 1'b0, scan_rgb: '0};
  pipe_t pipe_q, pipe_d;
  // Palette aperture response, active bank and deferred commit flag.
  typedef struct packed {
    logic        response_valid;
    logic [31:0] response_read_data;
    logic        active_bank;
    logic        commit_pending;
  } pal_t;
  localparam pal_t PAL_RESET = '{response_valid: 1'b0, response_read_data: '0,
                                 active_bank: 1'b0, commit_pending: 1'b0};
  pal_t pal_q, pal_d;
  logic [31:0] frame_sequence_q;

  assign framebuffer_request_ready_o = 1'b1;
  assign palette_request_ready_o = 1'b1;
  assign frame_sequence_o = frame_sequence_q;

  n2a_vga_timing u_timing (
    .clk_i(clk_i),
    .reset_i(reset_i),
    .pixel_x_o(timing_x),
    .pixel_y_o(timing_y),
    .visible_o(timing_visible),
    .hsync_o(timing_hsync),
    .vsync_o(timing_vsync),
    .line_start_o(timing_line_start),
    .line_end_o(timing_line_end),
    .frame_start_o(timing_frame_start),
    .frame_end_o(timing_frame_end)
  );

  always_comb begin
    scan_fetch_active = timing_visible &&
        (timing_y >= 10'(TOP_BORDER_LINES)) &&
        (timing_y < 10'(BOTTOM_IMAGE_LINE)) &&
        !timing_x[0];
    source_x = timing_x[9:1];
    source_y = 8'((timing_y - 10'd40) >> 1);
    scan_address = (16'(source_y) * 16'd320) + 16'(source_x);
  end

  // Four interleaved byte banks provide arbitrary unaligned four-byte
  // accesses using exactly one read/write port per bank. The scan port reads
  // the same row from all four banks and selects one byte after the edge.
  genvar bank;
  generate
  for (bank = 0; bank < 4; bank = bank + 1) begin : g_framebuffer
    // Two copies of each bank preserve software OLD_DATA while giving the
    // software and scan read ports independent, predictable RAM ports: the
    // software copy reads at its write address (single port), the scan copy
    // reads at the raster address (simple dual port).
    logic [1:0] lane_index;
    assign lane_index = 2'(bank) - framebuffer_request_address_i[1:0];
    logic [16:0] byte_address;
    assign byte_address = {1'b0, framebuffer_request_address_i} +
                               {15'b0, lane_index};
    logic write_enable;
    assign write_enable = !reset_i && framebuffer_request_valid_i &&
        framebuffer_request_write_i && framebuffer_request_write_strobe_i[lane_index] &&
        byte_address < 17'(ACTIVE_PIXEL_COUNT);
    logic [7:0] write_byte;
    assign write_byte = framebuffer_request_write_data_i[lane_index * 8 +: 8];
    // Unconditional reads keep both ports on the same physical clock,
    // including OLD_DATA on a software read/write collision. Response
    // validity masks cycles without a CPU request.
    n2a_sync_ram #(.DATA_WIDTH(8), .DEPTH(16384)) u_cpu_ram (
      .clk_i(clk_i),
      .write_enable_i(write_enable),
      .address_i(byte_address[15:2]),
      .write_data_i(write_byte),
      .read_data_o(cpu_bank_q[bank])
    );
    // Each source address lasts two pixel clocks; border data is masked by
    // the timing pipeline. No independently enabled RAM read clock is needed.
    n2a_sdp_ram #(.DATA_WIDTH(8), .DEPTH(16384)) u_scan_ram (
      .clk_i(clk_i),
      .write_enable_i(write_enable),
      .write_address_i(byte_address[15:2]),
      .write_data_i(write_byte),
      .read_address_i(scan_address[15:2]),
      .read_data_o(scan_bank_q[bank])
    );
  end
  endgenerate

  // Software port bookkeeping: response pulse, unaligned lane rotation and
  // the held even-column scan index.
  always_comb begin
    cpu_d = cpu_q;
    cpu_d.response_valid = framebuffer_request_valid_i;
    if (framebuffer_request_valid_i) begin
      cpu_d.offset = framebuffer_request_address_i[1:0];
      for (int lane = 0; lane < 4; lane++)
        cpu_d.lane_valid[lane] = ({1'b0, framebuffer_request_address_i} + 17'(lane)) <
            17'(ACTIVE_PIXEL_COUNT);
    end
    cpu_d.scan_fetch = scan_fetch_active;
    if (scan_fetch_active) cpu_d.scan_bank_select = scan_address[1:0];
    // Retain the selected even-column fetch for the second pixel. Physical
    // RAM reads remain unconditional; a coincident CPU write cannot change
    // the second member of the pair through the following RAM read.
    if (cpu_q.scan_fetch) cpu_d.scan_index_hold = scan_index_q;
  end

  `N2A_DFF_RST_VAL(cpu_q, cpu_d, clk_i, reset_i, CPU_RESET)
  assign framebuffer_response_valid_o = cpu_q.response_valid;

  always_comb begin
    for (int lane = 0; lane < 4; lane++)
      framebuffer_response_read_data_o[lane * 8 +: 8] =
          cpu_q.lane_valid[lane] ? cpu_bank_q[2'(cpu_q.offset + 2'(lane))] : 8'b0;
    scan_index_q = cpu_q.scan_fetch ? scan_bank_q[cpu_q.scan_bank_select] : cpu_q.scan_index_hold;
  end

  // The inactive palette is software-visible. Both banks reset black; the
  // framebuffer intentionally has no reset so it remains inferable as RAM.
  // The palette is a flop array: the next image is the current one with at
  // most one entry's byte lanes replaced, and reset clears both banks.
  always_comb begin
    pal_d = pal_q;
    pal_d.response_valid = palette_request_valid_i;
    if (palette_request_valid_i) begin
      pal_d.response_read_data = {
        20'b0, palette[~pal_q.active_bank][palette_request_index_i]
      };
    end

    if (timing_line_start && (timing_y == 10'd480) &&
        (pal_q.commit_pending || palette_commit_i)) begin
      pal_d.active_bank = ~pal_q.active_bank;
      pal_d.commit_pending = 1'b0;
    end else if (palette_commit_i) begin
      pal_d.commit_pending = 1'b1;
    end
  end

  `N2A_DFF_RST_VAL(pal_q, pal_d, clk_i, reset_i, PAL_RESET)
  // Actual resettable palette storage belongs to each bank. The outer
  // palette array is a read-only view for variable-bank CPU and pixel reads.
  genvar palette_bank, entry;
  generate
  for (palette_bank = 0; palette_bank < 2; palette_bank = palette_bank + 1) begin : g_palette
    logic [11:0] entries_q [0:255];
    logic [11:0] entries_d [0:255];
    for (entry = 0; entry < 256; entry = entry + 1) begin : g_read_view
      assign palette[palette_bank][entry] = entries_q[entry];
    end
    always_comb begin
      entries_d = entries_q;
      if (palette_request_valid_i && palette_request_write_i &&
          (|palette_request_write_strobe_i) &&
          (~pal_q.active_bank == 1'(palette_bank))) begin
        if (palette_request_write_strobe_i[0]) begin
          entries_d[palette_request_index_i][7:0] = palette_request_write_data_i[7:0];
        end
        if (palette_request_write_strobe_i[1]) begin
          entries_d[palette_request_index_i][11:8] = palette_request_write_data_i[11:8];
        end
      end
    end
    `N2A_DFF_ARRAY_RST_RANGE(entries_q, entries_d, clk_i, reset_i, 0, 255)
  end
  endgenerate
  assign palette_response_valid_o = pal_q.response_valid;
  assign palette_response_read_data_o = pal_q.response_read_data;
  assign palette_commit_pending_o = pal_q.commit_pending;
  assign active_palette_bank_o = pal_q.active_bank;

  // Synchronous framebuffer read plus synchronous palette lookup form a fixed
  // two-clock pixel pipeline. Timing and event signals take the same delay.
  always_comb begin
    pipe_d.x_q = timing_x;
    pipe_d.x_qq = pipe_q.x_q;
    pipe_d.y_q = timing_y;
    pipe_d.y_qq = pipe_q.y_q;
    pipe_d.visible_q = timing_visible;
    pipe_d.visible_qq = pipe_q.visible_q;
    pipe_d.hsync_q = timing_hsync;
    pipe_d.hsync_qq = pipe_q.hsync_q;
    pipe_d.vsync_q = timing_vsync;
    pipe_d.vsync_qq = pipe_q.vsync_q;
    pipe_d.frame_start_q = timing_frame_start;
    pipe_d.frame_start_qq = pipe_q.frame_start_q;
    pipe_d.frame_end_q = timing_frame_end;
    pipe_d.frame_end_qq = pipe_q.frame_end_q;
    pipe_d.scan_rgb = palette[pal_q.active_bank][scan_index_q];
  end

  `N2A_DFF_RST_VAL(pipe_q, pipe_d, clk_i, reset_i, PIPE_RESET)

  // Consume the common line-end event as a local contract check. This keeps
  // scanout coupled to the shared timing definition rather than re-deriving it.
  `N2A_ASSERT_CLOCKED_FATAL_WHEN_UNGUARDED(clk_i, reset_i, timing_frame_end, timing_line_end,
      "n2d framebuffer frame end must coincide with line end")

  logic [31:0] frame_sequence_next;
  logic frame_sequence_enable;
  assign frame_sequence_next = frame_sequence_q + 1'b1;
  assign frame_sequence_enable = pipe_q.frame_start_q;
  `N2A_DFF_RST_EN(frame_sequence_q, frame_sequence_next, clk_i, frame_sequence_enable, reset_i, '0)

  always_comb begin
    pixel_x_o = pipe_q.x_qq;
    pixel_y_o = pipe_q.y_qq;
    visible_o = pipe_q.visible_qq;
    vga_hsync_o = pipe_q.hsync_qq;
    vga_vsync_o = pipe_q.vsync_qq;
    frame_start_o = pipe_q.frame_start_qq;
    frame_end_o = pipe_q.frame_end_qq;
    vga_red_o = '0;
    vga_green_o = '0;
    vga_blue_o = '0;
    if (pipe_q.visible_qq &&
        (pipe_q.y_qq >= 10'(TOP_BORDER_LINES)) &&
        (pipe_q.y_qq < 10'(BOTTOM_IMAGE_LINE))) begin
      vga_red_o = pipe_q.scan_rgb[11:8];
      vga_green_o = pipe_q.scan_rgb[7:4];
      vga_blue_o = pipe_q.scan_rgb[3:0];
    end
  end
endmodule
