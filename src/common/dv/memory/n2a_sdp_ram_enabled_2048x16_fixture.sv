// Two-bank IHP geometry (2,048 x 16) on the public ports of the enabled
// simple-dual-port contract. The cocotb test derives widths from these
// ports, so one testcase covers every backend.
module n2a_sdp_ram_enabled_2048x16_fixture (
  input  logic        clk_i,
  input  logic        read_enable_i,
  input  logic        write_enable_i,
  input  logic [10:0] write_address_i,
  input  logic [15:0] write_data_i,
  input  logic [10:0] read_address_i,
  output logic [15:0] read_data_o
);
  n2a_sdp_ram_enabled #(
    .DATA_WIDTH(16),
    .DEPTH(2048)
  ) u_ram (
    .clk_i(clk_i),
    .read_enable_i(read_enable_i),
    .write_enable_i(write_enable_i),
    .write_address_i(write_address_i),
    .write_data_i(write_data_i),
    .read_address_i(read_address_i),
    .read_data_o(read_data_o)
  );
endmodule
