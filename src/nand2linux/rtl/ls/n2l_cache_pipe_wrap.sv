// Cache lookup pipe with its arrays (MAS_cache.md "Module mapping")
//----------------------------------------------------------
// 1. The tag array. D side: one set per entry, {tags, valid, modified, mru}
//    of every way, cleared by a sweep after reset. I side: {tags, tree-PLRU}
//    per set in the array and the valid bits in flops, cleared in one cycle
//    by reset or `clear` (fence.i); the I side has no sweep.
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
    // D side: cancel the Q2H core lookup (n2l_cache_pipe lu_kill_Q2H)
    input  logic                              lu_kill_Q2H,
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
    localparam int NUM_SETS        = 2 ** SET_ADRS_WIDTH;
    localparam int NUM_WAYS        = 2 ** WAY_WIDTH;
    localparam int TAGS_WIDTH      = NUM_WAYS * TAG_WIDTH;
    // I-side array entry: {tags, tree-PLRU bits}; D side: the whole record
    localparam int TAG_RAM_WIDTH   = DATA_SIDE ? SET_WIDTH : TAGS_WIDTH + NUM_WAYS - 1;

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
    logic [TAG_RAM_WIDTH-1:0]   tag_ram_wr_data;
    logic [TAG_RAM_WIDTH-1:0]   tag_ram_q;

    n2l_cache_pipe #(.DATA_SIDE (DATA_SIDE), .SET_ADRS_WIDTH (SET_ADRS_WIDTH), .WAY_WIDTH (WAY_WIDTH)) u_rv_cache_pipe (
        .clk                     (clk),
        .rst                     (rst),
        .lu_kill_Q2H             (lu_kill_Q2H),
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

    // The set record seen by the pipe is {tags, valid, modified, mru}. The D
    // side keeps it whole in the array. The I side splits it: tags and the
    // tree-PLRU bits (mru[NUM_WAYS-2:0]) in the array, valid in flops,
    // modified always zero.
    generate
        if (DATA_SIDE) begin : g_d_set_store
            assign tag_ram_wr_data     = wr_set_data_Q2H;
            assign rd_data_set_rsp_Q2H = tag_ram_q;
        end else begin : g_i_set_store
            logic [NUM_WAYS-1:0]       valid_rows [0:NUM_SETS-1];
            logic [SET_ADRS_WIDTH-1:0] rd_set_Q2H;
            logic [NUM_WAYS-1:0]       valid_Q2H;
            logic                      valid_reset;
            // Reset and fence.i invalidate every line in one cycle; the
            // invalidation is issued only while no lookup is in flight
            assign valid_reset = rst || clear;
            // (a separately declared genvar, as everywhere else in the
            // product RTL: the Quartus flow builds this source unmodified)
            genvar valid_set;
            for (valid_set = 0; valid_set < NUM_SETS; valid_set++) begin : g_valid
                logic [NUM_WAYS-1:0] valid_Q1H;
                logic                write_set;
                assign write_set = wr_set_en_Q2H && (wr_set_Q2H == SET_ADRS_WIDTH'(valid_set));
                `N2A_DFF_RST_EN(valid_Q1H, wr_set_data_Q2H[3*NUM_WAYS-1:2*NUM_WAYS], clk, write_set, valid_reset, '0)
                assign valid_rows[valid_set] = valid_Q1H;
            end
            // The array answers the Q1 read in Q2; the flops answer the same
            // set in Q2 (a write that lands at that edge is already visible,
            // which equals the pipe's Q3 forwarding of that write)
            `N2A_DFF_EN(rd_set_Q2H, rd_set_Q1H, clk, pipe_lu_req_Q1H.valid)
            assign valid_Q2H           = valid_rows[rd_set_Q2H];
            assign tag_ram_wr_data     = {wr_set_data_Q2H[SET_WIDTH-1 -: TAGS_WIDTH], wr_set_data_Q2H[NUM_WAYS-2:0]};
            // The split store drops the I side's modified bits and the unused
            // top bit of its tree-PLRU field: both are always zero
            `N2A_ASSERT_ERROR_NEVER(i_set_store_drops_only_zero_bits, clk, rst,
                wr_set_en_Q2H && (|wr_set_data_Q2H[2*NUM_WAYS-1:NUM_WAYS-1]))
            assign rd_data_set_rsp_Q2H = {tag_ram_q[TAG_RAM_WIDTH-1 -: TAGS_WIDTH], valid_Q2H,
                                          {NUM_WAYS{1'b0}}, 1'b0, tag_ram_q[NUM_WAYS-2:0]};
        end
    endgenerate

    // Tag array: the side's set entry. The D-side array is swept to zero after
    // reset; the I-side array needs no sweep (its valid bits are flops)
    n2l_cache_array #(
        .WORD_WIDTH     (TAG_RAM_WIDTH),
        .ADRS_WIDTH     (SET_ADRS_WIDTH),
        .CLEAR_ON_RESET (DATA_SIDE)
    ) u_rv_cache_array_tag (
        .clk        (clk),
        .rst        (rst),
        .clear      (DATA_SIDE ? clear : 1'b0),
        .wr_en      (wr_set_en_Q2H),
        .rd_en      (pipe_lu_req_Q1H.valid),
        .wr_address (wr_set_Q2H),
        .wr_data    (tag_ram_wr_data),
        .rd_address (rd_set_Q1H),
        .q          (tag_ram_q),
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
