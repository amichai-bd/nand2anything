// Simulation memory always returns on the late-response interface.
module n2l_pmon_dcache_fixture #(
    // D-cache geometry under test (n2l_cache_pkg "Geometry", one way within the 4 KiB page):
    // log2 sets (8 = 256 sets, the product default; 6 = 64 sets, the small
    // eviction-pressure profile) and log2 ways (2 = four ways)
    parameter int DCACHE_SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int DCACHE_WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH,
    // One tag-array entry: {tag, valid, modified, mru} of every way
    parameter int TAG_ENTRY_WIDTH = (2 ** DCACHE_WAY_WIDTH) * (28 - DCACHE_SET_ADRS_WIDTH + 3)
) (
    // Read-only pipeline-monitor observations at cache/RAM boundaries.
    output logic obs_data_write_en,
    output logic [DCACHE_SET_ADRS_WIDTH+DCACHE_WAY_WIDTH-1:0] obs_data_write_address,
    output logic [127:0] obs_result_line, obs_data_write_line,
    output logic obs_tag_read_en,
    output logic [DCACHE_SET_ADRS_WIDTH-1:0] obs_tag_address,
    output logic obs_data_read_en,
    output logic [DCACHE_SET_ADRS_WIDTH+DCACHE_WAY_WIDTH-1:0] obs_data_address,
    output logic [127:0] obs_data_line,
    output logic [TAG_ENTRY_WIDTH-1:0] obs_tag_data,
    output logic obs_tag_write_en,
    output logic [DCACHE_SET_ADRS_WIDTH-1:0] obs_tag_write_address,
    output logic [TAG_ENTRY_WIDTH-1:0] obs_tag_write_data,
    // The configured set-index width, for the address/tag-entry oracle
    output logic [7:0] obs_set_bits, obs_way_bits,
    output logic obs_lookup_valid, obs_lookup_probe,
    output logic obs_kill,            // the Q2H core lookup is cancelled (#304)
    output logic obs_held_word_valid, // a held Q105 answer is kept in its register (#304)
    output logic obs_store_quota_hold, // a fifth distinct store miss holds Q105 (#304 witness)
    output logic obs_fill_waiting,    // a ready TQ fill waits for its lookup slot (#304 witness)
    output logic obs_tq_lookup,       // the Q2H lookup enters the TQ (#304 cancel sink)
    output logic obs_tag_rsp,         // the Q2H tag response is valid (#304 cancel sink)
    output logic obs_early_rd_miss,   // the Q2H early read-miss answer (#304 cancel sink)
    output logic obs_req_merged,      // the Q2H lookup joins a TQ entry (#304 cancel sink)
    output logic [1:0] obs_lookup_op,
    output logic [2:0] obs_lookup_tag,
    output logic [31:0] obs_lookup_address,
    output logic obs_accept_valid,
    output logic [31:0] obs_accept_address,
    output logic [2:0] obs_accept_tag,
    output logic obs_hit, obs_miss,
    output logic [31:0] obs_word,
    output n2l_pkg::t_pmon_events pmon_events,
    input  logic                             clk,
    input  logic                             rst,
    input  logic                             enable,

    // Lookup side (rv_cpu, Q102H): the address of next cycle's access and
    // what it is (a store, the walker's PTE, an lr/sc/amo about to start)
    input  logic [n2l_pkg::RV_ADDR_W-1:0]     lookup_addr_Q102H,
    input  logic                             lookup_valid_Q102H,
    input  logic                             lookup_write_Q102H,
    input  logic                             lookup_pte_Q102H,
    input  logic                             lookup_atomic_Q102H,
    output logic                             ready_Q102H,
    output logic                             busy_Q102H,

    // Access side (n2l_bus, Q103H) and the Q104H answer
    input  logic                             ready_Q103H,
    input  n2l_pkg::t_mem_word_req            req_Q103H,
    input  logic [3:0]                       read_byte_en_Q103H,
    output logic [n2l_pkg::RV_XLEN-1:0]       rd_word_Q105H,
    output logic                             mem_hold_Q105H,
    output logic                             pte_retry_Q105H,

    // Host-port RAM reads (n2l_bus): coherent through the cache
    input  n2l_pkg::t_mem_word_req            host_rd_req,
    output logic [n2l_pkg::RV_XLEN-1:0]       host_rd_word,
    output logic                             host_rd_done,

    // Memory side: the n2l_ram data line channel (host reads, bypass
    // reads), the fill line channel (cache fills, addressed from the cache
    // pipe alone), posted word and line writes
    // The memory takes a posted word write next cycle (the SDRAM
    // backend's write buffer; constant 1 on the flat RAM); the bypass
    // store's admission honours it
    input  logic                             ram_wr_ready,
    input  n2l_cache_pkg::t_cache_wr_free     ram_wr_free,
    output n2l_pkg::t_mem_line_req            line_req,
    input  n2l_pkg::t_mem_line_resp           line_resp,
    // The registered response of a latency > 0 read (no request path)
    input  logic                             line_late,
    input  logic [n2l_pkg::CACHE_LINE_W-1:0]  line_late_line,
    // Fill offer remains valid until accepted; returned identity is independent
    // of the current offer and survives out-of-order MC demand selection.
    input logic fill_req_ready,
    output logic [2:0] fill_req_id,
    output logic fill_req_demand,
    output logic fill_promote_valid,
    output logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_promote_line,
    input logic [2:0] fill_late_id,
    input logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_late_addr,
    output n2l_pkg::t_mem_line_req            fill_req,
    input  n2l_pkg::t_mem_line_resp           fill_resp,
    input  logic                             fill_late,
    input  logic [n2l_pkg::CACHE_LINE_W-1:0]  fill_late_line,
    output n2l_pkg::t_mem_word_req            wr_req_Q103H,
    output n2l_pkg::t_mem_line_wr             wr_line_req,

    // Some line may be valid (the host-write assertion of n2l_soc)
    output logic                             any_valid,
    // Warm reset (wiki/src/nand2linux/reset/MAS.md): the tag sweep is
    // complete; nothing admitted, issuing, filling, buffered, probing or
    // serving a host read remains (a producers_stopped term)
    output logic                             init_done,
    output logic                             drained,
    // fence.i clean (n2l_soc): the fence pulse, the I-cache's quiet, busy
    output logic                             older_unresolved_Q104H,
    input  logic                             clean_start,
    input  logic                             clean_fetch_quiet,
    output logic                             clean_busy
);
    n2l_dcache #(.SET_ADRS_WIDTH(DCACHE_SET_ADRS_WIDTH), .WAY_WIDTH(DCACHE_WAY_WIDTH)) dut (.ram_resp_same_cycle(1'b0), .*);
    assign obs_set_bits = 8'(DCACHE_SET_ADRS_WIDTH);
    assign obs_way_bits = 8'(DCACHE_WAY_WIDTH);
    // Observe the actual enabled RAM ports, not a downstream mux/hold.
    assign obs_tag_read_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.read_enable_i;
    assign obs_tag_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.read_address_i;
    assign obs_tag_data = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.read_data_o;
    assign obs_tag_write_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.write_enable_i;
    assign obs_tag_write_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.write_address_i;
    assign obs_tag_write_data = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_tag.u_ram.write_data_i;
    assign obs_data_write_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_enable_i;
    assign obs_data_write_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_address_i;
    assign obs_data_write_line = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_data_i;
    assign obs_result_line = dut.u_rv_cache_top.pipe_rd_line_Q3H;
    assign obs_data_read_en = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_enable_i;
    assign obs_data_address = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_address_i;
    assign obs_data_line = dut.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.read_data_o;
    assign obs_lookup_valid = dut.u_rv_cache_top.pipe_lu_req_Q1H.valid;
    assign obs_kill = dut.lu_kill_Q2H;
    assign obs_held_word_valid = dut.forwarded_hold_valid;
    assign obs_store_quota_hold = dut.store_quota_miss || dut.store_hold;
    assign obs_fill_waiting = dut.fill_waiting;
    assign obs_tq_lookup = dut.u_rv_cache_top.pipe_lu_req_Q2H.valid;
    assign obs_tag_rsp = dut.u_rv_cache_top.pipe_tag_rsp_Q2H.valid;
    assign obs_early_rd_miss = dut.u_rv_cache_top.pipe_early_lu_rsp_Q2H.rd_miss;
    assign obs_req_merged = dut.u_rv_cache_top.req_merged;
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
