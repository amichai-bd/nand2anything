// Cache/TQ composition without the CPU admission token; simulation only.
module n2l_pipeline_tq_fixture #(
    // D-cache geometry under test (n2l_cache_pkg "Geometry")
    parameter int DCACHE_SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int DCACHE_WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH
) (
    input logic clk, rst,
    input logic install_ready,
    output logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] pending_store_lines,
    input logic request_valid, request_write, request_probe,
    input logic [31:0] request_address, request_data,
    input logic [3:0] request_mask,
    output logic ready, write_complete, idle, tags_ready,
    output logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] queue_free,
    output logic [7:0] num_entries,
    output logic merged,
    output n2l_cache_pkg::t_cache_rd_rsp response,
    output n2l_cache_pkg::t_cache_fm_req memory_request,
    output n2l_cache_pkg::t_cache_tag_rsp tag_response,
    input logic fill_valid,
    input logic [31:0] fill_address,
    input logic [127:0] fill_data,
    output logic hit, miss, probe,
    output logic [31:0] word_data,
    output logic [127:0] line_data,
    output logic [2:0] response_tag,
    output logic [1:0] response_op,
    output logic data_read, data_write,
    output logic [DCACHE_SET_ADRS_WIDTH+DCACHE_WAY_WIDTH-1:0] data_read_address, data_write_address,
    output logic [127:0] data_write_line,
    output logic [7:0] set_bits, way_bits
);
    n2l_cache_pkg::t_cache_req request;
    n2l_cache_pkg::t_cache_fm_rd_rsp fill;
    always_comb begin
        request = '0;
        request.valid = request_valid;
        request.tag = n2l_cache_pkg::CACHE_REQ_CORE;
        request.opcode = request_write ? n2l_cache_pkg::CACHE_WR_OP : n2l_cache_pkg::CACHE_RD_OP;
        request.address = request_address;
        request.data = request_data;
        request.byte_en = request_mask;
        request.probe = request_probe;
        fill.valid = fill_valid;
        fill.address = fill_address;
        fill.data = fill_data;
    end
    logic unused_fill_waiting;
    n2l_cache_top #(.DATA_SIDE(1'b1), .SET_ADRS_WIDTH(DCACHE_SET_ADRS_WIDTH), .WAY_WIDTH(DCACHE_WAY_WIDTH)) dut (
        .i_lookup_cancel_Q3H (1'b0),
        .clk(clk), .rst(rst), .clear(1'b0), .lu_kill_Q2H(1'b0),
        .core2cache_req(request), .ready(ready), .write_complete(write_complete),
        .cache2core_rsp(response), .tq_idle(idle), .fill_waiting(unused_fill_waiting), .tags_ready(tags_ready),
        .tq_free_count(queue_free), .req_merged(merged),
        .install_ready(install_ready), .pending_store_lines(pending_store_lines),
        .pipe_tag_rsp_Q2H(tag_response),
        .pipe_hit_Q3H(hit), .pipe_miss_Q3H(miss), .pipe_rd_word_Q3H(word_data),
        .pipe_rd_line_Q3H(line_data), .pipe_tag_Q3H(response_tag),
        .pipe_lu_op_Q3H(response_op), .pipe_probe_Q3H(probe),
        .cache2fm_req_Q3H(memory_request), .fm2cache_rd_rsp(fill), .clean_lu_req('0)
    );
    assign data_read = dut.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_enable_i;
    assign data_read_address = dut.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_address_i;
    assign data_write = dut.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_enable_i;
    assign data_write_address = dut.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_address_i;
    assign data_write_line = dut.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_data_i;
    assign num_entries = 8'(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY);
    assign set_bits = 8'(DCACHE_SET_ADRS_WIDTH);
    assign way_bits = 8'(DCACHE_WAY_WIDTH);
endmodule
