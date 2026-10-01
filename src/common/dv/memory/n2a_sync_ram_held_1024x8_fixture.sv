// Exact nand2linux CPU-side byte-lane geometry (1024 x 8: one display or
// cached VGA text/font lane with an enabled, held bus read) on the public
// ports of the common held-read composition. The cocotb test derives widths
// from these ports, so the same testcase proves this geometry.
module n2a_sync_ram_held_1024x8_fixture (
  input  logic       clk_i,
  input  logic       write_enable_i,
  input  logic [9:0] address_i,
  input  logic [7:0] write_data_i,
  input  logic       read_enable_i,
  output logic [7:0] read_data_o
);
  n2a_sync_ram_held #(
    .DATA_WIDTH(8),
    .DEPTH(1024)
  ) u_ram (
    .clk_i(clk_i),
    .write_enable_i(write_enable_i),
    .address_i(address_i),
    .write_data_i(write_data_i),
    .read_enable_i(read_enable_i),
    .read_data_o(read_data_o)
  );
endmodule
