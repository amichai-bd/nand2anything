// Simulation memory always returns on the late-response interface.
module n2l_pmon_icache_fixture #(
    // I-cache geometry under test (n2l_cache_pkg "Geometry", physically indexed, no page rule):
    // log2 sets (8 = 256 sets, the product default; 6 = 64 sets, the small
    // eviction-pressure profile) and log2 ways (2 = four ways)
    parameter int ICACHE_SET_ADRS_WIDTH = n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int ICACHE_WAY_WIDTH      = n2l_cache_pkg::ICACHE_WAY_WIDTH,
    // One tag-array entry: {tag, valid, modified, mru} of every way
    parameter int TAG_ENTRY_WIDTH = (2 ** ICACHE_WAY_WIDTH) * (28 - ICACHE_SET_ADRS_WIDTH + 3)
) (
    // Read-only pipeline-monitor observations at cache/RAM boundaries.
    output logic obs_lookup_response_valid, obs_fill_response_valid, obs_far_request,
    output logic [27:0] obs_lookup_response_line, obs_fill_response_line, obs_far_line,
    output logic obs_prefetch_hit_done, obs_prefetch_fill_done,
    output logic [27:0] obs_prefetch_hit_line, obs_prefetch_fill_line,
    output logic obs_buffer_write, obs_buffer_prefetched,
    output logic [n2l_cache_pkg::FETCH_SLOT_W-1:0] obs_buffer_slot,
    output logic [27:0] obs_buffer_line,
    output logic obs_data_write_en,
    output logic [ICACHE_SET_ADRS_WIDTH+ICACHE_WAY_WIDTH-1:0] obs_data_write_address,
    output logic [127:0] obs_result_line, obs_data_write_line,
    output logic obs_tag_read_en,
    output logic [ICACHE_SET_ADRS_WIDTH-1:0] obs_tag_address,
    output logic obs_data_read_en,
    output logic [ICACHE_SET_ADRS_WIDTH+ICACHE_WAY_WIDTH-1:0] obs_data_address,
    output logic [127:0] obs_data_line,
    output logic [TAG_ENTRY_WIDTH-1:0] obs_tag_data,
    output logic obs_tag_write_en,
    output logic [ICACHE_SET_ADRS_WIDTH-1:0] obs_tag_write_address,
    output logic [TAG_ENTRY_WIDTH-1:0] obs_tag_write_data,
    // The configured set-index width, for the address/tag-entry oracle
    output logic [7:0] obs_set_bits, obs_way_bits,
    // The edge the I-cache valid flops clear (fence.i after its drain)
    output logic obs_clear_tags,
    output logic obs_lookup_valid, obs_lookup_probe,
    output logic [1:0] obs_lookup_op,
    output logic [2:0] obs_lookup_tag,
    output logic [31:0] obs_lookup_address,
    output logic obs_accept_valid,
    output logic [31:0] obs_accept_address,
    output logic [2:0] obs_accept_tag,
    output logic obs_hit, obs_miss,
    output logic obs_ahead_issue, obs_ahead_cancel, obs_fill_lands,
    output logic [27:0] obs_fill_line,
    output logic [1:0] obs_ahead_valid,
    output logic [2:0] obs_owner_state [0:1],
    output logic [1:0] obs_owner_ahead, obs_owner_demand,
    output logic [27:0] obs_owner_line [0:1],
    output logic [31:0] obs_word,
    output n2l_pkg::t_pmon_events pmon_events,
    output logic [2:0] queue_free,
    // Redirect-cone witness (test_pipeline_fetch_redirect CONE_FIELDS): the
    // buffer next state, its write/touch controls and the owner channel picks
    output logic [137:0] obs_cone,
    input  logic                             clk,
    input  logic                             rst,
    input  logic                             enable,

    // Fetch side (rv_cpu)
    input  logic [n2l_pkg::RV_ADDR_W-1:0]     fetch_word_addr_Q100H,
    input  logic                             fetch_lookup_Q100H,
    input  logic                             fetch_rd_en_Q100H,
    input  logic                             invalidate,

    // Memory side (n2l_ram fetch line channel)
    input logic line_req_ready,
    output logic [2:0] line_req_id,
    input logic [2:0] line_late_id,
    output n2l_pkg::t_mem_line_req            line_req,
    input  n2l_pkg::t_mem_line_resp           line_resp,
    // The registered response of a latency > 0 read (no request path)
    input  logic                             line_late,
    input  logic [n2l_pkg::CACHE_LINE_W-1:0]  line_late_line,

    output logic [n2l_pkg::RV_INSN_W-1:0]     instruction_Q101H,
    output logic                             ready_Q101H,
    output logic                             any_valid,
    // Warm reset (wiki/src/nand2linux/reset/MAS.md): the tag sweep is
    // complete; no lookup issuing or pending, no fill outstanding/buffered,
    // no fence.i sweep running (a producers_stopped term)
    output logic                             init_done,
    output logic                             drained,
    // fence.i D-cache clean handshake (n2l_soc)
    input  logic                             dclean_busy,
    output logic                             fetch_quiet
);
    n2l_icache #(.SET_ADRS_WIDTH(ICACHE_SET_ADRS_WIDTH), .WAY_WIDTH(ICACHE_WAY_WIDTH)) dut (.ram_resp_same_cycle(1'b0), .*);
    assign obs_fill_lands = dut.fill_lands;
    assign obs_fill_line = dut.fill_line;
    assign obs_ahead_issue = dut.ahead_issue;
    assign obs_ahead_cancel = dut.ahead_cancel_Q3H;
    assign obs_ahead_valid = {dut.ahead_Q1H[1].valid, dut.ahead_Q1H[0].valid};
    for (genvar i = 0; i < 2; i++) begin : g_owner_observation
        assign obs_owner_state[i] = dut.owner_Q1H[i].state;
        assign obs_owner_ahead[i] = dut.owner_Q1H[i].ahead;
        assign obs_owner_demand[i] = dut.owner_Q1H[i].demand;
        assign obs_owner_line[i] = dut.owner_Q1H[i].line;
    end
    assign obs_set_bits = 8'(ICACHE_SET_ADRS_WIDTH);
    assign obs_way_bits = 8'(ICACHE_WAY_WIDTH);
    assign obs_clear_tags = dut.clear_tags;
    // Public cache-composition port: witness of legal queue occupancy.
    assign obs_lookup_response_valid = dut.iss_valid_Q3H && (dut.pipe_hit_Q3H || dut.pipe_miss_Q3H);
    assign obs_lookup_response_line = dut.iss_line_Q3H;
    assign obs_fill_response_valid = dut.cache2core_rsp.valid;
    assign obs_fill_response_line = dut.cache2core_rsp.address[31:4];
    assign obs_far_request = dut.cache2fm_req_Q3H.valid && dut.cache2fm_req_Q3H.opcode == n2l_cache_pkg::CACHE_FILL_REQ_OP;
    assign obs_far_line = dut.cache2fm_req_Q3H.address[31:4];
    assign obs_prefetch_hit_done = dut.iss_valid_Q3H && dut.pipe_hit_Q3H &&
                                  dut.iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_PREFETCH;
    assign obs_prefetch_hit_line = dut.iss_line_Q3H;
    assign obs_prefetch_fill_done = dut.cache2core_rsp.valid &&
                                   dut.cache2core_rsp.tag == n2l_cache_pkg::CACHE_REQ_PREFETCH;
    assign obs_prefetch_fill_line = dut.cache2core_rsp.address[31:4];
    assign obs_buffer_write = dut.buffer_write;
    assign obs_buffer_prefetched = dut.buf_write_prefetched;
    assign obs_buffer_slot = dut.buf_write_slot;
    assign obs_buffer_line = dut.buf_write_line;
    assign queue_free = dut.u_rv_cache_top.tq_free_count;
    assign obs_cone = {dut.next_buf_rank[0], dut.next_buf_rank[1], dut.next_buf_rank[2], dut.next_buf_rank[3],
                       dut.next_buf_rank[4], dut.next_buf_rank[5], dut.next_buf_rank[6], dut.next_buf_rank[7],
                       dut.next_buf_valid, dut.next_buf_prefetched, dut.buf_write, dut.buf_write_slot,
                       dut.buf_write_line, dut.buf_touch_valid, dut.buf_touch_slot,
                       dut.response_pick_valid, dut.response_pick, dut.fill_line,
                       dut.ram_pick_valid, dut.ram_pick,
                       dut.reserved_demand, dut.line_req};
    // Observe the actual enabled RAM ports, not a downstream mux/hold.
    assign obs_tag_read_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.read_enable_i;
    assign obs_tag_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.read_address_i;
    // The I-side set record {tags, valid, modified, tree-PLRU}: the array holds
    // tags and tree-PLRU bits, the valid bits are flops (n2l_cache_pipe_wrap)
    assign obs_tag_data = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.rd_data_set_rsp_Q2H;
    assign obs_tag_write_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.write_enable_i;
    assign obs_tag_write_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.write_address_i;
    assign obs_tag_write_data = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.wr_set_data_Q2H;
    assign obs_data_write_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_enable_i;
    assign obs_data_write_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_address_i;
    assign obs_data_write_line = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_data_i;
    assign obs_result_line = dut.u_rv_cache_top.pipe_rd_line_Q3H;
    assign obs_data_read_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_enable_i;
    assign obs_data_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_address_i;
    assign obs_data_line = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_data_o;
    assign obs_lookup_valid = dut.u_rv_cache_top.pipe_lu_req_Q1H.valid;
    assign obs_lookup_address = dut.u_rv_cache_top.pipe_lu_req_Q1H.address;
    assign obs_lookup_op = dut.u_rv_cache_top.pipe_lu_req_Q1H.lu_op;
    assign obs_lookup_tag = dut.u_rv_cache_top.pipe_lu_req_Q1H.tag;
    assign obs_lookup_probe = dut.u_rv_cache_top.pipe_lu_req_Q1H.probe;
    assign obs_accept_valid = dut.u_rv_cache_top.accepted_request.valid;
    assign obs_accept_address = dut.u_rv_cache_top.accepted_request.address;
    assign obs_accept_tag = dut.u_rv_cache_top.accepted_request.tag;
    assign obs_hit = dut.u_rv_cache_top.pipe_hit_Q3H;
    assign obs_miss = dut.u_rv_cache_top.pipe_miss_Q3H;
    assign obs_word = dut.u_rv_cache_top.pipe_rd_word_Q3H;
endmodule
