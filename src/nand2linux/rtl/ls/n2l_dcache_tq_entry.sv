// Data-cache transaction-queue entry (MAS_cache.md "Module mapping")
//----------------------------------------------------------
// One entry: IDLE -> LU_CORE (looked up) -> hit: IDLE, miss: MB_WAIT_FILL
// (the merge buffer holds the write bytes of a write-allocate) ->
// MB_FILL_READY (the far-memory line arrived and was merged) -> the fill
// lookup -> MB_INSTALL -> Q3 completion -> IDLE. A read or write to the same line while the entry waits
// merges into it (rd/wr merge hits). Adapted: 32-bit line addresses, the
// requester tag, and the non-allocating probe (a probe that misses returns
// to IDLE instead of waiting for a fill). The byte-wise merges are loops.
// Admission (allocation and the rd/wr merge hits) answers the pipe's
// registered Q2H lookup, never the live Q1H request: every term of the merge
// and allocation cone starts at a flop (MAS "Data-cache transaction queue").
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_dcache_tq_entry (
    input  logic                            clk,
    input  logic                            rst,
    input  n2l_cache_pkg::t_cache_tq_id      entry_id,
    // The registered core lookup in the pipe's Q2H (allocate or merge now)
    input  n2l_cache_pkg::t_cache_req        admit_req_Q2H,
    // A core lookup takes the pipe in Q1H this cycle (a fill lookup waits)
    input  logic                            core_req_valid_Q1H,
    input  logic                            allocate_entry,
    input  n2l_cache_pkg::t_cache_fm_rd_rsp  fm2cache_rd_rsp,
    input  n2l_cache_pkg::t_cache_lu_rsp     pipe_lu_rsp_Q3H,
    input  logic                            first_fill,
    output n2l_cache_pkg::t_cache_tq_entry   tq_entry,
    output logic                            rd_req_hit_mb,
    output logic                            rd_req_forward,
    output logic                            wr_req_hit_mb,
    output logic                            free_entry,
    output logic                            fill_entry
);

    n2l_cache_pkg::t_cache_tq_entry    next_tq_entry;
    logic               en_merge_buffer;
    logic               en_context;
    logic               en_rd_context;
    logic               fill_arrives;
    logic               miss_now_Q3H;
    logic               rsp_for_me_Q3H;
    logic               core_read_entry;
    n2l_cache_pkg::t_cache_word_offset new_alloc_word_offset;
    logic [n2l_cache_pkg::CACHE_NUM_BYTES_IN_CL-1:0] req_byte_lanes;

    // The write bytes of the request positioned in the line
    assign new_alloc_word_offset = admit_req_Q2H.address[n2l_cache_pkg::CACHE_MSB_WORD_OFFSET:n2l_cache_pkg::CACHE_LSB_WORD_OFFSET];
    always_comb begin
        req_byte_lanes = '0;
        for (int b = 0; b < 4; b++)
            req_byte_lanes[new_alloc_word_offset*4 + b] = admit_req_Q2H.byte_en[b];
    end

    // A merged lookup's response names the entry it joined but is not the
    // entry's own: always ignored (that entry may since have retired and
    // been reallocated). A merged write's own pipe pass writes the array (a
    // hit) or its bytes wait in this entry's merge buffer (a miss), so the
    // entry closes on its own response, never on a later write's
    assign rsp_for_me_Q3H = pipe_lu_rsp_Q3H.valid && (pipe_lu_rsp_Q3H.tq_id == entry_id) && !pipe_lu_rsp_Q3H.mb_hit_cancel;
    // The line may land in the very cycle the miss is reported (a latency-0
    // memory answers the fill request the pipe raises in that cycle)
    assign miss_now_Q3H = (tq_entry.state == n2l_cache_pkg::CACHE_S_LU_CORE) && rsp_for_me_Q3H &&
                          (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_MISS) && !tq_entry.probe;
    assign fill_arrives = ((tq_entry.state == n2l_cache_pkg::CACHE_S_MB_WAIT_FILL) || miss_now_Q3H) && fm2cache_rd_rsp.valid &&
                          (n2l_cache_pkg::cache_cl_address(fm2cache_rd_rsp.address) == tq_entry.cl_address);

    always_comb begin
        next_tq_entry   = tq_entry;
        en_merge_buffer = 1'b0;
        en_context      = 1'b0;
        en_rd_context   = 1'b0;

        unique case (tq_entry.state)
            n2l_cache_pkg::CACHE_S_IDLE: begin
                if (allocate_entry) begin
                    next_tq_entry.state          = n2l_cache_pkg::CACHE_S_LU_CORE;
                    en_context                   = 1'b1;
                    en_rd_context                = 1'b1;
                    en_merge_buffer              = 1'b1;
                    next_tq_entry.rd_indication  = admit_req_Q2H.opcode == n2l_cache_pkg::CACHE_RD_OP;
                    next_tq_entry.wr_indication  = admit_req_Q2H.opcode == n2l_cache_pkg::CACHE_WR_OP;
                    next_tq_entry.byte_en        = admit_req_Q2H.byte_en;
                    next_tq_entry.sign_extend    = admit_req_Q2H.sign_extend;
                    next_tq_entry.tag            = admit_req_Q2H.tag;
                    next_tq_entry.probe          = admit_req_Q2H.probe;
                    next_tq_entry.cl_address     = n2l_cache_pkg::cache_cl_address(admit_req_Q2H.address);
                    next_tq_entry.cl_word_offset = new_alloc_word_offset;
                    next_tq_entry.cl_byte_offset = admit_req_Q2H.address[n2l_cache_pkg::CACHE_MSB_BYTE_OFFSET:n2l_cache_pkg::CACHE_LSB_BYTE_OFFSET];
                    // A write's bytes land in the merge buffer, marked modified
                    next_tq_entry.merge_buffer_data       = '0;
                    next_tq_entry.merge_buffer_e_modified = '0;
                    if (admit_req_Q2H.opcode == n2l_cache_pkg::CACHE_WR_OP) begin
                        for (int b = 0; b < n2l_cache_pkg::CACHE_NUM_BYTES_IN_CL; b++) begin
                            if (req_byte_lanes[b]) begin
                                next_tq_entry.merge_buffer_data[b*8 +: 8]  = admit_req_Q2H.data[(b % 4)*8 +: 8];
                                next_tq_entry.merge_buffer_e_modified[b]   = 1'b1;
                            end
                        end
                    end
                end
            end
            n2l_cache_pkg::CACHE_S_LU_CORE: begin
                // Hit: done; miss: wait for the fill, or done for a probe; a
                // FILL result with this id is an older fill and is ignored
                if (rsp_for_me_Q3H) begin
                    next_tq_entry.state = (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_HIT)  ? n2l_cache_pkg::CACHE_S_IDLE :
                                          (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_MISS) ? (tq_entry.probe ? n2l_cache_pkg::CACHE_S_IDLE : n2l_cache_pkg::CACHE_S_MB_WAIT_FILL) :
                                          (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_FILL) ? n2l_cache_pkg::CACHE_S_LU_CORE :
                                                                                      n2l_cache_pkg::CACHE_S_ERROR;
                    if (fill_arrives)
                        next_tq_entry.state = n2l_cache_pkg::CACHE_S_MB_FILL_READY;
                end
            end
            n2l_cache_pkg::CACHE_S_MB_WAIT_FILL: begin
                // One outstanding fill per line: the response matches by address
                if (fill_arrives)
                    next_tq_entry.state = n2l_cache_pkg::CACHE_S_MB_FILL_READY;
            end
            n2l_cache_pkg::CACHE_S_MB_FILL_READY: begin
                // The fill lookup takes the pipe when no core request wants
                // it and no Q2H request merges into this entry now (that
                // merge lands at this edge, after the fill lookup would have
                // read the merge buffer and read context: hold one cycle)
                if (first_fill && !core_req_valid_Q1H && !rd_req_hit_mb && !wr_req_hit_mb)
                    next_tq_entry.state = n2l_cache_pkg::CACHE_S_MB_INSTALL;
            end
            n2l_cache_pkg::CACHE_S_MB_INSTALL: begin
                // Keep the ID and data owned through the final array write
                // and dirty-victim handoff, not just fill lookup selection.
                if (rsp_for_me_Q3H && (pipe_lu_rsp_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU))
                    next_tq_entry.state = n2l_cache_pkg::CACHE_S_IDLE;
            end
            default: next_tq_entry.state = tq_entry.state;
        endcase

        // The landing line fills the bytes no write has modified
        if (fill_arrives) begin
            en_merge_buffer = 1'b1;
            for (int b = 0; b < n2l_cache_pkg::CACHE_NUM_BYTES_IN_CL; b++)
                next_tq_entry.merge_buffer_data[b*8 +: 8] =
                    tq_entry.merge_buffer_e_modified[b] ? tq_entry.merge_buffer_data[b*8 +: 8]
                                                        : fm2cache_rd_rsp.data[b*8 +: 8];
        end
        // A covered core load is answered from a registered snapshot in the
        // TQ. Its completion does not end this entry's store/fill lifetime.
        if (rd_req_hit_mb) begin
            en_rd_context                = 1'b1;
            next_tq_entry.rd_indication  = !rd_req_forward;
            next_tq_entry.byte_en        = admit_req_Q2H.byte_en;
            next_tq_entry.sign_extend    = admit_req_Q2H.sign_extend;
            next_tq_entry.cl_word_offset = new_alloc_word_offset;
            next_tq_entry.cl_byte_offset = admit_req_Q2H.address[n2l_cache_pkg::CACHE_MSB_BYTE_OFFSET:n2l_cache_pkg::CACHE_LSB_BYTE_OFFSET];
            next_tq_entry.tag            = admit_req_Q2H.tag;
        end
        // Write after write to the waiting line: merge the bytes
        if (wr_req_hit_mb) begin
            en_merge_buffer             = 1'b1;
            en_rd_context               = 1'b1;
            next_tq_entry.wr_indication = 1'b1;
            for (int b = 0; b < n2l_cache_pkg::CACHE_NUM_BYTES_IN_CL; b++) begin
                if (req_byte_lanes[b]) begin
                    next_tq_entry.merge_buffer_data[b*8 +: 8] = admit_req_Q2H.data[(b % 4)*8 +: 8];
                    next_tq_entry.merge_buffer_e_modified[b]  = 1'b1;
                end
            end
            // (a fill arriving in the same cycle was merged above; the write's
            // bytes land over it)
        end
    end

    // A request to the line this entry serves merges into it, so one line
    // never has two fills outstanding. An entry already marked for a read
    // admits a further request only when that read is the core's: the core's
    // read is served the cycle its line lands (n2l_dcache hold_early), so a
    // later access to that line joins its entry (the read context then names
    // the newest read; the earlier one no longer waits). An entry reading for
    // another requester (PTE walker, I-cache refill, host) admits no merge.
    assign core_read_entry = tq_entry.tag == n2l_cache_pkg::CACHE_REQ_CORE;
    always_comb begin
        rd_req_hit_mb = admit_req_Q2H.valid && (admit_req_Q2H.opcode == n2l_cache_pkg::CACHE_RD_OP) &&
                        (!tq_entry.rd_indication || core_read_entry) && !tq_entry.probe && !admit_req_Q2H.probe &&
                        (n2l_cache_pkg::cache_cl_address(admit_req_Q2H.address) == tq_entry.cl_address) &&
                        ((tq_entry.state == n2l_cache_pkg::CACHE_S_MB_WAIT_FILL) || (tq_entry.state == n2l_cache_pkg::CACHE_S_MB_FILL_READY) ||
                         (tq_entry.state == n2l_cache_pkg::CACHE_S_LU_CORE));
        wr_req_hit_mb = admit_req_Q2H.valid && (admit_req_Q2H.opcode == n2l_cache_pkg::CACHE_WR_OP) &&
                        (!tq_entry.rd_indication || core_read_entry) && !tq_entry.probe &&
                        (n2l_cache_pkg::cache_cl_address(admit_req_Q2H.address) == tq_entry.cl_address) &&
                        ((tq_entry.state == n2l_cache_pkg::CACHE_S_MB_WAIT_FILL) || (tq_entry.state == n2l_cache_pkg::CACHE_S_MB_FILL_READY) ||
                         (tq_entry.state == n2l_cache_pkg::CACHE_S_LU_CORE));
    end

    assign rd_req_forward = rd_req_hit_mb &&
                            (admit_req_Q2H.tag == n2l_cache_pkg::CACHE_REQ_CORE) &&
                            (|req_byte_lanes) &&
                            ((tq_entry.merge_buffer_e_modified & req_byte_lanes) == req_byte_lanes);

    assign free_entry = tq_entry.state == n2l_cache_pkg::CACHE_S_IDLE;
    assign fill_entry = tq_entry.state == n2l_cache_pkg::CACHE_S_MB_FILL_READY;

    //----------------------------------------------------------
    // Sequential state (the entry record, field by field)
    //----------------------------------------------------------

    // These field registers are the state owners; tq_entry is a read-only view.
    n2l_cache_pkg::t_cache_tq_state state_Q1H;
    n2l_cache_pkg::t_cache_tq_state next_state;
    logic [n2l_cache_pkg::CACHE_NUM_BYTES_IN_CL-1:0] merge_buffer_e_modified_Q1H;
    logic [n2l_cache_pkg::CACHE_NUM_BYTES_IN_CL-1:0] next_merge_buffer_e_modified;
    n2l_cache_pkg::t_cache_cl merge_buffer_data_Q1H;
    n2l_cache_pkg::t_cache_cl next_merge_buffer_data;
    n2l_cache_pkg::t_cache_cl_address cl_address_Q1H;
    n2l_cache_pkg::t_cache_cl_address next_cl_address;
    logic probe_Q1H;
    logic next_probe;
    logic wr_indication_Q1H;
    logic next_wr_indication;
    logic rd_indication_Q1H;
    logic next_rd_indication;
    n2l_cache_pkg::t_cache_word_offset cl_word_offset_Q1H;
    n2l_cache_pkg::t_cache_word_offset next_cl_word_offset;
    n2l_cache_pkg::t_cache_byte_offset cl_byte_offset_Q1H;
    n2l_cache_pkg::t_cache_byte_offset next_cl_byte_offset;
    n2l_cache_pkg::t_cache_req_tag tag_Q1H;
    n2l_cache_pkg::t_cache_req_tag next_tag;
    logic [3:0] byte_en_Q1H;
    logic [3:0] next_byte_en;
    logic sign_extend_Q1H;
    logic next_sign_extend;
    logic en_wr_context;

    assign en_wr_context = en_context || wr_req_hit_mb;
    assign tq_entry.state = state_Q1H;
    assign next_state = next_tq_entry.state;
    assign tq_entry.merge_buffer_e_modified = merge_buffer_e_modified_Q1H;
    assign next_merge_buffer_e_modified = next_tq_entry.merge_buffer_e_modified;
    assign tq_entry.merge_buffer_data = merge_buffer_data_Q1H;
    assign next_merge_buffer_data = next_tq_entry.merge_buffer_data;
    assign tq_entry.cl_address = cl_address_Q1H;
    assign next_cl_address = next_tq_entry.cl_address;
    assign tq_entry.probe = probe_Q1H;
    assign next_probe = next_tq_entry.probe;
    assign tq_entry.wr_indication = wr_indication_Q1H;
    assign next_wr_indication = next_tq_entry.wr_indication;
    assign tq_entry.rd_indication = rd_indication_Q1H;
    assign next_rd_indication = next_tq_entry.rd_indication;
    assign tq_entry.cl_word_offset = cl_word_offset_Q1H;
    assign next_cl_word_offset = next_tq_entry.cl_word_offset;
    assign tq_entry.cl_byte_offset = cl_byte_offset_Q1H;
    assign next_cl_byte_offset = next_tq_entry.cl_byte_offset;
    assign tq_entry.tag = tag_Q1H;
    assign next_tag = next_tq_entry.tag;
    assign tq_entry.byte_en = byte_en_Q1H;
    assign next_byte_en = next_tq_entry.byte_en;
    assign tq_entry.sign_extend = sign_extend_Q1H;
    assign next_sign_extend = next_tq_entry.sign_extend;

    `N2A_DFF_RST_VAL(state_Q1H, next_state, clk, rst, n2l_cache_pkg::CACHE_S_IDLE)
    `N2A_DFF_EN(merge_buffer_e_modified_Q1H, next_merge_buffer_e_modified, clk, en_merge_buffer)
    `N2A_DFF_EN(merge_buffer_data_Q1H, next_merge_buffer_data, clk, en_merge_buffer)
    `N2A_DFF_EN(cl_address_Q1H, next_cl_address, clk, en_context)
    `N2A_DFF_EN(probe_Q1H, next_probe, clk, en_context)
    `N2A_DFF_EN(wr_indication_Q1H, next_wr_indication, clk, en_wr_context)
    `N2A_DFF_EN(rd_indication_Q1H, next_rd_indication, clk, en_rd_context)
    `N2A_DFF_EN(cl_word_offset_Q1H, next_cl_word_offset, clk, en_rd_context)
    `N2A_DFF_EN(cl_byte_offset_Q1H, next_cl_byte_offset, clk, en_rd_context)
    `N2A_DFF_EN(tag_Q1H, next_tag, clk, en_rd_context)
    `N2A_DFF_EN(byte_en_Q1H, next_byte_en, clk, en_rd_context)
    `N2A_DFF_EN(sign_extend_Q1H, next_sign_extend, clk, en_rd_context)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(dcache_tq_entry_state_known, clk, rst, tq_entry.state)
    `N2A_ASSERT_ERROR_NEVER(dcache_tq_entry_error, clk, rst, tq_entry.state == n2l_cache_pkg::CACHE_S_ERROR)
    // A probe never waits for a fill
    `N2A_ASSERT_ERROR_NEVER(dcache_tq_entry_probe_waits, clk, rst,
                       tq_entry.probe && (tq_entry.state == n2l_cache_pkg::CACHE_S_MB_WAIT_FILL))
    // A fill response only ever lands in an entry waiting for its line (or
    // reporting the miss this cycle)
    `N2A_ASSERT_ERROR(dcache_tq_entry_fill_matches, clk, rst,
                 fill_arrives |-> ((tq_entry.state == n2l_cache_pkg::CACHE_S_MB_WAIT_FILL) || miss_now_Q3H))

endmodule
