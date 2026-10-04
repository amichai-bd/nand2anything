// nand2linux memory controller (MAS_memory_controller.md)
//----------------------------------------------------------
// 1. Present the n2l_ram port contract of MAS_cache.md to the caches (three
//    line-read channels answered on late/late_line, the posted word-write
//    and line-write channels) and drive one n2l_sdram_ctrl behind it.
// 2. Capture each channel's one-cycle request pulse into that channel's
//    slot (one read pending per channel) and route the response to its
//    owner; a request captured before the SDRAM is initialised waits.
// 3. Accept every posted write in its cycle into a byte-masked write buffer
//    that merges writes to one line; export wr_ready for the bypass store.
// 4. Arbitrate one SDRAM operation at a time: a write when the buffer is
//    urgent, else the D-cache fill, the D-cache data read, the I-cache
//    fetch, else a write; reads never wait for older writes because a
//    response carries every buffered byte of its line (ordering by
//    forwarding) and a popped write is in the device before a later read.
// 5. Translate the RAM window to the 26-bit SDRAM byte address and count
//    reads per channel, writes, merges, refreshes, stall cycles.
//----------------------------------------------------------
// Capture-and-hold memory controller (owner routing, waiting_response) on
// the n2l_ram contract, with the write buffer and the fixed D-before-I
// priority (MAS_memory_controller.md). Loop rule of MAS_cache.md: late_line
// has no path from any request; the buffer merge reads flops only.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_mem_ctrl (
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
    // Posted word write (bypass stores) and posted line write (dirty evictions)
    input  n2l_pkg::t_mem_word_req           wr_req_Q103H,
    input  n2l_pkg::t_mem_line_wr            wr_line_req,
    // The buffer takes a write next cycle and the one after
    output logic                            wr_ready,
    // Never: every response is a late one
    output logic                            resp_same_cycle,
    // A posted write is not yet in the device (buffered or bursting): the
    // DV backdoor contract of MAS_memory_controller.md (a backdoor read of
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
    assign write_done = inflight_Q1H && inflight_write_Q1H && sdram_idle;
    logic next_fetch_slot_valid_Q1H;
    assign next_fetch_slot_valid_Q1H = fetch_line_req.valid ? 1'b1 : ((read_done && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_FETCH)) ? 1'b0 : fetch_slot_valid_Q1H);
    `N2A_DFF_RST(fetch_slot_valid_Q1H,
             next_fetch_slot_valid_Q1H,
             clk, rst)
    logic [LINE_ADDR_W-1:0] next_fetch_slot_addr_Q1H;
    assign next_fetch_slot_addr_Q1H = fetch_line_req.line_addr;
    logic fetch_slot_capture;
    assign fetch_slot_capture = fetch_line_req.valid;
    `N2A_DFF_RST_EN(fetch_slot_addr_Q1H, next_fetch_slot_addr_Q1H, clk, fetch_slot_capture, rst, '0)
    logic next_data_slot_valid_Q1H;
    assign next_data_slot_valid_Q1H = data_line_req.valid ? 1'b1 : ((read_done && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_DATA)) ? 1'b0 : data_slot_valid_Q1H);
    `N2A_DFF_RST(data_slot_valid_Q1H,
             next_data_slot_valid_Q1H,
             clk, rst)
    logic [LINE_ADDR_W-1:0] next_data_slot_addr_Q1H;
    assign next_data_slot_addr_Q1H = data_line_req.line_addr;
    logic data_slot_capture;
    assign data_slot_capture = data_line_req.valid;
    `N2A_DFF_RST_EN(data_slot_addr_Q1H, next_data_slot_addr_Q1H, clk, data_slot_capture, rst, '0)
    logic next_fill_slot_valid_Q1H;
    assign next_fill_slot_valid_Q1H = fill_line_req.valid ? 1'b1 : ((read_done && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_FILL)) ? 1'b0 : fill_slot_valid_Q1H);
    `N2A_DFF_RST(fill_slot_valid_Q1H,
             next_fill_slot_valid_Q1H,
             clk, rst)
    logic [LINE_ADDR_W-1:0] next_fill_slot_addr_Q1H;
    assign next_fill_slot_addr_Q1H = fill_line_req.line_addr;
    logic fill_slot_capture;
    assign fill_slot_capture = fill_line_req.valid;
    `N2A_DFF_RST_EN(fill_slot_addr_Q1H, next_fill_slot_addr_Q1H, clk, fill_slot_capture, rst, '0)

    // A slot is a candidate while it waits and is not the read in flight
    assign fetch_cand    = fetch_slot_valid_Q1H && !(inflight_Q1H && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_FETCH));
    assign data_cand     = data_slot_valid_Q1H  && !(inflight_Q1H && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_DATA));
    assign fill_cand     = fill_slot_valid_Q1H  && !(inflight_Q1H && (owner_Q1H == n2l_sdram_pkg::MC_OWNER_FILL));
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

    //----------------------------------------------------------
    // Arbitration and the SDRAM request
    //----------------------------------------------------------

    // Nothing in flight: an urgent write, else the D side then the I side,
    // else a write in the gap
    assign arb_write = !inflight_Q1H && !quiesce && wb_nonempty && (wb_urgent || !any_read_cand);
    assign arb_fill  = !inflight_Q1H && !quiesce && !arb_write && fill_cand;
    assign arb_data  = !inflight_Q1H && !quiesce && !arb_write && !fill_cand && data_cand;
    assign arb_fetch = !inflight_Q1H && !quiesce && !arb_write && !fill_cand && !data_cand && fetch_cand;
    assign arb_kind  = arb_write ? 2'd0 : (arb_fill ? 2'd1 : (arb_data ? 2'd2 : 2'd3));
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
    assign pick_addr  = pick_write ? wb_Q1H[wb_head_Q1H].line_addr :
                        (pick_fill ? fill_slot_addr_Q1H : (pick_data ? data_slot_addr_Q1H : fetch_slot_addr_Q1H));

    assign sdram_req_valid   = pick_write || pick_fill || pick_data || pick_fetch;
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

    assign owner_addr = (owner_Q1H == n2l_sdram_pkg::MC_OWNER_FILL) ? fill_slot_addr_Q1H :
                        ((owner_Q1H == n2l_sdram_pkg::MC_OWNER_DATA) ? data_slot_addr_Q1H : fetch_slot_addr_Q1H);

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

    // The SDRAM response and posted-write forwarding stop at this register.
    // A cache sees its late response one cycle after the device response;
    // the owner slot is already clear, but drained stays low until delivery.
    `N2A_DFF_RST(late_valid_Q1H, read_done, clk, rst)
    `N2A_DFF_RST_EN(late_owner_Q1H, owner_Q1H, clk, read_done, rst, n2l_sdram_pkg::MC_OWNER_NONE)
    `N2A_DFF_RST_EN(late_line_Q1H, resp_line, clk, read_done, rst, '0)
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

    assign stall_now = (fetch_slot_valid_Q1H || data_slot_valid_Q1H || fill_slot_valid_Q1H) && !read_done;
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
    // One outstanding read per channel: the caches are blocking
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_fetch_req_while_pending, clk, rst, fetch_line_req.valid && fetch_slot_valid_Q1H)
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_data_req_while_pending,  clk, rst, data_line_req.valid  && data_slot_valid_Q1H)
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_fill_req_while_pending,  clk, rst, fill_line_req.valid  && fill_slot_valid_Q1H)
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
    `N2A_ASSERT_ERROR(mem_ctrl_one_owner, clk, rst, $onehot0({fetch_late, data_late, fill_late}))
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_unsolicited_response, clk, rst,
                       sdram_resp_valid && !(inflight_Q1H && !inflight_write_Q1H))
    `N2A_ASSERT_ERROR(mem_ctrl_request_dropped, clk, rst, slot_age_Q1H < 32'(n2l_sdram_pkg::MC_SLOT_TIMEOUT))
    // A popped write is in the device before any later read is issued
    `N2A_ASSERT_ERROR_NEVER(mem_ctrl_read_after_popped_write, clk, rst,
                       accept && !pick_write && inflight_Q1H)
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
