// G5: only public canonical MMIO and VGA pins; no retained display datapath.
module n2l_vga_scanout_fixture #(
    parameter bit SCANOUT_ENABLE = 1'b1
) (
    input logic clk_i, pixel_clk_i, reset_i, advance_i,
    input logic read_i, write_i,
    input logic [11:0] word_address_i,
    input logic [3:0] byte_enable_i,
    input logic [31:0] write_data_i,
    output logic [31:0] read_data_o,
    output logic hsync_o, vsync_o,
    output logic [3:0] red_o, green_o, blue_o
);
    logic unused_628_pixel_reset_ack_0;

    n2l_pkg::t_mem_word_req request;
    logic [31:0] unused_host_read;
    assign request.rd_en = read_i;
    assign request.wr_en = write_i;
    assign request.word_idx = {20'b0, word_address_i};
    assign request.lane_wr_en = byte_enable_i;
    assign request.wr_word = write_data_i;
    n2l_vga #(.SCANOUT_ENABLE(SCANOUT_ENABLE)) u_vga (
        .pixel_reset_ack(unused_628_pixel_reset_ack_0),
        .clk(clk_i), .rst(reset_i), .ready_Q103H(advance_i),
        .req_Q103H(request), .host_req('0),
        .rd_word_Q104H(read_data_o), .host_rd_word(unused_host_read),
        .pix_clk(pixel_clk_i), .vga_hsync(hsync_o), .vga_vsync(vsync_o),
        .vga_r(red_o), .vga_g(green_o), .vga_b(blue_o)
    );
endmodule
