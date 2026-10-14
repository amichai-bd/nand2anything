// IHP SG13G2 backend of the common write-through single-port RAM contract
// owned by wiki/src/common/memory/HAS.md. It banks
// RM_IHPSG13_1P_4096x16_c3_bm_bist macros by the high address bits. The
// macro's native same-edge read-and-write operation is Write-Through, which
// is exactly this contract; the vendor read-first gap is why the read-first
// n2a_sync_ram has no IHP backend.
//
// Supported geometry: DATA_WIDTH 16 with DEPTH a power of two of at least
// 4096 (one word per macro row, the bit mask all ones), or DATA_WIDTH 8 with
// DEPTH a power of two of at least 8192 (two words per macro row: address
// bit 0 picks the byte lane, the bit mask writes only that lane, and the
// registered lane selects it from the read word; the macro's write-through
// output carries the written byte on its lane). Anything else fails at
// elaboration. Per the macro datasheet A_DLY is tied 1 and BIST is off.
//
// This file and n2a_sync_ram_wt.sv define the same module name. Only an IHP
// ASIC source list selects this file; a simulation target lists it only
// together with the DV macro model. The selection boundary needs one module name in differently
// named files, so the filename lint is waived for this file only.
/* verilator lint_off DECLFILENAME */
`include "src/common/rtl/macros.vh"

module n2a_sync_ram_wt #(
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
  localparam int unsigned MACRO_DEPTH = 4096;
  localparam int unsigned MACRO_ADDR_WIDTH = 12;
  localparam int unsigned MACRO_DATA_WIDTH = 16;
  // Words per macro row: two bytes, or one 16-bit word.
  localparam int unsigned LANES = (DATA_WIDTH == 8) ? 2 : 1;
  localparam int unsigned LANE_WIDTH = (LANES < 2) ? 1 : $clog2(LANES);
  localparam int unsigned WORD_WIDTH = MACRO_DATA_WIDTH / LANES;
  localparam int unsigned MIN_DEPTH = MACRO_DEPTH * LANES;
  localparam int unsigned IMPLEMENTATION_DEPTH =
      (DEPTH < MIN_DEPTH) ? MIN_DEPTH : DEPTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH = $clog2(IMPLEMENTATION_DEPTH);
  localparam int unsigned BANKS = IMPLEMENTATION_DEPTH / MIN_DEPTH;
  localparam int unsigned BANK_WIDTH = (BANKS < 2) ? 1 : $clog2(BANKS);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

  `N2A_ASSERT_PARAM(g_invalid_data_width, (DATA_WIDTH == MACRO_DATA_WIDTH) || (DATA_WIDTH == 8),
      "n2a_sync_ram_wt IHP backend supports DATA_WIDTH 16 or 8 only")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO && DEPTH >= MIN_DEPTH,
      "n2a_sync_ram_wt IHP backend DEPTH must be a power of two of at least 4096 (16-bit) or 8192 (8-bit)")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_sync_ram_wt ADDR_WIDTH must equal $clog2(DEPTH)")

  logic [REQUIRED_ADDR_WIDTH-1:0]   implementation_address;
  logic [MACRO_ADDR_WIDTH-1:0]      macro_address;
  logic [MACRO_DATA_WIDTH-1:0]      macro_write_data;
  logic [MACRO_DATA_WIDTH-1:0]      bank_read_data [0:BANKS-1];
  logic [MACRO_DATA_WIDTH-1:0]      macro_mask;
  logic [MACRO_DATA_WIDTH-1:0]      selected_word;
  logic [BANKS-1:0]                 bank_select;
  // Row address bits start above the lane bit.
  localparam int unsigned ROW_LSB = (LANES < 2) ? 0 : LANE_WIDTH;

  assign implementation_address = REQUIRED_ADDR_WIDTH'(address_i);
  assign macro_address = implementation_address[ROW_LSB +: MACRO_ADDR_WIDTH];

  if (LANES == 1) begin : g_word
    assign macro_write_data = MACRO_DATA_WIDTH'(write_data_i);
    assign macro_mask = {MACRO_DATA_WIDTH{1'b1}};
    assign read_data_o = DATA_WIDTH'(selected_word);
  end else begin : g_lanes
    // The byte is written on both lanes; the mask stores only its own. The
    // lane of the read is registered on the same edge to select it.
    logic lane, lane_q;
    assign lane = implementation_address[0];
    assign macro_write_data = {LANES{WORD_WIDTH'(write_data_i)}};
    assign macro_mask = lane ? {{WORD_WIDTH{1'b1}}, {WORD_WIDTH{1'b0}}}
                             : {{WORD_WIDTH{1'b0}}, {WORD_WIDTH{1'b1}}};
    `N2A_DFF(lane_q, lane, clk_i)
    assign read_data_o = DATA_WIDTH'(lane_q ? selected_word[MACRO_DATA_WIDTH-1:WORD_WIDTH]
                                            : selected_word[WORD_WIDTH-1:0]);
  end

  if (BANKS == 1) begin : g_one_bank
    assign bank_select = 1'b1;
    assign selected_word = bank_read_data[0];
  end else begin : g_banks
    logic [BANK_WIDTH-1:0] bank;
    logic [BANK_WIDTH-1:0] bank_q;
    assign bank = implementation_address[REQUIRED_ADDR_WIDTH-1:ROW_LSB + MACRO_ADDR_WIDTH];
    always_comb begin
      bank_select = '0;
      bank_select[bank] = 1'b1;
    end
    // The macro output is the one-edge registered read; the bank of that
    // read is registered on the same edge to select it.
    `N2A_DFF(bank_q, bank, clk_i)
    assign selected_word = bank_read_data[bank_q];
  end

  // Only the addressed bank is enabled; the others hold their outputs. With
  // A_REN=1 on a write edge the macro performs Write-Through.
  for (genvar index = 0; index < BANKS; index++) begin : g_bank
    RM_IHPSG13_1P_4096x16_c3_bm_bist u_sram (
      .A_CLK      (clk_i),
      .A_MEN      (bank_select[index]),
      .A_WEN      (write_enable_i),
      .A_REN      (1'b1),
      .A_ADDR     (macro_address),
      .A_DIN      (macro_write_data),
      .A_DLY      (1'b1),
      .A_DOUT     (bank_read_data[index]),
      .A_BM       (macro_mask),
      .A_BIST_CLK (1'b0),
      .A_BIST_EN  (1'b0),
      .A_BIST_MEN (1'b0),
      .A_BIST_WEN (1'b0),
      .A_BIST_REN (1'b0),
      .A_BIST_ADDR({MACRO_ADDR_WIDTH{1'b0}}),
      .A_BIST_DIN ({MACRO_DATA_WIDTH{1'b0}}),
      .A_BIST_BM  ({MACRO_DATA_WIDTH{1'b0}})
    );
  end
endmodule
