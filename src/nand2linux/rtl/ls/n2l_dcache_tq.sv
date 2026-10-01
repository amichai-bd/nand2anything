// Data-cache transaction queue (issue #50, adapted from
// src/rtl/mafia/d_cache/mafia_d_cache_tq.sv; MAS_cache.md "Module mapping")
//----------------------------------------------------------
// 1. rv_cache_pkg::CACHE_NUM_TQ_ENTRY entries (rv_dcache_tq_entry) tracking every
//    accepted request from lookup to completion; misses wait for their
//    fill in the merge buffer and re-enter the pipe as a FILL_LU.
// 2. The pipe lookup mux: a core request wins over a ready fill.
// 3. Merge hits: a read or write to a line an entry already waits for joins
//    that entry instead of allocating (one outstanding fill per line).
// 4. The read response to the requester (Q3H): a read hit, or the fill
//    that carries a read indication, with the whole line; a probe miss.
//----------------------------------------------------------
// Adapted: the requests arrive word-aligned with positioned byte lanes (the
// bus shapes the lanes and the read data), so MAFIA's alignment shifter and
// response un-shifter are dropped; the requester tag replaces reg_id; the
// probe result is reported. MAFIA cancelled the Q1H request behind a Q2H
// read miss (and disabled its reissue mux, FIXME in the source) to keep a
// second fill for one line away; here every request to a line an entry
// serves merges into that entry (rv_dcache_tq_entry), so nothing is
// cancelled and every accepted request is looked up.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_dcache_tq (
    input  logic                             clk,
    input  logic                             rst,
    input  n2l_cache_pkg::t_cache_req         pre_core2cache_req,
    output logic                             ready,
    output logic                             tq_idle,
    output logic [$clog2(n2l_cache_pkg::CACHE_NUM_TQ_ENTRY+1)-1:0] tq_free_count,
    output logic                             req_merged,     // the request joins an entry in flight
    output n2l_cache_pkg::t_cache_rd_rsp      cache2core_rsp,
    input  n2l_cache_pkg::t_cache_fm_rd_rsp   fm2cache_rd_rsp,
    output n2l_cache_pkg::t_cache_lu_req      pipe_lu_req_Q1H,
    input  n2l_cache_pkg::t_cache_early_lu_rsp pipe_early_lu_rsp_Q2H,
    input  n2l_cache_pkg::t_cache_lu_rsp      pipe_lu_rsp_Q3H
);

    n2l_cache_pkg::t_cache_req                          core2cache_req;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]       rd_req_hit_mb;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]       wr_req_hit_mb;
    logic                                any_rd_hit_mb;
    logic                                any_wr_hit_mb;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]       free_entries;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]       allocate_entry;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]       first_free;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]       fill_entries;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]       first_fill;
    n2l_cache_pkg::t_cache_tq_entry                     tq_entry [0:n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1];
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
    // Response to the requester
    //----------------------------------------------------------

    assign rd_hit_pipe_rsp_Q3H = pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_RD_LU) &&
                                 (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_HIT);
    assign fill_with_rd_indication_Q3H = pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) &&
                                         pipe_lu_rsp_Q3H.rd_indication;
    assign probe_miss_rsp_Q3H = pipe_lu_rsp_Q3H.valid && pipe_lu_rsp_Q3H.probe &&
                                (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_MISS);

    assign cache2core_rsp.valid      = rd_hit_pipe_rsp_Q3H || fill_with_rd_indication_Q3H || probe_miss_rsp_Q3H;
    assign cache2core_rsp.cl_data    = pipe_lu_rsp_Q3H.cl_data;
    assign cache2core_rsp.data       = n2l_cache_pkg::cache_word_of_line(pipe_lu_rsp_Q3H.cl_data,
                                                          pipe_lu_rsp_Q3H.address[n2l_cache_pkg::CACHE_MSB_WORD_OFFSET:n2l_cache_pkg::CACHE_LSB_WORD_OFFSET]);
    assign cache2core_rsp.address    = pipe_lu_rsp_Q3H.address;
    assign cache2core_rsp.tag        = pipe_lu_rsp_Q3H.tag;
    assign cache2core_rsp.probe_miss = probe_miss_rsp_Q3H;

    //----------------------------------------------------------
    // Entries
    //----------------------------------------------------------

    generate
        // Quartus rejects an inline genvar declaration (#52 synthesis finding)
        genvar entry;
        for (entry = 0; entry < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; entry++) begin : gen_tq_entries
            // The entry's id as a typed wire (a package-scoped cast in the port
            // list becomes an implicit net in Quartus, #52 synthesis finding)
            n2l_cache_pkg::t_cache_tq_id entry_id;
            assign entry_id = n2l_cache_pkg::t_cache_tq_id'(entry);
            n2l_dcache_tq_entry u_rv_dcache_tq_entry (
                .clk             (clk),
                .rst             (rst),
                .entry_id        (entry_id),
                .core2cache_req  (core2cache_req),
                .allocate_entry  (allocate_entry[entry]),
                .fm2cache_rd_rsp (fm2cache_rd_rsp),
                .pipe_lu_rsp_Q3H (pipe_lu_rsp_Q3H),
                .first_fill      (first_fill[entry]),
                .tq_entry        (tq_entry[entry]),
                .rd_req_hit_mb   (rd_req_hit_mb[entry]),
                .wr_req_hit_mb   (wr_req_hit_mb[entry]),
                .free_entry      (free_entries[entry]),
                .fill_entry      (fill_entries[entry])
            );
        end
    endgenerate

    // Allocate the first free entry to a request that merges nowhere
    always_comb begin
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            allocate_entry[i] = first_free[i] && core2cache_req.valid && !any_rd_hit_mb && !any_wr_hit_mb;
    end

    // Ready follows the registered occupancy (MAFIA: no combinational
    // ready/valid loop at the last free slot)
    assign tq_full = !(|free_entries);
    assign ready   = !tq_full;
    assign tq_idle = &free_entries;
    always_comb begin
        tq_free_count = '0;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            if (free_entries[i]) tq_free_count = tq_free_count + 1'b1;
    end

    assign any_rd_hit_mb = |rd_req_hit_mb;
    assign any_wr_hit_mb = |wr_req_hit_mb;
    assign req_merged    = any_rd_hit_mb || any_wr_hit_mb;

    always_comb begin
        first_free = '0;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            first_free[i] = free_entries[i] & (!(|first_free));
    end
    always_comb begin
        first_fill = '0;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            first_fill[i] = fill_entries[i] & (!(|first_fill));
    end
    always_comb begin
        enc_first_free = '0;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            if (first_free[i]) enc_first_free = n2l_cache_pkg::t_cache_tq_id'(i);
    end
    always_comb begin
        enc_first_fill = '0;
        fill_exists    = |first_fill;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            if (first_fill[i]) enc_first_fill = n2l_cache_pkg::t_cache_tq_id'(i);
    end
    always_comb begin
        enc_wr_req_hit_mb = '0;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            if (wr_req_hit_mb[i]) enc_wr_req_hit_mb = n2l_cache_pkg::t_cache_tq_id'(i);
    end
    always_comb begin
        enc_rd_req_hit_mb = '0;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            if (rd_req_hit_mb[i]) enc_rd_req_hit_mb = n2l_cache_pkg::t_cache_tq_id'(i);
    end

    //----------------------------------------------------------
    // Pipe lookup mux: the core request, else a ready fill
    //----------------------------------------------------------

    always_comb begin
        pipe_lu_req_Q1H = '0;
        if (core2cache_req.valid) begin
            pipe_lu_req_Q1H.valid         = 1'b1;
            pipe_lu_req_Q1H.tag           = core2cache_req.tag;
            pipe_lu_req_Q1H.lu_op         = (core2cache_req.opcode == n2l_cache_pkg::CACHE_WR_OP) ? n2l_cache_pkg::CACHE_WR_LU : n2l_cache_pkg::CACHE_RD_LU;
            pipe_lu_req_Q1H.address       = core2cache_req.address;
            pipe_lu_req_Q1H.data          = core2cache_req.data;
            pipe_lu_req_Q1H.tq_id         = any_wr_hit_mb ? enc_wr_req_hit_mb :
                                            any_rd_hit_mb ? enc_rd_req_hit_mb : enc_first_free;
            pipe_lu_req_Q1H.mb_hit_cancel = any_rd_hit_mb || any_wr_hit_mb;
            pipe_lu_req_Q1H.rd_indication = core2cache_req.opcode == n2l_cache_pkg::CACHE_RD_OP;
            pipe_lu_req_Q1H.wr_indication = core2cache_req.opcode == n2l_cache_pkg::CACHE_WR_OP;
            pipe_lu_req_Q1H.byte_en       = core2cache_req.byte_en;
            pipe_lu_req_Q1H.sign_extend   = core2cache_req.sign_extend;
            pipe_lu_req_Q1H.probe         = core2cache_req.probe;
        end else if (fill_exists) begin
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
        end
    end


    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(dcache_tq_ready_known, clk, rst, ready)
    // The pipe's early answer names the entry it looked up
    `N2A_ASSERT_ERROR(dcache_tq_early_rsp_names_entry, clk, rst,
                 (pipe_early_lu_rsp_Q2H.rd_miss || pipe_early_lu_rsp_Q2H.alloc_rd_fill) |->
                     (pipe_early_lu_rsp_Q2H.cl_address == tq_entry[pipe_early_lu_rsp_Q2H.lu_tq_id].cl_address))
    // A request is only ever presented while ready (rv_cache_top gates it)
    `N2A_ASSERT_ERROR_NEVER(dcache_tq_request_when_full, clk, rst, pre_core2cache_req.valid && tq_full)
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
