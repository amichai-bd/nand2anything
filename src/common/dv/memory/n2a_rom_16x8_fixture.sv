// Small committed image (16 x 8) on the public ports of the common
// synchronous ROM contract. INIT_FILE is a bare file name: the cocotb
// runner executes the simulator in the target's private test directory,
// and the target declares the tracked image
// src/common/dv/memory/rom_images/rom_16x8.hex as a `runtime_inputs` entry,
// so `build.py test` stages it there byte-for-byte (recorded in
// runtime_inputs.json) before the simulator starts. The test refuses to
// proceed unless the staged bytes equal the tracked file. It derives the
// geometry from these ports and parses the tracked hex as its oracle.
module n2a_rom_16x8_fixture (
  input  logic       clk_i,
  input  logic [3:0] address_i,
  output logic [7:0] read_data_o
);
  n2a_rom #(
    .DATA_WIDTH(8),
    .DEPTH(16),
    .INIT_FILE("rom_16x8.hex")
  ) u_rom (
    .clk_i(clk_i),
    .address_i(address_i),
    .read_data_o(read_data_o)
  );
endmodule
