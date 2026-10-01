// Intel MAX 10 M9K backend of the common synchronous ROM contract. It
// instantiates the vendor `altsyncram` primitive in ROM mode with an
// unregistered output (one-edge read latency) and its contents loaded from
// INIT_FILE, which a Quartus configuration sets to the staged Intel .mif
// holding word-for-word the same image the portable backend reads as
// Verilog hex. The staging tool proves that equivalence; this file only
// forwards the name.
//
// The geometry and image-selector parameters (DATA_WIDTH, DEPTH, ADDR_WIDTH,
// INIT_FILE, INIT_PLUSARG_FORMAT) are shared with the portable backend so a
// consumer instance elaborates under either source list; the image format
// behind INIT_FILE is backend-specific (Verilog hex there, Intel .mif here,
// hence the different default) and the two INTEL_* vendor facts exist only
// on this side, as in the other Intel backends. Plusargs do not exist on a
// board, so a non-empty INIT_PLUSARG_FORMAT is rejected at elaboration here
// instead of being silently ignored.
//
// This file and n2a_rom_portable.sv define the same module name. Only a
// Quartus source list selects this file; it never enters a Verilator
// product target. Verilator lint of the wiring uses the DV-only port stub in
// src/common/dv/memory/. The owning contract, parameter rationale and the
// Quartus fitter evidence obligation are in
// wiki/src/common/memory/SHARED_CONTRACTS.md.
// The selection boundary needs one module name in two differently named
// files, so the filename lint is waived for this file only.
/* verilator lint_off DECLFILENAME */
`include "src/common/rtl/macros.vh"

module n2a_rom #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH),
  parameter INIT_FILE = "rom.mif",
  parameter INIT_PLUSARG_FORMAT = "",
  // Vendor selection facts. The DE10-Lite consumers use the defaults; another
  // Intel board wrapper may override them without changing the contract.
  parameter INTEL_DEVICE_FAMILY = "MAX 10",
  parameter INTEL_RAM_BLOCK_TYPE = "M9K"
) (
  input  logic                                             clk_i,
  input  logic [((ADDR_WIDTH < 1) ? 1 : ADDR_WIDTH)-1:0]  address_i,
  output logic [((DATA_WIDTH < 1) ? 1 : DATA_WIDTH)-1:0]  read_data_o
);
  localparam int unsigned IMPLEMENTATION_DATA_WIDTH =
      (DATA_WIDTH < 1) ? 1 : DATA_WIDTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH =
      (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);
  localparam bit PLUSARG_INIT = (INIT_PLUSARG_FORMAT != "");

  `N2A_ASSERT_PARAM(g_invalid_data_width, DATA_WIDTH >= 1,
      "n2a_rom DATA_WIDTH must be at least 1")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2a_rom DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2a_rom ADDR_WIDTH must equal $clog2(DEPTH)")
  `N2A_ASSERT_PARAM(g_plusarg_on_vendor_rom, !PLUSARG_INIT,
      "n2a_rom INIT_PLUSARG_FORMAT must be empty for the Intel backend")

  // Pins that do not exist in ROM mode stay unconnected, exactly as
  // Intel-generated wrappers leave them: the port-A write inputs wren_a and
  // data_a, the port-B inputs address_b and data_b and the outputs q_b and
  // eccstatus. Every input that the mode uses is connected; the remaining
  // vendor inputs are tied to their inactive levels. Only the DV port-stub
  // lint sees missing pins.
  /* verilator lint_off PINMISSING */
  altsyncram #(
    .operation_mode("ROM"),
    .intended_device_family(INTEL_DEVICE_FAMILY),
    .ram_block_type(INTEL_RAM_BLOCK_TYPE),
    .lpm_type("altsyncram"),
    .width_a(IMPLEMENTATION_DATA_WIDTH),
    .widthad_a(REQUIRED_ADDR_WIDTH),
    .numwords_a(DEPTH),
    .width_byteena_a(1),
    .outdata_reg_a("UNREGISTERED"),
    .clock_enable_input_a("BYPASS"),
    .clock_enable_output_a("BYPASS"),
    .init_file(INIT_FILE),
    .init_file_layout("PORT_A"),
    .power_up_uninitialized("FALSE")
  ) u_ram (
    .clock0(clk_i),
    .address_a(address_i),
    .q_a(read_data_o),
    // Unused vendor inputs are tied to their documented inactive levels.
    .wren_b(1'b0),
    .rden_a(1'b1),
    .rden_b(1'b1),
    .clock1(1'b1),
    .clocken0(1'b1),
    .clocken1(1'b1),
    .clocken2(1'b1),
    .clocken3(1'b1),
    .aclr0(1'b0),
    .aclr1(1'b0),
    .byteena_a(1'b1),
    .byteena_b(1'b1),
    .addressstall_a(1'b0),
    .addressstall_b(1'b0)
  );
  /* verilator lint_on PINMISSING */
endmodule
