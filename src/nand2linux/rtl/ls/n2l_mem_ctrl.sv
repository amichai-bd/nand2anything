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
// 4. Rotate one SDRAM operation at a time across writes, D fills, auxiliary
//    reads and I fetches; the next grant may coincide with the completion
//    of the operation in flight. An urgent write may retain its turn once. A read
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

module n2l_mem_ctrl #(parameter bit FAST_PIPE = 1'b0) (
    input logic [2:0] return_delivered,
    input logic posted_write_permission,
    input logic cpu_tick,
    output logic [1:0] fetch_queue_count,
    output logic [2:0] fill_queue_count,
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
    input logic fill_promote_valid,
    input logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_promote_line,
    output logic [2:0] fetch_late_id, fill_late_id,
    output logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_late_addr,
    // Posted word write (bypass stores) and posted line write (dirty evictions)
    input  n2l_pkg::t_mem_word_req           wr_req_Q103H,
    input  n2l_pkg::t_mem_line_wr            wr_line_req,
    // The buffer takes a write next cycle and the one after
    output logic                            wr_ready,
    // Free write-buffer entries (registered): the D-cache's fence.i clean
    // reserves one per clean in flight (wiki platform/MAS.md "D-cache clean")
    output logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] wr_free,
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
    logic remove_fetch, remove_fill;
    logic [2:0] remove_fetch_id, remove_fill_id;
    logic [2:0] take_id;
    logic raw_fetch_valid, raw_fill_valid;
    logic [2:0] return_reserved;

    assign fetch_queue_count = unused_fetch_count;
    assign fill_queue_count = unused_fill_count;
    assign take_id = forward_valid ? forward_id : pick_id;
    generate
        if (FAST_PIPE) begin : g_fast_removal
            logic [2:0] reserve_return, next_return_reserved;
    assign reserve_return = {
        (sdram_req_valid && pick_fill) || (forward_valid && forward_owner == n2l_sdram_pkg::MC_OWNER_FILL),
        (sdram_req_valid && pick_data) || (forward_valid && forward_owner == n2l_sdram_pkg::MC_OWNER_DATA),
        (sdram_req_valid && pick_fetch) || (forward_valid && forward_owner == n2l_sdram_pkg::MC_OWNER_FETCH)};
            assign next_return_reserved = (return_reserved & ~return_delivered) | reserve_return;
            `N2A_DFF_RST(return_reserved, next_return_reserved, clk, rst)
            `N2A_DFF_RST(remove_fetch, take_fetch, clk, rst)
            `N2A_DFF_RST(remove_fill, take_fill, clk, rst)
            `N2A_DFF_RST(remove_fetch_id, take_id, clk, rst)
            `N2A_DFF_RST(remove_fill_id, take_id, clk, rst)
        end else begin : g_legacy_removal
            logic unused_return_delivered;
            assign unused_return_delivered = ^{return_delivered, posted_write_permission};
            assign return_reserved = '0;
            assign remove_fetch = take_fetch;
            assign remove_fill = take_fill;
            assign remove_fetch_id = take_id;
            assign remove_fill_id = take_id;
        end
    endgenerate
    assign fetch_slot_valid_Q1H = raw_fetch_valid && !(FAST_PIPE && remove_fetch);
    assign fill_slot_valid_Q1H = raw_fill_valid && !(FAST_PIPE && remove_fill);
    logic unused_fetch_demand, unused_fill_demand;
    logic [1:0] unused_fetch_count;
    logic [2:0] unused_fill_count;
    assign take_fetch = (accept && pick_fetch) || (forward_valid && (forward_owner == n2l_sdram_pkg::MC_OWNER_FETCH));
    assign take_fill = (accept && pick_fill) || (forward_valid && (forward_owner == n2l_sdram_pkg::MC_OWNER_FILL));
    n2l_mc_read_queue #(.REGISTERED_CANDIDATE(FAST_PIPE), .DEPTH(2)) u_fetch_queue (
        .clk(clk), .rst(rst), .enqueue_valid(fetch_line_req.valid), .enqueue_ready(fetch_req_ready),
        .enqueue_line(fetch_line_req.line_addr), .enqueue_owner(fetch_req_id), .enqueue_demand(1'b0),
        .promote_valid(1'b0), .promote_line('0),
        .candidate_valid(raw_fetch_valid), .candidate_line(fetch_slot_addr_Q1H),
        .candidate_owner(fetch_candidate_id), .candidate_demand(unused_fetch_demand),
        .take_valid(remove_fetch), .take_owner(remove_fetch_id), .count(unused_fetch_count)
    );
    n2l_mc_read_queue #(.REGISTERED_CANDIDATE(FAST_PIPE), .DEPTH(5)) u_fill_queue (
        .clk(clk), .rst(rst), .enqueue_valid(fill_line_req.valid), .enqueue_ready(fill_req_ready),
        .enqueue_line(fill_line_req.line_addr), .enqueue_owner(fill_req_id), .enqueue_demand(fill_req_demand),
        .promote_valid(fill_promote_valid), .promote_line(fill_promote_line),
        .candidate_valid(raw_fill_valid), .candidate_line(fill_slot_addr_Q1H),
        .candidate_owner(fill_candidate_id), .candidate_demand(unused_fill_demand),
        .take_valid(remove_fill), .take_owner(remove_fill_id), .count(unused_fill_count)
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
    assign fetch_cand    = fetch_slot_valid_Q1H && !return_reserved[0];
    assign data_cand     = data_slot_valid_Q1H && !return_reserved[1] && !(inflight_Q1H && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_DATA));
    assign fill_cand     = fill_slot_valid_Q1H && !return_reserved[2];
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
    assign wr_free     = n2l_sdram_pkg::MC_WB_CNT_W'(n2l_sdram_pkg::MC_WB_DEPTH) - wb_count_Q1H;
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
    logic [n2l_sdram_pkg::MC_WB_DEPTH-1:0] forward_hits, forward_hits_q;
    logic [LINE_ADDR_W-1:0] forward_match_addr_q;
    always_comb begin
        for (int i = 0; i < n2l_sdram_pkg::MC_WB_DEPTH; i++)
            forward_hits[i] = wb_Q1H[i].valid && (&wb_Q1H[i].mask) &&
                (wb_Q1H[i].line_addr == forward_addr);
    end
    // FAST: forward_block is forward_candidate with the live WB/address
    // revalidation (forward_full) replaced by its registered precondition
    // |forward_hits_q, so the controller take/pin cone starts from MC50 flops
    // and shallow candidate state only. forward_full implies some
    // forward_hits_q bit, so a forward is still never presented as a read too.
    // A stale registered hit withholds reads for one MC cycle and is then
    // re-registered from the current candidate; it carries the same
    // candidate/eligibility terms as forward_candidate, so it cannot persist
    // on a blocked slot. Held reads clear it and are never withdrawn.
    logic forward_block, forward_gate;
    generate
        if (FAST_PIPE) begin : g_forward_match
            `N2A_DFF_RST(forward_hits_q, forward_hits, clk, rst)
            `N2A_DFF_RST(forward_match_addr_q, forward_addr, clk, rst)
            assign forward_block = !inflight_Q1H && !quiesce && any_read_cand && read_found &&
                (|forward_hits_q) && (!held_Q1H || (held_kind_Q1H == 2'd0));
            assign forward_gate = forward_block;
        end else begin : g_forward_direct
            assign forward_hits_q = forward_hits;
            assign forward_match_addr_q = forward_addr;
            assign forward_gate = 1'b1;
            assign forward_block = forward_candidate;
        end
    endgenerate
    // A stale match cannot forward a popped/reallocated entry or a different
    // queue candidate. The response merge still handles first-cycle misses.
    always_comb begin
        forward_full = 1'b0;
        forward_line = '0;
        for (int i = 0; i < n2l_sdram_pkg::MC_WB_DEPTH; i++) begin
            if (forward_hits_q[i] && wb_Q1H[i].valid && (&wb_Q1H[i].mask) &&
                (wb_Q1H[i].line_addr == forward_match_addr_q) &&
                (forward_addr == forward_match_addr_q)) begin
                forward_full = 1'b1;
                forward_line = wb_Q1H[i].line;
            end
        end
    end
    assign forward_id = (read_kind == 2'd1) ? fill_candidate_id : ((read_kind == 2'd2) ? 3'd0 : fetch_candidate_id);
    assign forward_candidate = !inflight_Q1H && !quiesce && any_read_cand && read_found && forward_full &&
        (!held_Q1H || (held_kind_Q1H == 2'd0)) && forward_gate;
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

    // Rotate across writes, D fills, auxiliary reads and I fetches. An
    // urgent write may keep its turn once, so every rotation has at most
    // two write grants. Updating only on service preserves stalled choices.
    logic [1:0] service_cursor_Q1H, next_service_cursor;
    logic last_service_write_Q1H;
    logic service_valid;
    logic [1:0] service_kind, read_kind, scan_kind;
    logic [1:0] scanned_arb_kind, scanned_read_kind;
    logic scanned_arb_found, scanned_read_found;
    logic arb_found, read_found;
    logic [3:0] class_pending;
    assign class_pending = {fetch_cand, data_cand, fill_cand, wb_nonempty};
    always_comb begin
        scanned_arb_kind = '0;
        scanned_read_kind = '0;
        scanned_arb_found = 1'b0;
        scanned_read_found = 1'b0;
        scan_kind = '0;
        for (int offset = 0; offset < 4; offset++) begin
            scan_kind = service_cursor_Q1H + 2'(offset);
            if (class_pending[scan_kind]) begin
                if (!scanned_arb_found) begin
                    scanned_arb_found = 1'b1;
                    scanned_arb_kind = scan_kind;
                end
                if ((scan_kind != 2'd0) && !scanned_read_found) begin
                    scanned_read_found = 1'b1;
                    scanned_read_kind = scan_kind;
                end
            end
        end
    end
    generate
        if (FAST_PIPE) begin : g_registered_arbitration
            logic [1:0] kind_q, read_q;
            logic found_q, read_found_q;
            `N2A_DFF_RST(kind_q, scanned_arb_kind, clk, rst)
            `N2A_DFF_RST(read_q, scanned_read_kind, clk, rst)
            `N2A_DFF_RST(found_q, scanned_arb_found, clk, rst)
            `N2A_DFF_RST(read_found_q, scanned_read_found, clk, rst)
            assign arb_kind = kind_q;
            assign read_kind = read_q;
            assign arb_found = found_q && class_pending[kind_q];
            assign read_found = read_found_q && class_pending[read_q];
        end else begin : g_direct_arbitration
            assign arb_kind = scanned_arb_kind;
            assign read_kind = scanned_read_kind;
            assign arb_found = scanned_arb_found;
            assign read_found = scanned_read_found;
        end
    endgenerate
    assign arb_write = op_free && !quiesce && arb_found && (arb_kind == 2'd0);
    assign arb_fill  = op_free && !quiesce && arb_found && (arb_kind == 2'd1);
    assign arb_data  = op_free && !quiesce && arb_found && (arb_kind == 2'd2);
    assign arb_fetch = op_free && !quiesce && arb_found && (arb_kind == 2'd3);
    assign service_valid = accept || forward_valid;
    assign service_kind = forward_valid ? read_kind :
        (held_Q1H ? held_kind_Q1H : arb_kind);
    assign next_service_cursor = ((service_kind == 2'd0) && wb_urgent &&
        !last_service_write_Q1H) ? 2'd0 : service_kind + 2'd1;
    `N2A_DFF_RST_EN(service_cursor_Q1H, next_service_cursor, clk, service_valid, rst, '0)
    `N2A_DFF_RST_EN(last_service_write_Q1H, (service_kind == 2'd0), clk, service_valid, rst, 1'b0)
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

    assign sdram_req_valid   = pick_write || ((pick_fill || pick_data || pick_fetch) && !forward_block);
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
                             !raw_fetch_valid && !data_slot_valid_Q1H && !raw_fill_valid && !(|return_reserved);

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
    logic count_cpu_cycle;
    assign count_cpu_cycle = !FAST_PIPE || cpu_tick;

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
    assign next_stall_cycle_count = stall_cycle_count + 32'((stall_now) && count_cpu_cycle);
    `N2A_DFF_RST(stall_cycle_count, next_stall_cycle_count, clk, rst)
    logic [31:0] next_init_cycle_count;
    assign next_init_cycle_count = init_cycle_count + 32'(!sdram_initialized && count_cpu_cycle);
    `N2A_DFF_RST(init_cycle_count,  next_init_cycle_count, clk, rst)
    assign refresh_count = sdram_refresh_count;
    // Telemetry mirrored for a DV backdoor and the word request's read bit have
    // no consumer inside the controller; witnessed explicitly (project idiom).
    logic unused_record_fields;
    assign unused_record_fields = ^{refresh_count, wr_req_Q103H.rd_en};

    // Oldest waiting slot age: a request is never dropped
    logic [31:0] next_slot_age_Q1H;
    assign next_slot_age_Q1H = !stall_now ? '0 : (count_cpu_cycle ? slot_age_Q1H + 1'b1 : slot_age_Q1H);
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
                 wr_req_Q103H.wr_en |-> (FAST_PIPE ? $past(posted_write_permission) : $past(wr_ready)))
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
    `N2A_ASSERT_ERROR(mem_ctrl_physical_take_initialized, clk, rst,
        accept |-> sdram_initialized)
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_unsolicited_response, clk, rst,
                       sdram_resp_valid && !(inflight_Q1H && !inflight_write_Q1H))
    `N2A_ASSERT_ERROR(mem_ctrl_request_dropped, clk, rst, slot_age_Q1H < 32'(n2l_sdram_pkg::MC_SLOT_TIMEOUT))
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
