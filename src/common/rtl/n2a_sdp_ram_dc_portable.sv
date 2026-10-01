// Portable backend of the common independent-clock simple-dual-port RAM
// contract (collision-undefined class).
//
// One write port on write_clk_i, one registered read port on read_clk_i.
// A read edge that overlaps a write to the same word returns an unspecified
// value for that read only; storage is never corrupted and a later
// non-overlapping read returns the written word. No ordering, handshake or
// clock-domain crossing is provided; the consumer owns any ownership
// protocol. The owning contract is
// wiki/src/common/memory/SHARED_CONTRACTS.md.
//
// This file and n2a_sdp_ram_dc_intel.sv define the same module name. A build
// selects exactly one of them: Verilator targets list this file; a Quartus
// project lists the Intel file. Product RTL instantiates `n2a_sdp_ram_dc`
// and never selects a backend itself.
// The selection boundary needs one module name in two differently named
// files, so the filename lint is waived for this file only.
/* verilator lint_off DECLFILENAME */
`include "src/common/rtl/macros.vh"

module n2a_sdp_ram_dc #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH)
) (
  input  logic                                             write_clk_i,
  input  logic                                             write_enable_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  write_address_i,
  input  logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  write_data_i,
  input  logic                                             read_clk_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  read_address_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  read_data_o
);
  localparam int unsigned IMPLEMENTATION_DATA_WIDTH =
      (DATA_WIDTH < 1) ? 1 : DATA_WIDTH;
  localparam int unsigned IMPLEMENTATION_DEPTH = (DEPTH < 2) ? 2 : DEPTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH =
      (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

  logic [IMPLEMENTATION_DATA_WIDTH-1:0] memory [0:IMPLEMENTATION_DEPTH-1];
  logic [REQUIRED_ADDR_WIDTH-1:0] write_address;
  logic [REQUIRED_ADDR_WIDTH-1:0] read_address;

  // Explicit sizes keep an invalid ADDR_WIDTH probe lint-clean until its
  // elaboration diagnostic fires. Both are no-ops for supported values.
  assign write_address = REQUIRED_ADDR_WIDTH'(write_address_i);
  assign read_address = REQUIRED_ADDR_WIDTH'(read_address_i);

  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH >= 1,
      "n2a_sdp_ram_dc DATA_WIDTH must be at least 1")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2a_sdp_ram_dc DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_sdp_ram_dc ADDR_WIDTH must equal $clog2(DEPTH)")

  // One port process per clock on one array: the shape Quartus infers as a
  // dual-clock simple-dual-port block RAM. A simulator resolves an
  // overlapping same-word access in some deterministic order; that value is
  // an artifact, not a contract, and no test may assert it.
  `N2A_MEM_WRITE(memory, write_clk_i, write_enable_i, write_address, write_data_i)
  `N2A_MEM_READ(read_data_o, memory, read_clk_i, read_address)
endmodule
