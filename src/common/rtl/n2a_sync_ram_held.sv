// Common one-clock RAM with an enabled read and a held output: a thin,
// backend-neutral composition over the `n2a_sync_ram` contract.
//
// read_enable_i high at an edge: read_data_o shows the word at address_i
// after that edge (one-edge latency, same as n2a_sync_ram). read_enable_i
// low: read_data_o holds its last enabled result while the address and any
// writes change. Writes proceed regardless of read_enable_i, and a same-edge
// same-address enabled read plus write returns the OLD word (the inner
// contract's read-first collision). This is the proven Linux display-RAM
// qualifier: the RAM reads every edge; a one-cycle-delayed read qualifier
// selects the fresh word or a captured copy, so no cycle is added and the
// hold is a register, not a live read. Cost per instance: DATA_WIDTH + 1
// flops in fabric, no extra RAM.
//
// There is one file for both backends: the inner n2a_sync_ram takes its
// portable or Intel backend from the source list, exactly as every other
// consumer does. The owning contract is
// wiki/src/common/memory/SHARED_CONTRACTS.md.
`include "src/common/rtl/macros.vh"

module n2a_sync_ram_held #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH)
) (
  input  logic                                             clk_i,
  input  logic                                             write_enable_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  address_i,
  input  logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  write_data_i,
  input  logic                                             read_enable_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  read_data_o
);
  localparam int unsigned IMPLEMENTATION_DATA_WIDTH =
      (DATA_WIDTH < 1) ? 1 : DATA_WIDTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH =
      (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

  logic [IMPLEMENTATION_DATA_WIDTH-1:0] raw_read_data;
  logic [IMPLEMENTATION_DATA_WIDTH-1:0] held_read_data;
  logic                                 read_enable_q;

  // The wrapper names its own diagnostics so a consumer sees which contract
  // rejected the geometry; the inner RAM repeats the same checks.
  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH >= 1,
      "n2a_sync_ram_held DATA_WIDTH must be at least 1")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2a_sync_ram_held DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_sync_ram_held ADDR_WIDTH must equal $clog2(DEPTH)")

  // The storage reads every edge; the qualifier below decides what is shown.
  n2a_sync_ram #(
    .DATA_WIDTH(DATA_WIDTH),
    .DEPTH(DEPTH),
    .ADDR_WIDTH(ADDR_WIDTH)
  ) u_ram (
    .clk_i(clk_i),
    .write_enable_i(write_enable_i),
    .address_i(address_i),
    .write_data_i(write_data_i),
    .read_data_o(raw_read_data)
  );

  // read_enable_q marks "the raw word after this edge is a fresh enabled
  // read". While it is high the fresh word is shown and also captured, so
  // the capture always holds the last enabled result once the qualifier
  // drops. There is no reset: the output is unspecified until the first
  // enabled read has completed an edge, exactly like n2a_sync_ram.
  `N2A_DFF(read_enable_q, read_enable_i, clk_i)
  `N2A_DFF_EN(held_read_data, raw_read_data, clk_i, read_enable_q)

  assign read_data_o = read_enable_q ? raw_read_data : held_read_data;
endmodule
