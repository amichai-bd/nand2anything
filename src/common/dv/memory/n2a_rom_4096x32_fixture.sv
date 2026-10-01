// Exact nand2linux flat boot ROM geometry (4096 x 32) on the public ports of
// the common synchronous ROM contract, loaded from the committed full-depth
// image whose last word is non-zero. INIT_FILE is a bare file name that the
// target's `runtime_inputs` entry stages into the private test directory
// before the run, exactly as in n2a_rom_16x8_fixture.sv.
module n2a_rom_4096x32_fixture (
  input  logic        clk_i,
  input  logic [11:0] address_i,
  output logic [31:0] read_data_o
);
  n2a_rom #(
    .DATA_WIDTH(32),
    .DEPTH(4096),
    .INIT_FILE("rom_4096x32.hex")
  ) u_rom (
    .clk_i(clk_i),
    .address_i(address_i),
    .read_data_o(read_data_o)
  );
endmodule
