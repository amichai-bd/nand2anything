// IHP read-first single-port composition over the rising-edge SDP backend.
// This does not use the write-through 1P macro. See common memory HAS.
/* verilator lint_off DECLFILENAME */
`include "src/common/rtl/macros.vh"
module n2a_sync_ram #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH)
) (
  input  logic                                             clk_i,
  input  logic                                             write_enable_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  address_i,
  input  logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  write_data_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  read_data_o
);
  localparam int unsigned REQUIRED_ADDR_WIDTH = (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO = (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);
  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH >= 1,
      "n2a_sync_ram DATA_WIDTH must be at least 1")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2a_sync_ram DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_sync_ram ADDR_WIDTH must equal $clog2(DEPTH)")

  // Sharing the two logical addresses preserves same-port OLD_DATA. Source
  // lists select this file together with n2a_sdp_ram_ihp_edge.sv, never another
  // backend of either contract. Both wrappers validate geometry.
  n2a_sdp_ram #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH), .ADDR_WIDTH(ADDR_WIDTH)) u_ram (
    .clk_i(clk_i), .write_enable_i(write_enable_i),
    .write_address_i(address_i), .write_data_i(write_data_i),
    .read_address_i(address_i), .read_data_o(read_data_o)
  );
endmodule
