// Instruction-cache transaction queue (MAS_cache.md "Module mapping")
//----------------------------------------------------------
// 1. n2l_cache_pkg::CACHE_NUM_TQ_ENTRY read-only entries: IDLE -> LU_CORE -> hit: IDLE,
//    miss: MB_WAIT_FILL -> MB_FILL_READY -> the fill lookup -> IDLE.
// 2. The pipe lookup mux: a core request wins over a ready fill.
// 3. The read response (Q3H): a hit or the fill carrying a read
//    indication, with the whole line for the fetch buffer.
//----------------------------------------------------------
// 32-bit line addresses, the requester tag, depth from the package. The
// queue accepts while an entry is free, so the fetch-side adapter
// (n2l_icache) keeps a demand lookup and a prefetch in flight together and
// a read miss stalls nothing behind it. A lookup for a line an entry
// already serves joins that entry, any number of times: the entry's
// response then carries the newest requester's tag and word.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_icache_tq (
    input  logic                              clk,
    input  logic                              rst,
    input  logic                              lookup_cancel_Q3H,
    input  n2l_cache_pkg::t_cache_req          pre_core2cache_req,
    output logic                              ready,
    output logic                              tq_idle,
    output logic [$clog2(n2l_cache_pkg::CACHE_NUM_TQ_ENTRY+1)-1:0] tq_free_count,
    output logic                              req_merged,
    output n2l_cache_pkg::t_cache_rd_rsp       cache2core_rsp,
    input  n2l_cache_pkg::t_cache_fm_rd_rsp    fm2cache_rd_rsp,
    output n2l_cache_pkg::t_cache_lu_req       pipe_lu_req_Q1H,
    input  n2l_cache_pkg::t_cache_early_lu_rsp pipe_early_lu_rsp_Q2H,
    input  n2l_cache_pkg::t_cache_lu_rsp       pipe_lu_rsp_Q3H
);

    n2l_cache_pkg::t_cache_req                         core2cache_req;
    n2l_cache_pkg::t_cache_tq_state                    tq_state [0:n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1];
    n2l_cache_pkg::t_cache_tq_state                    next_tq_state [0:n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1];
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      rd_req_hit_mb;
    logic                               any_rd_hit_mb;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      free_entries;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      allocate_entry;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      first_free;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      fill_entries;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      first_fill;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      en_tq_context;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      en_tq_rd_context;
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      en_tq_merge_buffer_data;
    n2l_cache_pkg::t_cache_cl                          tq_merge_buffer_data [0:n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1];
    n2l_cache_pkg::t_cache_cl_address                  tq_cl_address [0:n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1];
    n2l_cache_pkg::t_cache_word_offset                 tq_cl_word_offset [0:n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1];
    n2l_cache_pkg::t_cache_req_tag                     tq_tag [0:n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1];
    logic [n2l_cache_pkg::CACHE_NUM_TQ_ENTRY-1:0]      tq_rd_indication;
    logic                               tq_full;
    logic                               rd_hit_pipe_rsp_Q3H;
    logic                               fill_with_rd_indication_Q3H;
    logic                               fill_exists;
    // Shared IDs also name eight-entry D queues; local I arrays stay four.
    localparam int ENTRY_INDEX_W = $clog2(n2l_cache_pkg::CACHE_NUM_TQ_ENTRY);
    n2l_cache_pkg::t_cache_tq_id                       enc_first_free;
    n2l_cache_pkg::t_cache_tq_id                       enc_first_fill;
    n2l_cache_pkg::t_cache_tq_id                       enc_rd_req_hit_mb;
    logic [$clog2(n2l_cache_pkg::CACHE_NUM_TQ_ENTRY+1)-1:0] tq_idle_counter;

    assign core2cache_req = pre_core2cache_req;

    //----------------------------------------------------------
    // Response
    //----------------------------------------------------------

    assign rd_hit_pipe_rsp_Q3H = pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_RD_LU) &&
                                 (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_HIT);
    assign fill_with_rd_indication_Q3H = pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) &&
                                         pipe_lu_rsp_Q3H.rd_indication;
    assign cache2core_rsp.valid      = rd_hit_pipe_rsp_Q3H || fill_with_rd_indication_Q3H;
    assign cache2core_rsp.cl_data    = pipe_lu_rsp_Q3H.cl_data;
    assign cache2core_rsp.data       = n2l_cache_pkg::cache_word_of_line(pipe_lu_rsp_Q3H.cl_data,
                                                          pipe_lu_rsp_Q3H.address[n2l_cache_pkg::CACHE_MSB_WORD_OFFSET:n2l_cache_pkg::CACHE_LSB_WORD_OFFSET]);
    assign cache2core_rsp.address    = pipe_lu_rsp_Q3H.address;
    assign cache2core_rsp.tag        = pipe_lu_rsp_Q3H.tag;
    assign cache2core_rsp.probe_miss = 1'b0;

    //----------------------------------------------------------
    // Entries
    //----------------------------------------------------------

    generate
        // Quartus rejects an inline genvar declaration (synthesis finding)
        genvar entry;
        for (entry = 0; entry < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; entry++) begin : gen_tq_state
            // Each generated register owns one entry; outer arrays are read-only views.
            n2l_cache_pkg::t_cache_tq_state state_Q1H, next_state;
            logic rd_indication_Q1H;
            n2l_cache_pkg::t_cache_cl merge_buffer_data_Q1H, fill_data;
            n2l_cache_pkg::t_cache_cl_address cl_address_Q1H, request_line;
            n2l_cache_pkg::t_cache_word_offset cl_word_offset_Q1H, request_word;
            n2l_cache_pkg::t_cache_req_tag tag_Q1H, request_tag;
            logic en_context, en_rd_context, en_merge_buffer;

            assign tq_state[entry] = state_Q1H;
            assign tq_rd_indication[entry] = rd_indication_Q1H;
            assign tq_merge_buffer_data[entry] = merge_buffer_data_Q1H;
            assign tq_cl_address[entry] = cl_address_Q1H;
            assign tq_cl_word_offset[entry] = cl_word_offset_Q1H;
            assign tq_tag[entry] = tag_Q1H;
            assign next_state = next_tq_state[entry];
            assign en_context = en_tq_context[entry];
            assign en_rd_context = en_tq_rd_context[entry];
            assign en_merge_buffer = en_tq_merge_buffer_data[entry];
            assign fill_data = fm2cache_rd_rsp.data;
            assign request_line = n2l_cache_pkg::cache_cl_address(core2cache_req.address);
            assign request_word = core2cache_req.address[n2l_cache_pkg::CACHE_MSB_WORD_OFFSET:n2l_cache_pkg::CACHE_LSB_WORD_OFFSET];
            assign request_tag = core2cache_req.tag;

            `N2A_DFF_RST_VAL(state_Q1H, next_state, clk, rst, n2l_cache_pkg::CACHE_S_IDLE)
            `N2A_DFF_EN(rd_indication_Q1H, 1'b1, clk, en_rd_context)
            `N2A_DFF_EN(merge_buffer_data_Q1H, fill_data, clk, en_merge_buffer)
            `N2A_DFF_EN(cl_address_Q1H, request_line, clk, en_context)
            `N2A_DFF_EN(cl_word_offset_Q1H, request_word, clk, en_rd_context)
            `N2A_DFF_EN(tag_Q1H, request_tag, clk, en_rd_context)
        end
    endgenerate

    always_comb begin
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            allocate_entry[i] = first_free[i] && core2cache_req.valid && !any_rd_hit_mb;
    end

    always_comb begin
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++) begin
            next_tq_state[i]           = tq_state[i];
            en_tq_context[i]           = 1'b0;
            en_tq_rd_context[i]        = 1'b0;
            en_tq_merge_buffer_data[i] = 1'b0;
            unique case (tq_state[i])
                n2l_cache_pkg::CACHE_S_IDLE: begin
                    if (allocate_entry[i]) begin
                        next_tq_state[i]    = (core2cache_req.opcode == n2l_cache_pkg::CACHE_RD_OP) ? n2l_cache_pkg::CACHE_S_LU_CORE : n2l_cache_pkg::CACHE_S_ERROR;
                        en_tq_context[i]    = 1'b1;
                        en_tq_rd_context[i] = 1'b1;
                    end
                end
                n2l_cache_pkg::CACHE_S_LU_CORE: begin
                    // (a merged lookup's response is not the entry's own)
                    if ((pipe_lu_rsp_Q3H.tq_id == n2l_cache_pkg::t_cache_tq_id'(i)) && pipe_lu_rsp_Q3H.valid &&
                        !pipe_lu_rsp_Q3H.mb_hit_cancel) begin
                        next_tq_state[i] = (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_HIT)  ? n2l_cache_pkg::CACHE_S_IDLE :
                                           (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_MISS) ? n2l_cache_pkg::CACHE_S_MB_WAIT_FILL :
                                           (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_FILL) ? n2l_cache_pkg::CACHE_S_LU_CORE :
                                                                                       n2l_cache_pkg::CACHE_S_ERROR;
                        // The line may land in the very cycle the miss is reported
                        if ((pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_MISS) && fm2cache_rd_rsp.valid &&
                            (n2l_cache_pkg::cache_cl_address(fm2cache_rd_rsp.address) == tq_cl_address[i])) begin
                            next_tq_state[i]           = n2l_cache_pkg::CACHE_S_MB_FILL_READY;
                            en_tq_merge_buffer_data[i] = 1'b1;
                        end
                    end
                end
                n2l_cache_pkg::CACHE_S_MB_WAIT_FILL: begin
                    if (fm2cache_rd_rsp.valid && (n2l_cache_pkg::cache_cl_address(fm2cache_rd_rsp.address) == tq_cl_address[i])) begin
                        next_tq_state[i]           = n2l_cache_pkg::CACHE_S_MB_FILL_READY;
                        en_tq_merge_buffer_data[i] = 1'b1;
                    end
                end
                n2l_cache_pkg::CACHE_S_MB_FILL_READY: begin
                    if (first_fill[i] && !core2cache_req.valid)
                        next_tq_state[i] = n2l_cache_pkg::CACHE_S_IDLE;
                end
                default: next_tq_state[i] = tq_state[i];
            endcase
            // Cancel refers only to this Q3 extra miss, never an accepted
            // memory transaction or another entry. Promotion is resolved by
            // the adapter before asserting this handshake.
            if (lookup_cancel_Q3H && pipe_lu_rsp_Q3H.tq_id == n2l_cache_pkg::t_cache_tq_id'(i))
                next_tq_state[i] = n2l_cache_pkg::CACHE_S_IDLE;
            // A second read of the line in flight joins the entry
            if (rd_req_hit_mb[i])
                en_tq_rd_context[i] = 1'b1;
        end
    end

    always_comb begin
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            rd_req_hit_mb[i] = core2cache_req.valid && (core2cache_req.opcode == n2l_cache_pkg::CACHE_RD_OP) &&
                               (n2l_cache_pkg::cache_cl_address(core2cache_req.address) == tq_cl_address[i]) &&
                               ((tq_state[i] == n2l_cache_pkg::CACHE_S_MB_WAIT_FILL) || (tq_state[i] == n2l_cache_pkg::CACHE_S_MB_FILL_READY) ||
                                (tq_state[i] == n2l_cache_pkg::CACHE_S_LU_CORE));
    end
    assign any_rd_hit_mb = |rd_req_hit_mb;
    assign req_merged    = any_rd_hit_mb;

    // Ready follows the registered occupancy (no combinational ready/valid loop)
    always_comb begin
        tq_idle_counter = '0;
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++)
            if (tq_state[i] == n2l_cache_pkg::CACHE_S_IDLE) tq_idle_counter = tq_idle_counter + 1'b1;
    end
    assign tq_full       = tq_idle_counter == '0;
    assign ready         = !tq_full;
    assign tq_idle       = &free_entries;
    assign tq_free_count = tq_idle_counter;

    always_comb begin
        for (int i = 0; i < n2l_cache_pkg::CACHE_NUM_TQ_ENTRY; i++) begin
            free_entries[i] = tq_state[i] == n2l_cache_pkg::CACHE_S_IDLE;
            fill_entries[i] = tq_state[i] == n2l_cache_pkg::CACHE_S_MB_FILL_READY;
        end
    end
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
            pipe_lu_req_Q1H.lu_op         = n2l_cache_pkg::CACHE_RD_LU;
            pipe_lu_req_Q1H.address       = core2cache_req.address;
            pipe_lu_req_Q1H.tq_id         = any_rd_hit_mb ? enc_rd_req_hit_mb : enc_first_free;
            pipe_lu_req_Q1H.mb_hit_cancel = any_rd_hit_mb;
            pipe_lu_req_Q1H.rd_indication = 1'b1;
            pipe_lu_req_Q1H.byte_en       = 4'hf;
        end else if (fill_exists) begin
            pipe_lu_req_Q1H.valid         = 1'b1;
            pipe_lu_req_Q1H.lu_op         = n2l_cache_pkg::CACHE_FILL_LU;
            pipe_lu_req_Q1H.address       = {tq_cl_address[ENTRY_INDEX_W'(enc_first_fill)], tq_cl_word_offset[ENTRY_INDEX_W'(enc_first_fill)], 2'b00};
            pipe_lu_req_Q1H.cl_data       = tq_merge_buffer_data[ENTRY_INDEX_W'(enc_first_fill)];
            pipe_lu_req_Q1H.tq_id         = enc_first_fill;
            pipe_lu_req_Q1H.rd_indication = tq_rd_indication[ENTRY_INDEX_W'(enc_first_fill)];
            pipe_lu_req_Q1H.tag           = tq_tag[ENTRY_INDEX_W'(enc_first_fill)];
            pipe_lu_req_Q1H.byte_en       = 4'hf;
        end
    end

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR(icache_tq_cancel_answering_miss, clk, rst,
        lookup_cancel_Q3H |-> (pipe_lu_rsp_Q3H.valid &&
            pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_RD_LU &&
            pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_MISS && !pipe_lu_rsp_Q3H.mb_hit_cancel))
    `N2A_ASSERT_ERROR_KNOWN(icache_tq_ready_known, clk, rst, ready)
    // A request is only ever presented while ready (rv_cache_top gates it)
    `N2A_ASSERT_ERROR_NEVER(icache_tq_request_when_full, clk, rst, pre_core2cache_req.valid && tq_full)
    // A merge names exactly one entry
    `N2A_ASSERT_ERROR(icache_tq_merge_onehot0, clk, rst, $onehot0(rd_req_hit_mb))
    `N2A_ASSERT_ERROR(icache_tq_early_id_in_range, clk, rst,
        (pipe_early_lu_rsp_Q2H.rd_miss || pipe_early_lu_rsp_Q2H.alloc_rd_fill) |->
        (pipe_early_lu_rsp_Q2H.lu_tq_id < n2l_cache_pkg::t_cache_tq_id'(n2l_cache_pkg::CACHE_NUM_TQ_ENTRY)))
    `N2A_ASSERT_ERROR(icache_tq_response_id_in_range, clk, rst,
        pipe_lu_rsp_Q3H.valid |->
        (pipe_lu_rsp_Q3H.tq_id < n2l_cache_pkg::t_cache_tq_id'(n2l_cache_pkg::CACHE_NUM_TQ_ENTRY)))
    // The pipe's early answer names the entry it looked up
    `N2A_ASSERT_ERROR(icache_tq_early_rsp_names_entry, clk, rst,
                 (pipe_early_lu_rsp_Q2H.rd_miss || pipe_early_lu_rsp_Q2H.alloc_rd_fill) |->
                     (pipe_early_lu_rsp_Q2H.cl_address == tq_cl_address[ENTRY_INDEX_W'(pipe_early_lu_rsp_Q2H.lu_tq_id)]))
    // A hit or miss response names a busy entry
    `N2A_ASSERT_ERROR(icache_tq_response_has_entry, clk, rst,
                 (pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.lu_op != n2l_cache_pkg::CACHE_FILL_LU) &&
                  (pipe_lu_rsp_Q3H.lu_result != n2l_cache_pkg::CACHE_NO_RSP) && !pipe_lu_rsp_Q3H.mb_hit_cancel) |->
                     (tq_state[ENTRY_INDEX_W'(pipe_lu_rsp_Q3H.tq_id)] != n2l_cache_pkg::CACHE_S_IDLE))

endmodule
