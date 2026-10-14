// Direct IHP dual-clock 1R1W mapping. No write buffering or CDC protocol.
// A writes on write_clk_i, B samples on read_clk_i; bank selection is captured
// on that same read edge. Overlapping same-word read data is unspecified.
// The official ideal model preserves storage on a read/write overlap, but its
// deterministic sampled value is not a silicon collision guarantee. The IHP
// datasheet says no conflict handling; physical overlap characterization is
// a qualification prerequisite, documented in common memory HAS.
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
  localparam int unsigned REQUIRED_ADDR_WIDTH =
      (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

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

  localparam int unsigned BANKS = (DEPTH < 1024) ? 1 : ((DEPTH + 1023) / 1024);
  localparam int unsigned BANK_WIDTH = (BANKS < 2) ? 1 : $clog2(BANKS);
  localparam int unsigned SLICES = (IMPLEMENTATION_DATA_WIDTH + 15) / 16;
  localparam int unsigned PADDED_WIDTH = 16 * SLICES;
  logic [BANK_WIDTH-1:0] write_bank, read_bank, read_bank_q;
  logic [PADDED_WIDTH-1:0] padded_write_data;
  logic [PADDED_WIDTH-1:0] bank_read_data [0:BANKS-1];
  assign write_bank = BANK_WIDTH'(write_address >> 10);
  assign read_bank = BANK_WIDTH'(read_address >> 10);
  assign padded_write_data = PADDED_WIDTH'(write_data_i);
  `N2A_DFF(read_bank_q, read_bank, read_clk_i)
  assign read_data_o = IMPLEMENTATION_DATA_WIDTH'(bank_read_data[read_bank_q]);

  for (genvar bank = 0; bank < BANKS; bank++) begin : g_bank
    logic write_select, read_select;
    assign write_select = write_enable_i && (write_bank == BANK_WIDTH'(bank));
    assign read_select = read_bank == BANK_WIDTH'(bank);
    for (genvar slice = 0; slice < SLICES; slice++) begin : g_slice
      logic [15:0] unused_write_read_data;
      `N2A_UNUSED_BITS(unused_a_output, unused_write_read_data)
      RM_IHPSG13_2P_1024x16_c2_bm_bist u_sram (
        .A_CLK(write_clk_i), .A_MEN(write_select), .A_WEN(1'b1), .A_REN(1'b0),
        .A_ADDR(10'(write_address)),
        .A_DIN(padded_write_data[16*slice +: 16]), .A_DLY(1'b1),
        .A_DOUT(unused_write_read_data), .A_BM(16'hffff),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0),
        .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(10'b0),
        .A_BIST_DIN(16'b0), .A_BIST_BM(16'b0),
        .B_CLK(read_clk_i), .B_MEN(read_select), .B_WEN(1'b0), .B_REN(1'b1),
        .B_ADDR(10'(read_address)), .B_DIN(16'b0), .B_DLY(1'b1),
        .B_DOUT(bank_read_data[bank][16*slice +: 16]), .B_BM(16'b0),
        .B_BIST_CLK(1'b0), .B_BIST_EN(1'b0), .B_BIST_MEN(1'b0),
        .B_BIST_WEN(1'b0), .B_BIST_REN(1'b0), .B_BIST_ADDR(10'b0),
        .B_BIST_DIN(16'b0), .B_BIST_BM(16'b0)
      );
    end
  end
endmodule
