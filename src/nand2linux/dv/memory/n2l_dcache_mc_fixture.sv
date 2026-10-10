`include "src/common/rtl/macros.vh"
// Simulation memory always returns on the late-response interface.
module n2l_dcache_mc_fixture #(
    // D-cache geometry under test (n2l_cache_pkg "Geometry"): log2 sets
    // (8 = 256 sets, the product default; 6 = 64 sets, the small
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
    output logic obs_kill,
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
    output  logic                             ram_wr_ready,
    output  n2l_cache_pkg::t_cache_wr_free     ram_wr_free,
    output n2l_pkg::t_mem_line_req            line_req,
    output  n2l_pkg::t_mem_line_resp           line_resp,
    // The registered response of a latency > 0 read (no request path)
    output  logic                             line_late,
    output  logic [n2l_pkg::CACHE_LINE_W-1:0]  line_late_line,
    // Fill offer remains valid until accepted; returned identity is independent
    // of the current offer and survives out-of-order MC demand selection.
    output logic fill_req_ready,
    output logic [2:0] fill_req_id,
    output logic fill_req_demand,
    output logic fill_promote_valid,
    output logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_promote_line,
    output logic [2:0] fill_late_id,
    output logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_late_addr,
    output n2l_pkg::t_mem_line_req            fill_req,
    output  n2l_pkg::t_mem_line_resp           fill_resp,
    output  logic                             fill_late,
    output  logic [n2l_pkg::CACHE_LINE_W-1:0]  fill_late_line,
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
    output logic                             clean_busy,
    // DV-only traffic source establishes a legal full-WB starting state.
    // Never overlaps a cache eviction; all later service uses the real MC.
    input n2l_pkg::t_mem_line_wr pressure_write,
    output logic mc_drained,
    output logic writes_pending,
    output logic sdram_req_valid, sdram_req_write,
    output logic [25:0] sdram_req_address,
    output logic [127:0] sdram_req_data,
    output logic [15:0] sdram_req_mask,
    input logic sdram_req_ready, sdram_resp_valid, sdram_idle,
    input logic [127:0] sdram_resp_data
);
    n2l_pmon_dcache_fixture #(.DCACHE_SET_ADRS_WIDTH(DCACHE_SET_ADRS_WIDTH), .DCACHE_WAY_WIDTH(DCACHE_WAY_WIDTH)) cache (.*);
    n2l_pkg::t_pmon_events unused_mc_events;
    n2l_pkg::t_mem_line_resp unused_fetch_resp;
    logic unused_fetch_ready, unused_data_ready, unused_fetch_late, unused_same_cycle;
    logic [127:0] unused_fetch_line;
    logic [2:0] unused_fetch_id;
    n2l_pkg::t_mem_line_wr mc_write;
    assign mc_write = pressure_write.valid ? pressure_write : wr_line_req;
    `N2A_ASSERT_ERROR_NEVER(fixture_write_collision, clk, rst, pressure_write.valid && wr_line_req.valid)
    logic [1:0] unused_fetch_queue_count;
    logic [2:0] unused_fill_queue_count;
    n2l_mem_ctrl mc (
        .return_delivered(3'b000), .posted_write_permission(1'b0), .cpu_tick(1'b1), .fetch_queue_count(unused_fetch_queue_count), .fill_queue_count(unused_fill_queue_count),
        .clk(clk), .rst(rst), .pmon_events(unused_mc_events),
        .fetch_line_req('0), .fetch_line_resp(unused_fetch_resp),
        .fetch_late(unused_fetch_late), .fetch_late_line(unused_fetch_line),
        .fetch_req_ready(unused_fetch_ready), .fetch_req_id(3'd0), .fetch_late_id(unused_fetch_id),
        .data_line_req(line_req), .data_line_resp(line_resp),
        .data_late(line_late), .data_late_line(line_late_line), .data_req_ready(unused_data_ready),
        .fill_line_req(fill_req), .fill_line_resp(fill_resp),
        .fill_late(fill_late), .fill_late_line(fill_late_line),
        .fill_req_ready(fill_req_ready), .fill_req_id(fill_req_id), .fill_req_demand(fill_req_demand),
        .fill_promote_valid(fill_promote_valid), .fill_promote_line(fill_promote_line),
        .fill_late_id(fill_late_id), .fill_late_addr(fill_late_addr),
        .wr_req_Q103H(wr_req_Q103H), .wr_line_req(mc_write), .wr_ready(ram_wr_ready), .wr_free(ram_wr_free),
        .resp_same_cycle(unused_same_cycle), .writes_pending(writes_pending),
        .quiesce(1'b0), .drained(mc_drained),
        .sdram_req_valid(sdram_req_valid), .sdram_req_write(sdram_req_write),
        .sdram_req_address(sdram_req_address), .sdram_req_data(sdram_req_data), .sdram_req_mask(sdram_req_mask),
        .sdram_req_ready(sdram_req_ready), .sdram_resp_valid(sdram_resp_valid),
        .sdram_resp_data(sdram_resp_data), .sdram_idle(sdram_idle),
        .sdram_initialized(1'b1), .sdram_refresh_count(32'd0)
    );
endmodule
