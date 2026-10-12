`include "src/common/rtl/macros.vh"

// Physical receive algorithm adapted from n2d_ps2_keyboard; see wiki/src/common/ps2/HAS.md.
module n2a_ps2_rx #(
  parameter int unsigned CLOCK_HZ = 25000000,
  parameter int unsigned TIMEOUT_US = 200
) (
  input logic clk_i, reset_i, enable_i, abort_i,
  input logic ps2_clk_i, ps2_data_i,
  output logic byte_valid_o,
  output logic [7:0] byte_o,
  output logic parity_error_o, frame_error_o, timeout_o, activity_o
);
  import n2a_types_pkg::*;

  localparam longint unsigned TIMEOUT_CYCLES =
      (64'(CLOCK_HZ) * 64'(TIMEOUT_US) + 64'd999999) / 64'd1000000;
  localparam int unsigned TW = (TIMEOUT_CYCLES < 2) ? 1 : $clog2(TIMEOUT_CYCLES);
  logic clock_sync, data_sync, falling;
  // Frame state is one packaged record; the timeout counter's width follows
  // the parameters, so it is a register of its own beside it.
  ps2_rx_state_t q, d;
  logic [TW-1:0] elapsed_q, elapsed_d;
  localparam ps2_rx_state_t RESET = '{previous:1'b1, default:'0};
  n2a_cdc_bit_sync #(.RESET_VALUE(1'b1)) u_clock (
    .clk_i(clk_i), .reset_i(reset_i), .async_i(ps2_clk_i), .sync_o(clock_sync));
  n2a_cdc_bit_sync #(.RESET_VALUE(1'b1)) u_data (
    .clk_i(clk_i), .reset_i(reset_i), .async_i(ps2_data_i), .sync_o(data_sync));
  `N2A_ASSERT_PARAM(g_clock, CLOCK_HZ > 0 && TIMEOUT_CYCLES >= 2,
      "PS2 clock/timeout must provide at least two clocks")
  assign falling = q.previous && !clock_sync;
  assign activity_o = enable_i && !abort_i && falling && !reset_i;
  assign byte_o = q.data;
  // A complete malformed frame remains a byte with error tags; timeout has no byte.
  assign byte_valid_o = activity_o && q.active && q.index == 4'd9;
  assign parity_error_o = byte_valid_o && !(^{q.data, q.parity});
  assign frame_error_o = activity_o &&
      ((q.active && q.index == 4'd9 && !data_sync) || (!q.active && data_sync));
  assign timeout_o = enable_i && !abort_i && !reset_i && q.active &&
      !falling && elapsed_q == TW'(TIMEOUT_CYCLES - 1);
  always_comb begin
    d = q;
    elapsed_d = elapsed_q;
    d.previous = clock_sync;
    if (!enable_i || abort_i) begin
      d.active = 1'b0;
      d.index = '0;
      elapsed_d = '0;
    end else if (q.active) begin
      if (falling) begin
        elapsed_d = '0;
        if (q.index < 4'd8) begin
          d.data[q.index[2:0]] = data_sync;
          d.index = q.index + 1'b1;
        end else if (q.index == 4'd8) begin
          d.parity = data_sync;
          d.index = 4'd9;
        end else begin
          d.active = 1'b0;
          d.index = '0;
        end
      end else if (timeout_o) begin
        d.active = 1'b0;
        d.index = '0;
        elapsed_d = '0;
      end else elapsed_d = elapsed_q + 1'b1;
    end else if (falling && !data_sync) begin
      d.active = 1'b1;
      d.index = '0;
      elapsed_d = '0;
    end
  end
  `N2A_DFF_ARST_VAL(q, d, clk_i, reset_i, RESET)
  `N2A_DFF_ARST_VAL(elapsed_q, elapsed_d, clk_i, reset_i, '0)
endmodule
