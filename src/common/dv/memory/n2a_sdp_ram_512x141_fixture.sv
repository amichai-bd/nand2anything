// Exact nand2doom packed I-cache way geometry (512 x 141: 13-bit tag plus
// 128-bit line) on the public ports of the common simple-dual-port contract.
// A non-byte-multiple width above 128 bits exercises wide-word handling.
module n2a_sdp_ram_512x141_fixture (
  input  logic         clk_i,
  input  logic         write_enable_i,
  input  logic [8:0]   write_address_i,
  input  logic [140:0] write_data_i,
  input  logic [8:0]   read_address_i,
  output logic [140:0] read_data_o
);
  n2a_sdp_ram #(
    .DATA_WIDTH(141),
    .DEPTH(512)
  ) u_ram (
    .clk_i(clk_i),
    .write_enable_i(write_enable_i),
    .write_address_i(write_address_i),
    .write_data_i(write_data_i),
    .read_address_i(read_address_i),
    .read_data_o(read_data_o)
  );
endmodule
