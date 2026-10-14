// Rising-edge-only IHP implementation of the common read-first SDP contracts.
// Uses the separately installed, provenance-pinned 1024x16 two-port macro;
// no PDK implementation is vendored here. See wiki/src/common/memory/HAS.md.
// Logical writes are buffered for one edge, with a collision bypass and read
// suppression. This preserves the public sampling edge, latency and hold;
// neither a faster clock nor an early/half-cycle address assumption is used.
// Startup is unspecified. There is deliberately no reset or initialization:
// consumers cannot reset away an accepted write still waiting to commit.
/* verilator lint_off DECLFILENAME */
`include "src/common/rtl/macros.vh"

module n2a_sdp_ram_enabled #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH)
) (
  input  logic                                             clk_i,
  input  logic                                             read_enable_i,
  input  logic                                             write_enable_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  write_address_i,
  input  logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  write_data_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  read_address_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  read_data_o
);
  localparam int unsigned IMPLEMENTATION_DATA_WIDTH =
      (DATA_WIDTH < 1) ? 1 : DATA_WIDTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH = (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam int unsigned BANKS = (DEPTH < 1024) ? 1 : ((DEPTH + 1023) / 1024);
  localparam int unsigned BANK_WIDTH = (BANKS < 2) ? 1 : $clog2(BANKS);
  localparam int unsigned SLICES = (IMPLEMENTATION_DATA_WIDTH + 15) / 16;
  localparam int unsigned PADDED_WIDTH = 16 * SLICES;
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH >= 1,
      "n2a_sdp_ram DATA_WIDTH must be at least 1")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2a_sdp_ram DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_sdp_ram ADDR_WIDTH must equal $clog2(DEPTH)")

  logic pending_write_q;
  logic [REQUIRED_ADDR_WIDTH-1:0] pending_address_q, write_address, read_address;
  logic [IMPLEMENTATION_DATA_WIDTH-1:0] pending_data_q, bypass_data_q;
  logic [BANK_WIDTH-1:0] write_bank, read_bank, read_bank_q;
  logic collision, collision_q;
  logic [PADDED_WIDTH-1:0] padded_write_data;
  logic [PADDED_WIDTH-1:0] bank_read_data [0:BANKS-1];
  logic [IMPLEMENTATION_DATA_WIDTH-1:0] selected_read_data;

  assign write_address = REQUIRED_ADDR_WIDTH'(write_address_i);
  assign read_address = REQUIRED_ADDR_WIDTH'(read_address_i);
  assign write_bank = BANK_WIDTH'(pending_address_q >> 10);
  assign read_bank = BANK_WIDTH'(read_address >> 10);
  assign padded_write_data = PADDED_WIDTH'(pending_data_q);
  assign collision = pending_write_q && (pending_address_q == read_address);
  assign selected_read_data = IMPLEMENTATION_DATA_WIDTH'(bank_read_data[read_bank_q]);

  // The physical array trails logical storage by one write. A read of that
  // pending word takes its complete value from the buffer and disables the
  // macro read, avoiding every simultaneous same-address physical access.
  // The current write is captured only AFTER this edge's read is selected.
  `N2A_DFF(pending_write_q, write_enable_i, clk_i)
  `N2A_DFF(pending_address_q, write_address, clk_i)
  `N2A_DFF(pending_data_q, write_data_i, clk_i)
  `N2A_DFF_EN(read_bank_q, read_bank, clk_i, read_enable_i)
  `N2A_DFF_EN(collision_q, collision, clk_i, read_enable_i)
  `N2A_DFF_EN(bypass_data_q, pending_data_q, clk_i, read_enable_i)

  // Both the selected macro output and this selection state hold when the
  // read is disabled, even if a pending write changes the held address.
  assign read_data_o = collision_q ? bypass_data_q : selected_read_data;

  for (genvar bank = 0; bank < BANKS; bank++) begin : g_bank
    logic write_select, read_select;
    assign write_select = pending_write_q && (write_bank == BANK_WIDTH'(bank));
    assign read_select = read_enable_i && !collision && (read_bank == BANK_WIDTH'(bank));
    for (genvar slice = 0; slice < SLICES; slice++) begin : g_slice
      logic [15:0] unused_write_read_data;
      `N2A_UNUSED_BITS(unused_a_output, unused_write_read_data)
      RM_IHPSG13_2P_1024x16_c2_bm_bist u_sram (
        .A_CLK(clk_i), .A_MEN(write_select), .A_WEN(1'b1), .A_REN(1'b0),
        .A_ADDR(10'(pending_address_q)),
        .A_DIN(padded_write_data[16*slice +: 16]), .A_DLY(1'b1),
        .A_DOUT(unused_write_read_data), .A_BM(16'hffff),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0),
        .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(10'b0),
        .A_BIST_DIN(16'b0), .A_BIST_BM(16'b0),
        .B_CLK(clk_i), .B_MEN(read_select), .B_WEN(1'b0), .B_REN(1'b1),
        .B_ADDR(10'(read_address)), .B_DIN(16'b0), .B_DLY(1'b1),
        .B_DOUT(bank_read_data[bank][16*slice +: 16]), .B_BM(16'b0),
        .B_BIST_CLK(1'b0), .B_BIST_EN(1'b0), .B_BIST_MEN(1'b0),
        .B_BIST_WEN(1'b0), .B_BIST_REN(1'b0), .B_BIST_ADDR(10'b0),
        .B_BIST_DIN(16'b0), .B_BIST_BM(16'b0)
      );
    end
  end
endmodule

// Existing consumers retain the always-active one-edge read contract.
module n2a_sdp_ram #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH)
) (
  input logic clk_i,
  input logic write_enable_i,
  input logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0] write_address_i,
  input logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0] write_data_i,
  input logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0] read_address_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0] read_data_o
);
  n2a_sdp_ram_enabled #(
    .DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH), .ADDR_WIDTH(ADDR_WIDTH)
  ) u_enabled (
    .clk_i(clk_i), .read_enable_i(1'b1),
    .write_enable_i(write_enable_i), .write_address_i(write_address_i),
    .write_data_i(write_data_i), .read_address_i(read_address_i),
    .read_data_o(read_data_o)
  );
endmodule
