// Portable backend of the common synchronous ROM contract: one registered
// read port and contents fixed at power-up from a Verilog-hex word image.
//
// read_data_o shows the word at address_i one rising edge later, on every
// edge (no enable, no hold, no reset, no write port). Contents come from
// $readmemh: with INIT_PLUSARG_FORMAT empty (the default) the fixed
// INIT_FILE is loaded, which Quartus infers as an initialized memory; with a
// non-empty format such as "ROM_HEX=%s" a simulation loads the image named
// by that plusarg and a missing plusarg is fatal at time zero. Both are
// untyped string parameters so Quartus Standard sees packed constants (a
// SystemVerilog `string` parameter is an unsupported aggregate there). The
// image producer owns completeness: $readmemh semantics are unchanged, so a
// short image leaves the remaining words uninitialized in simulation.
// The owning contract is wiki/src/common/memory/SHARED_CONTRACTS.md.
//
// This file and n2a_rom_intel.sv define the same module name. A build
// selects exactly one of them: Verilator targets list this file; a Quartus
// project lists the Intel file. Product RTL instantiates `n2a_rom` and never
// selects a backend itself.
// The selection boundary needs one module name in two differently named
// files, so the filename lint is waived for this file only.
/* verilator lint_off DECLFILENAME */
`include "src/common/rtl/macros.vh"

module n2a_rom #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH),
  parameter INIT_FILE = "rom.hex",
  parameter INIT_PLUSARG_FORMAT = ""
) (
  input  logic                                             clk_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  address_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  read_data_o
);
  localparam int unsigned IMPLEMENTATION_DATA_WIDTH =
      (DATA_WIDTH < 1) ? 1 : DATA_WIDTH;
  localparam int unsigned IMPLEMENTATION_DEPTH = (DEPTH < 2) ? 2 : DEPTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH =
      (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);
  // A plusarg-selected image is a simulation-only choice made by the
  // instantiating configuration; the empty default means the fixed file.
  localparam bit PLUSARG_INIT = (INIT_PLUSARG_FORMAT != "");
  // Packed plusarg path capacity in bits (512 characters), the same bound
  // the Linux cached boot ROM used for its simulation image path.
  localparam int unsigned PLUSARG_PATH_BITS = 8 * 512;

  logic [IMPLEMENTATION_DATA_WIDTH-1:0] memory [0:IMPLEMENTATION_DEPTH-1];
  logic [REQUIRED_ADDR_WIDTH-1:0] read_address;

  // The explicit size keeps an invalid ADDR_WIDTH probe lint-clean until its
  // elaboration diagnostic fires. It is a no-op for supported values.
  assign read_address = REQUIRED_ADDR_WIDTH'(address_i);

  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH >= 1,
      "n2a_rom DATA_WIDTH must be at least 1")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2a_rom DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_rom ADDR_WIDTH must equal $clog2(DEPTH)")

  generate
    if (PLUSARG_INIT) begin : g_init_plusarg
      `N2A_MEM_INIT_PLUSARG(memory, INIT_PLUSARG_FORMAT, PLUSARG_PATH_BITS,
          "n2a_rom: the image plusarg named by INIT_PLUSARG_FORMAT is required")
    end else begin : g_init_file
      `N2A_MEM_INIT_FILE(memory, INIT_FILE)
    end
  endgenerate

  // One read port process on the initialized array: the shape Quartus
  // infers as a synchronous ROM.
  `N2A_MEM_READ(read_data_o, memory, clk_i, read_address)
endmodule
