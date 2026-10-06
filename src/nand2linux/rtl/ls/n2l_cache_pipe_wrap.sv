// Cache lookup pipe with its arrays (MAS_cache.md "Module mapping")
//----------------------------------------------------------
// 1. The tag array (one set per entry: {tags, valid, modified, mru} of
//    every way), cleared by a sweep after reset and on `clear`.
// 2. One (sets x ways)x128 data array addressed by {set,selected_way}; tag
//    compare in Q2 enables its only read port, yielding one full line in Q3.
//    SET_ADRS_WIDTH and WAY_WIDTH select the side's geometry (n2l_cache_pkg
//    "Geometry"): 256 sets x 4 ways (16 KiB, 1024x128 data, 256x92 tags) by
//    default; 64 sets (4 KiB, 256x128 data, 64x100 tags) is the small
//    eviction-pressure profile.
// 3. The rv_cache_pipe between them.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_cache_pipe_wrap #(
    parameter bit DATA_SIDE      = 1'b1,
    parameter int SET_ADRS_WIDTH = DATA_SIDE ? n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH
                                             : n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int WAY_WIDTH      = DATA_SIDE ? n2l_cache_pkg::DCACHE_WAY_WIDTH
                                             : n2l_cache_pkg::ICACHE_WAY_WIDTH
) (
    input  logic                              clk,
    input  logic                              rst,
    // Restart the tag sweep (the I-cache invalidation of fence.i)
    input  logic                              clear,
    output logic                              init_done,
    // TQ interface
    input  n2l_cache_pkg::t_cache_lu_req       pipe_lu_req_Q1H,
    output n2l_cache_pkg::t_cache_early_lu_rsp pipe_early_lu_rsp_Q2H,
    output n2l_cache_pkg::t_cache_lu_req       pipe_lu_req_Q2H,
    input  n2l_cache_pkg::t_cache_lu_admit     pipe_lu_admit_Q2H,
    output n2l_cache_pkg::t_cache_lu_rsp       pipe_lu_rsp_Q3H,
    // Requester's Q3H selected-data answer
    output n2l_cache_pkg::t_cache_tag_rsp pipe_tag_rsp_Q2H,
    output logic                              pipe_hit_Q3H,
    output logic                              pipe_miss_Q3H,
    output n2l_cache_pkg::t_cache_word         pipe_rd_word_Q3H,
    output n2l_cache_pkg::t_cache_cl           pipe_rd_line_Q3H,
    output n2l_cache_pkg::t_cache_req_tag      pipe_tag_Q3H,
    output n2l_cache_pkg::t_cache_lu_opcode    pipe_lu_op_Q3H,
    output logic                              pipe_probe_Q3H,
    // Far memory
    output n2l_cache_pkg::t_cache_fm_req       cache2fm_req_Q3H
);

    localparam int TAG_WIDTH       = n2l_cache_pkg::CACHE_CL_ADRS_WIDTH - SET_ADRS_WIDTH;
    localparam int SET_WIDTH       = (2 ** WAY_WIDTH) * (TAG_WIDTH + 3);   // {tags, valid, modified, mru}
    localparam int DATA_ADRS_WIDTH = SET_ADRS_WIDTH + WAY_WIDTH;           // {set, way}

    logic [SET_ADRS_WIDTH-1:0]  rd_set_Q1H;
    logic [SET_WIDTH-1:0]       rd_data_set_rsp_Q2H;
    logic                       wr_set_en_Q2H;
    logic [SET_ADRS_WIDTH-1:0]  wr_set_Q2H;
    logic [SET_WIDTH-1:0]       wr_set_data_Q2H;
    logic [DATA_ADRS_WIDTH-1:0] rd_line_address_Q2H;
    n2l_cache_pkg::t_cache_cl rd_line_Q3H;
    logic rd_line_en_Q2H;
    logic                       wr_line_en_Q3H;
    logic [DATA_ADRS_WIDTH-1:0] wr_line_address_Q3H;
    n2l_cache_pkg::t_cache_cl   wr_line_data_Q3H;
    logic data_init_done_unused;

    n2l_cache_pipe #(.DATA_SIDE (DATA_SIDE), .SET_ADRS_WIDTH (SET_ADRS_WIDTH), .WAY_WIDTH (WAY_WIDTH)) u_rv_cache_pipe (
        .clk                     (clk),
        .rst                     (rst),
        .pipe_lu_req_Q1H         (pipe_lu_req_Q1H),
        .pipe_early_lu_rsp_Q2H   (pipe_early_lu_rsp_Q2H),
        .pipe_lu_req_Q2H         (pipe_lu_req_Q2H),
        .pipe_lu_admit_Q2H       (pipe_lu_admit_Q2H),
        .pipe_lu_rsp_Q3H         (pipe_lu_rsp_Q3H),
        .pipe_tag_rsp_Q2H        (pipe_tag_rsp_Q2H),
        .pipe_hit_Q3H            (pipe_hit_Q3H),
        .pipe_miss_Q3H           (pipe_miss_Q3H),
        .pipe_rd_word_Q3H        (pipe_rd_word_Q3H),
        .pipe_rd_line_Q3H        (pipe_rd_line_Q3H),
        .pipe_tag_Q3H            (pipe_tag_Q3H),
        .pipe_lu_op_Q3H          (pipe_lu_op_Q3H),
        .pipe_probe_Q3H          (pipe_probe_Q3H),
        .cache2fm_req_Q3H        (cache2fm_req_Q3H),
        .rd_set_Q1H              (rd_set_Q1H),
        .pre_rd_data_set_rsp_Q2H (rd_data_set_rsp_Q2H),
        .wr_set_en_Q2H           (wr_set_en_Q2H),
        .wr_set_Q2H              (wr_set_Q2H),
        .wr_set_data_Q2H         (wr_set_data_Q2H),
        .rd_line_address_Q2H     (rd_line_address_Q2H),
        .rd_line_en_Q2H          (rd_line_en_Q2H),
        .pre_rd_line_Q3H         (rd_line_Q3H),
        .wr_line_en_Q3H          (wr_line_en_Q3H),
        .wr_line_address_Q3H     (wr_line_address_Q3H),
        .wr_line_data_Q3H        (wr_line_data_Q3H)
    );

    // Tag array: {tags, valid, modified, mru} of the set, swept to zero
    n2l_cache_array #(
        .WORD_WIDTH     (SET_WIDTH),
        .ADRS_WIDTH     (SET_ADRS_WIDTH),
        .CLEAR_ON_RESET (1'b1)
    ) u_rv_cache_array_tag (
        .clk        (clk),
        .rst        (rst),
        .clear      (clear),
        .wr_en      (wr_set_en_Q2H),
        .rd_en      (pipe_lu_req_Q1H.valid),
        .wr_address (wr_set_Q2H),
        .wr_data    (wr_set_data_Q2H),
        .rd_address (rd_set_Q1H),
        .q          (rd_data_set_rsp_Q2H),
        .init_done  (init_done)
    );

    // One line-wide array, sets x ways rows addressed by {set, selected_way}.
    // The selected tag determines the sole read address and actual RAM rden.
    n2l_cache_array #(
        .WORD_WIDTH(n2l_cache_pkg::CACHE_CL_WIDTH),
        .ADRS_WIDTH(DATA_ADRS_WIDTH),
        .CLEAR_ON_RESET(1'b0)
    ) u_rv_cache_array_data (
        .clk(clk), .rst(rst), .clear(1'b0),
        .wr_en(wr_line_en_Q3H),
        .wr_address(wr_line_address_Q3H),
        .wr_data(wr_line_data_Q3H),
        .rd_en(rd_line_en_Q2H),
        .rd_address(rd_line_address_Q2H),
        .q(rd_line_Q3H), .init_done(data_init_done_unused)
    );
endmodule
