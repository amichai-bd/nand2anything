`include "src/common/rtl/macros.vh"
// Eight retained fetch lines plus two hit-only sequential offers; tag-first cache service and two lifetime owners.
// Demand classification may change until admission; accepted RAM identities
// remain stable. A lookup miss goes straight to RAM: I/D coherence is fence.i's
// D-cache clean (no D-cache probe). Fence suppresses delivery while all owed
// work still drains.
module n2l_icache #(
    // I-side geometry (n2l_cache_pkg "Geometry"): physically indexed, no
    // page rule. 256 sets x 4 ways = 16 KiB by default, 64 sets = 4 KiB
    parameter int SET_ADRS_WIDTH = n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int WAY_WIDTH      = n2l_cache_pkg::ICACHE_WAY_WIDTH
) (
    output n2l_pkg::t_pmon_events pmon_events,
    input  logic                             clk,
    input  logic                             rst,
    input  logic                             enable,

    // Fetch side (rv_cpu)
    input  logic [n2l_pkg::RV_ADDR_W-1:0]     fetch_word_addr_Q100H,
    input  logic                             fetch_lookup_Q100H,
    input  logic                             fetch_rd_en_Q100H,
    input  logic                             invalidate,
    // fence.i: the D-cache clean (n2l_dcache) runs; the sweep, and so every
    // post-fence fetch, waits for it. fetch_quiet: no fetch owner or RAM
    // offer is in flight (the clean starts writing back only then)
    input  logic                             dclean_busy,
    output logic                             fetch_quiet,

    // Memory side (n2l_ram fetch line channel)
    input  logic                             ram_resp_same_cycle,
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
    // Warm reset (wiki/src/nand2linux/reset/MAS.md): out of reset (the I
    // side has no tag sweep: its valid flops clear in one cycle); no lookup
    // issuing or pending, no fill outstanding/buffered, no fence.i
    // invalidation running (a producers_stopped term)
    output logic                             init_done,
    output logic                             drained
);


    localparam int PAGE_LINE_LSB = n2l_pkg::SV32_PAGE_SHIFT - n2l_pkg::CACHE_LINE_OFFSET_W;
    import n2l_cache_pkg::t_fetch_owner;
    import n2l_cache_pkg::t_fetch_ahead;
    import n2l_cache_pkg::t_fetch_inv_state;
    import n2l_cache_pkg::OWN_FREE, n2l_cache_pkg::OWN_LOOKUP, n2l_cache_pkg::OWN_WAIT_RAM;
    import n2l_cache_pkg::OWN_RAM, n2l_cache_pkg::OWN_RESPONSE, n2l_cache_pkg::OWN_INSTALL;
    import n2l_cache_pkg::INV_IDLE, n2l_cache_pkg::INV_DRAIN, n2l_cache_pkg::INV_CLEAR;
    localparam int FETCH_LINES = n2l_cache_pkg::FETCH_RETAINED_LINES;
    localparam int SLOT_W = n2l_cache_pkg::FETCH_SLOT_W;
    // Fixed product policy; the isolated retention-only measurement source
    // disables these lookups without adding a product configuration port.
    localparam int AHEAD_LOOKUPS = 2;
    t_fetch_owner owner_Q1H [0:1];
    t_fetch_owner next_owner [0:1];
    logic [1:0] owner_used, owner_demand, owner_promote, owner_match, owner_prefetch_match;
    logic free_owner_valid, free_owner, speculative_pending, reserved_demand;
    logic ram_pick_valid, ram_pick;
    logic response_pick_valid, response_pick;
    logic demand_need, demand_issue, prefetch_issue, demand_pending_Q1H;
    logic prefetch_pending_Q1H;
    logic iss_owner_Q2H, iss_owner_Q3H;

    n2l_cache_pkg::t_cache_req core2cache_req;
    logic cache_ready, write_complete, tq_idle, req_merged, clear_tags;
    logic unused_fill_waiting;  // (the I side has no back-to-back core admission)
    n2l_cache_pkg::t_cache_rd_rsp cache2core_rsp;
    n2l_cache_pkg::t_cache_tag_rsp unused_tag_rsp_Q2H;
    logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] unused_pending_store_lines;
    logic pipe_hit_Q3H, pipe_miss_Q3H, pipe_probe_Q3H;
    n2l_cache_pkg::t_cache_word pipe_rd_word_Q3H;
    n2l_cache_pkg::t_cache_cl pipe_rd_line_Q3H;
    n2l_cache_pkg::t_cache_req_tag pipe_tag_Q3H;
    n2l_cache_pkg::t_cache_lu_opcode pipe_lu_op_Q3H;
    n2l_cache_pkg::t_cache_fm_req cache2fm_req_Q3H;
    n2l_cache_pkg::t_cache_fm_rd_rsp fm2cache_rd_rsp;
    logic [$clog2(n2l_cache_pkg::CACHE_NUM_TQ_ENTRY+1)-1:0] tq_free_count;
    logic iss_valid_Q2H, iss_valid_Q3H, answered_Q3H;
    n2l_cache_pkg::t_cache_req_tag iss_tag_Q2H, iss_tag_Q3H;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] iss_line_Q2H, iss_line_Q3H;
    logic demand_hit_now, prefetch_hit_now, fill_request;
    logic fill_lands, fill_is_prefetch;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_line;
    n2l_cache_pkg::t_cache_cl fill_lands_data;

    logic [n2l_pkg::RV_ADDR_W-1:0] fetch_addr;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fetch_line;
    logic [1:0] fetch_word;
    logic bypass, fetch_consumed;
    logic [FETCH_LINES-1:0] buf_valid_Q1H, next_buf_valid;
    logic [FETCH_LINES-1:0] buf_prefetched_Q1H, next_buf_prefetched;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] buf_line_Q1H [0:FETCH_LINES-1];
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] next_buf_line [0:FETCH_LINES-1];
    n2l_cache_pkg::t_cache_cl buf_data_Q1H [0:FETCH_LINES-1];
    n2l_cache_pkg::t_cache_cl next_buf_data [0:FETCH_LINES-1];
    logic [SLOT_W-1:0] buf_rank_Q1H [0:FETCH_LINES-1];
    logic [SLOT_W-1:0] next_buf_rank [0:FETCH_LINES-1];
    logic [SLOT_W-1:0] inserted_rank [0:FETCH_LINES-1];
    logic [SLOT_W-1:0] transferred_rank [0:FETCH_LINES-1];
    logic [FETCH_LINES-1:0] victim_candidate;
    logic [FETCH_LINES-1:0] victim_older [0:FETCH_LINES-1];
    logic [FETCH_LINES-1:0] insert_other_valid;
    logic [1:0] insert_pair_count [0:3];
    logic [2:0] insert_quad_count [0:1];
    logic [SLOT_W-1:0] insert_cold_rank, insert_selected_rank;
    logic [SLOT_W-1:0] transfer_selected_rank, touch_selected_rank;
    logic [FETCH_LINES-1:0] buf_hit;
    logic buf_hit_any;
    logic [SLOT_W-1:0] buf_hit_slot;
    logic buf_write, buf_write_slot_valid, buf_write_match, buf_write_prefetched;
    logic [SLOT_W-1:0] buf_write_slot;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] buf_write_line;
    n2l_cache_pkg::t_cache_cl buf_write_data;
    logic buf_touch_valid;
    logic [SLOT_W-1:0] buf_touch_slot;
    // Last edge's qualified fetch: the deferred LRU touch and victim guard
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] last_fetch_line_Q1H;
    logic last_lookup_Q1H, last_consumed_Q1H, next_last_lookup_Q1H, next_last_consumed_Q1H;
    logic [FETCH_LINES-1:0] last_hit;
    logic prefetch_wanted, prefetch_req_valid_Q1H, next_prefetch_req_valid_Q1H;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] prefetch_candidate, prefetch_req_line_Q1H, prefetch_line_sel;
    logic prefetch_in_ram, prefetch_same_page, prefetch_in_buffer, prefetch_sel_valid;
    t_fetch_inv_state inv_state_Q1H, next_inv_state_Q1H;
    logic owners_drained;

    // Two registered offers, independent of retained LRU residency. Only one
    // speculative lifetime owner can look them up; an extra miss is dropped
    // unless the qualified demand has promoted it before the answer edge.
    t_fetch_ahead ahead_Q1H [0:1], next_ahead [0:1];
    logic ahead_issue, ahead_pick_valid, ahead_pick;
    logic ahead_hit_any, ahead_hit_slot, ahead_hit_now, ahead_cancel_Q3H;
    logic ahead_transfer_valid, ahead_transfer_slot;
    logic ahead_transfer_first_Q1H, next_ahead_transfer_first;
    logic [1:0] ahead_owed, ahead_transfer_done, ahead_transfers_remaining;
    logic [1:0] ahead_hit, ahead_resident, ahead_owned;
    logic ahead_origin_valid_Q1H, next_ahead_origin_valid;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] ahead_origin_Q1H, next_ahead_origin;
    logic ahead_origin_capture, ahead_context_change;
    logic ahead_context_pending_Q1H, next_ahead_context_pending;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] ahead_context_line_Q1H, next_ahead_context_line;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] ahead_origin_line;
    logic retention_response, ahead_transfer;

    // The existing uncached word latch and service contract are unchanged.
    logic byp_pending_Q1H, byp_serves_fetch, byp_latch_valid_Q1H;
    logic byp_issue, byp_rsp_now, byp_hit;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] byp_line_Q1H;
    logic [n2l_pkg::RV_ADDR_W-1:0] byp_word_addr_Q1H, byp_latch_addr_next, byp_latch_addr_Q1H;
    n2l_cache_pkg::t_cache_cl byp_latch_data_Q1H;
    logic has_lines_Q1H;
    logic [31:0] hit_count, miss_count, fill_count, invalidate_count;
    logic [31:0] prefetch_fill_count, prefetch_hit_count, demand_wait_count, merge_count;

    assign bypass = !enable;
    assign fetch_addr = {fetch_word_addr_Q100H[n2l_pkg::RV_ADDR_W-3:0], 2'b00};
    assign fetch_line = fetch_addr[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W];
    assign fetch_word = fetch_addr[3:2];
    always_comb begin
        buf_hit = '0;
        buf_hit_slot = '0;
        for (int i = 0; i < FETCH_LINES; i++) begin
            buf_hit[i] = buf_valid_Q1H[i] && (buf_line_Q1H[i] == fetch_line);
            if (buf_hit[i]) buf_hit_slot = SLOT_W'(i);
        end
    end
    always_comb begin
        prefetch_in_buffer = 1'b0;
        for (int i = 0; i < FETCH_LINES; i++) begin
            if (buf_valid_Q1H[i] && buf_line_Q1H[i] == prefetch_line_sel) prefetch_in_buffer = 1'b1;
        end
        for (int i = 0; i < 2; i++) begin
            if (ahead_Q1H[i].valid && ahead_Q1H[i].line == prefetch_line_sel) prefetch_in_buffer = 1'b1;
            owner_prefetch_match[i] = owner_Q1H[i].state != OWN_FREE && owner_Q1H[i].line == prefetch_line_sel;
        end
    end
    assign buf_hit_any = |buf_hit;
    always_comb begin
        ahead_hit_slot = 1'b0;
        ahead_pick_valid = 1'b0;
        ahead_pick = 1'b0;
        ahead_transfer_valid = 1'b0;
        ahead_transfer_slot = 1'b0;
        for (int i = 0; i < 2; i++) begin
            ahead_hit[i] = ahead_Q1H[i].valid && ahead_Q1H[i].line == fetch_line;
            if (ahead_hit[i]) ahead_hit_slot = 1'(i);
            ahead_resident[i] = 1'b0;
            ahead_owned[i] = 1'b0;
            for (int b = 0; b < FETCH_LINES; b++) begin
                ahead_resident[i] |= buf_valid_Q1H[b] && buf_line_Q1H[b] == ahead_Q1H[i].line;
            end
            for (int o = 0; o < 2; o++) begin
                ahead_owned[i] |= owner_Q1H[o].state != OWN_FREE && owner_Q1H[o].line == ahead_Q1H[i].line;
            end
            if (ahead_Q1H[i].wanted && !ahead_Q1H[i].valid && !ahead_resident[i] &&
                !ahead_owned[i] && !ahead_pick_valid) begin
                ahead_pick_valid = 1'b1;
                ahead_pick = 1'(i);
            end
            ahead_owed[i] = ahead_Q1H[i].valid && (ahead_Q1H[i].transfer ||
                (last_consumed_Q1H && last_fetch_line_Q1H == ahead_Q1H[i].line));
        end
        ahead_transfer_valid = |ahead_owed;
        // The older consumption inserts/touches first. A newer consumed slot
        // cannot replace it merely because its fixed slot index is smaller.
        ahead_transfer_slot = ahead_owed[ahead_transfer_first_Q1H] ?
            ahead_transfer_first_Q1H : (ahead_owed[1] ? 1'b1 : 1'b0);
    end
    assign ahead_transfer_done = ahead_transfer ? (2'b01 << ahead_transfer_slot) : 2'b00;
    assign ahead_transfers_remaining = ahead_owed & ~ahead_transfer_done;
    assign next_ahead_transfer_first = ahead_transfer && (|ahead_transfers_remaining) ?
        !ahead_transfer_slot : ahead_transfer_slot;
    `N2A_DFF_RST(ahead_transfer_first_Q1H, next_ahead_transfer_first, clk, buffer_reset)
    assign ahead_hit_any = |ahead_hit;
    assign ahead_hit_now = answered_Q3H && pipe_hit_Q3H && owner_Q1H[iss_owner_Q3H].ahead;
    assign ahead_cancel_Q3H = answered_Q3H && pipe_miss_Q3H &&
        owner_Q1H[iss_owner_Q3H].ahead && !owner_promote[iss_owner_Q3H];
    assign answered_Q3H = iss_valid_Q3H && (pipe_hit_Q3H || pipe_miss_Q3H) &&
                          pipe_lu_op_Q3H != n2l_cache_pkg::CACHE_FILL_LU;
    assign demand_hit_now = !bypass && answered_Q3H && pipe_hit_Q3H &&
                            (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_DEMAND);
    assign prefetch_hit_now = !bypass && answered_Q3H && pipe_hit_Q3H &&
                              (iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_PREFETCH);
    always_comb begin
        ready_Q101H = 1'b0;
        instruction_Q101H = '0;
        if (bypass) begin
            ready_Q101H = byp_hit || (ram_resp_same_cycle && line_req_ready && !byp_pending_Q1H && (line_req.line_addr == fetch_line)) ||
                          (byp_rsp_now && (byp_line_Q1H == fetch_line));
            instruction_Q101H = byp_hit ? n2l_cache_pkg::cache_word_of_line(byp_latch_data_Q1H, fetch_word) :
                byp_rsp_now ? n2l_cache_pkg::cache_word_of_line(line_late_line, fetch_word) :
                              n2l_cache_pkg::cache_word_of_line(line_resp.line, fetch_word);
        end else if ((inv_state_Q1H == INV_IDLE) && !invalidate) begin
            if (buf_hit_any) begin
                ready_Q101H = 1'b1;
                instruction_Q101H = n2l_cache_pkg::cache_word_of_line(buf_data_Q1H[buf_hit_slot], fetch_word);
            end else if (ahead_hit_any) begin
                ready_Q101H = 1'b1;
                instruction_Q101H = n2l_cache_pkg::cache_word_of_line(ahead_Q1H[ahead_hit_slot].data, fetch_word);
            end else if (answered_Q3H && pipe_hit_Q3H && (iss_line_Q3H == fetch_line)) begin
                ready_Q101H = 1'b1;
                instruction_Q101H = n2l_cache_pkg::cache_word_of_line(pipe_rd_line_Q3H, fetch_word);
            end else if (fill_lands && (fill_line == fetch_line)) begin
                ready_Q101H = 1'b1;
                instruction_Q101H = n2l_cache_pkg::cache_word_of_line(fill_lands_data, fetch_word);
            end
        end
    end
    assign fetch_consumed = !bypass && fetch_rd_en_Q100H && ready_Q101H;

    // Reserve once at lookup. A current-fetch promotion is recorded at this
    // edge and takes part in arbitration from the next edge: selection reads
    // only registered owner state, never the (late, redirectable) fetch line.
    always_comb begin
        free_owner_valid = 1'b0;
        free_owner = 1'b0;
        speculative_pending = 1'b0;
        for (int i = 0; i < 2; i++) begin
            owner_used[i] = owner_Q1H[i].state != OWN_FREE;
            owner_match[i] = owner_used[i] && (owner_Q1H[i].line == fetch_line);
            owner_demand[i] = owner_used[i] && owner_Q1H[i].demand;
            owner_promote[i] = owner_demand[i] ||
                (owner_used[i] && fetch_lookup_Q100H && !invalidate && inv_state_Q1H == INV_IDLE && owner_match[i]);
            if (!owner_used[i] && !free_owner_valid) begin
                free_owner_valid = 1'b1;
                free_owner = 1'(i);
            end
            // LH1: the speculative credit returns when the line is delivered
            // (fill_lands moves the owner to INSTALL); the INSTALL owner keeps
            // its owner record and TQ entry until its fill is written
            speculative_pending |= owner_used[i] && owner_Q1H[i].speculative &&
                                   owner_Q1H[i].state != OWN_INSTALL;
        end
    end
    assign demand_pending_Q1H = |owner_promote;
    assign prefetch_pending_Q1H = speculative_pending;
    assign demand_need = fetch_lookup_Q100H && !buf_hit_any && !ahead_hit_any && !(|owner_match);
    assign demand_issue = !bypass && !invalidate && inv_state_Q1H == INV_IDLE && demand_need &&
                          free_owner_valid && cache_ready && (tq_free_count >= 2);
    assign prefetch_candidate = fetch_line + 1'b1;
    assign prefetch_wanted = fetch_consumed;
    assign prefetch_sel_valid = prefetch_wanted || prefetch_req_valid_Q1H;
    assign prefetch_line_sel = prefetch_wanted ? prefetch_candidate : prefetch_req_line_Q1H;
    assign prefetch_in_ram = n2l_pkg::mem_addr_in_region({prefetch_line_sel, 4'b0000},
        n2l_pkg::N2L_RAM_BASE_ADDR, n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_RAM_SIZE_BYTES));
    assign prefetch_same_page = |prefetch_line_sel[PAGE_LINE_LSB-1:0];
    assign prefetch_issue = !bypass && !invalidate && inv_state_Q1H == INV_IDLE &&
        prefetch_sel_valid && prefetch_in_ram && prefetch_same_page && !prefetch_in_buffer &&
        !(|owner_prefetch_match) && !speculative_pending && !(fetch_lookup_Q100H && !ready_Q101H) &&
        free_owner_valid && cache_ready && (tq_free_count >= 2);
    always_comb begin
        next_prefetch_req_valid_Q1H = prefetch_sel_valid && prefetch_in_ram && prefetch_same_page &&
            !prefetch_in_buffer && !prefetch_issue;
        for (int i = 0; i < 2; i++) begin
            if (owner_prefetch_match[i] && !owner_Q1H[i].ahead) next_prefetch_req_valid_Q1H = 1'b0;
        end
        if (invalidate || bypass || inv_state_Q1H != INV_IDLE) next_prefetch_req_valid_Q1H = 1'b0;
    end
    `N2A_DFF_RST(prefetch_req_valid_Q1H, next_prefetch_req_valid_Q1H, clk, rst)
    `N2A_DFF_RST_EN(prefetch_req_line_Q1H, prefetch_candidate, clk, prefetch_wanted, rst, '0)
    assign ahead_issue = (AHEAD_LOOKUPS != 0) && !bypass && !invalidate && inv_state_Q1H == INV_IDLE &&
        ahead_pick_valid && fetch_lookup_Q100H &&
        (fetch_line == ahead_origin_Q1H || fetch_line == ahead_Q1H[0].line || fetch_line == ahead_Q1H[1].line) &&
        !demand_need && !prefetch_issue && !speculative_pending &&
        free_owner_valid && cache_ready && tq_free_count >= 2;
    always_comb begin
        core2cache_req = '0;
        core2cache_req.valid = demand_issue || prefetch_issue || ahead_issue;
        core2cache_req.opcode = n2l_cache_pkg::CACHE_RD_OP;
        core2cache_req.byte_en = 4'hf;
        core2cache_req.tag = demand_issue ? n2l_cache_pkg::CACHE_REQ_DEMAND : n2l_cache_pkg::CACHE_REQ_PREFETCH;
        core2cache_req.address = demand_issue ? fetch_addr :
            prefetch_issue ? {prefetch_line_sel, 4'b0000} : {ahead_Q1H[ahead_pick].line, 4'b0000};
    end
    logic next_iss_valid_Q2H;
    assign next_iss_valid_Q2H = core2cache_req.valid;
    `N2A_DFF_RST(iss_valid_Q2H, next_iss_valid_Q2H, clk, rst)
    `N2A_DFF_RST(iss_valid_Q3H, iss_valid_Q2H, clk, rst)
    `N2A_DFF_RST(iss_owner_Q2H, free_owner, clk, rst)
    `N2A_DFF_RST(iss_owner_Q3H, iss_owner_Q2H, clk, rst)
    n2l_cache_pkg::t_cache_req_tag next_iss_tag_Q2H;
    assign next_iss_tag_Q2H = core2cache_req.tag;
    `N2A_DFF_RST(iss_tag_Q2H, next_iss_tag_Q2H, clk, rst)
    `N2A_DFF_RST(iss_tag_Q3H, iss_tag_Q2H, clk, rst)
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] next_iss_line_Q2H;
    assign next_iss_line_Q2H = core2cache_req.address[31:4];
    `N2A_DFF_RST(iss_line_Q2H, next_iss_line_Q2H, clk, rst)
    `N2A_DFF_RST(iss_line_Q3H, iss_line_Q2H, clk, rst)

    // Fixed records, separate indices: a demand admitted at this edge reserves
    // RAM priority from the next edge.
    assign reserved_demand = |owner_demand;
    always_comb begin
        ram_pick_valid = 1'b0;
        ram_pick = 1'b0;
        response_pick_valid = 1'b0;
        response_pick = 1'b0;
        for (int i = 0; i < 2; i++) begin
            if (owner_Q1H[i].state == OWN_WAIT_RAM && (owner_demand[i] || !reserved_demand) &&
                (!ram_pick_valid || owner_demand[i])) begin
                ram_pick_valid = 1'b1;
                ram_pick = 1'(i);
            end
            if (owner_Q1H[i].state == OWN_RESPONSE &&
                (!response_pick_valid || owner_demand[i])) begin
                response_pick_valid = 1'b1;
                response_pick = 1'(i);
            end
        end
    end
    logic ram_offer_held, next_ram_offer_held, ram_offer_capture;
    logic [2:0] held_ram_id;
    logic [27:0] held_ram_line;
    logic [31:0] held_ram_word, offered_ram_word;
    logic ram_accept;
    assign line_req.valid = ram_offer_held ||
        (bypass ? (fetch_lookup_Q100H && !byp_hit && !byp_pending_Q1H) : ram_pick_valid);
    assign line_req_id = ram_offer_held ? held_ram_id : (bypass ? 3'd0 : {2'b00, ram_pick});
    assign line_req.line_addr = ram_offer_held ? held_ram_line :
        (bypass ? fetch_line : owner_Q1H[ram_pick].line);
    assign offered_ram_word = ram_offer_held ? held_ram_word : fetch_word_addr_Q100H;
    assign ram_accept = line_req.valid && line_req_ready;
    assign next_ram_offer_held = line_req.valid && !line_req_ready;
    assign ram_offer_capture = line_req.valid && !ram_offer_held;
    `N2A_DFF_RST(ram_offer_held, next_ram_offer_held, clk, rst)
    `N2A_DFF_RST_EN(held_ram_id, line_req_id, clk, ram_offer_capture, rst, '0)
    `N2A_DFF_RST_EN(held_ram_line, line_req.line_addr, clk, ram_offer_capture, rst, '0)
    `N2A_DFF_RST_EN(held_ram_word, fetch_word_addr_Q100H, clk, ram_offer_capture, rst, '0)
    // Delay an owed fill response instead of dropping its buffer insertion
    // when a selected cache hit uses the single buffer write port this edge.
    assign fill_lands = !bypass && response_pick_valid && !(answered_Q3H && pipe_hit_Q3H);
    assign fill_line = owner_Q1H[response_pick].line;
    assign fill_lands_data = owner_Q1H[response_pick].data;
    assign fill_is_prefetch = owner_Q1H[response_pick].speculative;
    assign fill_request = cache2fm_req_Q3H.valid && cache2fm_req_Q3H.opcode == n2l_cache_pkg::CACHE_FILL_REQ_OP;
    always_comb begin
        fm2cache_rd_rsp = '0;
        fm2cache_rd_rsp.valid = fill_lands;
        fm2cache_rd_rsp.address = {fill_line, 4'b0000};
        fm2cache_rd_rsp.data = fill_lands_data;
        for (int i = 0; i < 2; i++) begin
            next_owner[i] = owner_Q1H[i];
            next_owner[i].demand = owner_promote[i];
            if (owner_Q1H[i].state == OWN_LOOKUP && fill_request &&
                owner_Q1H[i].line == cache2fm_req_Q3H.address[31:4]) next_owner[i].state = OWN_WAIT_RAM;
            if (owner_Q1H[i].state == OWN_INSTALL && cache2core_rsp.valid &&
                owner_Q1H[i].line == cache2core_rsp.address[31:4]) next_owner[i].state = OWN_FREE;
        end
        if (ahead_cancel_Q3H) next_owner[iss_owner_Q3H].state = OWN_FREE;
        if (answered_Q3H && pipe_hit_Q3H) next_owner[iss_owner_Q3H].state = OWN_FREE;
        if (ram_accept && !bypass) begin
            next_owner[line_req_id[0]].state = ram_resp_same_cycle ? OWN_RESPONSE : OWN_RAM;
            if (ram_resp_same_cycle) next_owner[line_req_id[0]].data = line_resp.line;
        end
        if (!bypass && line_late) begin
            next_owner[line_late_id[0]].state = OWN_RESPONSE;
            next_owner[line_late_id[0]].data = line_late_line;
        end
        if (fill_lands) next_owner[response_pick].state = OWN_INSTALL;
        if (core2cache_req.valid) begin
            next_owner[free_owner] = '0;
            next_owner[free_owner].state = OWN_LOOKUP;
            next_owner[free_owner].speculative = prefetch_issue || ahead_issue;
            next_owner[free_owner].ahead = ahead_issue;
            next_owner[free_owner].demand = demand_issue;
            next_owner[free_owner].line = core2cache_req.address[31:4];
        end
    end
    `N2A_DFF_ARRAY_RST_EN(owner_Q1H, next_owner, clk, 1'b1, rst)

    // Demand admission provides early registered offers; consumption slides
    // the two-line window. Repeated words in one line do not retry dropped
    // misses or generate a completion-driven speculative chain.
    assign ahead_origin_capture = demand_issue || last_consumed_Q1H || ahead_context_pending_Q1H;
    assign ahead_origin_line = demand_issue ? fetch_line :
        last_consumed_Q1H ? last_fetch_line_Q1H : ahead_context_line_Q1H;
    assign ahead_context_change = ahead_origin_capture &&
        (!ahead_origin_valid_Q1H || ahead_origin_line != ahead_origin_Q1H) &&
        !(|ahead_transfers_remaining);
    assign next_ahead_context_pending = ahead_origin_capture &&
        (!ahead_origin_valid_Q1H || ahead_origin_line != ahead_origin_Q1H) && !ahead_context_change;
    assign next_ahead_context_line = ahead_origin_line;
    `N2A_DFF_RST(ahead_context_pending_Q1H, next_ahead_context_pending, clk, buffer_reset)
    `N2A_DFF_RST(ahead_context_line_Q1H, next_ahead_context_line, clk, buffer_reset)
    assign next_ahead_origin_valid = ahead_origin_valid_Q1H || ahead_context_change;
    assign next_ahead_origin = ahead_context_change ? ahead_origin_line : ahead_origin_Q1H;
    `N2A_DFF_RST(ahead_origin_valid_Q1H, next_ahead_origin_valid, clk, buffer_reset)
    `N2A_DFF_RST(ahead_origin_Q1H, next_ahead_origin, clk, buffer_reset)
    always_comb begin
        for (int i = 0; i < 2; i++) begin
            next_ahead[i] = ahead_Q1H[i];
            if (ahead_issue && ahead_pick == 1'(i)) next_ahead[i].wanted = 1'b0;
            if (ahead_Q1H[i].valid && last_consumed_Q1H && last_fetch_line_Q1H == ahead_Q1H[i].line)
                next_ahead[i].transfer = 1'b1;
            if (ahead_hit_now && iss_line_Q3H == ahead_Q1H[i].line) begin
                next_ahead[i].valid = 1'b1;
                next_ahead[i].data = pipe_rd_line_Q3H;
            end
            if (ahead_transfer && ahead_transfer_slot == 1'(i)) begin
                next_ahead[i].valid = 1'b0;
                next_ahead[i].transfer = 1'b0;
            end
            if (ahead_context_change) begin
                next_ahead[i] = '0;
                next_ahead[i].line = ahead_origin_line + n2l_pkg::CACHE_LINE_ADDR_W'(i + 1);
                next_ahead[i].wanted =
                    next_ahead[i].line[n2l_pkg::CACHE_LINE_ADDR_W-1:PAGE_LINE_LSB] ==
                        ahead_origin_line[n2l_pkg::CACHE_LINE_ADDR_W-1:PAGE_LINE_LSB] &&
                    n2l_pkg::mem_addr_in_region({next_ahead[i].line, 4'b0000},
                        n2l_pkg::N2L_RAM_BASE_ADDR, n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_RAM_SIZE_BYTES));
                // Keep a completed offer as the window moves forward. A hit
                // answering on this edge belongs to the same physical line.
                for (int j = 0; j < 2; j++) begin
                    if (ahead_Q1H[j].valid && ahead_Q1H[j].line == next_ahead[i].line) begin
                        next_ahead[i].valid = 1'b1;
                        next_ahead[i].data = ahead_Q1H[j].data;
                        next_ahead[i].wanted = 1'b0;
                    end
                end
                if (ahead_hit_now && iss_line_Q3H == next_ahead[i].line) begin
                    next_ahead[i].valid = 1'b1;
                    next_ahead[i].data = pipe_rd_line_Q3H;
                    next_ahead[i].wanted = 1'b0;
                end
            end
            // An unconsumed offer may be cancelled by cache bypass; each
            // consumed transfer remains owed until its own insertion, fence
            // or reset, including when the other slot inserts first.
            if (bypass) begin
                next_ahead[i].wanted = 1'b0;
                if (!next_ahead[i].transfer) next_ahead[i].valid = 1'b0;
            end
            if (invalidate || inv_state_Q1H != INV_IDLE) next_ahead[i] = '0;
        end
    end
    `N2A_DFF_ARRAY_RST_EN(ahead_Q1H, next_ahead, clk, 1'b1, rst)

    // One insertion per edge, exact LRU by accepted instruction consumption.
    // All unconsumed insertions enter cold; refreshing a line preserves rank.
    // Consumption is applied one edge late from registered state, and the
    // victim excludes last edge's qualified fetch line: no current fetch
    // input reaches the buffer's next state (invalidate only clears it).
    always_comb begin
        for (int i = 0; i < FETCH_LINES; i++) begin
            last_hit[i] = last_lookup_Q1H && buf_valid_Q1H[i] && buf_line_Q1H[i] == last_fetch_line_Q1H;
        end
    end
    // Compare registered ranks in parallel. Ties keep the original first-slot
    // priority; the previous lookup is excluded before selecting the oldest.
    generate
        genvar victim_i, victim_j, insert_i;
        for (victim_i = 0; victim_i < FETCH_LINES; victim_i++) begin : gen_victim
            for (victim_j = 0; victim_j < FETCH_LINES; victim_j++) begin : gen_compare
                if (victim_i == victim_j) begin : gen_self
                    assign victim_older[victim_i][victim_j] = 1'b1;
                end else if (victim_i < victim_j) begin : gen_later
                    assign victim_older[victim_i][victim_j] = last_hit[victim_j] || buf_rank_Q1H[victim_i] >= buf_rank_Q1H[victim_j];
                end else begin : gen_earlier
                    assign victim_older[victim_i][victim_j] = last_hit[victim_j] || buf_rank_Q1H[victim_i] > buf_rank_Q1H[victim_j];
                end
            end
            assign victim_candidate[victim_i] = !last_hit[victim_i] && (&victim_older[victim_i]);
        end
    endgenerate
    always_comb begin
        retention_response = (answered_Q3H && pipe_hit_Q3H && !ahead_hit_now) || fill_lands;
        buf_write = !bypass && inv_state_Q1H == INV_IDLE && (retention_response || ahead_transfer_valid);
        buf_write_line = fill_lands ? fill_line :
            retention_response ? iss_line_Q3H : ahead_Q1H[ahead_transfer_slot].line;
        buf_write_data = fill_lands ? fill_lands_data :
            retention_response ? pipe_rd_line_Q3H : ahead_Q1H[ahead_transfer_slot].data;
        buf_write_prefetched = fill_lands ? fill_is_prefetch :
            retention_response ? prefetch_hit_now : 1'b0;
        buf_write_slot = '0;
        buf_write_slot_valid = 1'b0;
        buf_write_match = 1'b0;
        for (int i = 0; i < FETCH_LINES; i++) begin
            if (buf_valid_Q1H[i] && buf_line_Q1H[i] == buf_write_line) begin
                buf_write_slot = SLOT_W'(i);
                buf_write_slot_valid = 1'b1;
                buf_write_match = 1'b1;
            end
        end
        if (!buf_write_match) begin
            for (int i = 0; i < FETCH_LINES; i++) begin
                if (!buf_valid_Q1H[i] && !buf_write_slot_valid) begin
                    buf_write_slot = SLOT_W'(i);
                    buf_write_slot_valid = 1'b1;
                end
            end
            if (!buf_write_slot_valid) begin
                for (int i = 0; i < FETCH_LINES; i++) begin
                    if (victim_candidate[i]) begin
                        buf_write_slot = SLOT_W'(i);
                        buf_write_slot_valid = 1'b1;
                    end
                end
            end
        end
        buf_write = buf_write && buf_write_slot_valid;
    end
    assign ahead_transfer = buf_write && !retention_response && ahead_transfer_valid;
    // Cold insertion counts only the other valid slots, using a balanced
    // fixed-eight sum rather than an accumulator at a dynamic array index.
    generate
        for (insert_i = 0; insert_i < FETCH_LINES; insert_i++) begin : gen_insert_count
            assign insert_other_valid[insert_i] = buf_valid_Q1H[insert_i] && buf_write_slot != SLOT_W'(insert_i);
        end
        for (insert_i = 0; insert_i < 4; insert_i++) begin : gen_insert_pair
            assign insert_pair_count[insert_i] = 2'(insert_other_valid[2*insert_i]) + 2'(insert_other_valid[2*insert_i+1]);
        end
        for (insert_i = 0; insert_i < 2; insert_i++) begin : gen_insert_quad
            assign insert_quad_count[insert_i] = 3'(insert_pair_count[2*insert_i]) + 3'(insert_pair_count[2*insert_i+1]);
        end
    endgenerate
    assign insert_cold_rank = insert_quad_count[0] + insert_quad_count[1];
    assign insert_selected_rank = buf_rank_Q1H[buf_write_slot];
    always_comb begin
        next_buf_valid = buf_valid_Q1H;
        next_buf_prefetched = buf_prefetched_Q1H;
        for (int i = 0; i < FETCH_LINES; i++) begin
            next_buf_line[i] = buf_line_Q1H[i];
            next_buf_data[i] = buf_data_Q1H[i];
            if (buf_write && buf_write_slot == SLOT_W'(i)) begin
                next_buf_line[i] = buf_write_line;
                next_buf_data[i] = buf_write_data;
                if (!buf_write_match) begin
                    next_buf_valid[i] = 1'b1;
                    next_buf_prefetched[i] = buf_write_prefetched;
                end
            end
            // All slots read the same immutable pre-insertion ranks.
            inserted_rank[i] = buf_rank_Q1H[i];
            if (buf_write && !buf_write_match) begin
                if (buf_write_slot == SLOT_W'(i)) inserted_rank[i] = insert_cold_rank;
                else if (buf_valid_Q1H[i] && buf_valid_Q1H[buf_write_slot] &&
                         buf_rank_Q1H[i] > insert_selected_rank)
                    inserted_rank[i] = buf_rank_Q1H[i] - 1'b1;
            end
        end
        if (buf_touch_valid) next_buf_prefetched[buf_touch_slot] = 1'b0;
    end
    assign transfer_selected_rank = inserted_rank[buf_write_slot];
    always_comb begin
        // An owed consumption touches after its own insertion, before the
        // newer previous-edge consumption. No iteration reads an array that
        // another iteration in this stage has modified.
        for (int i = 0; i < FETCH_LINES; i++) begin
            transferred_rank[i] = inserted_rank[i];
            if (ahead_transfer) begin
                if (buf_write_slot == SLOT_W'(i)) transferred_rank[i] = '0;
                else if (next_buf_valid[i] && inserted_rank[i] < transfer_selected_rank)
                    transferred_rank[i] = inserted_rank[i] + 1'b1;
            end
        end
        buf_touch_valid = 1'b0;
        buf_touch_slot = '0;
        for (int i = 0; i < FETCH_LINES; i++) begin
            if (last_consumed_Q1H && last_hit[i]) begin
                buf_touch_valid = 1'b1;
                buf_touch_slot = SLOT_W'(i);
            end
        end
        if (ahead_transfer && last_consumed_Q1H && last_fetch_line_Q1H == buf_write_line) begin
            buf_touch_valid = 1'b1;
            buf_touch_slot = buf_write_slot;
        end
    end
    assign touch_selected_rank = transferred_rank[buf_touch_slot];
    always_comb begin
        for (int i = 0; i < FETCH_LINES; i++) begin
            next_buf_rank[i] = transferred_rank[i];
            if (buf_touch_valid) begin
                if (buf_touch_slot == SLOT_W'(i)) next_buf_rank[i] = '0;
                else if (next_buf_valid[i] && transferred_rank[i] < touch_selected_rank)
                    next_buf_rank[i] = transferred_rank[i] + 1'b1;
            end
        end
    end
    // A touch consumes the marker even when it follows an owed ahead touch.
    // Kept with the insertion owner to give each next-state vector one writer.
    logic buffer_reset;
    assign buffer_reset = rst || invalidate;
    assign next_last_lookup_Q1H = !bypass && fetch_lookup_Q100H && inv_state_Q1H == INV_IDLE;
    assign next_last_consumed_Q1H = fetch_consumed && inv_state_Q1H == INV_IDLE;
    `N2A_DFF_RST(last_lookup_Q1H, next_last_lookup_Q1H, clk, buffer_reset)
    `N2A_DFF_RST(last_consumed_Q1H, next_last_consumed_Q1H, clk, buffer_reset)
    `N2A_DFF_RST_EN(last_fetch_line_Q1H, fetch_line, clk, next_last_lookup_Q1H, rst, '0)
    `N2A_DFF_RST(buf_valid_Q1H, next_buf_valid, clk, buffer_reset)
    `N2A_DFF_RST(buf_prefetched_Q1H, next_buf_prefetched, clk, buffer_reset)
    `N2A_DFF_ARRAY_RST_EN(buf_rank_Q1H, next_buf_rank, clk, 1'b1, buffer_reset)
    logic buffer_write;
    assign buffer_write = !(rst || invalidate) && buf_write;
    `N2A_DFF_ARRAY_EN(buf_line_Q1H, next_buf_line, clk, buffer_write)
    `N2A_DFF_ARRAY_EN(buf_data_Q1H, next_buf_data, clk, buffer_write)

    // No owner is discarded by fence. INSTALL retains credit until the final
    // Q3 fill response/data write is consumed, even after TQ entry release.
    assign owners_drained = !(|owner_used) && tq_idle && !iss_valid_Q2H && !iss_valid_Q3H &&
                            !cache2core_rsp.valid && !cache2fm_req_Q3H.valid;
    always_comb begin
        next_inv_state_Q1H = inv_state_Q1H;
        unique case (inv_state_Q1H)
            INV_IDLE: if (invalidate) next_inv_state_Q1H = INV_DRAIN;
            // (and the D-cache clean has posted its last write-back: no
            // post-fence fetch reaches RAM before it)
            INV_DRAIN: if (owners_drained && !dclean_busy) next_inv_state_Q1H = INV_CLEAR;
            // The valid flops clear in this one cycle; there is no tag sweep
            INV_CLEAR: next_inv_state_Q1H = INV_IDLE;
            default: next_inv_state_Q1H = INV_IDLE;
        endcase
    end
    `N2A_DFF_RST_VAL(inv_state_Q1H, next_inv_state_Q1H, clk, rst, INV_IDLE)
    assign clear_tags = inv_state_Q1H == INV_CLEAR;
    assign fetch_quiet = owners_drained && !ram_offer_held;
    assign drained = owners_drained && !ram_offer_held && !byp_pending_Q1H && !demand_issue && !prefetch_issue && !ahead_issue && inv_state_Q1H == INV_IDLE;
    logic next_has_lines_Q1H;
    assign next_has_lines_Q1H = clear_tags ? 1'b0 : (has_lines_Q1H || fill_lands);
    `N2A_DFF_RST(has_lines_Q1H, next_has_lines_Q1H, clk, rst)
    assign any_valid = !bypass && (has_lines_Q1H || (|buf_valid_Q1H) || ahead_hit_any);

    assign byp_hit   = bypass && byp_latch_valid_Q1H && (byp_latch_addr_Q1H == fetch_word_addr_Q100H);
    assign byp_issue = bypass && ram_accept;
    assign byp_rsp_now = byp_pending_Q1H && line_late;
    logic next_byp_pending_Q1H;
    assign next_byp_pending_Q1H = (byp_issue && !ram_resp_same_cycle) ? 1'b1 : (byp_rsp_now ? 1'b0 : byp_pending_Q1H);
    `N2A_DFF_RST(byp_pending_Q1H, next_byp_pending_Q1H, clk, rst)
    `N2A_DFF_RST_EN(byp_line_Q1H, line_req.line_addr, clk, byp_issue, rst, '0)
    `N2A_DFF_RST_EN(byp_word_addr_Q1H, offered_ram_word, clk, byp_issue, rst, '0)
    // The held fetch keeps its word: the latch holds the last answered fetch.
    // A late line answers the fetch only if the PC still points into the
    // line that was read; after a redirect it does not, and the latch then
    // keeps the word the read was issued for (never the current PC's address
    // with another line's data: found by the latency-8 caches-off boot)
    assign byp_serves_fetch    = byp_rsp_now && (byp_line_Q1H == fetch_line);
    assign byp_latch_addr_next = (byp_issue && ram_resp_same_cycle) ? offered_ram_word : (byp_rsp_now && !byp_serves_fetch) ? byp_word_addr_Q1H : fetch_word_addr_Q100H;
    logic next_byp_latch_valid_Q1H;
    assign next_byp_latch_valid_Q1H = bypass && (byp_rsp_now || (byp_issue && ram_resp_same_cycle)) ? 1'b1 : byp_latch_valid_Q1H;
    `N2A_DFF_RST(byp_latch_valid_Q1H, next_byp_latch_valid_Q1H, clk, rst)
    logic byp_latch_capture;
    assign byp_latch_capture = byp_rsp_now || (byp_issue && ram_resp_same_cycle);
    `N2A_DFF_RST_EN(byp_latch_addr_Q1H, byp_latch_addr_next, clk, byp_latch_capture, rst, '0)
    n2l_cache_pkg::t_cache_cl next_byp_latch_data_Q1H;
    assign next_byp_latch_data_Q1H = ram_resp_same_cycle ? line_resp.line : line_late_line;
    `N2A_DFF_RST_EN(byp_latch_data_Q1H, next_byp_latch_data_Q1H, clk,
                byp_latch_capture, rst, '0)

    n2l_cache_top #(.DATA_SIDE (1'b0), .SET_ADRS_WIDTH (SET_ADRS_WIDTH), .WAY_WIDTH (WAY_WIDTH)) u_rv_cache_top (
        .clk              (clk),
        .rst              (rst),
        .clear            (clear_tags),
        .lu_kill_Q2H      (1'b0),
        .i_lookup_cancel_Q3H (ahead_cancel_Q3H),
        .core2cache_req   (core2cache_req),
        .ready            (cache_ready),
        .tags_ready       (init_done),
        .write_complete   (write_complete),
        .cache2core_rsp   (cache2core_rsp),
        .tq_idle          (tq_idle),
        .fill_waiting     (unused_fill_waiting),
        .tq_free_count    (tq_free_count),
        .pending_store_lines (unused_pending_store_lines),
        .install_ready (1'b1),
        .req_merged       (req_merged),
        .pipe_tag_rsp_Q2H (unused_tag_rsp_Q2H),
        .pipe_hit_Q3H     (pipe_hit_Q3H),
        .pipe_miss_Q3H    (pipe_miss_Q3H),
        .pipe_rd_word_Q3H (pipe_rd_word_Q3H),
        .pipe_rd_line_Q3H (pipe_rd_line_Q3H),
        .pipe_tag_Q3H     (pipe_tag_Q3H),
        .pipe_lu_op_Q3H   (pipe_lu_op_Q3H),
        .pipe_probe_Q3H   (pipe_probe_Q3H),
        .cache2fm_req_Q3H (cache2fm_req_Q3H),
        .fm2cache_rd_rsp  (fm2cache_rd_rsp),
        .clean_lu_req     ('0)
    );


    logic [31:0] next_hit_count;
    assign next_hit_count = hit_count + 1'b1;
    logic count_hit;
    assign count_hit = fetch_rd_en_Q100H && ready_Q101H;
    `N2A_DFF_RST_EN(hit_count, next_hit_count, clk, count_hit, rst, '0)
    logic [31:0] next_miss_count;
    assign next_miss_count = miss_count + 1'b1;
    `N2A_DFF_RST_EN(miss_count, next_miss_count, clk, demand_issue, rst, '0)
    logic [31:0] next_fill_count;
    assign next_fill_count = fill_count + 1'b1;
    `N2A_DFF_RST_EN(fill_count, next_fill_count, clk, fill_lands, rst, '0)
    logic [31:0] next_invalidate_count;
    assign next_invalidate_count = invalidate_count + 1'b1;
    `N2A_DFF_RST_EN(invalidate_count, next_invalidate_count, clk, invalidate, rst, '0)
    logic [31:0] next_prefetch_fill_count;
    assign next_prefetch_fill_count = prefetch_fill_count + 1'b1;
    logic count_prefetch_fill;
    assign count_prefetch_fill = fill_lands && fill_is_prefetch;
    `N2A_DFF_RST_EN(prefetch_fill_count, next_prefetch_fill_count, clk, count_prefetch_fill, rst, '0)
    logic [31:0] next_prefetch_hit_count;
    assign next_prefetch_hit_count = prefetch_hit_count + 1'b1;
    logic count_prefetch_hit;
    // A slot consumed on the previous edge clears its marker at this edge.
    assign count_prefetch_hit = fetch_consumed && buf_hit_any && buf_prefetched_Q1H[buf_hit_slot] &&
                                !(last_consumed_Q1H && last_hit[buf_hit_slot]);
    `N2A_DFF_RST_EN(prefetch_hit_count, next_prefetch_hit_count, clk,
        count_prefetch_hit, rst, '0)
    logic [31:0] next_demand_wait_count;
    assign next_demand_wait_count = demand_wait_count + 1'b1;
    logic count_demand_wait;
    assign count_demand_wait = fetch_rd_en_Q100H && !ready_Q101H;
    `N2A_DFF_RST_EN(demand_wait_count, next_demand_wait_count, clk, count_demand_wait, rst, '0)
    logic [31:0] next_merge_count;
    assign next_merge_count = merge_count + 1'b1;
    logic count_merge;
    assign count_merge = core2cache_req.valid && req_merged;
    `N2A_DFF_RST_EN(merge_count, next_merge_count, clk, count_merge, rst, '0)

    generate
        genvar owner_check;
        for (owner_check = 0; owner_check < 2; owner_check++) begin : gen_owner_checks
            `N2A_ASSERT_ERROR(icache_install_preserves_identity_and_data, clk, rst,
                (owner_Q1H[owner_check].state == OWN_INSTALL && cache2core_rsp.valid &&
                 owner_Q1H[owner_check].line == cache2core_rsp.address[31:4]) |->
                (cache2core_rsp.cl_data == owner_Q1H[owner_check].data &&
                 cache2core_rsp.tag == (owner_Q1H[owner_check].speculative ?
                    n2l_cache_pkg::CACHE_REQ_PREFETCH : n2l_cache_pkg::CACHE_REQ_DEMAND)))
        end
        genvar rank_a, rank_b;
        for (rank_a = 0; rank_a < FETCH_LINES; rank_a++) begin : gen_rank_a
            for (rank_b = rank_a + 1; rank_b < FETCH_LINES; rank_b++) begin : gen_rank_b
                `N2A_ASSERT_ERROR(icache_unique_valid_lru_rank, clk, rst,
                    (buf_valid_Q1H[rank_a] && buf_valid_Q1H[rank_b]) |->
                        (buf_rank_Q1H[rank_a] != buf_rank_Q1H[rank_b]))
            end
        end
    endgenerate
    `N2A_ASSERT_ERROR(icache_extra_cancel_contract, clk, rst,
        ahead_cancel_Q3H |-> (answered_Q3H && pipe_miss_Q3H &&
            owner_Q1H[iss_owner_Q3H].state == OWN_LOOKUP &&
            owner_Q1H[iss_owner_Q3H].line == iss_line_Q3H &&
            iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_PREFETCH &&
            owner_Q1H[iss_owner_Q3H].ahead && !owner_promote[iss_owner_Q3H] && !fill_request))
    `N2A_ASSERT_ERROR(icache_extra_cancel_returns_owner_once, clk, rst,
        $past(ahead_cancel_Q3H) |-> owner_Q1H[$past(iss_owner_Q3H)].state == OWN_FREE)
    `N2A_ASSERT_ERROR(icache_extra_never_unpromoted_ram, clk, rst,
        (line_req.valid && !bypass && owner_Q1H[line_req_id[0]].ahead) |->
            owner_Q1H[line_req_id[0]].demand)
    `N2A_ASSERT_ERROR(icache_ahead_unique, clk, rst,
        (ahead_Q1H[0].valid && ahead_Q1H[1].valid) |-> ahead_Q1H[0].line != ahead_Q1H[1].line)
    `N2A_ASSERT_ERROR_KNOWN(icache_ready_known, clk, rst, ready_Q101H)
    `N2A_ASSERT_ERROR(icache_instruction_known_when_ready, clk, rst,
        (ready_Q101H && fetch_rd_en_Q100H) |-> !$isunknown(instruction_Q101H))
    `N2A_ASSERT_ERROR(icache_rd_en_is_lookup, clk, rst, fetch_rd_en_Q100H |-> fetch_lookup_Q100H)
    `N2A_ASSERT_ERROR(icache_issue_accepted, clk, rst, core2cache_req.valid |-> (cache_ready && free_owner_valid))
    // Two lifetime reservations cannot occupy more than two of four TQ slots.
    // Event27 keeps its original TQ threshold and is legally zero here.
    `N2A_ASSERT_ERROR(icache_reserved_tq_bound, clk, rst, tq_free_count >= 2)
    `N2A_ASSERT_ERROR_NEVER(icache_duplicate_owner, clk, rst,
        (&owner_used) && (owner_Q1H[0].line == owner_Q1H[1].line))
    // At most one speculative owner holds the speculative credit: a second
    // may exist only while the first is installing its delivered line
    `N2A_ASSERT_ERROR_NEVER(icache_two_speculative_owners, clk, rst,
        (&owner_used) && owner_Q1H[0].speculative && owner_Q1H[1].speculative &&
        (owner_Q1H[0].state != OWN_INSTALL) && (owner_Q1H[1].state != OWN_INSTALL))
    `N2A_ASSERT_ERROR_NEVER(icache_merge_without_credit, clk, rst, core2cache_req.valid && req_merged)
    `N2A_ASSERT_ERROR(icache_hit_has_owner, clk, rst,
        (answered_Q3H && pipe_hit_Q3H) |-> (owner_Q1H[iss_owner_Q3H].state == OWN_LOOKUP &&
                                         owner_Q1H[iss_owner_Q3H].line == iss_line_Q3H))
    `N2A_ASSERT_ERROR(icache_fill_has_owner, clk, rst, fill_request |->
        ((owner_Q1H[0].state == OWN_LOOKUP && owner_Q1H[0].line == cache2fm_req_Q3H.address[31:4]) ||
         (owner_Q1H[1].state == OWN_LOOKUP && owner_Q1H[1].line == cache2fm_req_Q3H.address[31:4])))
    `N2A_ASSERT_ERROR(icache_ram_demand_priority, clk, rst,
        (line_req.valid && !ram_offer_held && !bypass && reserved_demand) |-> owner_demand[ram_pick])
    `N2A_ASSERT_ERROR(icache_ram_accept_owned, clk, rst,
        (ram_accept && !bypass) |-> ((line_req_id < 3'd2) && (owner_Q1H[line_req_id[0]].state == OWN_WAIT_RAM)))
    `N2A_ASSERT_ERROR(icache_ram_response_owned, clk, rst,
        (line_late && !bypass) |-> ((line_late_id < 3'd2) && (owner_Q1H[line_late_id[0]].state == OWN_RAM)))
    `N2A_ASSERT_ERROR(icache_bypass_response_owned, clk, rst,
        (line_late && bypass) |-> (byp_pending_Q1H && (line_late_id == 3'd0)))
    `N2A_ASSERT_ERROR(icache_prefetch_guardrails, clk, rst,
        prefetch_issue |-> (prefetch_in_ram && prefetch_same_page && !prefetch_pending_Q1H &&
                           !(fetch_lookup_Q100H && !ready_Q101H)))
    `N2A_ASSERT_ERROR(icache_invalidate_empties_buffer, clk, rst, $past(invalidate) |-> buf_valid_Q1H == '0)
    `N2A_ASSERT_ERROR(icache_clear_when_drained, clk, rst, clear_tags |-> owners_drained)
    // Once quiet during a fence, nothing fetches until the sweep ends
    `N2A_ASSERT_ERROR(icache_fence_stays_quiet, clk, rst,
        (!bypass && (inv_state_Q1H == INV_DRAIN) && $past(inv_state_Q1H == INV_DRAIN) && $past(fetch_quiet)) |->
            (fetch_quiet && !line_req.valid))
    `N2A_ASSERT_ERROR(icache_buffer_hit_onehot, clk, rst, $onehot0(buf_hit))
    `N2A_ASSERT_ERROR(icache_line_req_in_ram, clk, rst,
        line_req.valid |-> n2l_pkg::mem_addr_in_region({line_req.line_addr, 4'b0000},
            n2l_pkg::N2L_RAM_BASE_ADDR, n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_RAM_SIZE_BYTES)))
    `N2A_ASSERT_ERROR_NEVER(icache_bypass_touches_cache, clk, rst, bypass && core2cache_req.valid)
    `N2A_ASSERT_ERROR_NEVER(icache_bypass_latch_line_mismatch, clk, rst,
        byp_rsp_now && (byp_latch_addr_next[n2l_pkg::RV_ADDR_W-3:n2l_pkg::CACHE_LINE_OFFSET_W-2] != byp_line_Q1H))
    always_comb begin
        pmon_events = '0;
        pmon_events.ifetch_wait = fetch_rd_en_Q100H && !ready_Q101H;
        pmon_events.icache_demand_access = demand_issue;
        pmon_events.icache_demand_miss = demand_hit_now ? 1'b0 :
            (!bypass && answered_Q3H && iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_DEMAND && pipe_miss_Q3H);
        pmon_events.icache_refill = fill_lands;
        pmon_events.icache_queue_blocked = !bypass && inv_state_Q1H == INV_IDLE && fetch_lookup_Q100H &&
            !buf_hit_any && !demand_pending_Q1H && init_done && tq_free_count < 2;
    end
endmodule
