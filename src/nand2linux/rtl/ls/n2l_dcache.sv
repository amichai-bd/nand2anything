`include "src/common/rtl/macros.vh"
// Data-side cache adapter (MAS_cache.md)
//----------------------------------------------------------
// Wraps the data cache (n2l_cache_top, DATA_SIDE) behind the core's memory
// ports, mapped onto n2l_ctrl's hold layer instead of a whole-core freeze:
// 1. A Q103 request reads tags at its accepting edge. Q104 compares them
//    and enables one selected 128-bit line read, available in Q105.
// 2. The Q105 miss response freezes the pipeline until its owning fill
//    arrives. Admission credits prevent a younger RAM response being lost.
// 3. The walker's PTE read that misses raises pte_retry_Q105H in the same
//    cycle (the walker drops the walk and restarts when busy_Q102H clears).
// 4. An lr/sc/amo slot is warmed up before its sequence starts (its READ
//    and MODIFY then hit): ready_Q102H for an atomic lookup means "the line
//    is present" (rv_atomic cannot be frozen).
// 5. Stores are posted: a write hit updates the line in pipe Q3H, a write
//    miss allocates through the TQ merge buffer (write-back, write-allocate).
// 6. Dirty evictions leave through the posted line-write channel; fills come
//    back through the line-read channel (one outstanding: ready_Q102H waits).
// 7. Host reads look through the D-cache with a non-allocating probe
//    (write-back coherence for DV); I-cache refills read RAM directly, their
//    coherence with stores is fence.i's clean (item 8).
// 8. fence.i cleans the cache (clean_start): once nothing older is in
//    flight it sweeps the sets with CACHE_CLEAN_LU lookups, back to back
//    while write-buffer credit remains, writing each modified line back and
//    keeping it valid; the core, host reads and the I-cache's fence sweep
//    wait for clean_busy to drop.
// 9. +rv_cache_pkg::CACHE_DISABLE (enable = 0): a bypass around the idle cache (a load or
//    PTE read is one RAM line read, a store one posted word write; a one-line
//    latch serves the walker's same-cycle retry and the atomic warm-up).
//----------------------------------------------------------
// Loop rule: ready_Q102H, busy_Q102H, mem_hold_Q105H, and pte_retry_Q105H
// depend on flops and on the lookup address only, never on the lookup
// qualifiers or on the memory's response valid path through them.
// VIPT: an ordinary load/store lookup carries no address (the core
// translates it in Q103H, after admission): its admission assumes RAM and
// is the same for every address; the lookup address is the walker's PTE or
// the held lr/sc/amo's registered physical address. An admitted ordinary
// access that is not issued in Q103H (an MMIO access, or one the core
// replays) frees its slot: only an issued access becomes a Q104H owner.
//----------------------------------------------------------


module n2l_dcache #(
    // D-side geometry (n2l_cache_pkg "Geometry"): one way within the 4 KiB
    // page. 256 sets x 4 ways = 16 KiB by default, 64 sets = 4 KiB
    parameter int SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH
) (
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

    // Access side (n2l_bus, Q103H) and the Q105H answer
    input  logic                             ready_Q103H,
    input  n2l_pkg::t_mem_word_req            req_Q103H,
    // Positioned byte lanes of the validated ordinary load; PTEs use all lanes.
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
    input  logic                             ram_resp_same_cycle,
    // The memory takes a posted word write next cycle (the SDRAM
    // backend's write buffer; constant 1 on the flat RAM); the bypass
    // store's admission honours it
    input  logic                             ram_wr_ready,
    // Free write-buffer entries (n2l_mem_ctrl wr_free): the fence.i clean's
    // reservation per clean in flight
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

    // fence.i (wiki/src/nand2linux/platform/MAS.md "D-cache clean"): the
    // pulse starts the clean; it sweeps once the I-cache has no fetch in
    // flight (clean_fetch_quiet); clean_busy holds the core and the
    // I-cache's sweep until the last write-back has been posted
    // Back-to-back admission (#304): the Q104H ordinary RAM access is not a
    // proved hit (nor a quota-safe store): a younger device access in Q103H
    // must wait (n2l_soc replays it), it cannot be cancelled like a lookup
    output logic                             older_unresolved_Q104H,
    input  logic                             clean_start,
    input  logic                             clean_fetch_quiet,
    output logic                             clean_busy
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    // The cache proper
    n2l_cache_pkg::t_cache_req        core2cache_req;
    logic              cache_ready;
    logic              write_complete;
    n2l_cache_pkg::t_cache_rd_rsp     cache2core_rsp;
    logic              tq_idle;
    logic              pipe_hit_Q3H;
    logic              pipe_miss_Q3H;
    n2l_cache_pkg::t_cache_word       pipe_rd_word_Q3H;
    n2l_cache_pkg::t_cache_cl         unused_pipe_rd_line_Q3H;  // (the I-cache probe's line, removed with #242)
    n2l_cache_pkg::t_cache_req_tag    pipe_tag_Q3H;
    n2l_cache_pkg::t_cache_lu_opcode  pipe_lu_op_Q3H;
    logic              pipe_probe_Q3H;
    n2l_cache_pkg::t_cache_fm_req     cache2fm_req_Q3H;
    n2l_cache_pkg::t_cache_fm_rd_rsp  fm2cache_rd_rsp;
    logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] tq_free_count;

    // Access decode
    logic [n2l_pkg::RV_ADDR_W-1:0]         acc_addr;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] acc_line;
    logic [1:0]                           acc_word;
    logic                                 acc_valid;
    logic                                 acc_read;
    logic                                 acc_pte;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] lookup_line;
    logic                                 lookup_is_ram;
    logic [1:0]                           host_word;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] host_line;

    // fence.i clean sequencer
    n2l_cache_pkg::t_cache_clean_state clean_state_Q1H, next_clean_state_Q1H;
    logic [SET_ADRS_WIDTH:0]   clean_ptr_Q1H, next_clean_ptr_Q1H;   // MSB: every set issued
    logic [SET_ADRS_WIDTH-1:0] clean_set_Q2H, clean_issue_set;
    logic [1:0] clean_owed;
    logic clean_issue, clean_repeat, clean_sets_done, clean_Q2H, clean_Q3H, clean_dirty_Q2H, clean_dirty_Q3H;
    logic clean_sweeping, pipe_drained, busy_access;
    n2l_cache_pkg::t_cache_lu_req clean_lu_req;
    logic [n2l_pkg::RV_XLEN-1:0] clean_count, clean_cycle_count, clean_line_count;

    // Issue arbiter (one lookup per cycle into the cache)
    logic core_issue;
    logic warm_issue;
    logic host_issue;
    logic bypass;

    // Metadata crosses tag Q2 and selected-data Q3 with its request.
    logic                                 iss_valid_Q2H;
    logic iss_valid_Q3H;
    n2l_cache_pkg::t_cache_req_tag                       iss_tag_Q2H;
    n2l_cache_pkg::t_cache_req_tag iss_tag_Q3H;
    logic                                 iss_read_Q2H;
    logic iss_read_Q3H;
    logic                                 iss_write_Q2H;
    logic iss_write_Q3H;
    logic [1:0]                           iss_word_Q2H;
    logic [1:0] iss_word_Q3H;
    logic                                 iss_merged_Q2H;
    logic iss_merged_Q3H;
    logic                                 req_merged;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] iss_line_Q2H;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] iss_line_Q3H;
    logic                                 answered_Q3H;
    logic                                 miss_now_Q3H;    // a miss requests its fill in this response cycle
    logic                                 core_rd_miss_Q3H;
    logic                                 pte_rd_miss_Q3H;

    // A core read miss holds the core until its line lands
    logic              hold_wait_Q1H;
    logic              next_hold_wait_Q1H;
    logic              hold_rsp_now;
    logic              hold_early;
    logic              hold_from_tq;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] hold_line_Q1H;
    logic [1:0]                           hold_word_Q1H;
    logic                                 hold_merged_Q1H;
    n2l_cache_pkg::t_cache_word       hold_word;

    logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] pending_store_lines;
    logic store_quota_miss, store_hold, next_store_hold, store_hold_wait;
    logic ordinary_ram_Q103H, ordinary_ram_Q104H, ordinary_ram_Q105H;
    logic ordinary_ram_pending;
    logic ordinary_tag_hit_Q104H;
    logic ordinary_ram_admission_blocked;
    logic fill_waiting;
    logic b2b_store_room, b2b_behind_store_Q104H;
    // Back-to-back cancel/replay (#304)
    logic hold_onset_Q3H, lu_kill_Q2H, replay_issue;
    logic replay_wait_Q1H, replay_ready_Q1H, replay_Q2H, replay_Q3H;
    n2l_cache_pkg::t_cache_req replay_req_Q1H;
    n2l_cache_pkg::t_cache_tag_rsp pipe_tag_rsp_Q2H;
    logic next_ordinary_ram_Q103H;
    assign next_ordinary_ram_Q103H = lookup_valid_Q102H && ready_Q102H && !lookup_pte_Q102H && !lookup_atomic_Q102H;
    `N2A_DFF_RST_EN(ordinary_ram_Q103H,
        next_ordinary_ram_Q103H,
        clk, ready_Q103H, rst, 1'b0)
    logic next_ordinary_ram_Q104H;
    assign next_ordinary_ram_Q104H = ordinary_ram_Q103H && acc_valid;
    `N2A_DFF_RST_EN(ordinary_ram_Q104H, next_ordinary_ram_Q104H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(ordinary_ram_Q105H, ordinary_ram_Q104H, clk, ready_Q103H, rst, 1'b0)
    assign ordinary_ram_pending = ordinary_ram_Q103H || ordinary_ram_Q104H || ordinary_ram_Q105H;
    // A proved ordinary hit returns its admission credit before retirement.
    // With II2, that hit retires on the edge the next owner reads its tags,
    // before any later selected-data read can replace the old RAM output.
    // A merged request belongs to the outstanding TQ fill, not this tag hit.
    assign ordinary_tag_hit_Q104H = !bypass && ordinary_ram_Q104H && !iss_merged_Q2H &&
        pipe_tag_rsp_Q2H.valid && pipe_tag_rsp_Q2H.hit && !pipe_tag_rsp_Q2H.probe &&
        (pipe_tag_rsp_Q2H.tag == n2l_cache_pkg::CACHE_REQ_CORE) &&
        ((pipe_tag_rsp_Q2H.lu_op == n2l_cache_pkg::CACHE_RD_LU) ||
         (pipe_tag_rsp_Q2H.lu_op == n2l_cache_pkg::CACHE_WR_LU));
    // Back-to-back (II1) admission (#304, platform MAS "Back-to-back
    // admission"): an ordinary access enters while the previous one is in
    // Q103 (its hit or miss unknown). At most one unresolved access is ever
    // older than it: a Q104 access must be a proved hit, or a store miss
    // that cannot trip the four-line store quota (at most two pending store
    // lines). When the Q103 access then starts a core hold in Q3H (a load
    // miss or a quota store), the younger lookup is in the cache's Q2H: it
    // is cancelled there (lu_kill_Q2H) and re-issued from the replay slot
    // once it reaches Q105. A ready TQ fill keeps its lookup slot (back to
    // back core lookups would starve it into fill_force and refuse an
    // admitted access), and nothing is admitted while a replay is pending.
    // Terms are flops only (the loop rule above).
    assign b2b_store_room = (pending_store_lines <= ($bits(pending_store_lines))'(2)) && !fill_waiting;
    assign b2b_behind_store_Q104H = ordinary_ram_Q104H && iss_write_Q2H && !iss_merged_Q2H && b2b_store_room;
    assign older_unresolved_Q104H = !bypass && ordinary_ram_Q104H && !ordinary_tag_hit_Q104H && !b2b_behind_store_Q104H;
    assign ordinary_ram_admission_blocked = (ordinary_ram_Q103H && fill_waiting) ||
        (ordinary_ram_Q104H && !ordinary_tag_hit_Q104H && !b2b_behind_store_Q104H) ||
        replay_wait_Q1H || replay_ready_Q1H || replay_Q2H;


    // Atomic warm-up
    logic                                 warm_valid_Q1H;
    logic                                 next_warm_valid_Q1H;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] warm_line_Q1H;
    logic                                 warm_pending_Q1H;
    logic                                 next_warm_pending_Q1H;
    logic                                 warm_match;
    logic                                 warm_hit_Q3H;
    logic                                 warm_fill_rsp;

    // Probe and host bookkeeping
    logic host_pending_Q1H;
    logic host_ram_read_Q1H;      // probe miss: the host word comes from RAM
    logic host_ram_wait_Q1H;      // that RAM line read is outstanding (latency > 0)
    logic host_bypass_issue;
    logic byp_core_read_expected_Q1H;   // a core read lookup admitted last cycle, not latched: it issues now
    logic byp_core_write_expected_Q1H;  // a store lookup admitted last cycle: its posted write is on the bus now
    logic [1:0] host_word_Q1H;

    // Far memory: accepted owners retain IDs and addresses until response;
    // requested fills remain pending until their installation lookup.
    logic                                 fill_outstanding_Q1H;
    logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] fill_pending_count_Q1H;
    logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] next_fill_pending_count_Q1H;
    logic                                 fill_installing_Q3H;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0] fill_owned, next_fill_owned;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_owner_line [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY];
    logic                                 fill_request;
    logic                                 evict_request;
    // Five unaccepted offers. Accepted reads move to the MC independently;
    // the TQ keeps returned data, so this queue holds metadata only.
    localparam int FILL_QUEUE_DEPTH = 5;
    localparam int FILL_QUEUE_INDEX_W = $clog2(FILL_QUEUE_DEPTH);
    logic [FILL_QUEUE_INDEX_W-1:0] fill_q_read, next_fill_q_read;
    logic [FILL_QUEUE_INDEX_W-1:0] fill_q_write, next_fill_q_write;
    logic [$clog2(FILL_QUEUE_DEPTH+1)-1:0] fill_q_count, next_fill_q_count;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_q_line [FILL_QUEUE_DEPTH];
    logic [2:0] fill_q_id [FILL_QUEUE_DEPTH];
    logic fill_q_demand [FILL_QUEUE_DEPTH];
    logic fill_q_push, fill_q_pop;
    logic                                 fm_buf_valid_Q1H;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fm_buf_line_Q1H;
    logic                                 fill_start;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_start_line;
    n2l_cache_pkg::t_cache_fm_rd_rsp                     next_fm2cache_rd_rsp;

    // Bypass: one RAM read outstanding and the one-line latch
    logic                                 byp_pending_Q1H;
    logic [2:0]                           byp_kind_Q1H;   // 0 core, 1 pte, 2 warm, 3 host
    logic [1:0]                           byp_word_Q1H;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] byp_line_Q1H;
    logic                                 byp_rsp_now;
    logic                                 byp_core_rd_Q104H;
    logic                                 byp_core_rd_same_cycle_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0]           byp_word_Q104H;
    // Two-line latch: the two PTE lines of one walk survive each other, as
    // they do in a 4-way set with the caches on (the walk restarts from
    // level 1 after a dropped PTE read; found by the caches-off latency-8
    // Linux boot, where a one-line latch made level 1 retry twice)
    logic [1:0]                           byp_latch_valid_Q1H;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] byp_latch_line_Q1H [0:1];
    n2l_cache_pkg::t_cache_cl              byp_latch_data_Q1H [0:1];
    logic                                 byp_latch_mru_Q1H;   // the entry used last
    logic [1:0]                           next_byp_latch_valid;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] next_byp_latch_line [0:1];
    n2l_cache_pkg::t_cache_cl              next_byp_latch_data [0:1];
    logic                                 next_byp_latch_mru;
    logic [1:0]                           byp_latch_hit_acc;
    logic [1:0]                           byp_latch_hit_lookup;
    logic                                 byp_latch_match_acc;
    logic                                 byp_latch_match_lookup;
    logic                                 byp_latch_acc_sel;
    logic                                 byp_latch_victim;
    logic [1:0]                           byp_latch_store_drop;
    logic                                 byp_issue_core;
    logic                                 byp_issue_pte;
    logic                                 byp_issue_warm;
    logic                                 byp_issue_host;
    logic                                 byp_read_word_Q104H_valid;

    logic has_lines_Q1H;
    logic byp_latch_load;
    logic acc_pte_Q104H;
    logic warm_line_read_Q2H;
    logic warm_line_read_Q3H;
    logic [n2l_pkg::RV_XLEN-1:0] byp_word_reg_Q104H;

    // DV-visible counters (MAS_cache.md "DV Hooks")
    logic [n2l_pkg::RV_XLEN-1:0] hit_count;
    logic [n2l_pkg::RV_XLEN-1:0] miss_count;
    logic [n2l_pkg::RV_XLEN-1:0] fill_count;
    logic [n2l_pkg::RV_XLEN-1:0] read_count;
    logic [n2l_pkg::RV_XLEN-1:0] write_hit_count;
    logic [n2l_pkg::RV_XLEN-1:0] write_miss_count;
    logic [n2l_pkg::RV_XLEN-1:0] evict_count;
    logic [n2l_pkg::RV_XLEN-1:0] host_read_count;
    logic [n2l_pkg::RV_XLEN-1:0] hold_cycle_count;

    //----------------------------------------------------------
    // Decode
    //----------------------------------------------------------

    assign bypass    = !enable;
    assign acc_addr  = {req_Q103H.word_idx[n2l_pkg::RV_ADDR_W-3:0], 2'b00};
    assign acc_line  = acc_addr[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W];
    assign acc_word  = acc_addr[3:2];
    assign acc_valid = req_Q103H.rd_en || req_Q103H.wr_en;
    assign acc_read  = req_Q103H.rd_en;
    // The walker checks and reads its PTE in one cycle (rv_mmu.sv
    // mmu_Q102H.check_valid with mmu_mem_req_valid_Q103H): the access is
    // the walker's when the check is up now
    assign acc_pte = lookup_pte_Q102H;
    assign lookup_line   = lookup_addr_Q102H[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W];
    assign lookup_is_ram = n2l_pkg::mem_addr_in_region(lookup_addr_Q102H, n2l_pkg::N2L_RAM_BASE_ADDR,
                                                      n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_RAM_SIZE_BYTES));
    assign host_word = host_rd_req.word_idx[1:0];
    assign host_line = host_rd_req.word_idx[n2l_pkg::RV_ADDR_W-3:2];

    //----------------------------------------------------------
    // Ready and busy (Q102H)
    //----------------------------------------------------------

    assign warm_match             = warm_valid_Q1H && (warm_line_Q1H == lookup_line);
    assign byp_latch_hit_lookup[0] = byp_latch_valid_Q1H[0] && (byp_latch_line_Q1H[0] == lookup_line);
    assign byp_latch_hit_lookup[1] = byp_latch_valid_Q1H[1] && (byp_latch_line_Q1H[1] == lookup_line);
    assign byp_latch_match_lookup  = |byp_latch_hit_lookup;

    // Ordinary cache accesses reserve two pipeline credits and wait for any
    // held CPU owner, but can proceed during older store fills. PTE/atomic
    // accesses additionally drain pending fills; atomics need a warmed line.
    // Bypass requires no RAM read outstanding; an atomic or the walker's PTE
    // at latency > 0 needs the latch.
    always_comb begin
        if ((lookup_pte_Q102H || lookup_atomic_Q102H) && !lookup_is_ram)
            ready_Q102H = 1'b1;
        else if (clean_busy)
            ready_Q102H = 1'b0;
        else if (!bypass)
            ready_Q102H = !(lookup_pte_Q102H || lookup_atomic_Q102H ? ordinary_ram_pending :
                            ordinary_ram_admission_blocked) && cache_ready && (tq_free_count >= 2) &&
                          !miss_now_Q3H && !hold_wait_Q1H && !store_hold &&
                          (!(lookup_pte_Q102H || lookup_atomic_Q102H) ||
                           (!fill_outstanding_Q1H && !fm_buf_valid_Q1H && !fill_request &&
                            (fill_pending_count_Q1H == '0))) &&
                          (!lookup_atomic_Q102H || warm_match);
        else
            // (and no bypass core read issuing this cycle, known from last cycle's admitted lookup:
            // a slot admitted now would sit in Q103H through that read's
            // hold with neither the latch, its own read, nor a hold to
            // serve it in the landing cycle; found by the latency-8
            // caches-off Linux boot: two back-to-back loads of one line,
            // the second returned a stale word. Only flops feed this term)
            ready_Q102H = !ordinary_ram_pending && !byp_pending_Q1H && !byp_core_read_expected_Q1H && !host_bypass_issue &&
                          (!lookup_write_Q102H || ram_wr_ready) &&
                          (lookup_write_Q102H || ram_resp_same_cycle || !lookup_atomic_Q102H || byp_latch_match_lookup) &&
                          (!lookup_pte_Q102H || ram_resp_same_cycle || byp_latch_match_lookup);
    end
    // Busy until every requested fill is installed (a lookup in the FILL
    // lookup's Q2H reads the tags before their write; from its Q3H it hits):
    // the walker's dropped PTE read restarts once and then hits
    // (a core access issued now is answered after two read edges and may miss:
    // busy from the issue, so a
    // walk never starts into a cycle whose admission a miss could refuse)
    // (in bypass, a core or host read issuing this cycle counts as busy like
    // core_issue does in cache mode: a walk that started into it had its
    // first PTE check refused and paid a retry that was not a miss, breaking
    // the per-level bound; found by the caches-off latency-8 Linux boot)
    assign busy_access = store_hold || ordinary_ram_pending || iss_valid_Q2H || core_issue || miss_now_Q3H || fill_request || fm_buf_valid_Q1H ||
                        fill_outstanding_Q1H || (fill_pending_count_Q1H != '0) ||
                        byp_pending_Q1H || (bypass && (byp_core_read_expected_Q1H || host_bypass_issue)) ||
                        warm_pending_Q1H || hold_wait_Q1H ||
                        replay_wait_Q1H || replay_ready_Q1H || replay_Q2H || replay_Q3H;
    assign busy_Q102H = busy_access || clean_busy;
    // Fill owners and the pending count remain live through the Q3 data
    // write and dirty-victim handoff. All other pipeline, probe and response
    // obligations must also finish before reset may stop us.
    // This completion predicate does not change lookup busy/ready or gate
    // admitted requests: the MC must capture the final eviction normally.
    assign pipe_drained = !busy_access && (tq_free_count == ($bits(tq_free_count))'(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY)) &&
                     !host_pending_Q1H && !fill_outstanding_Q1H &&
                     !iss_valid_Q2H && !iss_valid_Q3H && !fill_installing_Q3H && !evict_request &&
                     !cache2core_rsp.valid && !write_complete && !forwarded_hold_valid;
    assign drained = pipe_drained && !clean_busy;

    //----------------------------------------------------------
    // fence.i clean (cache mode)
    //----------------------------------------------------------

    // DRAIN: everything older than the fence finishes first (stores waiting
    // in a merge buffer install their fill, an older probe answers), the
    // I-cache has no fetch in flight, and nothing is issuing this cycle (a
    // new host read waits for the whole clean). SWEEP: one CACHE_CLEAN_LU per
    // set and cycle; a clean writes back its set's first dirty way and, when
    // another dirty way remains (clean_more in Q2H), the same set is looked
    // up again in the next issue slot (the pipe's Q3-to-Q2 set forwarding
    // shows it the cleared bit), so a fence costs one lookup per set plus one
    // per further dirty way of a set. Credit: each clean in flight reserves
    // one write-buffer entry until its write-back is counted by the MC: a
    // clean issues when the dirty cleans in Q2H/Q3H plus itself fit the free
    // entries (ram_wr_free); a full buffer stalls the sweep, which resumes
    // and rewinds to a set whose repeat it missed. The sweep ends when every
    // set has been issued and no clean is in Q2H or Q3H (the last write-back
    // posted). Caches off: there is nothing to clean. The I-cache's sweep,
    // and so every post-fence fetch, waits for clean_busy to drop.
    assign clean_busy      = clean_state_Q1H != n2l_cache_pkg::CACHE_CLEAN_IDLE;
    assign clean_sweeping  = clean_state_Q1H == n2l_cache_pkg::CACHE_CLEAN_SWEEP;
    assign clean_dirty_Q2H = clean_Q2H && pipe_tag_rsp_Q2H.dirty_evict;
    assign clean_repeat    = clean_Q2H && pipe_tag_rsp_Q2H.clean_more;
    assign clean_owed      = 2'(clean_dirty_Q2H) + 2'(clean_dirty_Q3H);
    assign clean_sets_done = clean_ptr_Q1H[SET_ADRS_WIDTH];
    assign clean_issue_set = clean_repeat ? clean_set_Q2H : clean_ptr_Q1H[SET_ADRS_WIDTH-1:0];
    assign clean_issue     = clean_sweeping && (clean_repeat || !clean_sets_done) &&
                             ($bits(ram_wr_free)'(clean_owed) < ram_wr_free);
    always_comb begin
        next_clean_state_Q1H = clean_state_Q1H;
        unique case (clean_state_Q1H)
            n2l_cache_pkg::CACHE_CLEAN_IDLE:
                if (clean_start) next_clean_state_Q1H = n2l_cache_pkg::CACHE_CLEAN_DRAIN;
            n2l_cache_pkg::CACHE_CLEAN_DRAIN:
                if (pipe_drained && (bypass || clean_fetch_quiet) && !core2cache_req.valid)
                    next_clean_state_Q1H = bypass ? n2l_cache_pkg::CACHE_CLEAN_IDLE : n2l_cache_pkg::CACHE_CLEAN_SWEEP;
            n2l_cache_pkg::CACHE_CLEAN_SWEEP:
                if (clean_sets_done && !clean_issue && !clean_Q2H && !clean_Q3H)
                    next_clean_state_Q1H = n2l_cache_pkg::CACHE_CLEAN_IDLE;
            default:
                next_clean_state_Q1H = n2l_cache_pkg::CACHE_CLEAN_IDLE;
        endcase
    end
    `N2A_DFF_RST_VAL(clean_state_Q1H, next_clean_state_Q1H, clk, rst, n2l_cache_pkg::CACHE_CLEAN_IDLE)
    // The next new set: advanced by each new issue, rewound to the Q2H set
    // when its repeat could not issue, cleared when a clean starts
    always_comb begin
        next_clean_ptr_Q1H = clean_ptr_Q1H;
        if (clean_start)
            next_clean_ptr_Q1H = '0;
        else if (clean_issue && !clean_repeat)
            next_clean_ptr_Q1H = clean_ptr_Q1H + 1'b1;
        else if (clean_repeat && !clean_issue)
            next_clean_ptr_Q1H = {1'b0, clean_set_Q2H};
    end
    `N2A_DFF_RST(clean_ptr_Q1H, next_clean_ptr_Q1H, clk, rst)
    `N2A_DFF_RST(clean_Q2H, clean_issue, clk, rst)
    `N2A_DFF_RST(clean_Q3H, clean_Q2H, clk, rst)
    `N2A_DFF_RST(clean_dirty_Q3H, clean_dirty_Q2H, clk, rst)
    `N2A_DFF_RST_EN(clean_set_Q2H, clean_issue_set, clk, clean_issue, rst, '0)
    always_comb begin
        clean_lu_req       = '0;
        clean_lu_req.valid = clean_issue;
        clean_lu_req.lu_op = n2l_cache_pkg::CACHE_CLEAN_LU;
        clean_lu_req.address[n2l_cache_pkg::CACHE_LSB_SET +: SET_ADRS_WIDTH] = clean_issue_set;
    end

    //----------------------------------------------------------
    // Issue arbiter (cache mode)
    //----------------------------------------------------------

    // The core's access first (it was promised by ready_Q102H), then an
    // atomic warm-up, then a host read; the latter two leave an entry for the
    // core (three free) and one host read at a time
    // (only on an advancing edge: a core lookup's Q3H answer then meets its
    // own Q105; ready_Q103H is !pipe_hold, so this also covers a debug halt)
    assign core_issue   = !bypass && acc_valid && ready_Q103H;
    // (nothing issues while a core read misses or is held: the TQ would
    // cancel a lookup behind a read miss)
    // (a warm-up may miss and fill: never while a fill is outstanding or
    // about to be requested, like ready_Q102H)
    assign warm_issue   = !ordinary_ram_pending && !bypass && !clean_busy && lookup_valid_Q102H && lookup_atomic_Q102H && lookup_is_ram && !warm_match &&
                          !warm_pending_Q1H && !core_issue && cache_ready && (tq_free_count >= 3) &&
                          !fill_outstanding_Q1H && !fm_buf_valid_Q1H && !fill_request && !miss_now_Q3H && !mem_hold_Q105H;
    // (a host probe is non-allocating: issued while a store miss's fill is
    // outstanding, buffered, pending, or about to be requested it would miss
    // and read the memory's stale line while the store's bytes wait in the
    // merge buffer; serialized behind every pending fill, so a host read
    // after a retired store observes it at any latency; found by the
    // riscv-tests signature read-back on the SDRAM backend; only flops
    // and pipe state in the term)
    assign host_issue   = !ordinary_ram_pending && !bypass && !clean_busy && host_rd_req.rd_en && !host_pending_Q1H && !core_issue && !warm_issue &&
                          cache_ready && (tq_free_count >= 3) && !mem_hold_Q105H &&
                          !fill_outstanding_Q1H && !fm_buf_valid_Q1H && (fill_pending_count_Q1H == '0) &&
                          !fill_request && !miss_now_Q3H;

    always_comb begin
        core2cache_req         = '0;
        core2cache_req.byte_en = 4'hf;
        if (replay_issue) begin
            core2cache_req = replay_req_Q1H;
        end else if (core_issue) begin
            core2cache_req.valid   = 1'b1;
            core2cache_req.tag     = acc_pte ? n2l_cache_pkg::CACHE_REQ_PTE : n2l_cache_pkg::CACHE_REQ_CORE;
            core2cache_req.opcode  = req_Q103H.wr_en ? n2l_cache_pkg::CACHE_WR_OP : n2l_cache_pkg::CACHE_RD_OP;
            core2cache_req.address = acc_addr;
            core2cache_req.data    = req_Q103H.wr_word;
            core2cache_req.byte_en = req_Q103H.wr_en ? req_Q103H.lane_wr_en :
                                      (acc_pte ? 4'hf : read_byte_en_Q103H);
        end else if (warm_issue) begin
            core2cache_req.valid   = 1'b1;
            core2cache_req.tag     = n2l_cache_pkg::CACHE_REQ_WARM;
            core2cache_req.opcode  = n2l_cache_pkg::CACHE_RD_OP;
            core2cache_req.address = {lookup_line, 4'b0000};
        end else if (host_issue) begin
            core2cache_req.valid   = 1'b1;
            core2cache_req.tag     = n2l_cache_pkg::CACHE_REQ_HOST;
            core2cache_req.opcode  = n2l_cache_pkg::CACHE_RD_OP;
            core2cache_req.address = {host_line, host_word, 2'b00};
            core2cache_req.probe   = 1'b1;
        end
    end

    // What was issued (the pipe answers it now)
    logic next_iss_valid_Q2H;
    assign next_iss_valid_Q2H = core2cache_req.valid;
    `N2A_DFF_RST(iss_valid_Q2H, next_iss_valid_Q2H, clk, rst)
    logic next_iss_valid_Q3H;
    assign next_iss_valid_Q3H = iss_valid_Q2H && !lu_kill_Q2H;
    `N2A_DFF_RST(iss_valid_Q3H, next_iss_valid_Q3H, clk, rst)
    n2l_cache_pkg::t_cache_req_tag next_iss_tag_Q2H;
    assign next_iss_tag_Q2H = core2cache_req.tag;
    `N2A_DFF_RST(iss_tag_Q2H, next_iss_tag_Q2H, clk, rst)
    `N2A_DFF_RST(iss_tag_Q3H, iss_tag_Q2H, clk, rst)
    logic next_iss_read_Q2H;
    assign next_iss_read_Q2H = core2cache_req.valid && (core2cache_req.opcode == n2l_cache_pkg::CACHE_RD_OP);
    `N2A_DFF_RST(iss_read_Q2H, next_iss_read_Q2H, clk, rst)
    `N2A_DFF_RST(iss_read_Q3H, iss_read_Q2H, clk, rst)
    logic next_iss_write_Q2H;
    assign next_iss_write_Q2H = core2cache_req.valid && (core2cache_req.opcode == n2l_cache_pkg::CACHE_WR_OP);
    `N2A_DFF_RST(iss_write_Q2H, next_iss_write_Q2H, clk, rst)
    `N2A_DFF_RST(iss_write_Q3H, iss_write_Q2H, clk, rst)
    logic [1:0] next_iss_word_Q2H;
    assign next_iss_word_Q2H = core2cache_req.address[3:2];
    `N2A_DFF_RST(iss_word_Q2H, next_iss_word_Q2H, clk, rst)
    `N2A_DFF_RST(iss_word_Q3H, iss_word_Q2H, clk, rst)
    // The TQ admits (allocates or merges) the pipe's registered Q2H lookup
    assign iss_merged_Q2H = req_merged;
    `N2A_DFF_RST(iss_merged_Q3H, iss_merged_Q2H, clk, rst)
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] next_iss_line_Q2H;
    assign next_iss_line_Q2H = core2cache_req.address[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W];
    `N2A_DFF_RST(iss_line_Q2H, next_iss_line_Q2H, clk, rst)
    `N2A_DFF_RST(iss_line_Q3H, iss_line_Q2H, clk, rst)

    //----------------------------------------------------------
    // Q3H answers (the core's Q105H)
    //----------------------------------------------------------

    assign answered_Q3H     = iss_valid_Q3H && (pipe_hit_Q3H || pipe_miss_Q3H) && (pipe_lu_op_Q3H != n2l_cache_pkg::CACHE_FILL_LU);
    assign miss_now_Q3H     = answered_Q3H && pipe_miss_Q3H && !pipe_probe_Q3H;
    // A covered merged load owns the normal Q105 response even though the
    // array lookup misses. It must not create a hold that waits for a fill
    // whose read indication was already discharged by the TQ snapshot.
    logic core_merged_rsp_Q3H;
    assign core_merged_rsp_Q3H = iss_valid_Q3H && iss_read_Q3H && iss_merged_Q3H &&
                               (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_CORE) &&
                               cache2core_rsp.valid && !cache2core_rsp.probe_miss &&
                               (cache2core_rsp.tag == n2l_cache_pkg::CACHE_REQ_CORE) &&
                               (pipe_lu_op_Q3H == n2l_cache_pkg::CACHE_RD_LU) &&
                               (cache2core_rsp.address[n2l_pkg::RV_ADDR_W-1:2] == {iss_line_Q3H, iss_word_Q3H});
    assign core_rd_miss_Q3H = answered_Q3H && iss_read_Q3H && (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_CORE) &&
                             pipe_miss_Q3H && !core_merged_rsp_Q3H;
    // The TQ response pulses independently of the CPU pipeline advance, and
    // with back-to-back admission (#304) a younger lookup's selected-data
    // read replaces the data RAM output the cycle after a hit answers. If
    // Q105 is held when a core read answers (a hit's word or a covered
    // merge's response), preserve its word until that owner can consume it;
    // later reads, fill installation or merge-buffer updates must not
    // replace it.
    logic forwarded_hold_valid, next_forwarded_hold_valid;
    logic [n2l_pkg::RV_XLEN-1:0] forwarded_hold_word, capture_word;
    logic capture_forwarded_hold, core_rd_hit_Q3H;
    assign core_rd_hit_Q3H = answered_Q3H && iss_read_Q3H && (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_CORE) &&
                             pipe_hit_Q3H;
    assign capture_forwarded_hold = (core_merged_rsp_Q3H || core_rd_hit_Q3H) && !ready_Q103H && !forwarded_hold_valid;
    assign capture_word = core_merged_rsp_Q3H ? cache2core_rsp.data : pipe_rd_word_Q3H;
    assign next_forwarded_hold_valid = !ready_Q103H && (forwarded_hold_valid || capture_forwarded_hold);
    `N2A_DFF_RST(forwarded_hold_valid, next_forwarded_hold_valid, clk, rst)
    `N2A_DFF_RST_EN(forwarded_hold_word, capture_word, clk, capture_forwarded_hold, rst, '0)
    // Q102 has no translated line address, so reserve a speculative lookup
    // even at the four-store quota. Hits and same-line merges retire normally.
    // A fifth distinct miss occupies a pipeline reservation and holds Q105
    // until an older line installs; it cannot retire and admit another owner.
    assign store_quota_miss = answered_Q3H && iss_write_Q3H && !iss_merged_Q3H &&
        (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_CORE) && pipe_miss_Q3H &&
        (pending_store_lines >= ($bits(pending_store_lines))'(4));
    assign store_hold_wait = store_hold && (pending_store_lines > ($bits(pending_store_lines))'(4));
    assign next_store_hold = store_quota_miss || store_hold_wait;
    `N2A_DFF_RST(store_hold, next_store_hold, clk, rst)

    // Back-to-back cancel and replay (#304). A core hold starts in Q3H (a
    // load miss or a quota store); the only younger ordinary lookup then in
    // flight is the cache's Q2H one (admission above). It is cancelled and
    // its request, kept in the replay slot from its issue, is re-issued when
    // it reaches Q105 (the pipeline advances past the older access); Q105
    // holds until the re-issued lookup answers in Q3H like any core access.
    // Generally: a core lookup in Q2H whose owner does not advance this edge
    // (Q105 is held, for any reason) would answer in Q3H before reaching
    // Q105, so it is cancelled and replayed (not the replay itself, which
    // the Q105 hold is waiting for)
    assign hold_onset_Q3H = core_rd_miss_Q3H || store_quota_miss;
    assign lu_kill_Q2H    = !ready_Q103H && iss_valid_Q2H && !replay_Q2H &&
                            (iss_tag_Q2H == n2l_cache_pkg::CACHE_REQ_CORE);
    `N2A_DFF_RST_EN(replay_req_Q1H, core2cache_req, clk, core_issue, rst, '0)
    logic next_replay_wait_Q1H, next_replay_ready_Q1H;
    assign next_replay_wait_Q1H  = lu_kill_Q2H || (replay_wait_Q1H && !ready_Q103H);
    assign next_replay_ready_Q1H = (replay_wait_Q1H && ready_Q103H) || (replay_ready_Q1H && !replay_issue);
    `N2A_DFF_RST(replay_wait_Q1H, next_replay_wait_Q1H, clk, rst)
    `N2A_DFF_RST(replay_ready_Q1H, next_replay_ready_Q1H, clk, rst)
    assign replay_issue = replay_ready_Q1H && cache_ready && (tq_free_count >= ($bits(tq_free_count))'(1));
    `N2A_DFF_RST(replay_Q2H, replay_issue, clk, rst)
    `N2A_DFF_RST(replay_Q3H, replay_Q2H, clk, rst)
    assign pte_rd_miss_Q3H  = answered_Q3H && iss_read_Q3H && (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_PTE) && pipe_miss_Q3H;
    assign warm_hit_Q3H     = answered_Q3H && (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_WARM) && pipe_hit_Q3H;
    assign warm_fill_rsp    = cache2core_rsp.valid && (cache2core_rsp.tag == n2l_cache_pkg::CACHE_REQ_WARM) && !cache2core_rsp.probe_miss;

    // The held core read (its line and word, and whether it joined an
    // older entry's fill). A read with its own entry is served the cycle its
    // line lands (no merged bytes can exist: the core is frozen); a read
    // that joined an older entry (a store's) is served by that entry's fill
    // response, which carries the merged bytes and the read's word offset
    `N2A_DFF_RST_EN(hold_line_Q1H, iss_line_Q3H, clk, core_rd_miss_Q3H, rst, '0)
    `N2A_DFF_RST_EN(hold_word_Q1H, iss_word_Q3H, clk, core_rd_miss_Q3H, rst, '0)
    `N2A_DFF_RST_EN(hold_merged_Q1H, iss_merged_Q3H, clk, core_rd_miss_Q3H, rst, '0)
    assign hold_early   = hold_wait_Q1H && !hold_merged_Q1H && next_fm2cache_rd_rsp.valid &&
                          (next_fm2cache_rd_rsp.address[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W] == hold_line_Q1H);
    assign hold_from_tq = hold_wait_Q1H && cache2core_rsp.valid && (cache2core_rsp.tag == n2l_cache_pkg::CACHE_REQ_CORE) &&
                          !cache2core_rsp.probe_miss &&
                          (cache2core_rsp.address[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W] == hold_line_Q1H);
    assign hold_rsp_now = hold_early || hold_from_tq;
    assign next_hold_wait_Q1H = core_rd_miss_Q3H ? 1'b1 : (hold_rsp_now ? 1'b0 : hold_wait_Q1H);
    `N2A_DFF_RST(hold_wait_Q1H, next_hold_wait_Q1H, clk, rst)
    assign hold_word = hold_early ? n2l_cache_pkg::cache_word_of_line(next_fm2cache_rd_rsp.data, hold_word_Q1H)
                                  : cache2core_rsp.data;

    logic byp_core_rd_Q105H, acc_pte_Q105H, byp_valid_Q105H;
    logic [n2l_pkg::RV_XLEN-1:0] byp_word_Q105H;
    logic byp_complete_Q105H;
    `N2A_DFF_RST_EN(byp_core_rd_Q105H, byp_core_rd_Q104H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(acc_pte_Q105H, acc_pte_Q104H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(byp_valid_Q105H, byp_read_word_Q104H_valid, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(byp_word_Q105H, byp_word_Q104H, clk, ready_Q103H, rst, '0)
    assign byp_complete_Q105H = byp_valid_Q105H || (byp_rsp_now && (byp_kind_Q1H == 3'd0));

    // Bypass answers
    assign byp_rsp_now = byp_pending_Q1H && line_late;

    // The pipeline freezes while a core read has no data yet (cache miss,
    // or a bypass read still in flight); the walker's missing PTE is retried
    assign mem_hold_Q105H  = store_quota_miss || store_hold_wait || core_rd_miss_Q3H || (hold_wait_Q1H && !hold_rsp_now) ||
                             replay_ready_Q1H || replay_Q2H ||
                             (bypass && byp_core_rd_Q105H && !acc_pte_Q105H && !byp_complete_Q105H);
    assign pte_retry_Q105H = pte_rd_miss_Q3H ||
                             (byp_core_rd_Q105H && bypass && !byp_complete_Q105H && acc_pte_Q105H);
    // (in bypass a read without its word yet also freezes the core unless it
    // is the walker's, which drops the walk instead)

    // The Q105H word: a hit's word, the served fill's word, or the bypass word
    always_comb begin
        if (bypass)
            rd_word_Q105H = byp_valid_Q105H ? byp_word_Q105H :
                n2l_cache_pkg::cache_word_of_line(line_late_line, byp_word_Q1H);
        else if (forwarded_hold_valid)
            rd_word_Q105H = forwarded_hold_word;
        else if (hold_rsp_now)
            rd_word_Q105H = hold_word;
        else if (core_merged_rsp_Q3H)
            rd_word_Q105H = cache2core_rsp.data;
        else
            rd_word_Q105H = pipe_rd_word_Q3H;
    end

    // Atomic warm-up bookkeeping: a hit or a fill for the WARM tag makes the
    // line present; the atomic's READ (a core read of that line) or a fill
    // landing anywhere (a possible eviction) drops it
    assign next_warm_pending_Q1H = warm_issue ? 1'b1 : ((warm_hit_Q3H || warm_fill_rsp) ? 1'b0 : warm_pending_Q1H);
    `N2A_DFF_RST(warm_pending_Q1H, next_warm_pending_Q1H, clk, rst)
    always_comb begin
        next_warm_valid_Q1H = warm_valid_Q1H;
        if (warm_hit_Q3H || warm_fill_rsp || (bypass && byp_rsp_now && (byp_kind_Q1H == 3'd2)))
            next_warm_valid_Q1H = 1'b1;
        else if ((core_issue && (acc_line == warm_line_Q1H)) || (bypass && byp_issue_core) ||
                 (!bypass && fill_installing_Q3H && (pipe_tag_Q3H != n2l_cache_pkg::CACHE_REQ_WARM)))
            next_warm_valid_Q1H = 1'b0;
    end
    `N2A_DFF_RST(warm_valid_Q1H, next_warm_valid_Q1H, clk, rst)
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] next_warm_line_Q1H;
    assign next_warm_line_Q1H = bypass ? byp_line_Q1H : iss_line_Q3H;
    logic warm_line_capture;
    assign warm_line_capture = warm_hit_Q3H || warm_fill_rsp || (bypass && byp_rsp_now && (byp_kind_Q1H == 3'd2));
    `N2A_DFF_RST_EN(warm_line_Q1H, next_warm_line_Q1H, clk,
                warm_line_capture, rst, '0)

    //----------------------------------------------------------
    // Host reads
    //----------------------------------------------------------

    // Host read: a probe hit answers at once; a miss (or bypass) reads RAM,
    // answered in the same cycle at latency 0, else by the late line
    logic next_host_pending_Q1H;
    assign next_host_pending_Q1H = (host_issue || host_bypass_issue) ? 1'b1 : (host_rd_done ? 1'b0 : host_pending_Q1H);
    `N2A_DFF_RST(host_pending_Q1H, next_host_pending_Q1H, clk, rst)
    logic host_capture;
    assign host_capture = host_issue || host_bypass_issue;
    `N2A_DFF_RST_EN(host_word_Q1H, host_word, clk, host_capture, rst, '0)
    always_comb begin
        host_rd_done = 1'b0;
        host_rd_word = '0;
        if (!bypass && answered_Q3H && (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_HOST) && pipe_hit_Q3H) begin
            host_rd_done = 1'b1;
            host_rd_word = pipe_rd_word_Q3H;
        end else if (host_ram_read_Q1H && ram_resp_same_cycle) begin
            host_rd_done = 1'b1;
            host_rd_word = n2l_cache_pkg::cache_word_of_line(line_resp.line, host_word_Q1H);
        end else if ((host_ram_wait_Q1H || (byp_pending_Q1H && (byp_kind_Q1H == 3'd3))) && line_late) begin
            host_rd_done = 1'b1;
            host_rd_word = n2l_cache_pkg::cache_word_of_line(line_late_line, host_word_Q1H);
        end
    end
    // A host probe that missed continues as a RAM line read
    assign host_ram_read_Q1H = !bypass && answered_Q3H && (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_HOST) && pipe_miss_Q3H;
    logic next_host_ram_wait_Q1H;
    assign next_host_ram_wait_Q1H = (host_ram_read_Q1H && !ram_resp_same_cycle) ? 1'b1 : (line_late ? 1'b0 : host_ram_wait_Q1H);
    `N2A_DFF_RST(host_ram_wait_Q1H, next_host_ram_wait_Q1H, clk, rst)

    //----------------------------------------------------------
    // Far memory (cache mode): fills and dirty evictions
    //----------------------------------------------------------

    assign fill_request  = !bypass && cache2fm_req_Q3H.valid && (cache2fm_req_Q3H.opcode == n2l_cache_pkg::CACHE_FILL_REQ_OP);
    assign evict_request = !bypass && cache2fm_req_Q3H.valid && (cache2fm_req_Q3H.opcode == n2l_cache_pkg::CACHE_DIRTY_EVICT_OP);

    // The dirty eviction is posted to RAM in its cycle
    assign wr_line_req.valid     = evict_request;
    assign wr_line_req.line_addr = cache2fm_req_Q3H.address[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W];
    assign wr_line_req.line      = cache2fm_req_Q3H.data;

    // Retain offers locally until memory accepts. Empty-queue fall-through
    // preserves same-cycle memory service; accepted owners progress independently.
    // Every line remains uniquely owned by its TQ entry through installation.
    assign fm_buf_valid_Q1H = fill_q_count != '0;
    assign fm_buf_line_Q1H = fill_q_line[fill_q_read];
    assign fill_start = fill_req.valid && fill_req_ready;
    assign fill_req_id = fm_buf_valid_Q1H ? fill_q_id[fill_q_read] : cache2fm_req_Q3H.tq_id;
    // Demand promotion is a priority hint only: it never creates, removes or
    // reorders ownership of a fill, it only marks a queued line as demand. The
    // core request arrives late in the CPU cycle, so the hint is registered
    // one CPU cycle before both fill queues (here and in the MC) compare it
    // against their current lines. A stale hint matches nothing or marks the
    // same line, so no fill is lost or duplicated.
    logic fill_promote_live;
    assign fill_promote_live = core2cache_req.valid && !core2cache_req.probe &&
        (core2cache_req.opcode == n2l_cache_pkg::CACHE_RD_OP);
    `N2A_DFF_RST(fill_promote_valid, fill_promote_live, clk, rst)
    `N2A_DFF_RST_EN(fill_promote_line, core2cache_req.address[n2l_pkg::RV_ADDR_W-1:4],
        clk, fill_promote_live, rst, '0)
    assign fill_req_demand = (fm_buf_valid_Q1H ? fill_q_demand[fill_q_read] : iss_read_Q3H) ||
        (fill_promote_valid && (fill_promote_line == fill_start_line));
    assign fill_start_line = fm_buf_valid_Q1H ? fm_buf_line_Q1H :
        cache2fm_req_Q3H.address[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W];
    assign fill_q_pop = fill_start && fm_buf_valid_Q1H;
    assign fill_q_push = fill_request && !(fill_start && !fm_buf_valid_Q1H);
    assign next_fill_q_count = fill_q_count + ($bits(fill_q_count))'(fill_q_push) -
        ($bits(fill_q_count))'(fill_q_pop);
    assign next_fill_q_read = !fill_q_pop ? fill_q_read :
        ((fill_q_read == FILL_QUEUE_INDEX_W'(FILL_QUEUE_DEPTH-1)) ? '0 : fill_q_read + 1'b1);
    assign next_fill_q_write = !fill_q_push ? fill_q_write :
        ((fill_q_write == FILL_QUEUE_INDEX_W'(FILL_QUEUE_DEPTH-1)) ? '0 : fill_q_write + 1'b1);
    `N2A_DFF_RST(fill_q_count, next_fill_q_count, clk, rst)
    `N2A_DFF_RST(fill_q_read, next_fill_q_read, clk, rst)
    `N2A_DFF_RST(fill_q_write, next_fill_q_write, clk, rst)
    generate
        genvar fill_slot;
        for (fill_slot = 0; fill_slot < FILL_QUEUE_DEPTH; fill_slot++) begin : gen_fill_queue
            logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] line_q;
            logic capture;
            logic demand_q, next_demand;
            logic [2:0] id_q;
            assign capture = fill_q_push && (fill_q_write == FILL_QUEUE_INDEX_W'(fill_slot));
            assign fill_q_line[fill_slot] = line_q;
            assign fill_q_id[fill_slot] = id_q;
            assign fill_q_demand[fill_slot] = demand_q;
            assign next_demand = capture ? (iss_read_Q3H ||
                (fill_promote_valid && (fill_promote_line == cache2fm_req_Q3H.address[n2l_pkg::RV_ADDR_W-1:4]))) :
                (demand_q || (fill_promote_valid && (fill_promote_line == line_q)));
            `N2A_DFF_RST(demand_q, next_demand, clk, rst)
            `N2A_DFF_RST_EN(id_q, cache2fm_req_Q3H.tq_id, clk, capture, rst, '0)
            `N2A_DFF_RST_EN(line_q,
                cache2fm_req_Q3H.address[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W],
                clk, capture, rst, '0)
        end
    endgenerate
    assign fill_req.valid     = fm_buf_valid_Q1H || fill_request;
    assign fill_req.line_addr = fill_start_line;
    assign line_req.valid     = host_ram_read_Q1H || byp_issue_core || byp_issue_pte || byp_issue_warm || byp_issue_host;
    assign line_req.line_addr = host_ram_read_Q1H ? iss_line_Q3H :
                                byp_issue_core    ? acc_line :
                                (byp_issue_pte || byp_issue_warm) ? lookup_line : host_line;

    // Retain each accepted TQ owner until its response. The response selects
    // its saved line by ID, never by the currently offered request.
    always_comb begin
        next_fill_owned = fill_owned;
        if (fill_late) next_fill_owned[fill_late_id] = 1'b0;
        if (fill_start && !ram_resp_same_cycle) next_fill_owned[fill_req_id] = 1'b1;
    end
    `N2A_DFF_RST(fill_owned, next_fill_owned, clk, rst)
    assign fill_outstanding_Q1H = |fill_owned;
    generate
        genvar owner_slot;
        for (owner_slot = 0; owner_slot < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; owner_slot++) begin : gen_fill_owners
            logic capture;
            logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] line_q;
            assign capture = fill_start && (fill_req_id == 3'(owner_slot));
            assign fill_owner_line[owner_slot] = line_q;
            `N2A_DFF_RST_EN(line_q, fill_start_line, clk, capture, rst, '0)
            `N2A_ASSERT_ERROR_NEVER(dcache_evict_owned_fill, clk, rst,
                evict_request && fill_owned[owner_slot] && (wr_line_req.line_addr == line_q))
        end
    endgenerate

    // Requested fills remain pending through the FILL completion at Q3H.
    assign fill_installing_Q3H = pipe_lu_op_Q3H == n2l_cache_pkg::CACHE_FILL_LU;
    assign next_fill_pending_count_Q1H = fill_pending_count_Q1H + ($bits(fill_pending_count_Q1H))'(fill_request) -
        ($bits(fill_pending_count_Q1H))'(fill_installing_Q3H);
    `N2A_DFF_RST(fill_pending_count_Q1H, next_fill_pending_count_Q1H, clk, rst)

    // The fill response is presented to the TQ the cycle the memory answers
    // (the requesting entry takes it while reporting its miss, or in
    // MB_WAIT_FILL), with no register stage in between
    always_comb begin
        next_fm2cache_rd_rsp         = '0;
        next_fm2cache_rd_rsp.valid   = !bypass && ((fill_start && ram_resp_same_cycle) || fill_late);
        next_fm2cache_rd_rsp.address = ram_resp_same_cycle ? {fill_start_line, 4'b0000} : {fill_owner_line[fill_late_id], 4'b0000};
        next_fm2cache_rd_rsp.data    = ram_resp_same_cycle ? fill_resp.line : fill_late_line;
    end
    assign fm2cache_rd_rsp = next_fm2cache_rd_rsp;

    // Has anything ever been filled (host-write assertion)
    logic next_has_lines_Q1H;
    assign next_has_lines_Q1H = has_lines_Q1H || (!bypass && fill_installing_Q3H) ||
                            (!bypass && cache2core_rsp.valid && !cache2core_rsp.probe_miss);
    `N2A_DFF_RST(has_lines_Q1H, next_has_lines_Q1H, clk, rst)
    assign any_valid = has_lines_Q1H && !bypass;

    //----------------------------------------------------------
    // Bypass (enable = 0): RAM directly, with the one-line latch
    //----------------------------------------------------------

    assign byp_latch_hit_acc[0] = byp_latch_valid_Q1H[0] && (byp_latch_line_Q1H[0] == acc_line);
    assign byp_latch_hit_acc[1] = byp_latch_valid_Q1H[1] && (byp_latch_line_Q1H[1] == acc_line);
    assign byp_latch_match_acc  = |byp_latch_hit_acc;
    assign byp_latch_acc_sel    = byp_latch_hit_acc[1];
    // A core read not in the latch reads RAM (one outstanding); a store is
    // posted; the walker's PTE line (its check drops until the latch holds
    // it, latency > 0), a warm-up, or a host read reads RAM when the port
    // is free
    assign byp_issue_core = bypass && acc_read && !byp_latch_match_acc && !byp_pending_Q1H;
    assign byp_issue_pte  = bypass && lookup_valid_Q102H && lookup_pte_Q102H && lookup_is_ram && !ram_resp_same_cycle &&
                            !byp_latch_match_lookup && !byp_pending_Q1H && !acc_valid;
    assign byp_issue_warm = bypass && lookup_valid_Q102H && lookup_atomic_Q102H && lookup_is_ram &&
                            !byp_latch_match_lookup && !byp_pending_Q1H && !acc_valid && !byp_issue_pte;
    // (a presented PTE check or atomic warm-up keeps the host out, judged
    // from the lookup's kind qualifiers alone, never from lookup_valid_Q102H:
    // lookup_valid carries the CSR redirect, and ready/busy feed the
    // interrupt gate that produces it, so the valid would close a loop; the
    // UNOPTFLAT lint check reports exactly that loop)
    assign host_bypass_issue = bypass && host_rd_req.rd_en && !host_pending_Q1H && !byp_pending_Q1H &&
                               !byp_core_read_expected_Q1H && !byp_core_write_expected_Q1H &&
                               !lookup_pte_Q102H && !lookup_atomic_Q102H;
    // (a host line read never shares a cycle with a posted word write:
    // n2l_ram does not merge them; the store in Q103H now was a write lookup
    // admitted last cycle, a flop)
    logic next_byp_core_write_expected_Q1H;
    assign next_byp_core_write_expected_Q1H = bypass && lookup_valid_Q102H && ready_Q102H && lookup_write_Q102H &&
                                              !lookup_pte_Q102H && !lookup_atomic_Q102H;
    `N2A_DFF_RST(byp_core_write_expected_Q1H,
             next_byp_core_write_expected_Q1H, clk, rst)
    // The registered expectation replaces the Q103H request record in the
    // ready/busy terms: that record also carries the walker's PTE read, whose
    // valid depends on ready through pte_retry, so any use of it in ready
    // closes a combinational loop (Verilator UNOPTFLAT).
    // A core read admitted with its line not latched issues in the next cycle
    logic next_byp_core_read_expected_Q1H;
    // (an ordinary lookup has no address: the expectation is conservative,
    // and an access that hits the latch, or is not issued, ends it unused)
    assign next_byp_core_read_expected_Q1H = bypass && lookup_valid_Q102H && ready_Q102H && !lookup_write_Q102H && !lookup_pte_Q102H &&
             !lookup_atomic_Q102H;
    `N2A_DFF_RST(byp_core_read_expected_Q1H,
             next_byp_core_read_expected_Q1H, clk, rst)
    assign byp_issue_host = host_bypass_issue;

    logic next_byp_pending_Q1H;
    assign next_byp_pending_Q1H = (line_req.valid && bypass && !ram_resp_same_cycle) ? 1'b1 :
                              (byp_rsp_now ? 1'b0 : byp_pending_Q1H);
    `N2A_DFF_RST(byp_pending_Q1H, next_byp_pending_Q1H, clk, rst)
    logic [2:0] next_byp_kind_Q1H;
    assign next_byp_kind_Q1H = byp_issue_core ? 3'd0 : byp_issue_pte ? 3'd1 : byp_issue_warm ? 3'd2 : 3'd3;
    logic byp_capture;
    assign byp_capture = line_req.valid && bypass;
    `N2A_DFF_RST_EN(byp_kind_Q1H, next_byp_kind_Q1H, clk,
                byp_capture, rst, '0)
    logic [1:0] next_byp_word_Q1H;
    assign next_byp_word_Q1H = byp_issue_core ? acc_word : host_word;
    `N2A_DFF_RST_EN(byp_word_Q1H, next_byp_word_Q1H, clk, byp_capture, rst, '0)
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] next_byp_line_Q1H;
    assign next_byp_line_Q1H = line_req.line_addr;
    `N2A_DFF_RST_EN(byp_line_Q1H, next_byp_line_Q1H, clk, byp_capture, rst, '0)

    // The latch: the walker's PTE lines and the atomic warm-up line only (a
    // store to a latched line drops it); an ordinary core or host read keeps
    // its own in-flight response and hold path and never allocates here, so
    // the two entries always hold a walk's level-1 and level-0 lines and
    // ordinary loads cannot evict them. A line lands in an invalid entry,
    // else in the one not used last
    assign byp_latch_load   = bypass && (((line_req.valid && ram_resp_same_cycle) && (byp_issue_pte || byp_issue_warm)) ||
                                         (byp_rsp_now && ((byp_kind_Q1H == 3'd1) || (byp_kind_Q1H == 3'd2))));
    assign byp_latch_victim = !byp_latch_valid_Q1H[0] ? 1'b0 :
                              !byp_latch_valid_Q1H[1] ? 1'b1 : !byp_latch_mru_Q1H;
    assign byp_latch_store_drop[0] = bypass && req_Q103H.wr_en && byp_latch_valid_Q1H[0] && (acc_line == byp_latch_line_Q1H[0]);
    assign byp_latch_store_drop[1] = bypass && req_Q103H.wr_en && byp_latch_valid_Q1H[1] && (acc_line == byp_latch_line_Q1H[1]);
    // Two-line bypass latch, one indexed entry written per load.
    // Next state: a store drop clears an entry, a load then (re)fills the
    // victim, so a load of a dropped entry leaves it valid, as before.
    always_comb begin
        next_byp_latch_valid = byp_latch_valid_Q1H;
        next_byp_latch_mru   = byp_latch_mru_Q1H;
        for (int i = 0; i < 2; i++) begin
            next_byp_latch_line[i] = byp_latch_line_Q1H[i];
            next_byp_latch_data[i] = byp_latch_data_Q1H[i];
        end
        if (byp_latch_store_drop[0]) next_byp_latch_valid[0] = 1'b0;
        if (byp_latch_store_drop[1]) next_byp_latch_valid[1] = 1'b0;
        if (byp_latch_load) begin
            next_byp_latch_valid[byp_latch_victim] = 1'b1;
            next_byp_latch_line[byp_latch_victim]  = ram_resp_same_cycle ? line_req.line_addr : byp_line_Q1H;
            next_byp_latch_data[byp_latch_victim]  = ram_resp_same_cycle ? line_resp.line : line_late_line;
            next_byp_latch_mru = byp_latch_victim;
        end else if (bypass && acc_read && byp_latch_match_acc) begin
            next_byp_latch_mru = byp_latch_acc_sel;
        end
    end
    `N2A_DFF_RST(byp_latch_valid_Q1H, next_byp_latch_valid, clk, rst)
    `N2A_DFF_RST(byp_latch_mru_Q1H, next_byp_latch_mru, clk, rst)
    // Line and data entries are not reset; they change only on a load
    logic byp_latch_write;
    assign byp_latch_write = !rst && byp_latch_load;
    `N2A_DFF_ARRAY_EN(byp_latch_line_Q1H, next_byp_latch_line, clk, byp_latch_write)
    `N2A_DFF_ARRAY_EN(byp_latch_data_Q1H, next_byp_latch_data, clk, byp_latch_write)

    // The bypass Q104H word: registered from the same-cycle response or the
    // latch at Q103H, or the response landing now for a read in flight
    logic next_byp_core_rd_Q104H;
    assign next_byp_core_rd_Q104H = bypass && acc_read;
    `N2A_DFF_RST(byp_core_rd_Q104H, next_byp_core_rd_Q104H, clk, rst)
    `N2A_DFF_RST(acc_pte_Q104H, acc_pte, clk, rst)
    logic next_byp_core_rd_same_cycle_Q104H;
    assign next_byp_core_rd_same_cycle_Q104H = bypass && acc_read && (byp_latch_match_acc || ram_resp_same_cycle);
    `N2A_DFF_RST(byp_core_rd_same_cycle_Q104H, next_byp_core_rd_same_cycle_Q104H, clk, rst)
    logic [n2l_pkg::RV_XLEN-1:0] next_byp_word_reg_Q104H;
    assign next_byp_word_reg_Q104H = byp_latch_match_acc ? n2l_cache_pkg::cache_word_of_line(byp_latch_data_Q1H[byp_latch_acc_sel], acc_word)
                                    : n2l_cache_pkg::cache_word_of_line(line_resp.line, acc_word);
    `N2A_DFF_RST_EN(byp_word_reg_Q104H,
                next_byp_word_reg_Q104H,
                clk, next_byp_core_rd_Q104H, rst, '0)
    assign byp_read_word_Q104H_valid = byp_core_rd_same_cycle_Q104H || (byp_rsp_now && (byp_kind_Q1H == 3'd0));
    assign byp_word_Q104H = byp_core_rd_same_cycle_Q104H ? byp_word_reg_Q104H
                                                         : n2l_cache_pkg::cache_word_of_line(line_late_line, byp_word_Q1H);

    // Bypass stores are posted word writes; cache-mode stores never reach RAM
    assign wr_req_Q103H.rd_en      = 1'b0;
    assign wr_req_Q103H.wr_en      = bypass && req_Q103H.wr_en;
    assign wr_req_Q103H.word_idx   = req_Q103H.word_idx;
    assign wr_req_Q103H.lane_wr_en = req_Q103H.lane_wr_en;
    assign wr_req_Q103H.wr_word    = req_Q103H.wr_word;

    //----------------------------------------------------------
    // The cache
    //----------------------------------------------------------

    n2l_cache_top #(.DATA_SIDE (1'b1), .SET_ADRS_WIDTH (SET_ADRS_WIDTH), .WAY_WIDTH (WAY_WIDTH)) u_rv_cache_top (
        .i_lookup_cancel_Q3H (1'b0),
        .clk              (clk),
        .rst              (rst),
        .clear            (1'b0),
        .lu_kill_Q2H      (lu_kill_Q2H),
        .core2cache_req   (core2cache_req),
        .ready            (cache_ready),
        .tags_ready       (init_done),
        .write_complete   (write_complete),
        .cache2core_rsp   (cache2core_rsp),
        .tq_idle          (tq_idle),
        .fill_waiting     (fill_waiting),
        .tq_free_count    (tq_free_count),
        .pending_store_lines (pending_store_lines),
        .install_ready (ram_wr_ready),
        .req_merged       (req_merged),
        .pipe_tag_rsp_Q2H (pipe_tag_rsp_Q2H),
        .pipe_hit_Q3H     (pipe_hit_Q3H),
        .pipe_miss_Q3H    (pipe_miss_Q3H),
        .pipe_rd_word_Q3H (pipe_rd_word_Q3H),
        .pipe_rd_line_Q3H (unused_pipe_rd_line_Q3H),
        .pipe_tag_Q3H     (pipe_tag_Q3H),
        .pipe_lu_op_Q3H   (pipe_lu_op_Q3H),
        .pipe_probe_Q3H   (pipe_probe_Q3H),
        .cache2fm_req_Q3H (cache2fm_req_Q3H),
        .fm2cache_rd_rsp  (fm2cache_rd_rsp),
        .clean_lu_req     (clean_lu_req)
    );

    //----------------------------------------------------------
    // Counters
    //----------------------------------------------------------

    logic [n2l_pkg::RV_XLEN-1:0] next_hit_count;
    assign next_hit_count = hit_count + 1'b1;
    logic count_hit;
    assign count_hit = answered_Q3H && iss_read_Q3H && pipe_hit_Q3H && ((iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_CORE) || (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_PTE));
    `N2A_DFF_RST_EN(hit_count, next_hit_count, clk,
                count_hit, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_miss_count;
    assign next_miss_count = miss_count + 1'b1;
    logic count_miss;
    assign count_miss = core_rd_miss_Q3H || pte_rd_miss_Q3H;
    `N2A_DFF_RST_EN(miss_count, next_miss_count, clk, count_miss, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_fill_count;
    assign next_fill_count = fill_count + 1'b1;
    logic count_fill;
    assign count_fill = fm2cache_rd_rsp.valid;
    `N2A_DFF_RST_EN(fill_count, next_fill_count, clk, count_fill, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_read_count;
    assign next_read_count = read_count + 1'b1;
    logic count_read;
    assign count_read = acc_read && ready_Q103H && !mem_hold_Q105H;
    `N2A_DFF_RST_EN(read_count, next_read_count, clk, count_read, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_write_hit_count;
    assign next_write_hit_count = write_hit_count + 1'b1;
    logic count_write_hit;
    assign count_write_hit = answered_Q3H && iss_write_Q3H && pipe_hit_Q3H;
    `N2A_DFF_RST_EN(write_hit_count, next_write_hit_count, clk, count_write_hit, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_write_miss_count;
    assign next_write_miss_count = write_miss_count + 1'b1;
    logic count_write_miss;
    assign count_write_miss = answered_Q3H && iss_write_Q3H && pipe_miss_Q3H;
    `N2A_DFF_RST_EN(write_miss_count, next_write_miss_count, clk, count_write_miss, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_evict_count;
    assign next_evict_count = evict_count + 1'b1;
    `N2A_DFF_RST_EN(evict_count, next_evict_count, clk, evict_request, rst, '0)
    // Back-to-back (#304): younger lookups cancelled and replayed
    logic [n2l_pkg::RV_XLEN-1:0] replay_count, next_replay_count;
    assign next_replay_count = replay_count + 1'b1;
    `N2A_DFF_RST_EN(replay_count, next_replay_count, clk, lu_kill_Q2H, rst, '0)
    // fence.i clean: cleans run, cycles busy, lines written back
    logic [n2l_pkg::RV_XLEN-1:0] next_clean_count, next_clean_cycle_count, next_clean_line_count;
    assign next_clean_count      = clean_count + 1'b1;
    assign next_clean_cycle_count = clean_cycle_count + 1'b1;
    assign next_clean_line_count = clean_line_count + 1'b1;
    `N2A_DFF_RST_EN(clean_count, next_clean_count, clk, clean_start, rst, '0)
    `N2A_DFF_RST_EN(clean_cycle_count, next_clean_cycle_count, clk, clean_busy, rst, '0)
    `N2A_DFF_RST_EN(clean_line_count, next_clean_line_count, clk, evict_request && clean_Q3H, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_host_read_count;
    assign next_host_read_count = host_read_count + 1'b1;
    `N2A_DFF_RST_EN(host_read_count, next_host_read_count, clk, host_rd_done, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_hold_cycle_count;
    assign next_hold_cycle_count = hold_cycle_count + 1'b1;
    `N2A_DFF_RST_EN(hold_cycle_count, next_hold_cycle_count, clk, mem_hold_Q105H, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    // An already promised younger request may follow only a proved hit.
    // Back-to-back (#304): when a core hold starts, no younger ordinary
    // access waits in Q103 (admission needed the older one proved in Q104);
    // the only younger lookup in flight is the Q2H one, which is cancelled
    `N2A_ASSERT_ERROR_NEVER(dcache_no_younger_ram_during_older_miss, clk, rst,
        ordinary_ram_Q103H && hold_onset_Q3H)
    `N2A_ASSERT_ERROR(dcache_kill_names_core_lookup, clk, rst,
        lu_kill_Q2H |-> (iss_valid_Q2H && (iss_tag_Q2H == n2l_cache_pkg::CACHE_REQ_CORE)))
    // One replay at a time, re-issued once, with Q105 held until it answers
    `N2A_ASSERT_ERROR_NEVER(dcache_replay_overlap, clk, rst,
        lu_kill_Q2H && (replay_wait_Q1H || replay_ready_Q1H || replay_Q2H || replay_Q3H))
    `N2A_ASSERT_ERROR(dcache_replay_holds_q105, clk, rst, replay_ready_Q1H |-> mem_hold_Q105H)
    `N2A_ASSERT_ERROR(dcache_replay_issue_ready, clk, rst, replay_issue |-> (replay_ready_Q1H && !core_issue))
    `N2A_ASSERT_ERROR_NEVER(dcache_replay_bypass, clk, rst, bypass && (lu_kill_Q2H || replay_ready_Q1H))
    // The data-RAM output replacement hazard (#304): a core read answered
    // in Q3H whose Q105 does not advance keeps its word in a register, so a
    // younger lookup's selected-data read can never change what Q105 reads;
    // and no core lookup is issued on a held edge
    `N2A_ASSERT_ERROR(dcache_held_answer_captured, clk, rst,
        $past(core_rd_hit_Q3H && !ready_Q103H && !rst) |-> forwarded_hold_valid)
    `N2A_ASSERT_ERROR(dcache_core_issue_advances, clk, rst, core_issue |-> ready_Q103H)
    // The only Q105 hold that is not this cache's is a debug halt, which
    // n2l_ctrl acknowledges only with no memory instruction in Q102..Q105.
    // A core answer in Q3H under such a hold is captured above; a core
    // lookup still in Q2H would need a replay that the foreign hold never
    // releases in order, so it must never coexist with one
    `N2A_ASSERT_ERROR_NEVER(dcache_foreign_hold_with_lookup, clk, rst,
        !ready_Q103H && !mem_hold_Q105H &&
        iss_valid_Q2H && (iss_tag_Q2H == n2l_cache_pkg::CACHE_REQ_CORE) && !replay_Q2H)
    // A core lookup reaches Q3H only on the edge its own Q105 consumes it
    `N2A_ASSERT_ERROR(dcache_core_answer_aligned, clk, rst,
        (answered_Q3H && (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_CORE) && !replay_Q3H) |->
            ($past(ready_Q103H) || $past(rst)))
    `N2A_ASSERT_ERROR(dcache_early_credit_has_owner, clk, rst,
        ordinary_tag_hit_Q104H |-> (ordinary_ram_Q104H && !bypass))
    `N2A_ASSERT_ERROR_KNOWN(dcache_ready_known, clk, rst, {ready_Q102H, busy_Q102H, mem_hold_Q105H, pte_retry_Q105H})
    `N2A_ASSERT_ERROR(dcache_drained_no_admission, clk, rst,
                 drained |-> !(line_req.valid || fill_req.valid || wr_req_Q103H.wr_en || wr_line_req.valid))
    // fence.i clean: one fence at a time; nothing but cleans enters the
    // cache during the sweep; a clean's write-back is the only one owed
    // (credit reserved at issue) and always finds its slot
    `N2A_ASSERT_ERROR_NEVER(dcache_clean_start_while_busy, clk, rst, clean_start && clean_busy)
    `N2A_ASSERT_ERROR_NEVER(dcache_clean_sweep_alone, clk, rst, clean_sweeping && core2cache_req.valid)
    // Cleans in flight never exceed the reserved credit: every write-back
    // still owed (a dirty clean in Q2H or Q3H) has a free buffer entry
    `N2A_ASSERT_ERROR(dcache_clean_owed_within_credit, clk, rst,
                 $bits(ram_wr_free)'(clean_owed) <= ram_wr_free)
    // A new host read never enters while a clean runs
    `N2A_ASSERT_ERROR_NEVER(dcache_clean_no_host_issue, clk, rst, clean_busy && host_issue)
    `N2A_ASSERT_ERROR(dcache_clean_evict_is_dirty_clean, clk, rst,
                 (clean_Q3H && evict_request) == clean_dirty_Q3H)
    `N2A_ASSERT_ERROR(dcache_clean_no_fill, clk, rst, clean_sweeping |-> !fill_request && !fill_req.valid)
    // The walker's check is neither a store nor an atomic (rv_ctrl)
    `N2A_ASSERT_ERROR_NEVER(dcache_pte_lookup_qualified, clk, rst,
                       lookup_pte_Q102H && (lookup_write_Q102H || lookup_atomic_Q102H))
    `N2A_ASSERT_ERROR_KNOWN(dcache_req_known, clk, rst, req_Q103H)
    // The promise of ready_Q102H: a core access issued into the cache is
    // accepted (never dropped by a busy queue)
    `N2A_ASSERT_ERROR(dcache_core_access_accepted, clk, rst,
                 (acc_valid && !bypass && !mem_hold_Q105H) |-> cache_ready)
    // The issued lookup is answered after two read edges or was cancelled
    // (never with the blocking adapters: asserted in the TQ)
    `N2A_ASSERT_ERROR(dcache_issue_answered, clk, rst,
                 iss_valid_Q3H |-> (pipe_hit_Q3H || pipe_miss_Q3H))
    `N2A_ASSERT_ERROR(dcache_fifth_store_is_held, clk, rst,
        (pending_store_lines > ($bits(pending_store_lines))'(4)) |-> store_hold)
    `N2A_ASSERT_ERROR(dcache_store_pending_bound, clk, rst,
        pending_store_lines <= ($bits(pending_store_lines))'(5))
    // A fill's dirty victim has the two-entry credit; a clean's write-back
    // its reserved entry
    `N2A_ASSERT_ERROR(dcache_dirty_victim_has_credit, clk, rst,
                 evict_request |-> (clean_Q3H ? (ram_wr_free != '0) : ram_wr_ready))
    // Bounded unaccepted requests and uniquely retained accepted owners.
    `N2A_ASSERT_ERROR_NEVER(dcache_fill_overflow, clk, rst, fill_q_push && !fill_q_pop && (fill_q_count == ($bits(fill_q_count))'(FILL_QUEUE_DEPTH)))
    `N2A_ASSERT_ERROR_NEVER(dcache_fill_owner_reused, clk, rst, fill_start && fill_owned[fill_req_id])
    `N2A_ASSERT_ERROR(dcache_fill_return_owned, clk, rst, fill_late |-> fill_owned[fill_late_id])
    `N2A_ASSERT_ERROR(dcache_fill_return_address, clk, rst,
        fill_late |-> (fill_late_addr == fill_owner_line[fill_late_id]))
    // Every installed fill was requested; at most the queue's depth pend
    `N2A_ASSERT_ERROR_NEVER(dcache_fill_pending_underflow, clk, rst,
                       fill_installing_Q3H && !fill_request && (fill_pending_count_Q1H == '0))
    `N2A_ASSERT_ERROR(dcache_fill_pending_bounded, clk, rst, fill_pending_count_Q1H <= ($bits(fill_pending_count_Q1H))'(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY))
    `N2A_ASSERT_ERROR_NEVER(dcache_line_channel_double_request, clk, rst,
                       (host_ram_read_Q1H + byp_issue_core + byp_issue_pte + byp_issue_warm + byp_issue_host) > 1)
    // The fill channel answers only the fill it was asked for
    `N2A_ASSERT_ERROR(dcache_fill_resp_expected, clk, rst,
                 fill_resp.valid |-> (fill_start || fill_outstanding_Q1H))
    // A PTE read is never bypassed while the caches are enabled, and the
    // walker's read is retried exactly when it missed
    `N2A_ASSERT_ERROR(dcache_pte_retry_is_miss, clk, rst,
                 (!bypass && pte_retry_Q105H) |-> pte_rd_miss_Q3H)
    // An atomic's READ hits: the warm-up made its line present
    `N2A_ASSERT_ERROR_NEVER(dcache_atomic_read_misses, clk, rst,
                       core_rd_miss_Q3H && warm_line_read_Q3H)
    `N2A_DFF_RST(warm_line_read_Q3H, warm_line_read_Q2H, clk, rst)
    logic next_warm_line_read_Q2H;
    assign next_warm_line_read_Q2H = core_issue && acc_read && warm_valid_Q1H && (acc_line == warm_line_Q1H);
    `N2A_DFF_RST(warm_line_read_Q2H, next_warm_line_read_Q2H, clk, rst)
    // The hold ends with the held read's word, from exactly one source
    `N2A_ASSERT_ERROR(dcache_hold_ends_with_word, clk, rst, hold_rsp_now |-> !mem_hold_Q105H)
    `N2A_ASSERT_ERROR_NEVER(dcache_hold_two_sources, clk, rst, hold_early && hold_from_tq)
    // Bypass touches no line
    `N2A_ASSERT_ERROR_NEVER(dcache_bypass_touches_cache, clk, rst, bypass && core2cache_req.valid)
    // A bypass core read that reaches Q104H always has a word source: it was
    // served in its Q103H cycle (latch or same-cycle RAM) or its own RAM read
    // is pending (the hold then waits for the landing line); never neither
    `N2A_ASSERT_ERROR(dcache_bypass_read_served, clk, rst,
                 (bypass && byp_core_rd_Q104H && !acc_pte_Q104H) |-> (byp_core_rd_same_cycle_Q104H || byp_pending_Q1H))
    `N2A_ASSERT_ERROR_NEVER(dcache_bypass_latch_duplicate, clk, rst,
                       (&byp_latch_valid_Q1H) && (byp_latch_line_Q1H[0] == byp_latch_line_Q1H[1]))
    // The cache never receives a probe while a core access issues
    `N2A_ASSERT_ERROR(dcache_one_lookup_per_cycle, clk, rst,
                 $onehot0({core_issue, warm_issue, host_issue}))

    // Passive PMON observations; no event feeds functional control.
    always_comb begin
        pmon_events = '0;
        pmon_events.data_hold = mem_hold_Q105H;
        pmon_events.dcache_read_access = acc_read && ready_Q103H && !mem_hold_Q105H;
        pmon_events.dcache_read_miss = core_rd_miss_Q3H || pte_rd_miss_Q3H;
        pmon_events.dcache_write_miss = answered_Q3H && iss_write_Q3H && pipe_miss_Q3H;
        pmon_events.dcache_refill = fm2cache_rd_rsp.valid;
        pmon_events.dcache_writeback = evict_request;
        pmon_events.dcache_fill_blocked = !bypass && lookup_valid_Q102H && lookup_is_ram && init_done &&
            !ready_Q102H && (fill_outstanding_Q1H || fm_buf_valid_Q1H || fill_request || miss_now_Q3H);
    end

endmodule
