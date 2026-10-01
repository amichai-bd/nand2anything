// Public-port tag/data array contract; no internal state is forced.
module n2l_array_fixture (
    input logic clk, rst, clear, wr_en,
    input logic [5:0] wr_address, rd_address,
    input logic [99:0] tag_wr_data,
    input logic [127:0] data_wr_data,
    output logic [99:0] tag_q,
    output logic [127:0] data_q,
    output logic tag_init_done, data_init_done
);
    n2l_cache_array #(.WORD_WIDTH(100), .ADRS_WIDTH(6), .CLEAR_ON_RESET(1'b1)) tags (
        .clk(clk), .rst(rst), .clear(clear), .wr_en(wr_en), .rd_en(1'b1),
        .wr_address(wr_address), .rd_address(rd_address), .wr_data(tag_wr_data),
        .q(tag_q), .init_done(tag_init_done)
    );
    n2l_cache_array #(.WORD_WIDTH(128), .ADRS_WIDTH(6), .CLEAR_ON_RESET(1'b0)) data (
        .clk(clk), .rst(rst), .clear(1'b0), .wr_en(wr_en), .rd_en(1'b1),
        .wr_address(wr_address), .rd_address(rd_address), .wr_data(data_wr_data),
        .q(data_q), .init_done(data_init_done)
    );
endmodule
