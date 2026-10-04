// Public-pin composition of the endpoint, physical receiver and existing FIFO.
module n2l_jtag_keyboard_fixture #(
  parameter int unsigned CLOCK_HZ = 25000000
) (
  input logic clk_i, reset_i, ps2_clk_i, ps2_data_i, tck_i,
  input logic [1:0] ir_i,
  input logic capture_i, shift_i, update_i, update_ir_i, tdi_i,
  output logic tdo_o,
  input logic request_valid_i, request_write_i,
  input logic [1:0] request_register_i,
  input logic [31:0] request_data_i,
  input logic [3:0] request_strobe_i,
  output logic request_ready_o,
  output logic response_valid_o, response_error_o,
  output logic [31:0] response_data_o,
  input logic response_ready_i,
  output logic data_pending_o,
  output logic inject_valid_o, inject_ready_o,
  output logic [7:0] inject_byte_o
);
  n2a_jtag_keyboard u_endpoint (
    .clk_i(clk_i), .reset_i(reset_i), .tck_i(tck_i), .ir_i(ir_i),
    .capture_i(capture_i), .shift_i(shift_i), .update_i(update_i),
    .update_ir_i(update_ir_i), .tdi_i(tdi_i), .tdo_o(tdo_o),
    .inject_valid_o(inject_valid_o), .inject_byte_o(inject_byte_o), .inject_ready_i(inject_ready_o));
  n2l_ps2 #(.CLOCK_HZ(CLOCK_HZ)) u_ps2 (
    .clk_i(clk_i), .reset_i(reset_i), .ps2_clk_i(ps2_clk_i), .ps2_data_i(ps2_data_i),
    .request_valid_i(request_valid_i), .request_write_i(request_write_i),
    .request_register_i(request_register_i), .request_data_i(request_data_i),
    .request_strobe_i(request_strobe_i), .request_ready_o(request_ready_o),
    .response_valid_o(response_valid_o), .response_error_o(response_error_o),
    .response_data_o(response_data_o), .response_ready_i(response_ready_i),
    .data_pending_o(data_pending_o), .inject_valid_i(inject_valid_o),
    .inject_byte_i(inject_byte_o), .inject_ready_o(inject_ready_o));
endmodule
