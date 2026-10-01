// Deliberately wrong board capture offset; same public-pin device and driver.
module n2l_sdram_board_wrong_fixture (
    input logic clk, rst, request_valid, request_write,
    input logic [25:0] request_address,
    input logic [127:0] request_data,
    input logic [15:0] request_mask,
    input logic device_drive,
    input logic [15:0] device_data,
    output logic request_ready, response_valid, idle, initialized,
    output logic [127:0] response_data,
    output logic [31:0] refresh_count,
    output logic [12:0] dram_addr,
    output logic [1:0] dram_bank,
    output logic dram_ras_n, dram_cas_n, dram_we_n, dram_cke, dram_cs_n,
    output logic dram_clk, dram_dqml, dram_dqmh,
    output logic [15:0] dram_data
);
    n2l_sdram_board_fixture #(.CAPTURE(2)) u_fixture (
        .clk(clk), .rst(rst), .request_valid(request_valid),
        .request_write(request_write), .request_address(request_address),
        .request_data(request_data), .request_mask(request_mask),
        .device_drive(device_drive), .device_data(device_data),
        .request_ready(request_ready), .response_valid(response_valid),
        .idle(idle), .initialized(initialized), .response_data(response_data),
        .refresh_count(refresh_count), .dram_addr(dram_addr), .dram_bank(dram_bank),
        .dram_ras_n(dram_ras_n), .dram_cas_n(dram_cas_n), .dram_we_n(dram_we_n),
        .dram_cke(dram_cke), .dram_cs_n(dram_cs_n), .dram_clk(dram_clk),
        .dram_dqml(dram_dqml), .dram_dqmh(dram_dqmh), .dram_data(dram_data)
    );
endmodule
