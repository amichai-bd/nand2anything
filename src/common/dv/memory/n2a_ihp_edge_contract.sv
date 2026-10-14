// Public-port comparison of all four same-clock memory contracts.
module n2a_ihp_edge_contract #(
  parameter int unsigned DATA_WIDTH = 141,
  parameter int unsigned DEPTH = 2048,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH)
) (
  input logic clk_i,
  input logic read_enable_i,
  input logic write_enable_i,
  input logic [ADDR_WIDTH-1:0] write_address_i,
  input logic [DATA_WIDTH-1:0] write_data_i,
  input logic [ADDR_WIDTH-1:0] read_address_i,
  output logic [DATA_WIDTH-1:0] enabled_data_o,
  output logic [DATA_WIDTH-1:0] always_data_o,
  output logic [DATA_WIDTH-1:0] sync_data_o,
  output logic [DATA_WIDTH-1:0] held_data_o
);
  n2a_sdp_ram_enabled #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) u_enabled (
    .clk_i(clk_i), .read_enable_i(read_enable_i), .write_enable_i(write_enable_i),
    .write_address_i(write_address_i), .write_data_i(write_data_i),
    .read_address_i(read_address_i), .read_data_o(enabled_data_o)
  );
  n2a_sdp_ram #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) u_always (
    .clk_i(clk_i), .write_enable_i(write_enable_i),
    .write_address_i(write_address_i), .write_data_i(write_data_i),
    .read_address_i(read_address_i), .read_data_o(always_data_o)
  );
  n2a_sync_ram #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) u_sync (
    .clk_i(clk_i), .write_enable_i(write_enable_i), .address_i(write_address_i),
    .write_data_i(write_data_i), .read_data_o(sync_data_o)
  );
  n2a_sync_ram_held #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) u_held (
    .clk_i(clk_i), .read_enable_i(read_enable_i), .write_enable_i(write_enable_i),
    .address_i(write_address_i), .write_data_i(write_data_i), .read_data_o(held_data_o)
  );
endmodule
