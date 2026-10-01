// Exact nand2linux pixel-replica lane geometry (1024 x 8: one display or VGA
// text/font byte lane written on the system clock and read on the pixel
// clock) on the public ports of the common independent-clock
// simple-dual-port contract. The cocotb test derives widths from these
// ports, so the same testcase proves this geometry.
module n2a_sdp_ram_dc_1024x8_fixture (
  input  logic       write_clk_i,
  input  logic       write_enable_i,
  input  logic [9:0] write_address_i,
  input  logic [7:0] write_data_i,
  input  logic       read_clk_i,
  input  logic [9:0] read_address_i,
  output logic [7:0] read_data_o
);
  n2a_sdp_ram_dc #(
    .DATA_WIDTH(8),
    .DEPTH(1024)
  ) u_ram (
    .write_clk_i(write_clk_i),
    .write_enable_i(write_enable_i),
    .write_address_i(write_address_i),
    .write_data_i(write_data_i),
    .read_clk_i(read_clk_i),
    .read_address_i(read_address_i),
    .read_data_o(read_data_o)
  );
endmodule
