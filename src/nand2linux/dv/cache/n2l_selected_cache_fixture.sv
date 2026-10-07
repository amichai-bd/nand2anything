module n2l_selected_cache_fixture #(
    // D-cache geometry under test (n2l_cache_pkg "Geometry"); a set count
    // whose way exceeds the 4 KiB page must fail elaboration
    parameter int DCACHE_SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int DCACHE_WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH
) (
    input logic clk, rst,
    input logic valid,
    input logic [1:0] op,
    input logic [31:0] address,
    input logic [127:0] fill_line,
    input logic [31:0] write_word,
    input logic [3:0] byte_en,
    output logic ready, hit, miss,
    output logic [127:0] read_line,
    output logic tag_read, data_read,
    output logic [DCACHE_SET_ADRS_WIDTH+DCACHE_WAY_WIDTH-1:0] data_address,
    output logic [7:0] set_bits, way_bits,
    output logic response_valid,
    output logic evict_valid,
    output logic [127:0] evict_line
);
    n2l_cache_pkg::t_cache_lu_req request;
    n2l_cache_pkg::t_cache_early_lu_rsp early_response;
    n2l_cache_pkg::t_cache_lu_req registered_request;
    n2l_cache_pkg::t_cache_lu_rsp response;
    n2l_cache_pkg::t_cache_fm_req far_request;
    n2l_cache_pkg::t_cache_word read_word;
    n2l_cache_pkg::t_cache_req_tag tag;
    n2l_cache_pkg::t_cache_lu_opcode response_op;
    logic probe;
    n2l_cache_pkg::t_cache_tag_rsp tag_response;
    always_comb begin
        request = '0;
        request.valid = valid;
        request.lu_op = n2l_cache_pkg::t_cache_lu_opcode'(op);
        request.address = address;
        request.cl_data = fill_line;
        request.data = write_word;
        request.byte_en = byte_en;
        request.rd_indication = op == 2'b01;
    end
    n2l_cache_pipe_wrap #(.DATA_SIDE(1'b1), .SET_ADRS_WIDTH(DCACHE_SET_ADRS_WIDTH), .WAY_WIDTH(DCACHE_WAY_WIDTH)) dut (
        .clk(clk), .rst(rst), .clear(1'b0), .lu_kill_Q2H(1'b0), .init_done(ready),
        .pipe_lu_req_Q1H(request), .pipe_early_lu_rsp_Q2H(early_response),
        .pipe_lu_req_Q2H(registered_request), .pipe_lu_admit_Q2H('0),
        .pipe_lu_rsp_Q3H(response), .pipe_tag_rsp_Q2H(tag_response), .pipe_hit_Q3H(hit), .pipe_miss_Q3H(miss),
        .pipe_rd_word_Q3H(read_word), .pipe_rd_line_Q3H(read_line),
        .pipe_tag_Q3H(tag), .pipe_lu_op_Q3H(response_op), .pipe_probe_Q3H(probe),
        .cache2fm_req_Q3H(far_request)
    );
    assign tag_read = dut.u_rv_cache_array_tag.u_ram.read_enable_i;
    assign data_read = dut.u_rv_cache_array_data.u_ram.read_enable_i;
    assign data_address = dut.u_rv_cache_array_data.u_ram.read_address_i;
    assign response_valid = response.valid;
    assign set_bits = 8'(DCACHE_SET_ADRS_WIDTH);
    assign way_bits = 8'(DCACHE_WAY_WIDTH);
    assign evict_valid = far_request.valid && far_request.opcode == n2l_cache_pkg::CACHE_DIRTY_EVICT_OP;
    assign evict_line = far_request.data;
    logic unused;
    assign unused = ^{early_response, registered_request, read_word, tag, response_op, probe,
        response, far_request, tag_response};
endmodule
