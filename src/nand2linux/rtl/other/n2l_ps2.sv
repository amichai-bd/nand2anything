`include "src/common/rtl/macros.vh"

// Register selection is local, not an address decoder or PLIC assignment.
module n2l_ps2 #(
  parameter int unsigned CLOCK_HZ = 25000000
) (
  input logic clk_i, reset_i, ps2_clk_i, ps2_data_i,
  input logic request_valid_i, request_write_i,
  input logic [1:0] request_register_i,
  input logic [31:0] request_data_i,
  input logic [3:0] request_strobe_i,
  output logic request_ready_o,
  output logic response_valid_o, response_error_o,
  output logic [31:0] response_data_o,
  input logic response_ready_i,
  output logic data_pending_o,
  // JTAG scancode injection: a byte enters the FIFO exactly like a
  // received one (no parity/frame flags); refused while a real byte lands this
  // cycle, while the control register is written, or while the FIFO is full.
  input logic inject_valid_i,
  input logic [7:0] inject_byte_i,
  output logic inject_ready_o
);
  typedef struct packed {
    logic enable;
    logic [2:0] rd, wr;
    logic [3:0] count;
    logic overflow, parity, frame, error_seen, activity;
    logic response_valid, response_error;
    logic [31:0] response_data;
  } state_t;
  state_t q, d;
  localparam state_t RESET = '0;
  logic [9:0] entries [0:7];
  logic [7:0] rx_byte;
  logic rx_valid, rx_parity, rx_frame, rx_timeout, rx_activity;
  logic accept, control, pop, push, space, write_entry;
  logic [9:0] entry_data;
  logic [31:0] read_data;
  logic access_error;
  assign request_ready_o = !reset_i && (!q.response_valid || response_ready_i);
  assign accept = request_valid_i && request_ready_o;
  // Full-word writes only at this isolated interface; integration must reconcile lanes.
  assign control = accept && request_write_i && request_register_i == 2'd2 &&
      request_strobe_i == 4'hf && request_data_i[31:3] == '0;
  assign pop = accept && !request_write_i && request_register_i == 2'd0 && q.count != 0;
  assign space = q.count < 4'd8 || pop;
  logic inject_take;
  assign inject_take = inject_valid_i && !reset_i && !rx_valid && !control && space;
  assign inject_ready_o = inject_take;
  assign push = (rx_valid || inject_take) && !control && space;
  assign write_entry = push;
  assign entry_data = rx_valid ? {rx_frame, rx_parity, rx_byte} : {2'b00, inject_byte_i};
  assign data_pending_o = !reset_i && q.enable && q.count != 0;
  assign response_valid_o = q.response_valid;
  assign response_error_o = q.response_error;
  assign response_data_o = q.response_data;
  n2a_ps2_rx #(.CLOCK_HZ(CLOCK_HZ)) u_receiver (
    .clk_i(clk_i), .reset_i(reset_i), .enable_i(q.enable), .abort_i(control),
    .ps2_clk_i(ps2_clk_i), .ps2_data_i(ps2_data_i), .byte_valid_o(rx_valid),
    .byte_o(rx_byte), .parity_error_o(rx_parity), .frame_error_o(rx_frame),
    .timeout_o(rx_timeout), .activity_o(rx_activity));
  always_comb begin
    read_data = '0;
    access_error = 1'b0;
    case (request_register_i)
      2'd0: begin
        access_error = request_write_i;
        if (q.count != 0) read_data[9:0] = entries[q.rd];
      end
      2'd1: begin
        access_error = request_write_i;
        read_data[0] = q.count != 0;
        read_data[1] = q.count == 0;
        read_data[2] = q.count == 4'd8;
        read_data[6:3] = q.count;
        read_data[11:7] = {q.activity, q.error_seen, q.frame, q.parity, q.overflow};
      end
      2'd2: begin
        read_data[0] = q.enable;
        access_error = request_write_i &&
            (request_strobe_i != 4'hf || request_data_i[31:3] != '0);
      end
      default: access_error = 1'b1;
    endcase
    d = q;
    if (accept) begin
      d.response_valid = 1'b1;
      d.response_data = read_data;
      d.response_error = access_error;
    end else if (response_ready_i) d.response_valid = 1'b0;
    if (rx_activity) d.activity = 1'b1;
    if (rx_parity) d.parity = 1'b1;
    if (rx_frame) d.frame = 1'b1;
    if (rx_timeout || rx_parity || rx_frame) d.error_seen = 1'b1;
    if (rx_valid && !space) begin
      d.overflow = 1'b1;
      d.error_seen = 1'b1;
    end
    if (push) d.wr = q.wr + 1'b1;
    if (pop) d.rd = q.rd + 1'b1;
    case ({push, pop})
      2'b10: d.count = q.count + 1'b1;
      2'b01: d.count = q.count - 1'b1;
      default: d.count = q.count;
    endcase
    if (control) begin
      d.enable = request_data_i[0];
      if (request_data_i[1]) begin
        d.rd = '0;
        d.wr = '0;
        d.count = '0;
      end
      if (request_data_i[2]) begin
        d.overflow = 1'b0;
        d.parity = 1'b0;
        d.frame = 1'b0;
        d.error_seen = 1'b0;
        d.activity = 1'b0;
      end
    end
  end
  `N2A_DFF_ARST_VAL(q, d, clk_i, reset_i, RESET)
  logic [2:0] fifo_write_pointer;
  assign fifo_write_pointer = q.wr;
  `N2A_MEM_WRITE_ARST_GATED(entries, clk_i, reset_i, write_entry, fifo_write_pointer, entry_data)
  `N2A_ASSERT_CLOCKED_ARST_FATAL_UNGUARDED(clk_i, reset_i,
      q.count <= 4'd8, "PS2 FIFO overflowed its storage")
endmodule
