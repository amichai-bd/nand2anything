// Data-cache transaction queue (MAS_cache.md "Module mapping")
//----------------------------------------------------------
// 1. n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY entries (n2l_dcache_tq_entry) tracking every
//    accepted request from lookup to completion; misses wait for their
//    fill in the merge buffer and re-enter the pipe as a FILL_LU.
// 2. The pipe lookup mux: a core request wins over a ready fill; a clean
//    (n2l_dcache's fence.i sweep) is presented only while the queue is
//    idle and the core is held, so it never competes.
// 3. Admission in Q2H: the pipe's registered core lookup allocates an entry
//    or, when an entry already serves its line, merges into it (one
//    outstanding fill per line); the chosen entry and the merge are handed
//    back to the pipe's Q2H. The live Q1H request reaches only the lookup
//    mux and the fill-issue gate, never the entries' merge or allocation.
// 4. The read response to the requester (Q3H): a read hit, or the fill
//    that carries a read indication, with the whole line; a probe miss.
//----------------------------------------------------------
// Requests arrive word-aligned with positioned byte lanes (the bus shapes
// the lanes and the read data), so the queue has no alignment shifter or
// response un-shifter; the requester tag names who asked and the probe
// result is reported. A request to a line an entry already serves merges
// into that entry (n2l_dcache_tq_entry) and still makes its own pipe pass,
// flagged mb_hit_cancel so its response is not taken as the entry's: one
// line never has two fills outstanding, nothing is cancelled and every
// accepted request is looked up.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_dcache_tq (
    input  logic                             clk,
    input  logic                             rst,
    input  n2l_cache_pkg::t_cache_req         pre_core2cache_req,
    output logic                             ready,
    output logic                             tq_idle,
    // A ready fill waits for a lookup slot (n2l_dcache leaves the slot free:
    // back-to-back core admission is suspended while it waits)
    output logic                             fill_waiting,
    // Free entries less the Q2H core lookup (counted as allocating)
    output logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] tq_free_count,
    output logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] pending_store_lines,
    input logic install_ready,
    output logic                             req_merged,     // Q2H: the core lookup joins an entry in flight
    output n2l_cache_pkg::t_cache_rd_rsp      cache2core_rsp,
    input  n2l_cache_pkg::t_cache_fm_rd_rsp   fm2cache_rd_rsp,
    output n2l_cache_pkg::t_cache_lu_req      pipe_lu_req_Q1H,
    input  n2l_cache_pkg::t_cache_lu_req      pipe_lu_req_Q2H,
    output n2l_cache_pkg::t_cache_lu_admit    pipe_lu_admit_Q2H,
    input  n2l_cache_pkg::t_cache_early_lu_rsp pipe_early_lu_rsp_Q2H,
    input  n2l_cache_pkg::t_cache_lu_rsp      pipe_lu_rsp_Q3H,
    // The fence.i sweep's CACHE_CLEAN_LU lookup (taken when presented)
    input  n2l_cache_pkg::t_cache_lu_req      clean_lu_req
);

    n2l_cache_pkg::t_cache_req                          core2cache_req;
    n2l_cache_pkg::t_cache_req                          admit_req_Q2H;
    logic                                core_lu_Q2H;
    logic                                fill_hold;
    logic install_inflight, fill_can_issue, fill_force, fill_issue;
    logic [1:0] fill_competitors, next_fill_competitors;
    n2l_cache_pkg::t_cache_tq_id fill_cursor, next_fill_cursor;
    logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] free_count;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       rd_req_hit_mb;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       rd_req_forward;
    n2l_cache_pkg::t_cache_rd_rsp early_rsp_Q3H, next_early_rsp;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       wr_req_hit_mb;
    logic                                any_rd_hit_mb;
    logic                                any_wr_hit_mb;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       free_entries;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       allocate_entry;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       first_free;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       fill_entries;
    logic [n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1:0]       first_fill;
    n2l_cache_pkg::t_cache_tq_entry                     tq_entry [0:n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1];
    logic                                tq_full;
    logic                                rd_hit_pipe_rsp_Q3H;
    logic                                fill_with_rd_indication_Q3H;
    logic                                probe_miss_rsp_Q3H;
    n2l_cache_pkg::t_cache_tq_id                        enc_first_free;
    n2l_cache_pkg::t_cache_tq_id                        enc_first_fill;
    n2l_cache_pkg::t_cache_tq_id                        enc_wr_req_hit_mb;
    n2l_cache_pkg::t_cache_tq_id                        enc_rd_req_hit_mb;
    logic                                fill_exists;

    assign core2cache_req = pre_core2cache_req;

    //----------------------------------------------------------
    // Admission request (Q2H): the pipe's registered core lookup
    //----------------------------------------------------------

    assign core_lu_Q2H = pipe_lu_req_Q2H.valid && ((pipe_lu_req_Q2H.lu_op == n2l_cache_pkg::CACHE_RD_LU) ||
                                                   (pipe_lu_req_Q2H.lu_op == n2l_cache_pkg::CACHE_WR_LU));
    always_comb begin
        admit_req_Q2H             = '0;
        admit_req_Q2H.valid       = core_lu_Q2H;
        admit_req_Q2H.tag         = pipe_lu_req_Q2H.tag;
        admit_req_Q2H.opcode      = (pipe_lu_req_Q2H.lu_op == n2l_cache_pkg::CACHE_WR_LU) ? n2l_cache_pkg::CACHE_WR_OP
                                                                                          : n2l_cache_pkg::CACHE_RD_OP;
        admit_req_Q2H.address     = pipe_lu_req_Q2H.address;
        admit_req_Q2H.data        = pipe_lu_req_Q2H.data;
        admit_req_Q2H.byte_en     = pipe_lu_req_Q2H.byte_en;
        admit_req_Q2H.sign_extend = pipe_lu_req_Q2H.sign_extend;
        admit_req_Q2H.probe       = pipe_lu_req_Q2H.probe;
    end
    // (the fill data, tq_id, merge and read/write indications of the
    // registered lookup are the pipe's own; admission decides them here)
    logic pipe_lu_req_Q2H_unused;
    assign pipe_lu_req_Q2H_unused = ^{pipe_lu_req_Q2H.cl_data, pipe_lu_req_Q2H.tq_id, pipe_lu_req_Q2H.mb_hit_cancel,
                                      pipe_lu_req_Q2H.rd_indication, pipe_lu_req_Q2H.wr_indication};

    //----------------------------------------------------------
    // Response to the requester
    //----------------------------------------------------------

    assign rd_hit_pipe_rsp_Q3H = pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_RD_LU) &&
                                 (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_HIT);
    assign fill_with_rd_indication_Q3H = pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) &&
                                         pipe_lu_rsp_Q3H.rd_indication;
    assign probe_miss_rsp_Q3H = pipe_lu_rsp_Q3H.valid && pipe_lu_rsp_Q3H.probe &&
                                (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_MISS);

    // The snapshot is made from the registered Q2 request and older entry
    // bytes. Q3 still belongs to that same lookup, so forwarding consumes
    // its normal response slot and cannot collide with a different lookup.
    always_comb begin
        next_early_rsp = '0;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++) begin
            if (rd_req_forward[i]) begin
                next_early_rsp.valid   = 1'b1;
                next_early_rsp.address = admit_req_Q2H.address;
                next_early_rsp.tag     = admit_req_Q2H.tag;
                next_early_rsp.cl_data = tq_entry[i].merge_buffer_data;
                next_early_rsp.data    = n2l_cache_pkg::cache_word_of_line(
                    tq_entry[i].merge_buffer_data,
                    admit_req_Q2H.address[n2l_cache_pkg::CACHE_MSB_WORD_OFFSET:n2l_cache_pkg::CACHE_LSB_WORD_OFFSET]);
            end
        end
    end
    `N2A_DFF_RST(early_rsp_Q3H, next_early_rsp, clk, rst)

    always_comb begin
        cache2core_rsp = '0;
        cache2core_rsp.valid      = rd_hit_pipe_rsp_Q3H || fill_with_rd_indication_Q3H || probe_miss_rsp_Q3H;
        cache2core_rsp.cl_data    = pipe_lu_rsp_Q3H.cl_data;
        cache2core_rsp.data       = n2l_cache_pkg::cache_word_of_line(pipe_lu_rsp_Q3H.cl_data,
                                                          pipe_lu_rsp_Q3H.address[n2l_cache_pkg::CACHE_MSB_WORD_OFFSET:n2l_cache_pkg::CACHE_LSB_WORD_OFFSET]);
        cache2core_rsp.address    = pipe_lu_rsp_Q3H.address;
        cache2core_rsp.tag        = pipe_lu_rsp_Q3H.tag;
        cache2core_rsp.probe_miss = probe_miss_rsp_Q3H;
        if (early_rsp_Q3H.valid)
            cache2core_rsp = early_rsp_Q3H;
    end

    //----------------------------------------------------------
    // Entries
    //----------------------------------------------------------

    generate
        // Quartus rejects an inline genvar declaration (synthesis finding)
        genvar entry;
        for (entry = 0; entry < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; entry++) begin : gen_tq_entries
            // The entry's id as a typed wire (a package-scoped cast in the port
            // list becomes an implicit net in Quartus)
            n2l_cache_pkg::t_cache_tq_id entry_id;
            assign entry_id = n2l_cache_pkg::t_cache_tq_id'(entry);
            n2l_dcache_tq_entry u_rv_dcache_tq_entry (
                .clk             (clk),
                .rst             (rst),
                .entry_id        (entry_id),
                .admit_req_Q2H   (admit_req_Q2H),
                .core_req_valid_Q1H (core2cache_req.valid),
                .allocate_entry  (allocate_entry[entry]),
                .fm2cache_rd_rsp (fm2cache_rd_rsp),
                .pipe_lu_rsp_Q3H (pipe_lu_rsp_Q3H),
                .first_fill      (first_fill[entry] && fill_can_issue),
                .tq_entry        (tq_entry[entry]),
                .rd_req_hit_mb   (rd_req_hit_mb[entry]),
                .rd_req_forward  (rd_req_forward[entry]),
                .wr_req_hit_mb   (wr_req_hit_mb[entry]),
                .free_entry      (free_entries[entry]),
                .fill_entry      (fill_entries[entry])
            );
        end
    endgenerate

    // Allocate the first free entry to a Q2H lookup that merges nowhere
    always_comb begin
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++)
            allocate_entry[i] = first_free[i] && core_lu_Q2H && !any_rd_hit_mb && !any_wr_hit_mb;
    end

    // Ready follows the registered occupancy (no combinational
    // ready/valid loop at the last free slot). The Q2H lookup has not
    // allocated yet and counts as allocating, so a request accepted now
    // finds a free entry in its Q2H; only flops feed these terms
    always_comb begin
        free_count = '0;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++)
            if (free_entries[i]) free_count = free_count + 1'b1;
    end
    assign tq_free_count = free_count - ($bits(free_count))'(core_lu_Q2H);
    assign tq_full = tq_free_count == '0;
    // Count pending store lines independently of any early load completion.
    // LU_CORE is speculative; its eventual miss is charged at Q3.
    always_comb begin
        pending_store_lines = '0;
        install_inflight = 1'b0;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++) begin
            if (tq_entry[i].state == n2l_cache_pkg::CACHE_S_MB_INSTALL)
                install_inflight = 1'b1;
            if (tq_entry[i].wr_indication &&
                ((tq_entry[i].state == n2l_cache_pkg::CACHE_S_MB_WAIT_FILL) ||
                 (tq_entry[i].state == n2l_cache_pkg::CACHE_S_MB_FILL_READY) ||
                 (tq_entry[i].state == n2l_cache_pkg::CACHE_S_MB_INSTALL)))
                pending_store_lines = pending_store_lines + 1'b1;
        end
    end
    // One installation reserves one downstream write slot through Q3.
    assign fill_can_issue = install_ready && !install_inflight;
    assign fill_force = fill_exists && fill_can_issue && (fill_competitors == 2'd3);
    assign fill_waiting = fill_exists;
    assign fill_issue = pipe_lu_req_Q1H.valid && (pipe_lu_req_Q1H.lu_op == n2l_cache_pkg::CACHE_FILL_LU);
    assign next_fill_competitors = (!fill_exists || !fill_can_issue || fill_issue) ? 2'd0 :
        ((core2cache_req.valid && (fill_competitors != 2'd3)) ? fill_competitors + 1'b1 : fill_competitors);
    `N2A_DFF_RST(fill_competitors, next_fill_competitors, clk, rst)
    assign ready   = !tq_full && !fill_force;
    assign tq_idle = (&free_entries) && !core_lu_Q2H;

    assign any_rd_hit_mb = |rd_req_hit_mb;
    assign any_wr_hit_mb = |wr_req_hit_mb;
    assign req_merged    = any_rd_hit_mb || any_wr_hit_mb;

    always_comb begin
        first_free = '0;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++)
            first_free[i] = free_entries[i] & (!(|first_free));
    end
    // Rotate after each selected fill so newly reused low entries cannot
    // starve older returned lines. The cursor changes only on actual issue.
    assign next_fill_cursor = (enc_first_fill == n2l_cache_pkg::t_cache_tq_id'(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY-1)) ?
        '0 : enc_first_fill + 1'b1;
    `N2A_DFF_RST_EN(fill_cursor, next_fill_cursor, clk, fill_issue, rst, '0)
    always_comb begin
        first_fill = '0;
        for (int offset = 0; offset < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; offset++) begin
            n2l_cache_pkg::t_cache_tq_id index;
            index = n2l_cache_pkg::t_cache_tq_id'((int'(fill_cursor) + offset) % n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY);
            first_fill[index] = fill_entries[index] & (!(|first_fill));
        end
    end
    always_comb begin
        enc_first_free = '0;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++)
            if (first_free[i]) enc_first_free = n2l_cache_pkg::t_cache_tq_id'(i);
    end
    always_comb begin
        enc_first_fill = '0;
        // Existence is independent of the rotating winner selection.
        fill_exists    = |fill_entries;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++)
            if (first_fill[i]) enc_first_fill = n2l_cache_pkg::t_cache_tq_id'(i);
    end
    always_comb begin
        enc_wr_req_hit_mb = '0;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++)
            if (wr_req_hit_mb[i]) enc_wr_req_hit_mb = n2l_cache_pkg::t_cache_tq_id'(i);
    end
    always_comb begin
        enc_rd_req_hit_mb = '0;
        for (int i = 0; i < n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY; i++)
            if (rd_req_hit_mb[i]) enc_rd_req_hit_mb = n2l_cache_pkg::t_cache_tq_id'(i);
    end

    // The Q2H admission handed back to the pipe (the entry the lookup
    // allocated or joined; a joined lookup's response is ignored)
    always_comb begin
        pipe_lu_admit_Q2H               = '0;
        pipe_lu_admit_Q2H.valid         = core_lu_Q2H;
        pipe_lu_admit_Q2H.tq_id         = any_wr_hit_mb ? enc_wr_req_hit_mb :
                                          any_rd_hit_mb ? enc_rd_req_hit_mb : enc_first_free;
        pipe_lu_admit_Q2H.mb_hit_cancel = any_rd_hit_mb || any_wr_hit_mb;
    end

    //----------------------------------------------------------
    // Pipe lookup mux: the core request, else a ready fill
    //----------------------------------------------------------

    // A Q2H lookup merging into the first ready fill's entry lands at this
    // edge, after that fill lookup would read the merge buffer and the read
    // context: the fill waits one cycle (a rare race; no data bypass)
    assign fill_hold = |(first_fill & (rd_req_hit_mb | wr_req_hit_mb));

    always_comb begin
        pipe_lu_req_Q1H = '0;
        if (core2cache_req.valid) begin
            pipe_lu_req_Q1H.valid         = 1'b1;
            pipe_lu_req_Q1H.tag           = core2cache_req.tag;
            pipe_lu_req_Q1H.lu_op         = (core2cache_req.opcode == n2l_cache_pkg::CACHE_WR_OP) ? n2l_cache_pkg::CACHE_WR_LU : n2l_cache_pkg::CACHE_RD_LU;
            pipe_lu_req_Q1H.address       = core2cache_req.address;
            pipe_lu_req_Q1H.data          = core2cache_req.data;
            // (tq_id and mb_hit_cancel are decided in Q2H: pipe_lu_admit_Q2H)
            pipe_lu_req_Q1H.rd_indication = core2cache_req.opcode == n2l_cache_pkg::CACHE_RD_OP;
            pipe_lu_req_Q1H.wr_indication = core2cache_req.opcode == n2l_cache_pkg::CACHE_WR_OP;
            pipe_lu_req_Q1H.byte_en       = core2cache_req.byte_en;
            pipe_lu_req_Q1H.sign_extend   = core2cache_req.sign_extend;
            pipe_lu_req_Q1H.probe         = core2cache_req.probe;
        end else if (fill_exists && fill_can_issue && !fill_hold) begin
            pipe_lu_req_Q1H.valid         = 1'b1;
            pipe_lu_req_Q1H.lu_op         = n2l_cache_pkg::CACHE_FILL_LU;
            pipe_lu_req_Q1H.tq_id         = enc_first_fill;
            pipe_lu_req_Q1H.address       = {tq_entry[enc_first_fill].cl_address,
                                             tq_entry[enc_first_fill].cl_word_offset,
                                             tq_entry[enc_first_fill].cl_byte_offset};
            pipe_lu_req_Q1H.cl_data       = tq_entry[enc_first_fill].merge_buffer_data;
            pipe_lu_req_Q1H.rd_indication = tq_entry[enc_first_fill].rd_indication;
            pipe_lu_req_Q1H.wr_indication = tq_entry[enc_first_fill].wr_indication;
            pipe_lu_req_Q1H.tag           = tq_entry[enc_first_fill].tag;
            pipe_lu_req_Q1H.byte_en       = tq_entry[enc_first_fill].byte_en;
            pipe_lu_req_Q1H.sign_extend   = tq_entry[enc_first_fill].sign_extend;
        end else if (clean_lu_req.valid) begin
            pipe_lu_req_Q1H               = clean_lu_req;
        end
    end


    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(dcache_tq_ready_known, clk, rst, ready)
    // A clean is a CACHE_CLEAN_LU presented only to an idle queue with no
    // core request: it is always taken
    `N2A_ASSERT_ERROR(dcache_tq_clean_alone, clk, rst,
                 clean_lu_req.valid |-> ((clean_lu_req.lu_op == n2l_cache_pkg::CACHE_CLEAN_LU) &&
                                         !pre_core2cache_req.valid && !fill_exists && tq_idle))
    `N2A_ASSERT_ERROR(dcache_tq_install_has_owner, clk, rst,
                 (pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU)) |->
                     (tq_entry[pipe_lu_rsp_Q3H.tq_id].state == n2l_cache_pkg::CACHE_S_MB_INSTALL))
    `N2A_ASSERT_ERROR(dcache_tq_forward_owns_response, clk, rst,
                 early_rsp_Q3H.valid |-> (pipe_lu_rsp_Q3H.valid &&
                     pipe_lu_rsp_Q3H.mb_hit_cancel &&
                     (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_RD_LU) &&
                     (pipe_lu_rsp_Q3H.address == early_rsp_Q3H.address)))
    // The pipe's early answer names the entry it looked up: a fill's
    // entry, the entry a read miss joined, or the entry it allocates now
    `N2A_ASSERT_ERROR(dcache_tq_early_rsp_names_entry, clk, rst,
                 (pipe_early_lu_rsp_Q2H.alloc_rd_fill ||
                  (pipe_early_lu_rsp_Q2H.rd_miss && req_merged)) |->
                     (pipe_early_lu_rsp_Q2H.cl_address == tq_entry[pipe_early_lu_rsp_Q2H.lu_tq_id].cl_address))
    `N2A_ASSERT_ERROR(dcache_tq_early_rsp_allocates, clk, rst,
                 (pipe_early_lu_rsp_Q2H.rd_miss && !req_merged) |-> allocate_entry[pipe_early_lu_rsp_Q2H.lu_tq_id])
    // A request is only ever presented while ready (rv_cache_top gates it)
    `N2A_ASSERT_ERROR_NEVER(dcache_tq_request_when_full, clk, rst, pre_core2cache_req.valid && tq_full)
    // The Q2H lookup always finds an entry to allocate or join
    `N2A_ASSERT_ERROR(dcache_tq_admit_has_entry, clk, rst, core_lu_Q2H |-> (|free_entries))
    // A fill never issues past a merge into its own entry
    `N2A_ASSERT_ERROR_NEVER(dcache_tq_fill_past_merge, clk, rst,
                       pipe_lu_req_Q1H.valid && (pipe_lu_req_Q1H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) &&
                       (rd_req_hit_mb[pipe_lu_req_Q1H.tq_id] || wr_req_hit_mb[pipe_lu_req_Q1H.tq_id]))
    // One entry per line: a merge hit is unique
    `N2A_ASSERT_ERROR(dcache_tq_merge_hit_onehot0, clk, rst, $onehot0(rd_req_hit_mb) && $onehot0(wr_req_hit_mb))
    // A hit or miss response names a busy entry (a lookup that merged into
    // a waiting entry answers nothing: that entry's fill answers it and may
    // already have retired)
    `N2A_ASSERT_ERROR(dcache_tq_response_has_entry, clk, rst,
                 (pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op != n2l_cache_pkg::CACHE_FILL_LU) &&
                  (pipe_lu_rsp_Q3H.lu_result != n2l_cache_pkg::CACHE_NO_RSP) && !pipe_lu_rsp_Q3H.mb_hit_cancel) |->
                     (tq_entry[pipe_lu_rsp_Q3H.tq_id].state != n2l_cache_pkg::CACHE_S_IDLE))

endmodule
