// Cache (transaction queue + lookup pipe + arrays), one side
// (MAS_cache.md "Module mapping")
//----------------------------------------------------------
// 1. ready = out of reset, tag sweep done, transaction queue admits.
// 2. The accepted request enters the TQ; the TQ drives the pipe with core
//    lookups and fill lookups and returns the Q3H response. The data-side
//    TQ admits (allocates or merges) the pipe's registered Q2H lookup.
// 3. write_complete: a store landed (hit) or its merged fill installed.
// 4. The pipe's Q3H selected-data answer is exported without another
//    register; the TQ's Q3H response carries fills and probe results.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_cache_top #(
    parameter bit DATA_SIDE      = 1'b1,
    // The side's set and way counts (n2l_cache_pkg "Geometry"); the TQs
    // are independent of them
    parameter int SET_ADRS_WIDTH = DATA_SIDE ? n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH
                                             : n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int WAY_WIDTH      = DATA_SIDE ? n2l_cache_pkg::DCACHE_WAY_WIDTH
                                             : n2l_cache_pkg::ICACHE_WAY_WIDTH
) (
    input  logic                              clk,
    input  logic                              rst,
    input  logic                              clear,          // fence.i tag sweep (I side)
    input  logic                              lu_kill_Q2H,    // D side: cancel the Q2H core lookup (tie 0 on the I side)
    input  logic                              i_lookup_cancel_Q3H, // I-only extra miss: release answering TQ entry
    // Requester interface
    input  n2l_cache_pkg::t_cache_req          core2cache_req,
    output logic                              ready,
    output logic                              write_complete,
    output n2l_cache_pkg::t_cache_rd_rsp       cache2core_rsp, // Q3H: fills, probe results, hits
    output logic                              tq_idle,        // no transaction in flight
    output logic                              fill_waiting,   // D side: a ready fill waits for a lookup slot
    output logic                              tags_ready,     // the reset/clear tag sweep is complete (warm-reset readiness)
    output logic [$clog2((DATA_SIDE ? n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY : n2l_cache_pkg::CACHE_NUM_TQ_ENTRY)+1)-1:0] tq_free_count,
    input logic install_ready,
    output logic [$clog2(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY+1)-1:0] pending_store_lines,
    output logic                              req_merged,     // the accepted request joins an entry in flight
    output n2l_cache_pkg::t_cache_tag_rsp pipe_tag_rsp_Q2H,
    // Q3H answer after tag and selected-data read edges
    output logic                              pipe_hit_Q3H,
    output logic                              pipe_miss_Q3H,
    output n2l_cache_pkg::t_cache_word         pipe_rd_word_Q3H,
    output n2l_cache_pkg::t_cache_cl           pipe_rd_line_Q3H,
    output n2l_cache_pkg::t_cache_req_tag      pipe_tag_Q3H,
    output n2l_cache_pkg::t_cache_lu_opcode    pipe_lu_op_Q3H,
    output logic                              pipe_probe_Q3H,
    // Far memory
    output n2l_cache_pkg::t_cache_fm_req       cache2fm_req_Q3H,
    input  n2l_cache_pkg::t_cache_fm_rd_rsp    fm2cache_rd_rsp,
    // D side: the fence.i sweep's clean lookup (tie '0 on the I side)
    input  n2l_cache_pkg::t_cache_lu_req       clean_lu_req
);

    n2l_cache_pkg::t_cache_fm_req       pipe_fm_req_Q3H;
    n2l_cache_pkg::t_cache_lu_req       pipe_lu_req_Q1H;
    n2l_cache_pkg::t_cache_early_lu_rsp pipe_early_lu_rsp_Q2H;
    n2l_cache_pkg::t_cache_lu_req       pipe_lu_req_Q2H;
    n2l_cache_pkg::t_cache_lu_admit     pipe_lu_admit_Q2H;
    n2l_cache_pkg::t_cache_lu_rsp       pipe_lu_rsp_Q3H;
    logic                init_done;
    logic                tq_ready;
    n2l_cache_pkg::t_cache_req          accepted_request;

    assign ready = !rst && init_done && tq_ready;
    assign tags_ready = init_done;
    always_comb begin
        accepted_request       = core2cache_req;
        accepted_request.valid = core2cache_req.valid && ready;
    end

    // A store completes on a hit or on the installation of its merged fill
    assign write_complete = DATA_SIDE && pipe_lu_rsp_Q3H.valid && !pipe_lu_rsp_Q3H.rd_indication &&
                            ((pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_HIT) || (pipe_lu_rsp_Q3H.lu_result == n2l_cache_pkg::CACHE_FILL));

    generate
        if (DATA_SIDE) begin : gen_data_tq
            n2l_dcache_tq u_rv_dcache_tq (
                .clk                   (clk),
                .rst                   (rst),
                .pre_core2cache_req    (accepted_request),
                .ready                 (tq_ready),
                .tq_idle               (tq_idle),
                .fill_waiting          (fill_waiting),
                .tq_free_count         (tq_free_count),
                .req_merged            (req_merged),
                .pending_store_lines   (pending_store_lines),
                .install_ready         (install_ready),
                .cache2core_rsp        (cache2core_rsp),
                .fm2cache_rd_rsp       (fm2cache_rd_rsp),
                .pipe_lu_req_Q1H       (pipe_lu_req_Q1H),
                .pipe_lu_req_Q2H       (pipe_lu_req_Q2H),
                .pipe_lu_admit_Q2H     (pipe_lu_admit_Q2H),
                .pipe_early_lu_rsp_Q2H (pipe_early_lu_rsp_Q2H),
                .pipe_lu_rsp_Q3H       (pipe_lu_rsp_Q3H),
                .clean_lu_req          (clean_lu_req)
            );
        end else begin : gen_fetch_tq
            // The I-side TQ admits in Q1H: no Q2H admission, and the
            // registered lookup is not read
            logic pipe_lu_req_Q2H_unused;
            assign pipe_lu_admit_Q2H = '0;
            assign pending_store_lines = '0;
            assign fill_waiting = 1'b0;
            assign pipe_lu_req_Q2H_unused = ^{pipe_lu_req_Q2H, install_ready, clean_lu_req};
            n2l_icache_tq u_rv_icache_tq (
                .lookup_cancel_Q3H      (i_lookup_cancel_Q3H),
                .clk                   (clk),
                .rst                   (rst),
                .pre_core2cache_req    (accepted_request),
                .ready                 (tq_ready),
                .tq_idle               (tq_idle),
                .tq_free_count         (tq_free_count),
                .req_merged            (req_merged),
                .cache2core_rsp        (cache2core_rsp),
                .fm2cache_rd_rsp       (fm2cache_rd_rsp),
                .pipe_lu_req_Q1H       (pipe_lu_req_Q1H),
                .pipe_early_lu_rsp_Q2H (pipe_early_lu_rsp_Q2H),
                .pipe_lu_rsp_Q3H       (pipe_lu_rsp_Q3H)
            );
        end
    endgenerate

    n2l_cache_pipe_wrap #(.DATA_SIDE (DATA_SIDE), .SET_ADRS_WIDTH (SET_ADRS_WIDTH), .WAY_WIDTH (WAY_WIDTH)) u_rv_cache_pipe_wrap (
        .clk                   (clk),
        .rst                   (rst),
        .clear                 (clear),
        .lu_kill_Q2H           (lu_kill_Q2H),
        .init_done             (init_done),
        .pipe_lu_req_Q1H       (pipe_lu_req_Q1H),
        .pipe_early_lu_rsp_Q2H (pipe_early_lu_rsp_Q2H),
        .pipe_lu_req_Q2H       (pipe_lu_req_Q2H),
        .pipe_lu_admit_Q2H     (pipe_lu_admit_Q2H),
        .pipe_lu_rsp_Q3H       (pipe_lu_rsp_Q3H),
        .pipe_tag_rsp_Q2H        (pipe_tag_rsp_Q2H),
        .pipe_hit_Q3H          (pipe_hit_Q3H),
        .pipe_miss_Q3H         (pipe_miss_Q3H),
        .pipe_rd_word_Q3H      (pipe_rd_word_Q3H),
        .pipe_rd_line_Q3H      (pipe_rd_line_Q3H),
        .pipe_tag_Q3H          (pipe_tag_Q3H),
        .pipe_lu_op_Q3H        (pipe_lu_op_Q3H),
        .pipe_probe_Q3H        (pipe_probe_Q3H),
        .cache2fm_req_Q3H      (pipe_fm_req_Q3H)
    );

    `N2A_ASSERT_ERROR_NEVER(cache_top_d_side_i_cancel, clk, rst, DATA_SIDE && i_lookup_cancel_Q3H)
    always_comb begin
        cache2fm_req_Q3H = pipe_fm_req_Q3H;
        cache2fm_req_Q3H.valid = pipe_fm_req_Q3H.valid && !i_lookup_cancel_Q3H;
    end
    // The I side is read-only (an assertion, not simulation-only code)
    `N2A_ASSERT_ERROR_NEVER(cache_top_i_side_write, clk, rst,
                       !DATA_SIDE && core2cache_req.valid && (core2cache_req.opcode == n2l_cache_pkg::CACHE_WR_OP))
    `N2A_ASSERT_ERROR_KNOWN(cache_top_ready_known, clk, rst, ready)
    // A request is only accepted while ready; a clear only while nothing is in flight
    `N2A_ASSERT_ERROR(cache_top_clear_when_idle, clk, rst, clear |-> tq_idle)
    `N2A_ASSERT_ERROR_NEVER(cache_top_i_side_clean, clk, rst, !DATA_SIDE && clean_lu_req.valid)
    `N2A_ASSERT_ERROR_NEVER(cache_top_i_side_kill, clk, rst, !DATA_SIDE && lu_kill_Q2H)

endmodule
