// Exact same-clock true-dual-port composition from collision-free IHP SDP.
// Each logical writer owns a data bank, replicated once per reader (4 copies).
// A one-bit-per-word last-writer table selects the pre-edge owner's data for
// each reader. Both table reads are read-first, so same/mixed-port collisions
// preserve the old word. Two writes to one word remain forbidden. No reset.
// Cost: 4x data macro capacity plus DEPTH owner bits mapped to ordinary logic.
// This deliberately trades area for the existing contract; no architecture,
// capacity, latency or clock change. See wiki/src/common/memory/HAS.md.
/* verilator lint_off DECLFILENAME */
`include "src/common/rtl/macros.vh"

module n2a_tdp_ram #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH)
) (
  input  logic                                             clk_i,
  input  logic                                             a_write_enable_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  a_address_i,
  input  logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  a_write_data_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  a_read_data_o,
  input  logic                                             b_write_enable_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  b_address_i,
  input  logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  b_write_data_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  b_read_data_o
);
  localparam int unsigned IMPLEMENTATION_DATA_WIDTH =
      (DATA_WIDTH < 1) ? 1 : DATA_WIDTH;
  localparam int unsigned IMPLEMENTATION_DEPTH = (DEPTH < 2) ? 2 : DEPTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH =
      (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

  logic owner [0:IMPLEMENTATION_DEPTH-1];
  logic a_owner_q, b_owner_q;
  logic [REQUIRED_ADDR_WIDTH-1:0] a_address;
  logic [REQUIRED_ADDR_WIDTH-1:0] b_address;

  // Explicit sizes keep an invalid ADDR_WIDTH probe lint-clean until its
  // elaboration diagnostic fires. Both are no-ops for supported values.
  assign a_address = REQUIRED_ADDR_WIDTH'(a_address_i);
  assign b_address = REQUIRED_ADDR_WIDTH'(b_address_i);

  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH >= 1,
      "n2a_tdp_ram DATA_WIDTH must be at least 1")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2a_tdp_ram DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_tdp_ram ADDR_WIDTH must equal $clog2(DEPTH)")

  logic [IMPLEMENTATION_DATA_WIDTH-1:0] a_from_a, a_from_b, b_from_a, b_from_b;

  `N2A_MEM_READ(a_owner_q, owner, clk_i, a_address)
  `N2A_MEM_READ(b_owner_q, owner, clk_i, b_address)
  `N2A_MEM_WRITE(owner, clk_i, a_write_enable_i, a_address, 1'b0)
  `N2A_MEM_WRITE(owner, clk_i, b_write_enable_i, b_address, 1'b1)
  `N2A_ASSERT_NO_RESET(tdp_no_double_write, clk_i,
      !(a_write_enable_i && b_write_enable_i && (a_address == b_address)))

  n2a_sdp_ram #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH), .ADDR_WIDTH(ADDR_WIDTH)) u_a_for_a (
    .clk_i(clk_i), .write_enable_i(a_write_enable_i),
    .write_address_i(a_address_i), .write_data_i(a_write_data_i),
    .read_address_i(a_address_i), .read_data_o(a_from_a)
  );
  n2a_sdp_ram #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH), .ADDR_WIDTH(ADDR_WIDTH)) u_a_for_b (
    .clk_i(clk_i), .write_enable_i(a_write_enable_i),
    .write_address_i(a_address_i), .write_data_i(a_write_data_i),
    .read_address_i(b_address_i), .read_data_o(b_from_a)
  );
  n2a_sdp_ram #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH), .ADDR_WIDTH(ADDR_WIDTH)) u_b_for_a (
    .clk_i(clk_i), .write_enable_i(b_write_enable_i),
    .write_address_i(b_address_i), .write_data_i(b_write_data_i),
    .read_address_i(a_address_i), .read_data_o(a_from_b)
  );
  n2a_sdp_ram #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH), .ADDR_WIDTH(ADDR_WIDTH)) u_b_for_b (
    .clk_i(clk_i), .write_enable_i(b_write_enable_i),
    .write_address_i(b_address_i), .write_data_i(b_write_data_i),
    .read_address_i(b_address_i), .read_data_o(b_from_b)
  );
  assign a_read_data_o = a_owner_q ? a_from_b : a_from_a;
  assign b_read_data_o = b_owner_q ? b_from_b : b_from_a;
endmodule
