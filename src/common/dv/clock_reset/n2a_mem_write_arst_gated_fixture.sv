`include "src/common/rtl/macros.vh"

// Focused fixture for N2A_MEM_WRITE_ARST_GATED: storage is never cleared by
// reset, no write happens at a reset edge or at a clock edge while reset is
// held, and the first enabled write after release lands.
module n2a_mem_write_arst_gated_fixture (
  input  logic       clk_i,
  input  logic       reset_i,
  input  logic       write_i,
  input  logic [1:0] address_i,
  input  logic [7:0] data_i,
  input  logic [1:0] read_address_i,
  output logic [7:0] read_data_o
);
  logic [7:0] memory [0:3];

  `N2A_MEM_WRITE_ARST_GATED(memory, clk_i, reset_i, write_i, address_i, data_i)

  // Observation only: the fixture exposes the word directly.
  assign read_data_o = memory[read_address_i];
endmodule
