// nand2linux memory controller (platform/MAS.md "SDRAM command sequencer")
//----------------------------------------------------------
// 1. Present the n2l_ram port contract of MAS_cache.md to the caches (three
//    line-read channels answered on late/late_line, the posted word-write
//    and line-write channels) and drive one n2l_sdram_ctrl behind it.
// 2. Accept reads into D5/I2 pending queues and one auxiliary slot. Retain
//    producer IDs and addresses through physical service and late response;
//    requests accepted before the SDRAM is initialised wait.
// 3. Accept every posted write in its cycle into a byte-masked write buffer
//    that merges writes to one line; export wr_ready for the bypass store.
// 4. Grant one SDRAM operation at a time, demand first: a starved class,
//    then a write drain, then demand reads (D fill, auxiliary, I fetch,
//    rotating), then background reads (store fills, I prefetches), then
//    writes; the next grant may coincide with the completion of the
//    operation in flight. An urgent write may retain its turn once. A read
//    response carries queued buffered bytes of its line. A complete queued line
//    can answer without a device read; a popped write completes before any
//    subsequent read/forward. Pending physical requests retain their owner.
// 5. Translate the RAM window to the 26-bit SDRAM byte address and count
//    reads per channel, writes, merges, refreshes, stall cycles.
//----------------------------------------------------------
// Capture-and-hold memory controller (owner routing, waiting_response) on
// the n2l_ram data records, with queued acceptance/owner sidebands and
// rotating service (platform/MAS.md). Loop rule of MAS_cache.md: late_line
// has no path from any request; the buffer merge reads flops only.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_mem_ctrl #(
    // Pending I-fetch reads: up to 4 (3-bit producer IDs); the I-cache's
    // owners bound what is actually offered
    parameter int FETCH_QUEUE_DEPTH = 2
) (
    output n2l_pkg::t_pmon_events pmon_events,
    input  logic                            clk,
    input  logic                            rst,

    // Line-read channels of the instruction and data caches (n2l_ram contract)
    input  n2l_pkg::t_mem_line_req           fetch_line_req,
    output n2l_pkg::t_mem_line_resp          fetch_line_resp,
    output logic                            fetch_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] fetch_late_line,
    input  n2l_pkg::t_mem_line_req           data_line_req,
    output n2l_pkg::t_mem_line_resp          data_line_resp,
    output logic                            data_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] data_late_line,
    input  n2l_pkg::t_mem_line_req           fill_line_req,
    output n2l_pkg::t_mem_line_resp          fill_line_resp,
    output logic                            fill_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] fill_late_line,
    // Queued reads retain producer IDs through the registered response.
    output logic fetch_req_ready, data_req_ready, fill_req_ready,
    input logic [2:0] fetch_req_id, fill_req_id,
    input logic fill_req_demand,
    // I-fetch demand/prefetch class and promotion of a queued prefetch line
    input logic fetch_req_demand,
    input logic fetch_promote_valid,
    input logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fetch_promote_line,
    input logic fill_promote_valid,
    input logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_promote_line,
    output logic [2:0] fetch_late_id, fill_late_id,
    output logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_late_addr,
    // Posted word write (bypass stores) and posted line write (dirty evictions)
    input  n2l_pkg::t_mem_word_req           wr_req_Q103H,
    input  n2l_pkg::t_mem_line_wr            wr_line_req,
    // The buffer takes a write next cycle and the one after
    output logic                            wr_ready,
    // Never: every response is a late one
    output logic                            resp_same_cycle,
    // A posted write is not yet in the device (buffered or bursting): the
    // DV backdoor contract of platform/MAS.md "SDRAM command sequencer" (a backdoor read of
    // the device alone is stale while this is set; the harness merges the
    // buffered and in-flight bytes instead)
    output logic                            writes_pending,
    // Warm reset (wiki/src/nand2linux/reset/MAS.md): no new arbitration
    // while quiesced (a held decision still completes); nothing buffered, in
    // flight, held or waiting in a read slot (a producers_stopped term)
    input  logic                            quiesce,
    output logic                            drained,

    // The SDRAM controller
    output logic                                      sdram_req_valid,
    output logic                                      sdram_req_write,
    output logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    sdram_req_address,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    sdram_req_data,
    output logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    sdram_req_mask,
    input  logic                                      sdram_req_ready,
    input  logic                                      sdram_resp_valid,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    sdram_resp_data,
    input  logic                                      sdram_idle,
    input  logic                                      sdram_initialized,
    input  logic [31:0]                               sdram_refresh_count
);

    // Starvation guard: a class head (and an I-fetch queue entry) waiting
    // this many cycles is served first (platform MAS)
    localparam int MC_AGE_LIMIT = 64;
    localparam int LINE_ADDR_W = n2l_pkg::CACHE_LINE_ADDR_W;
    localparam int LINE_W      = n2l_pkg::CACHE_LINE_W;

    //----------------------------------------------------------
    // Read slots
    //----------------------------------------------------------

    logic                   fetch_slot_valid_Q1H;
    logic [LINE_ADDR_W-1:0] fetch_slot_addr_Q1H;
    logic                   data_slot_valid_Q1H;
    logic [LINE_ADDR_W-1:0] data_slot_addr_Q1H;
    logic                   fill_slot_valid_Q1H;
    logic [LINE_ADDR_W-1:0] fill_slot_addr_Q1H;
    logic                   inflight_Q1H;
    logic                   inflight_write_Q1H;
    n2l_sdram_pkg::t_mc_owner              owner_Q1H;
    logic                   accept;
    logic                   read_done;
    logic forward_candidate, forward_valid, read_complete;
    logic forward_full;
    logic [LINE_ADDR_W-1:0] forward_addr;
    logic [LINE_W-1:0] forward_line;
    n2l_sdram_pkg::t_mc_owner forward_owner, complete_owner;
    logic [LINE_W-1:0] complete_line;
    logic                   write_done;
    logic                   fetch_cand;
    logic                   data_cand;
    logic                   fill_cand;
    logic                   any_read_cand;
    logic                   arb_write;
    logic                   arb_fill;
    logic                   arb_data;
    logic                   arb_fetch;
    logic [1:0]             arb_kind;
    logic                   held_Q1H;
    logic [1:0]             held_kind_Q1H;
    logic                   pick_write;
    logic                   pick_fill;
    logic                   pick_data;
    logic                   pick_fetch;
    n2l_sdram_pkg::t_mc_owner              pick_owner;
    logic [LINE_ADDR_W-1:0] pick_addr;
    logic [LINE_ADDR_W-1:0] owner_addr;
    logic [LINE_W-1:0]      resp_line;
    logic                   late_valid_Q1H;
    n2l_sdram_pkg::t_mc_owner late_owner_Q1H;
    logic [LINE_W-1:0]      late_line_Q1H;
    logic [31:0]            slot_age_Q1H;

    // Capture: set by the pulse, cleared when this slot's read returns
    assign read_done  = inflight_Q1H && !inflight_write_Q1H && sdram_resp_valid;
    // A write is in the device once the controller can take another
    // operation (a write's PRECHARGE capture point) or is idle again
    assign write_done = inflight_Q1H && inflight_write_Q1H && (sdram_req_ready || sdram_idle);
    // The arbiter may grant in the cycle the operation in flight completes
    // (the controller's capture point); forwarding still needs no operation
    // in flight, so two completions never meet in one cycle
    logic op_free;
    assign op_free = !inflight_Q1H || read_done || write_done;
    logic [2:0] fetch_candidate_id, fill_candidate_id;
    logic [2:0] pick_id, held_id_Q1H, active_id_Q1H, late_id_Q1H;
    logic [2:0] forward_id, complete_id;
    logic [LINE_ADDR_W-1:0] held_addr_Q1H, active_addr_Q1H, late_addr_Q1H, complete_addr;
    logic take_fetch, take_fill;
    logic fetch_cand_demand, fill_cand_demand;
    logic fetch_take_demand, fill_take_demand;
    logic fill_demand_waiting, unused_fetch_demand_waiting;
    logic [$clog2(FETCH_QUEUE_DEPTH+1)-1:0] unused_fetch_count;
    logic [2:0] unused_fill_count;
    assign take_fetch = (accept && pick_fetch) || (forward_valid && (forward_owner == n2l_sdram_pkg::MC_OWNER_FETCH));
    assign take_fill = (accept && pick_fill) || (forward_valid && (forward_owner == n2l_sdram_pkg::MC_OWNER_FILL));
    // I fetches: demand strictly first (a prefetch never hides a demand),
    // except that an entry waiting MC_AGE_LIMIT cycles becomes the candidate,
    // so a prefetch is bounded even while recycled demand owners keep arriving
    n2l_mc_read_queue #(.DEPTH(FETCH_QUEUE_DEPTH), .DEMAND_RUN_LIMIT(0),
                        .OLDEST_AGE_LIMIT(MC_AGE_LIMIT)) u_fetch_queue (
        .clk(clk), .rst(rst), .enqueue_valid(fetch_line_req.valid), .enqueue_ready(fetch_req_ready),
        .enqueue_line(fetch_line_req.line_addr), .enqueue_owner(fetch_req_id), .enqueue_demand(fetch_req_demand),
        .promote_valid(fetch_promote_valid), .promote_line(fetch_promote_line),
        .candidate_valid(fetch_slot_valid_Q1H), .candidate_line(fetch_slot_addr_Q1H),
        .candidate_owner(fetch_candidate_id), .candidate_demand(fetch_cand_demand),
        .demand_waiting(unused_fetch_demand_waiting),
        .take_valid(take_fetch), .take_owner(forward_valid ? forward_id : pick_id), .take_demand(fetch_take_demand),
        .count(unused_fetch_count)
    );
    n2l_mc_read_queue #(.DEPTH(5)) u_fill_queue (
        .clk(clk), .rst(rst), .enqueue_valid(fill_line_req.valid), .enqueue_ready(fill_req_ready),
        .enqueue_line(fill_line_req.line_addr), .enqueue_owner(fill_req_id), .enqueue_demand(fill_req_demand),
        .promote_valid(fill_promote_valid), .promote_line(fill_promote_line),
        .candidate_valid(fill_slot_valid_Q1H), .candidate_line(fill_slot_addr_Q1H),
        .candidate_owner(fill_candidate_id), .candidate_demand(fill_cand_demand),
        .demand_waiting(fill_demand_waiting),
        .take_valid(take_fill), .take_owner(forward_valid ? forward_id : pick_id), .take_demand(fill_take_demand),
        .count(unused_fill_count)
    );
    assign data_req_ready = !data_slot_valid_Q1H;
    logic next_data_slot_valid_Q1H;
    assign next_data_slot_valid_Q1H = (data_line_req.valid && data_req_ready) ? 1'b1 : ((read_complete && (complete_owner == n2l_sdram_pkg::MC_OWNER_DATA)) ? 1'b0 : data_slot_valid_Q1H);
    `N2A_DFF_RST(data_slot_valid_Q1H,
             next_data_slot_valid_Q1H,
             clk, rst)
    logic [LINE_ADDR_W-1:0] next_data_slot_addr_Q1H;
    assign next_data_slot_addr_Q1H = data_line_req.line_addr;
    logic data_slot_capture;
    assign data_slot_capture = data_line_req.valid && data_req_ready;
    `N2A_DFF_RST_EN(data_slot_addr_Q1H, next_data_slot_addr_Q1H, clk, data_slot_capture, rst, '0)
    // A slot is a candidate while it waits and is not the read in flight
    assign fetch_cand    = fetch_slot_valid_Q1H;
    assign data_cand     = data_slot_valid_Q1H  && !(inflight_Q1H && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_DATA));
    assign fill_cand     = fill_slot_valid_Q1H;
    assign any_read_cand = fetch_cand || data_cand || fill_cand;

    //----------------------------------------------------------
    // Write buffer
    //----------------------------------------------------------

    n2l_sdram_pkg::t_mc_wb_entry           wb_Q1H [0:n2l_sdram_pkg::MC_WB_DEPTH-1];
    n2l_sdram_pkg::t_mc_wb_entry           wb_next [0:n2l_sdram_pkg::MC_WB_DEPTH-1];
    logic [n2l_sdram_pkg::MC_WB_PTR_W-1:0] wb_head_Q1H;
    logic [n2l_sdram_pkg::MC_WB_PTR_W-1:0] wb_tail_Q1H;
    logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] wb_count_Q1H;
    logic                   post_valid;
    logic                   post_word;
    logic [LINE_ADDR_W-1:0] post_addr;
    logic [LINE_W-1:0]      post_line;
    logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0] post_mask;
    logic [1:0]             post_word_offset;
    logic [n2l_sdram_pkg::MC_WB_DEPTH-1:0] wb_merge_hit;
    logic                   wb_merge;
    logic                   wb_alloc;
    logic                   wb_pop;
    logic                   wb_nonempty;
    logic                   wb_urgent;
    logic                   wb_change;

    // The posted write of this cycle as a masked line
    assign post_word        = wr_req_Q103H.wr_en;
    assign post_valid       = post_word || wr_line_req.valid;
    assign post_word_offset = wr_req_Q103H.word_idx[1:0];
    always_comb begin
        if (wr_line_req.valid) begin
            post_addr = wr_line_req.line_addr;
            post_line = wr_line_req.line;
            post_mask = '1;
        end else begin
            post_addr = wr_req_Q103H.word_idx[LINE_ADDR_W+1:2];
            // The word replicated into every position; the mask selects one
            post_line = {n2l_pkg::CACHE_LINE_WORDS{wr_req_Q103H.wr_word}};
            post_mask = n2l_sdram_pkg::SDRAM_MASK_W'(wr_req_Q103H.lane_wr_en) << (post_word_offset * 4);
        end
    end

    // Merge into the entry of the same line unless it pops this cycle
    always_comb begin
        for (int i = 0; i < n2l_sdram_pkg::MC_WB_DEPTH; i++)
            wb_merge_hit[i] = post_valid && wb_Q1H[i].valid && (wb_Q1H[i].line_addr == post_addr) &&
                              !(wb_pop && (wb_head_Q1H == n2l_sdram_pkg::MC_WB_PTR_W'(i)));
    end
    assign wb_merge    = |wb_merge_hit;
    assign wb_alloc    = post_valid && !wb_merge;
    assign wb_nonempty = wb_count_Q1H != '0;
    assign wb_urgent   = wb_count_Q1H >= n2l_sdram_pkg::MC_WB_CNT_W'(n2l_sdram_pkg::MC_WB_URGENT);
    assign wr_ready    = wb_count_Q1H <= n2l_sdram_pkg::MC_WB_CNT_W'(n2l_sdram_pkg::MC_WB_DEPTH - 2);
    assign wb_change   = wb_alloc || wb_merge || wb_pop;

    always_comb begin
        for (int i = 0; i < n2l_sdram_pkg::MC_WB_DEPTH; i++) begin
            wb_next[i] = wb_Q1H[i];
            if (wb_pop && (wb_head_Q1H == n2l_sdram_pkg::MC_WB_PTR_W'(i)))
                wb_next[i].valid = 1'b0;
            if (wb_merge_hit[i]) begin
                for (int b = 0; b < n2l_sdram_pkg::SDRAM_MASK_W; b++)
                    if (post_mask[b]) wb_next[i].line[b*8 +: 8] = post_line[b*8 +: 8];
                wb_next[i].mask = wb_Q1H[i].mask | post_mask;
            end
            if (wb_alloc && (wb_tail_Q1H == n2l_sdram_pkg::MC_WB_PTR_W'(i))) begin
                wb_next[i].valid     = 1'b1;
                wb_next[i].line_addr = post_addr;
                wb_next[i].line      = post_line;
                wb_next[i].mask      = post_mask;
            end
        end
    end
    `N2A_DFF_ARRAY_RST_EN(wb_Q1H, wb_next, clk, wb_change, rst)
    logic [n2l_sdram_pkg::MC_WB_PTR_W-1:0] next_wb_head_Q1H;
    assign next_wb_head_Q1H = wb_head_Q1H + n2l_sdram_pkg::MC_WB_PTR_W'(wb_pop);
    `N2A_DFF_RST(wb_head_Q1H, next_wb_head_Q1H, clk, rst)
    logic [n2l_sdram_pkg::MC_WB_PTR_W-1:0] next_wb_tail_Q1H;
    assign next_wb_tail_Q1H = wb_tail_Q1H + n2l_sdram_pkg::MC_WB_PTR_W'(wb_alloc);
    `N2A_DFF_RST(wb_tail_Q1H, next_wb_tail_Q1H, clk, rst)
    logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] next_wb_count_Q1H;
    assign next_wb_count_Q1H = wb_count_Q1H + n2l_sdram_pkg::MC_WB_CNT_W'(wb_alloc) - n2l_sdram_pkg::MC_WB_CNT_W'(wb_pop);
    `N2A_DFF_RST(wb_count_Q1H, next_wb_count_Q1H, clk, rst)

    // Complete queued lines can answer without a device read. Keep the WB
    // entry live. A previously presented physical read cannot be cancelled;
    // a held write may coexist with forwarding while its handshake stalls.
    assign forward_owner = (read_kind == 2'd1) ? n2l_sdram_pkg::MC_OWNER_FILL :
        ((read_kind == 2'd2) ? n2l_sdram_pkg::MC_OWNER_DATA : n2l_sdram_pkg::MC_OWNER_FETCH);
    assign forward_addr = (read_kind == 2'd1) ? fill_slot_addr_Q1H :
        ((read_kind == 2'd2) ? data_slot_addr_Q1H : fetch_slot_addr_Q1H);
    always_comb begin
        forward_full = 1'b0;
        forward_line = '0;
        for (int i = 0; i < n2l_sdram_pkg::MC_WB_DEPTH; i++) begin
            if (wb_Q1H[i].valid && (wb_Q1H[i].line_addr == forward_addr) && (&wb_Q1H[i].mask)) begin
                forward_full = 1'b1;
                forward_line = wb_Q1H[i].line;
            end
        end
    end
    assign forward_id = (read_kind == 2'd1) ? fill_candidate_id : ((read_kind == 2'd2) ? 3'd0 : fetch_candidate_id);
    assign forward_candidate = !inflight_Q1H && !quiesce && any_read_cand && forward_full &&
        (!held_Q1H || (held_kind_Q1H == 2'd0));
    // A write accepted this cycle leaves the searchable buffer and completes
    // physically first. Otherwise snapshot only registered older WB bytes.
    assign forward_valid = forward_candidate && !(pick_write && sdram_req_ready);
    assign read_complete = read_done || forward_valid;
    assign complete_owner = forward_valid ? forward_owner : owner_Q1H;
    assign complete_line = forward_valid ? forward_line : resp_line;
    assign complete_id = forward_valid ? forward_id : active_id_Q1H;
    assign complete_addr = forward_valid ? forward_addr : active_addr_Q1H;

    //----------------------------------------------------------
    // Arbitration and the SDRAM request
    //----------------------------------------------------------

    // Demand-first selection (platform/MAS.md "Writeback forwarding and
    // bounded arbitration"), from registered state only:
    //   1. a class whose head has waited MC_AGE_LIMIT cycles (starvation
    //      guard; fixed write/fill/data/fetch order among aged classes);
    //   2. writes while draining (from MC_WB_URGENT entries down to empty);
    //   3. demand reads: D-fill demand, the auxiliary slot and I-fetch
    //      demand, rotating with equal priority;
    //   4. background reads: store fills and I prefetches, rotating;
    //   5. writes.
    // Class kinds: 0 write, 1 fill, 2 data (auxiliary), 3 fetch.
    localparam int MC_AGE_W     = 8;
    logic [1:0] demand_cursor_Q1H, background_cursor_Q1H;
    logic [1:0] next_demand_cursor, next_background_cursor;
    logic drain_Q1H, next_drain;
    logic service_valid;
    logic [1:0] service_kind, read_kind;
    logic arb_found, read_found;
    logic [3:0] class_pending, class_demand, class_background, class_aged;
    logic [MC_AGE_W-1:0] class_age_Q1H [0:3];
    logic [MC_AGE_W-1:0] class_age_next [0:3];
    logic service_demand;
    assign class_pending    = {fetch_cand, data_cand, fill_cand, wb_nonempty};
    // The D-fill class ranks as demand while its queue holds a demand entry,
    // even when the store-progress quota made a store fill its candidate, so
    // a D demand never waits at background priority behind its own queue
    logic fill_rank_demand;
    assign fill_rank_demand = fill_cand_demand || fill_demand_waiting;
    assign class_demand     = {fetch_cand && fetch_cand_demand, data_cand, fill_cand && fill_rank_demand, 1'b0};
    assign class_background = {fetch_cand && !fetch_cand_demand, 1'b0, fill_cand && !fill_rank_demand, 1'b0};
    always_comb begin
        for (int k = 0; k < 4; k++)
            class_aged[k] = class_pending[k] && (class_age_Q1H[k] >= MC_AGE_W'(MC_AGE_LIMIT));
    end
    // Rotation from a cursor among read kinds 1..3
    logic [1:0] scan_read_kind;
    always_comb begin
        scan_read_kind = '0;
        arb_found = 1'b0;
        arb_kind  = '0;
        read_found = 1'b0;
        read_kind  = '0;
        // Reads, in priority order (the forwarding candidate is this read)
        for (int i = 1; i < 4; i++)
            if (!read_found && class_aged[i]) begin read_found = 1'b1; read_kind = 2'(i); end
        for (int i = 0; i < 3; i++) begin
            scan_read_kind = 2'(1 + ((32'(demand_cursor_Q1H) - 1 + i) % 3));
            if (!read_found && class_demand[scan_read_kind]) begin read_found = 1'b1; read_kind = scan_read_kind; end
        end
        for (int i = 0; i < 3; i++) begin
            scan_read_kind = 2'(1 + ((32'(background_cursor_Q1H) - 1 + i) % 3));
            if (!read_found && class_background[scan_read_kind]) begin read_found = 1'b1; read_kind = scan_read_kind; end
        end
        // Grant: aged classes, drain, then reads, then writes
        if (|class_aged) begin
            arb_found = 1'b1;
            arb_kind  = class_aged[0] ? 2'd0 : read_kind;
        end else if (drain_Q1H && wb_nonempty) begin
            arb_found = 1'b1;
            arb_kind  = 2'd0;
        end else if (read_found) begin
            arb_found = 1'b1;
            arb_kind  = read_kind;
        end else if (wb_nonempty) begin
            arb_found = 1'b1;
            arb_kind  = 2'd0;
        end
    end
    assign arb_write = op_free && !quiesce && arb_found && (arb_kind == 2'd0);
    assign arb_fill  = op_free && !quiesce && arb_found && (arb_kind == 2'd1);
    assign arb_data  = op_free && !quiesce && arb_found && (arb_kind == 2'd2);
    assign arb_fetch = op_free && !quiesce && arb_found && (arb_kind == 2'd3);
    assign service_valid = accept || forward_valid;
    assign service_kind = forward_valid ? read_kind :
        (held_Q1H ? held_kind_Q1H : arb_kind);
    // The served request's own class (the entry removed by ID, so a held
    // choice is classified as itself, not as the queue's current candidate)
    // decides which cursor moves past it; the auxiliary slot is demand
    assign service_demand = (service_kind == 2'd1) ? fill_take_demand :
                            ((service_kind == 2'd3) ? fetch_take_demand : 1'b1);
    logic demand_cursor_en, background_cursor_en;
    assign demand_cursor_en     = service_valid && (service_kind != 2'd0) && service_demand;
    assign background_cursor_en = service_valid && (service_kind != 2'd0) && !service_demand;
    assign next_demand_cursor     = (service_kind == 2'd3) ? 2'd1 : service_kind + 2'd1;
    assign next_background_cursor = next_demand_cursor;
    `N2A_DFF_RST_EN(demand_cursor_Q1H, next_demand_cursor, clk, demand_cursor_en, rst, 2'd1)
    `N2A_DFF_RST_EN(background_cursor_Q1H, next_background_cursor, clk, background_cursor_en, rst, 2'd1)
    // Write drain hysteresis: from MC_WB_URGENT entries until empty
    assign next_drain = wb_urgent ? 1'b1 : (wb_nonempty ? drain_Q1H : 1'b0);
    `N2A_DFF_RST(drain_Q1H, next_drain, clk, rst)
    // Head age per class: cycles waiting since the class was last served,
    // counted only while the device can serve (initialised, not quiescing)
    always_comb begin
        for (int k = 0; k < 4; k++) begin
            if (!class_pending[k] || (service_valid && (service_kind == 2'(k))))
                class_age_next[k] = '0;
            else if (sdram_initialized && !quiesce && (class_age_Q1H[k] != '1))
                class_age_next[k] = class_age_Q1H[k] + 1'b1;
            else
                class_age_next[k] = class_age_Q1H[k];
        end
    end
    `N2A_DFF_ARRAY_RST_EN(class_age_Q1H, class_age_next, clk, 1'b1, rst)
    // A decision presented while the controller is not ready (a refresh) is
    // held until accepted (captured-request rule); a younger
    // higher-priority request waits one operation
    logic next_held_Q1H;
    assign next_held_Q1H = sdram_req_valid && !accept;
    `N2A_DFF_RST(held_Q1H, next_held_Q1H, clk, rst)
    logic arb_capture;
    assign arb_capture = !held_Q1H;
    `N2A_DFF_RST_EN(held_kind_Q1H, arb_kind, clk, arb_capture, rst, '0)
    assign pick_write = held_Q1H ? (held_kind_Q1H == 2'd0) : arb_write;
    assign pick_fill  = held_Q1H ? (held_kind_Q1H == 2'd1) : arb_fill;
    assign pick_data  = held_Q1H ? (held_kind_Q1H == 2'd2) : arb_data;
    assign pick_fetch = held_Q1H ? (held_kind_Q1H == 2'd3) : arb_fetch;
    assign pick_owner = pick_fill ? n2l_sdram_pkg::MC_OWNER_FILL : (pick_data ? n2l_sdram_pkg::MC_OWNER_DATA : (pick_fetch ? n2l_sdram_pkg::MC_OWNER_FETCH : n2l_sdram_pkg::MC_OWNER_NONE));
    assign pick_addr  = held_Q1H ? held_addr_Q1H : pick_write ? wb_Q1H[wb_head_Q1H].line_addr :
                        (pick_fill ? fill_slot_addr_Q1H : (pick_data ? data_slot_addr_Q1H : fetch_slot_addr_Q1H));

    assign pick_id = held_Q1H ? held_id_Q1H :
        (pick_fill ? fill_candidate_id : (pick_fetch ? fetch_candidate_id : 3'd0));
    `N2A_DFF_RST_EN(held_addr_Q1H, pick_addr, clk, arb_capture, rst, '0)
    `N2A_DFF_RST_EN(held_id_Q1H, pick_id, clk, arb_capture, rst, '0)
    `N2A_DFF_RST_EN(active_addr_Q1H, pick_addr, clk, accept, rst, '0)
    `N2A_DFF_RST_EN(active_id_Q1H, pick_id, clk, accept, rst, '0)

    assign sdram_req_valid   = pick_write || ((pick_fill || pick_data || pick_fetch) && !forward_candidate);
    assign sdram_req_write   = pick_write;
    // The RAM window offset is the SDRAM byte address (the base is aligned)
    assign sdram_req_address = n2l_sdram_pkg::SDRAM_ADDR_W'({pick_addr, {n2l_pkg::CACHE_LINE_OFFSET_W{1'b0}}} - n2l_pkg::N2L_RAM_BASE_ADDR);
    assign sdram_req_data    = wb_Q1H[wb_head_Q1H].line;
    assign sdram_req_mask    = wb_Q1H[wb_head_Q1H].mask;
    assign accept            = sdram_req_valid && sdram_req_ready;
    assign wb_pop            = accept && pick_write;

    // One operation in flight: a read until its response, a write until the
    // controller is idle again (the burst is then in the device)
    logic next_inflight_Q1H;
    assign next_inflight_Q1H = accept ? 1'b1 : ((read_done || write_done) ? 1'b0 : inflight_Q1H);
    `N2A_DFF_RST(inflight_Q1H, next_inflight_Q1H, clk, rst)
    `N2A_DFF_RST_EN(inflight_write_Q1H, pick_write, clk, accept, rst, 1'b0)
    `N2A_DFF_RST_EN(owner_Q1H, pick_owner, clk, accept, rst, n2l_sdram_pkg::MC_OWNER_NONE)

    //----------------------------------------------------------
    // Responses (routed by owner, merged with the buffer)
    //----------------------------------------------------------

    assign owner_addr = active_addr_Q1H;

    // Every byte the buffer holds for the responding line wins over the device
    always_comb begin
        resp_line = sdram_resp_data;
        for (int i = 0; i < n2l_sdram_pkg::MC_WB_DEPTH; i++) begin
            if (wb_Q1H[i].valid && (wb_Q1H[i].line_addr == owner_addr)) begin
                for (int b = 0; b < n2l_sdram_pkg::SDRAM_MASK_W; b++)
                    if (wb_Q1H[i].mask[b]) resp_line[b*8 +: 8] = wb_Q1H[i].line[b*8 +: 8];
            end
        end
    end

    // The SDRAM response or complete queued-WB snapshot stops at this register.
    // A cache sees its late response one cycle after capture;
    // the owner slot is already clear, but drained stays low until delivery.
    `N2A_DFF_RST(late_valid_Q1H, read_complete, clk, rst)
    `N2A_DFF_RST_EN(late_owner_Q1H, complete_owner, clk, read_complete, rst, n2l_sdram_pkg::MC_OWNER_NONE)
    `N2A_DFF_RST_EN(late_line_Q1H, complete_line, clk, read_complete, rst, '0)
    `N2A_DFF_RST_EN(late_id_Q1H, complete_id, clk, read_complete, rst, '0)
    `N2A_DFF_RST_EN(late_addr_Q1H, complete_addr, clk, read_complete, rst, '0)
    assign fetch_late_id = late_id_Q1H;
    assign fill_late_id = late_id_Q1H;
    assign fill_late_addr = late_addr_Q1H;
    assign fetch_late = late_valid_Q1H && (late_owner_Q1H == n2l_sdram_pkg::MC_OWNER_FETCH);
    assign data_late  = late_valid_Q1H && (late_owner_Q1H == n2l_sdram_pkg::MC_OWNER_DATA);
    assign fill_late  = late_valid_Q1H && (late_owner_Q1H == n2l_sdram_pkg::MC_OWNER_FILL);
    assign fetch_late_line = fetch_late ? late_line_Q1H : '0;
    assign data_late_line  = data_late  ? late_line_Q1H : '0;
    assign fill_late_line  = fill_late  ? late_line_Q1H : '0;
    assign fetch_line_resp.valid = fetch_late;
    assign fetch_line_resp.line  = fetch_late_line;
    assign data_line_resp.valid  = data_late;
    assign data_line_resp.line   = data_late_line;
    assign fill_line_resp.valid  = fill_late;
    assign fill_line_resp.line   = fill_late_line;
    assign resp_same_cycle = 1'b0;
    assign writes_pending  = wb_nonempty || (inflight_Q1H && inflight_write_Q1H);
    assign drained         = !wb_nonempty && !inflight_Q1H && !held_Q1H && !late_valid_Q1H &&
                             !fetch_slot_valid_Q1H && !data_slot_valid_Q1H && !fill_slot_valid_Q1H;

    //----------------------------------------------------------
    // Counters (DV-visible)
    //----------------------------------------------------------

    logic [31:0] fetch_read_count;
    logic [31:0] data_read_count;
    logic [31:0] fill_read_count;
    logic [31:0] write_count;
    logic [31:0] word_write_count;
    logic [31:0] line_write_count;
    logic [31:0] write_merge_count;
    logic [31:0] refresh_count;
    logic [31:0] stall_cycle_count;
    logic [31:0] init_cycle_count;
    logic        stall_now;

    assign stall_now = (fetch_slot_valid_Q1H || data_slot_valid_Q1H || fill_slot_valid_Q1H || (inflight_Q1H && !inflight_write_Q1H)) && !read_complete;
    logic [31:0] next_fetch_read_count;
    assign next_fetch_read_count = fetch_read_count  + 32'(accept && pick_fetch);
    `N2A_DFF_RST(fetch_read_count,  next_fetch_read_count, clk, rst)
    logic [31:0] next_data_read_count;
    assign next_data_read_count = data_read_count   + 32'(accept && pick_data);
    `N2A_DFF_RST(data_read_count,   next_data_read_count, clk, rst)
    logic [31:0] next_fill_read_count;
    assign next_fill_read_count = fill_read_count   + 32'(accept && pick_fill);
    `N2A_DFF_RST(fill_read_count,   next_fill_read_count, clk, rst)
    logic [31:0] next_write_count;
    assign next_write_count = write_count       + 32'(wb_pop);
    `N2A_DFF_RST(write_count,       next_write_count, clk, rst)
    logic [31:0] next_word_write_count;
    assign next_word_write_count = word_write_count  + 32'(post_word);
    `N2A_DFF_RST(word_write_count,  next_word_write_count, clk, rst)
    logic [31:0] next_line_write_count;
    assign next_line_write_count = line_write_count  + 32'(wr_line_req.valid);
    `N2A_DFF_RST(line_write_count,  next_line_write_count, clk, rst)
    logic [31:0] next_write_merge_count;
    assign next_write_merge_count = write_merge_count + 32'(wb_merge);
    `N2A_DFF_RST(write_merge_count, next_write_merge_count, clk, rst)
    logic [31:0] next_stall_cycle_count;
    assign next_stall_cycle_count = stall_cycle_count + 32'(stall_now);
    `N2A_DFF_RST(stall_cycle_count, next_stall_cycle_count, clk, rst)
    logic [31:0] next_init_cycle_count;
    assign next_init_cycle_count = init_cycle_count  + 32'(!sdram_initialized);
    `N2A_DFF_RST(init_cycle_count,  next_init_cycle_count, clk, rst)
    assign refresh_count = sdram_refresh_count;
    // Telemetry mirrored for a DV backdoor and the word request's read bit have
    // no consumer inside the controller; witnessed explicitly (project idiom).
    logic unused_record_fields;
    assign unused_record_fields = ^{refresh_count, wr_req_Q103H.rd_en};

    // Oldest waiting slot age: a request is never dropped
    logic [31:0] next_slot_age_Q1H;
    assign next_slot_age_Q1H = stall_now ? slot_age_Q1H + 1'b1 : '0;
    `N2A_DFF_RST(slot_age_Q1H, next_slot_age_Q1H, clk, rst)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(mem_ctrl_req_known, clk, rst,
                       {fetch_line_req.valid, data_line_req.valid, fill_line_req.valid, wr_req_Q103H.wr_en, wr_line_req.valid})
    // The auxiliary channel keeps one slot; its serial producers (host read,
    // bypass) never offer while it is owed, so a refused offer would be lost.
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_data_req_while_pending, clk, rst,
        data_line_req.valid && !data_req_ready)
    // A producer retains IDs until its response, including active service.
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_fetch_active_id_reuse, clk, rst,
        fetch_line_req.valid && fetch_req_ready && inflight_Q1H &&
        (owner_Q1H == n2l_sdram_pkg::MC_OWNER_FETCH) && (fetch_req_id == active_id_Q1H))
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_fill_active_id_reuse, clk, rst,
        fill_line_req.valid && fill_req_ready && inflight_Q1H &&
        (owner_Q1H == n2l_sdram_pkg::MC_OWNER_FILL) && (fill_req_id == active_id_Q1H))
    // The word write exists only in bypass mode, the eviction only with caches
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_two_writes, clk, rst, wr_req_Q103H.wr_en && wr_line_req.valid)
    // The buffer never overflows: cached mode by construction, bypass by wr_ready
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_write_buffer_overflow, clk, rst,
                       wb_alloc && (wb_count_Q1H == n2l_sdram_pkg::MC_WB_CNT_W'(n2l_sdram_pkg::MC_WB_DEPTH)) && !wb_pop)
    `N2A_ASSERT_ERROR(mem_ctrl_wr_ready_honoured, clk, rst,
                 wr_req_Q103H.wr_en |-> $past(wr_ready))
    // Every request is inside the RAM window (the 64 MiB of the part);
    // checked on the captured slots and buffer entries as sampled one cycle
    // earlier ($past pairs a valid with the address it was captured with:
    // the simulator evaluates a concurrent assertion in the clocked process, so
    // a valid that rose at this edge could otherwise be paired with the
    // address flop's value before the same edge, the reset zero).
    // The simulator in use (Verilator 5.052) cannot apply $past to an element
    // of an unpacked struct array (wb_Q1H[i].valid / .line_addr), so the
    // buffer fields are aliased into packed vectors by continuous assignment.
    // An alias is pure combinational wiring of the same flop outputs with no
    // register, reset or enable of its own: in every preponed sampling region
    // it equals the field it mirrors, so $past(alias[i]) is the value
    // wb_Q1H[i] held one clock earlier, exactly what the direct form sampled.
    // The property, its clock, its reset disable, its severity and its seven
    // terms are unchanged. The aliases are unconditional; with assertions
    // disabled they are unused wiring that synthesis removes.
    logic [n2l_sdram_pkg::MC_WB_DEPTH-1:0]                  wb_valid_alias_Q1H;
    logic [n2l_sdram_pkg::MC_WB_DEPTH-1:0][LINE_ADDR_W-1:0] wb_line_addr_alias_Q1H;
    // Quartus rejects an inline genvar declaration (a synthesis finding; the
    // same form failed Analysis & Synthesis here, error 10170), so the loop
    // variable is declared separately inside an explicit generate region.
    genvar wb_alias_idx;
    generate
        for (wb_alias_idx = 0; wb_alias_idx < n2l_sdram_pkg::MC_WB_DEPTH; wb_alias_idx++) begin : g_wb_alias
            assign wb_valid_alias_Q1H[wb_alias_idx]     = wb_Q1H[wb_alias_idx].valid;
            assign wb_line_addr_alias_Q1H[wb_alias_idx] = wb_Q1H[wb_alias_idx].line_addr;
        end
    endgenerate
    `N2A_ASSERT_ERROR(mem_ctrl_addr_in_window, clk, rst,
                 (!$past(fetch_slot_valid_Q1H) || n2l_sdram_pkg::mem_ctrl_line_in_window($past(fetch_slot_addr_Q1H))) &&
                 (!$past(data_slot_valid_Q1H)  || n2l_sdram_pkg::mem_ctrl_line_in_window($past(data_slot_addr_Q1H))) &&
                 (!$past(fill_slot_valid_Q1H)  || n2l_sdram_pkg::mem_ctrl_line_in_window($past(fill_slot_addr_Q1H))) &&
                 (!$past(wb_valid_alias_Q1H[0]) || n2l_sdram_pkg::mem_ctrl_line_in_window($past(wb_line_addr_alias_Q1H[0]))) &&
                 (!$past(wb_valid_alias_Q1H[1]) || n2l_sdram_pkg::mem_ctrl_line_in_window($past(wb_line_addr_alias_Q1H[1]))) &&
                 (!$past(wb_valid_alias_Q1H[2]) || n2l_sdram_pkg::mem_ctrl_line_in_window($past(wb_line_addr_alias_Q1H[2]))) &&
                 (!$past(wb_valid_alias_Q1H[3]) || n2l_sdram_pkg::mem_ctrl_line_in_window($past(wb_line_addr_alias_Q1H[3]))))
    // The presented operation does not change while the controller is not
    // ready (a same-line merge may grow a presented write's data and mask)
    `N2A_ASSERT_ERROR_STABLE_WHEN(mem_ctrl_request_stable, clk, rst,
                             sdram_req_valid && !sdram_req_ready,
                             {sdram_req_valid, sdram_req_write, sdram_req_address})
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_forward_response_collision, clk, rst, forward_valid && read_done)
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_forward_popped_write, clk, rst, forward_valid && wb_pop)
    `N2A_ASSERT_ERROR(mem_ctrl_one_owner, clk, rst, $onehot0({fetch_late, data_late, fill_late}))
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_unsolicited_response, clk, rst,
                       sdram_resp_valid && !(inflight_Q1H && !inflight_write_Q1H))
    `N2A_ASSERT_ERROR(mem_ctrl_request_dropped, clk, rst, slot_age_Q1H < 32'(n2l_sdram_pkg::MC_SLOT_TIMEOUT))
    // Starvation bound: an aged class is served within the other aged
    // classes, the operation in flight and a refresh (4 x 19 + 8 cycles)
    genvar class_idx;
    generate
        for (class_idx = 0; class_idx < 4; class_idx++) begin : g_class_starvation
            `N2A_ASSERT_ERROR(mem_ctrl_class_starved, clk, rst,
                         32'(class_age_Q1H[class_idx]) <= 32'(MC_AGE_LIMIT + 4 * 19 + 8))
        end
    endgenerate
    `N2A_ASSERT_ERROR_KNOWN(mem_ctrl_fetch_class_known, clk, rst,
                       fetch_line_req.valid ? fetch_req_demand : 1'b0)
    // A popped write is in the device before any later read is issued
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_read_after_popped_write, clk, rst,
                       accept && !pick_write && inflight_Q1H && !(read_done || write_done))
    // Every accepted operation completes once before the next is accepted
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_accept_while_busy, clk, rst,
                       accept && inflight_Q1H && !(read_done || write_done))
    // A response carries every buffered byte of its line. The expected line is
    // computed by continuous assignment outside the property: Verilator 5.032
    // cannot apply the assertion's implicit $sampled to the unpacked write
    // buffer argument. The wire is combinational over the same inputs and flop
    // outputs, so in the sampling region it equals the inline call; the
    // property, clock, reset disable and severity are unchanged. With
    // assertions disabled it is unused wiring that synthesis removes.
    logic [LINE_W-1:0] resp_expected;
    assign resp_expected = n2l_sdram_pkg::mem_ctrl_fwd_check(sdram_resp_data, owner_addr, wb_Q1H);
    `N2A_ASSERT_ERROR(mem_ctrl_resp_reflects_buffer, clk, rst, read_done |-> (resp_line == resp_expected))
    `N2A_ASSERT_ERROR(mem_ctrl_resp_known, clk, rst, read_done |-> !$isunknown(resp_line))

    // Passive PMON observations; no event feeds functional control.
    always_comb begin
        pmon_events = '0;
        pmon_events.mem_fetch_read = accept && pick_fetch;
        pmon_events.mem_data_read = accept && pick_data;
        pmon_events.mem_fill_read = accept && pick_fill;
        pmon_events.mem_write = accept && pick_write;
        pmon_events.mem_backpressure = sdram_req_valid && !sdram_req_ready;
        pmon_events.mem_read_service = inflight_Q1H && !inflight_write_Q1H;
        pmon_events.mem_write_pending = writes_pending;
    end

endmodule
