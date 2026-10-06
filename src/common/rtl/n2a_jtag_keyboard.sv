`include "src/common/rtl/macros.vh"

// One held command/response mailbox between a host on Virtual JTAG and the
// consumer's PS/2 byte stream (wiki/src/common/jtag/HAS.md). The endpoint
// holds no byte FIFO: the consumer accepts each offered byte or refuses it.
module n2a_jtag_keyboard (
  input logic clk_i, reset_i, tck_i,
  input logic [1:0] ir_i,
  input logic capture_i, shift_i, update_i, update_ir_i, tdi_i,
  output logic tdo_o,
  output logic inject_valid_o,
  output logic [7:0] inject_byte_o,
  input logic inject_ready_i
);
  localparam logic [63:0] RESET_RESPONSE = 64'h5a00_0000_0000_0000;
  logic sys_reset, scan_reset;
  n2a_reset_sync u_sys_reset (.clk_i(clk_i), .async_reset_i(reset_i), .reset_o(sys_reset));
  n2a_reset_sync u_scan_reset (.clk_i(tck_i), .async_reset_i(reset_i), .reset_o(scan_reset));

  typedef struct packed {
    logic [63:0] shift_data, command, response;
    logic [6:0] bits_shifted;
    logic [1:0] instruction;
    logic scan_open, request, busy, error_seen, bypass;
  } scan_t;
  scan_t scan_q, scan_d;
  localparam scan_t SCAN_RESET = '{response: RESET_RESPONSE, default: '0};
  logic ack_sync, req_sync, ack_q;
  logic [63:0] response_q;
  n2a_cdc_bit_sync u_req (.clk_i(clk_i), .reset_i(sys_reset),
    .async_i(scan_q.request), .sync_o(req_sync));
  n2a_cdc_bit_sync u_ack (.clk_i(tck_i), .reset_i(scan_reset),
    .async_i(ack_q), .sync_o(ack_sync));

  always_comb begin
    scan_d = scan_q;
    if (scan_q.busy && ack_sync == scan_q.request) begin
      // Response is held throughout acknowledgement synchronization.
      scan_d.response = response_q;
      scan_d.busy = 1'b0;
    end
    if (update_ir_i || ir_i != scan_q.instruction) begin
      scan_d.instruction = ir_i;
      scan_d.scan_open = 1'b0;
      scan_d.bits_shifted = '0;
    end else if (capture_i) begin
      scan_d.shift_data = scan_q.response;
      scan_d.shift_data[55] = scan_q.busy;
      scan_d.shift_data[54] = scan_q.error_seen;
      scan_d.bits_shifted = '0;
      scan_d.scan_open = ir_i == 2'd1 || ir_i == 2'd2;
      scan_d.bypass = 1'b0;
    end else if (shift_i) begin
      scan_d.bypass = tdi_i;
      if (scan_q.scan_open) begin
        scan_d.shift_data = {tdi_i, scan_q.shift_data[63:1]};
        if (scan_q.bits_shifted < 7'd65)
          scan_d.bits_shifted = scan_q.bits_shifted + 1'b1;
      end
    end else if (update_i) begin
      scan_d.scan_open = 1'b0;
      if (ir_i == 2'd1) begin
        // The Intel hub delivers TDI to the node late and pads the scan with
        // extra Shift-DR cycles (seven on the DE2-115), so the command is the
        // last 64 bits shifted in and a scan may exceed 64 Shift-DR cycles.
        if (!scan_q.scan_open || scan_q.bits_shifted < 7'd64 || scan_q.busy) begin
          scan_d.error_seen = 1'b1;
        end else if (!scan_q.error_seen) begin
          scan_d.command = scan_q.shift_data;
          scan_d.request = !scan_q.request;
          scan_d.busy = 1'b1;
        end
      end
    end
  end
  `N2A_DFF_ARST_VAL(scan_q, scan_d, tck_i, scan_reset, SCAN_RESET)
  assign tdo_o = (ir_i == 2'd1 || ir_i == 2'd2) ? scan_q.shift_data[0] : scan_q.bypass;

  typedef enum logic [2:0] {IDLE, DECODE, OFFER, ACCOUNT, FINISH} phase_t;
  typedef struct packed {
    phase_t phase;
    logic [63:0] command, last_command, response;
    logic ack, have_last, fault, valid, take;
    logic [7:0] expected_seq, byte_data;
    logic [2:0] accepted, code;
    logic [31:0] total;
  } system_t;
  system_t q, d;
  localparam system_t SYSTEM_RESET = '{phase: IDLE, response: RESET_RESPONSE, default: '0};
  logic [63:0] completion;
  logic [7:0] command_seq;
  assign command_seq = q.command[47:40];
  assign completion = {8'h5a, 2'b00, q.code, q.accepted, 8'h00, command_seq, q.total};
  assign ack_q = q.ack;
  assign response_q = q.response;
  // Register both byte/valid before FIFO arbitration and acceptance afterward.
  // Only the actual FIFO write edge counts, never staging a pending byte.
  assign inject_valid_o = q.valid && !sys_reset && !reset_i;
  assign inject_byte_o = q.byte_data;

  always_comb begin
    d = q;
    d.valid = 1'b0;
    case (q.phase)
      IDLE: if (req_sync != q.ack) begin
        d.command = scan_q.command;
        d.accepted = '0;
        d.phase = DECODE;
      end
      DECODE: begin
        if (q.fault) begin
          // Preserve the first protocol failure until a system reset.
          d.ack = req_sync;
          d.phase = IDLE;
        end else if (q.command[63:56] != 8'ha3 || q.command[55:48] < 8'd1 ||
            q.command[55:48] > 8'd4 || q.command[39:32] != 0) begin
          d.code = 3'd3;
          d.fault = 1'b1;
          d.phase = FINISH;
        end else if (q.have_last && q.command == q.last_command) begin
          d.ack = req_sync;
          d.phase = IDLE;
        end else if (command_seq != q.expected_seq) begin
          d.code = 3'd4;
          d.fault = 1'b1;
          d.phase = FINISH;
        end else begin
          d.expected_seq = q.expected_seq + 1'b1;
          d.code = 3'd1;
          d.byte_data = q.command[7:0];
          d.valid = 1'b1;
          d.phase = OFFER;
        end
      end
      OFFER: begin
        d.take = inject_ready_i;
        d.phase = ACCOUNT;
      end
      ACCOUNT: begin
        if (!q.take) begin
          d.code = 3'd2;
          d.phase = FINISH;
        end else begin
          d.accepted = q.accepted + 1'b1;
          d.total = q.total + 1'b1;
          if ({5'b0, d.accepted} == q.command[55:48]) d.phase = FINISH;
          else begin
            d.byte_data = q.command[8*int'(d.accepted) +: 8];
            d.valid = 1'b1;
            d.phase = OFFER;
          end
        end
      end
      FINISH: begin
        d.response = completion;
        d.ack = req_sync;
        if (q.code == 3'd1 || q.code == 3'd2) begin
          d.last_command = q.command;
          d.have_last = 1'b1;
        end
        d.phase = IDLE;
      end
      default: d.phase = IDLE;
    endcase
  end
  `N2A_DFF_ARST_VAL(q, d, clk_i, sys_reset, SYSTEM_RESET)
  `N2A_ASSERT_CLOCKED_ARST_FATAL(clk_i, sys_reset, q.accepted <= 3'd4, "Prefix exceeded batch limit")
  `N2A_ASSERT_CLOCKED_ARST_FATAL(clk_i, sys_reset, !q.valid || q.phase == OFFER, "Byte outside offer phase")
endmodule
