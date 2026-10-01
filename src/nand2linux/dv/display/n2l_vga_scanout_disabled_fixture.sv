// Same public G5 fixture, explicitly elaborated without scanout.
module n2l_vga_scanout_disabled_fixture (
    input logic clk_i, pixel_clk_i, reset_i, advance_i,
    input logic read_i, write_i,
    input logic [11:0] word_address_i,
    input logic [3:0] byte_enable_i,
    input logic [31:0] write_data_i,
    output logic [31:0] read_data_o,
    output logic hsync_o, vsync_o,
    output logic [3:0] red_o, green_o, blue_o
);
    n2l_vga_scanout_fixture #(.SCANOUT_ENABLE(1'b0)) u_fixture (
        .clk_i(clk_i), .pixel_clk_i(pixel_clk_i), .reset_i(reset_i),
        .advance_i(advance_i), .read_i(read_i), .write_i(write_i),
        .word_address_i(word_address_i), .byte_enable_i(byte_enable_i),
        .write_data_i(write_data_i), .read_data_o(read_data_o),
        .hsync_o(hsync_o), .vsync_o(vsync_o),
        .red_o(red_o), .green_o(green_o), .blue_o(blue_o)
    );
endmodule
