// Exact nand2doom framebuffer bank geometry (16,384 x 8) on the public ports
// of the common simple-dual-port contract. The cocotb test derives widths
// from these ports, so the same testcase proves this geometry.
module n2a_sdp_ram_16384x8_fixture (
  input  logic        clk_i,
  input  logic        write_enable_i,
  input  logic [13:0] write_address_i,
  input  logic [7:0]  write_data_i,
  input  logic [13:0] read_address_i,
  output logic [7:0]  read_data_o
);
  n2a_sdp_ram #(
    .DATA_WIDTH(8),
    .DEPTH(16384)
  ) u_ram (
    .clk_i(clk_i),
    .write_enable_i(write_enable_i),
    .write_address_i(write_address_i),
    .write_data_i(write_data_i),
    .read_address_i(read_address_i),
    .read_data_o(read_data_o)
  );
endmodule
