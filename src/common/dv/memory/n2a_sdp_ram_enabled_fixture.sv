// Cache data geometry; public contract pins only.
module n2a_sdp_ram_enabled_fixture (
    input logic clk_i,
    input logic read_enable_i,
    input logic write_enable_i,
    input logic [7:0] write_address_i,
    input logic [127:0] write_data_i,
    input logic [7:0] read_address_i,
    output logic [127:0] read_data_o
);
    n2a_sdp_ram_enabled #(.DATA_WIDTH(128), .DEPTH(256)) u_ram (
        .clk_i(clk_i), .read_enable_i(read_enable_i),
        .write_enable_i(write_enable_i), .write_address_i(write_address_i),
        .write_data_i(write_data_i), .read_address_i(read_address_i),
        .read_data_o(read_data_o)
    );
endmodule
