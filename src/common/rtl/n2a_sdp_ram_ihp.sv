// IHP SG13G2 backend of the common same-clock simple-dual-port RAM contract
// owned by wiki/src/common/memory/HAS.md (n2a_sdp_ram, n2a_sdp_ram_enabled).
// It banks RM_IHPSG13_2P_1024x16_c2_bm_bist macros, whose datasheet promises
// no conflict handling between the ports, and still meets the read-first
// contract exactly by separating the ports in time:
//
//   - port A writes on the rising edge of clk_i (A_REN=0);
//   - port B reads on the FALLING edge of clk_i, half a cycle after the
//     previous write landed and half a cycle before the next one;
//   - the bank output is captured into read_data_o on the next rising edge.
//
// So the word captured at rising edge N is the word at read_address_i after
// every write before edge N and before the write of edge N (read-first,
// complete old word on a same-address collision), with one-edge latency. The
// two ports never touch the array in the same half cycle. The read address
// must settle within half a clock period and the macro clock-to-output plus
// the bank mux must fit the other half; static timing checks both.
//
// Supported geometry: DATA_WIDTH 16 and DEPTH a power of two of at least
// 1024; anything else fails at elaboration. A_DLY/B_DLY are tied 1, masks
// all ones and BIST off, per the macro datasheet.
//
// This file and n2a_sdp_ram_portable.sv / n2a_sdp_ram_intel.sv define the
// same module names. Only an IHP ASIC source list selects this file; a
// simulation target lists it only together with the DV macro model. The
// selection boundary needs one module name in differently named files, so
// the filename lint is waived for this file only.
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
  localparam int unsigned MACRO_DEPTH = 1024;
  localparam int unsigned MACRO_ADDR_WIDTH = 10;
  localparam int unsigned MACRO_DATA_WIDTH = 16;
  localparam int unsigned IMPLEMENTATION_DEPTH =
      (DEPTH < MACRO_DEPTH) ? MACRO_DEPTH : DEPTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH = $clog2(IMPLEMENTATION_DEPTH);
  localparam int unsigned BANKS = IMPLEMENTATION_DEPTH / MACRO_DEPTH;
  localparam int unsigned BANK_WIDTH = (BANKS < 2) ? 1 : $clog2(BANKS);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH == MACRO_DATA_WIDTH,
      "n2a_sdp_ram IHP backend supports DATA_WIDTH 16 only")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO && DEPTH >= MACRO_DEPTH,
      "n2a_sdp_ram IHP backend DEPTH must be a power of two of at least 1024")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_sdp_ram ADDR_WIDTH must equal $clog2(DEPTH)")

  logic                             read_clock;
  logic [REQUIRED_ADDR_WIDTH-1:0]   write_address;
  logic [REQUIRED_ADDR_WIDTH-1:0]   read_address;
  logic [MACRO_DATA_WIDTH-1:0]      macro_write_data;
  logic [MACRO_DATA_WIDTH-1:0]      bank_read_data [0:BANKS-1];
  logic [BANKS-1:0]                 write_select;
  logic [BANKS-1:0]                 read_select;
  logic [MACRO_DATA_WIDTH-1:0]      selected_read_data;

  // Port B's clock is the inverted system clock: its rising edge is the
  // system clock's falling edge.
  assign read_clock = !clk_i;
  assign write_address = REQUIRED_ADDR_WIDTH'(write_address_i);
  assign read_address = REQUIRED_ADDR_WIDTH'(read_address_i);
  assign macro_write_data = MACRO_DATA_WIDTH'(write_data_i);

  if (BANKS == 1) begin : g_one_bank
    assign write_select = 1'b1;
    assign read_select = 1'b1;
    assign selected_read_data = bank_read_data[0];
  end else begin : g_banks
    logic [BANK_WIDTH-1:0] write_bank;
    logic [BANK_WIDTH-1:0] read_bank;
    assign write_bank = write_address[REQUIRED_ADDR_WIDTH-1:MACRO_ADDR_WIDTH];
    assign read_bank = read_address[REQUIRED_ADDR_WIDTH-1:MACRO_ADDR_WIDTH];
    always_comb begin
      write_select = '0;
      write_select[write_bank] = 1'b1;
      read_select = '0;
      read_select[read_bank] = 1'b1;
    end
    // read_address_i is held for the whole cycle, so the bank read at the
    // falling edge is still the one it selects at the next rising edge.
    assign selected_read_data = bank_read_data[read_bank];
  end

  // The captured word is the registered read; a disabled read keeps it.
  `N2A_DFF_EN(read_data_o, DATA_WIDTH'(selected_read_data), clk_i, read_enable_i)

  for (genvar index = 0; index < BANKS; index++) begin : g_bank
    // Port A never reads (A_REN=0), so its output holds and is unused.
    logic [MACRO_DATA_WIDTH-1:0] write_port_read_data;
    `N2A_UNUSED_BITS(unused_write_port_read_data, write_port_read_data)
    RM_IHPSG13_2P_1024x16_c2_bm_bist u_sram (
      .A_CLK      (clk_i),
      .A_MEN      (write_select[index]),
      .A_WEN      (write_enable_i),
      .A_REN      (1'b0),
      .A_ADDR     (write_address[MACRO_ADDR_WIDTH-1:0]),
      .A_DIN      (macro_write_data),
      .A_DLY      (1'b1),
      .A_DOUT     (write_port_read_data),
      .A_BM       ({MACRO_DATA_WIDTH{1'b1}}),
      .A_BIST_CLK (1'b0),
      .A_BIST_EN  (1'b0),
      .A_BIST_MEN (1'b0),
      .A_BIST_WEN (1'b0),
      .A_BIST_REN (1'b0),
      .A_BIST_ADDR({MACRO_ADDR_WIDTH{1'b0}}),
      .A_BIST_DIN ({MACRO_DATA_WIDTH{1'b0}}),
      .A_BIST_BM  ({MACRO_DATA_WIDTH{1'b0}}),
      .B_CLK      (read_clock),
      .B_MEN      (read_select[index]),
      .B_WEN      (1'b0),
      .B_REN      (1'b1),
      .B_ADDR     (read_address[MACRO_ADDR_WIDTH-1:0]),
      .B_DIN      ({MACRO_DATA_WIDTH{1'b0}}),
      .B_DLY      (1'b1),
      .B_DOUT     (bank_read_data[index]),
      .B_BM       ({MACRO_DATA_WIDTH{1'b0}}),
      .B_BIST_CLK (1'b0),
      .B_BIST_EN  (1'b0),
      .B_BIST_MEN (1'b0),
      .B_BIST_WEN (1'b0),
      .B_BIST_REN (1'b0),
      .B_BIST_ADDR({MACRO_ADDR_WIDTH{1'b0}}),
      .B_BIST_DIN ({MACRO_DATA_WIDTH{1'b0}}),
      .B_BIST_BM  ({MACRO_DATA_WIDTH{1'b0}})
    );
  end
endmodule

// The always-enabled contract, as in every SDP backend.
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
