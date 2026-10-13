`default_nettype none
`include "src/common/rtl/macros.vh"

// External cartridge backing: the cartridge backing port and the cartridge
// load port served by one off-chip cartridge bus (the ASIC chip top carries
// it through pads to an external ROM/RAM device). The bus uses the backing
// records unchanged: the chip presents one request and holds it until the
// device samples it with cart_ready_i high; exactly one response follows on
// a later edge. One request is outstanding at a time and the next one is
// presented after the edge that sampled the response. Both ports share the
// bus through the SDRAM backing's fixed-priority arbiter (the mapper first):
// the mapper's ready is the device's ready while nothing is outstanding; the
// load port's ready also excludes an edge on which the mapper presents a
// request. Each response is routed to the owner recorded at acceptance and
// is dropped while reset_i (the system reset) holds the outstanding flag
// clear. With a device that is always ready and answers on the next edge,
// the mapper sees exactly the on-chip backing's timing.
module n2m_cartridge_external (
  input  logic                                   clk_i,
  input  logic                                   reset_i,
  // Cartridge backing port (the mapper).
  input  n2m_cartridge_pkg::backing_request_t    request_i,
  output logic                                   ready_o,
  output n2m_cartridge_pkg::backing_response_t   response_o,
  // Load port (the loader and the simulation preload path).
  input  n2m_cartridge_pkg::backing_request_t    load_request_i,
  output logic                                   load_ready_o,
  output n2m_cartridge_pkg::backing_response_t   load_response_o,
  // Constant: the external device needs no initialization handshake.
  output logic                                   initialized_o,
  // Off-chip cartridge bus.
  output n2m_cartridge_pkg::backing_request_t    cart_request_o,
  input  logic                                   cart_ready_i,
  input  n2m_cartridge_pkg::backing_response_t   cart_response_i
);
  logic outstanding_q, outstanding_d, owner_load_q;
  logic accept, response_valid;

  // Arbitration: the mapper wins an edge on which both present a request.
  assign ready_o = !outstanding_q && cart_ready_i;
  assign load_ready_o = ready_o && !request_i.valid;
  always_comb begin
    cart_request_o = request_i.valid ? request_i : load_request_i;
    cart_request_o.valid = !outstanding_q && (request_i.valid || load_request_i.valid);
  end
  assign accept = cart_request_o.valid && cart_ready_i;
  assign initialized_o = 1'b1;

  // One outstanding request; its owner is recorded on the acceptance edge.
  assign response_valid = outstanding_q && cart_response_i.valid;
  assign outstanding_d = accept || (outstanding_q && !cart_response_i.valid);
  `N2A_DFF_RST(outstanding_q, outstanding_d, clk_i, reset_i)
  `N2A_DFF_RST_EN(owner_load_q, !request_i.valid, clk_i, accept, reset_i, 1'b0)

  always_comb begin
    response_o.valid = response_valid && !owner_load_q;
    response_o.read_data = cart_response_i.read_data;
    load_response_o.valid = response_valid && owner_load_q;
    load_response_o.read_data = cart_response_i.read_data;
  end

  `N2A_ASSERT(request_known, clk_i, reset_i,
      !request_i.valid || !$isunknown(request_i))
  `N2A_ASSERT(load_request_known, clk_i, reset_i,
      !load_request_i.valid || !$isunknown(load_request_i))
  `N2A_ASSERT_KNOWN(cart_ready_known, clk_i, reset_i, cart_ready_i)
  `N2A_ASSERT_KNOWN(cart_response_valid_known, clk_i, reset_i, cart_response_i.valid)
  // The device answers only an accepted request.
  `N2A_ASSERT(cart_response_requested, clk_i, reset_i,
      !cart_response_i.valid || outstanding_q)
  `N2A_ASSERT_NEVER(rom_write_rejected, clk_i, reset_i,
      request_i.valid && !request_i.ram && request_i.write)
endmodule
