// Public I-cache/TQ composition for credit release and invalid-cancel DV.
module n2l_icache_cancel_fixture (
    input logic clk, rst,
    input logic request_valid,
    input logic [31:0] request_address,
    input logic cancel,
    input logic fill_valid,
    input logic [31:0] fill_address,
    input logic [127:0] fill_data,
    output logic ready, idle, tags_ready, merged,
    output logic [2:0] free_count,
    output logic hit, miss,
    output n2l_cache_pkg::t_cache_rd_rsp response,
    output n2l_cache_pkg::t_cache_fm_req memory_request,
    output n2l_cache_pkg::t_cache_tag_rsp tag_response,
    output logic [31:0] word_data,
    output logic [127:0] line_data,
    output logic [2:0] response_tag,
    output logic [1:0] response_op,
    output logic probe, write_complete, fill_waiting,
    output logic [3:0] pending_store_lines
);
    n2l_cache_pkg::t_cache_req request;
    n2l_cache_pkg::t_cache_fm_rd_rsp fill;
    always_comb begin
        request = '0;
        request.valid = request_valid;
        request.tag = n2l_cache_pkg::CACHE_REQ_PREFETCH;
        request.opcode = n2l_cache_pkg::CACHE_RD_OP;
        request.address = request_address;
        request.byte_en = 4'hf;
        fill.valid = fill_valid;
        fill.address = fill_address;
        fill.data = fill_data;
    end
    n2l_cache_top #(.DATA_SIDE(1'b0)) dut (
        .clk(clk), .rst(rst), .clear(1'b0), .lu_kill_Q2H(1'b0),
        .i_lookup_cancel_Q3H(cancel), .core2cache_req(request),
        .ready(ready), .tq_idle(idle), .tags_ready(tags_ready),
        .req_merged(merged), .tq_free_count(free_count),
        .cache2core_rsp(response), .cache2fm_req_Q3H(memory_request),
        .fm2cache_rd_rsp(fill), .clean_lu_req('0), .install_ready(1'b1),
        .pending_store_lines(pending_store_lines), .write_complete(write_complete),
        .fill_waiting(fill_waiting), .pipe_tag_rsp_Q2H(tag_response),
        .pipe_hit_Q3H(hit), .pipe_miss_Q3H(miss), .pipe_rd_word_Q3H(word_data),
        .pipe_rd_line_Q3H(line_data), .pipe_tag_Q3H(response_tag),
        .pipe_lu_op_Q3H(response_op), .pipe_probe_Q3H(probe)
    );
endmodule
