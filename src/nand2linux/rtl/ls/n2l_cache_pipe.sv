// Cache lookup pipe (MAS_cache.md "Module mapping")
//----------------------------------------------------------
// Q1 presents an accepted tag read. Q2 compares tags, selects a hit or dirty
// refill victim and enables the sole line-wide data read. Q3 presents data,
// the TQ response and byte-merged write/refill. Q4 forwards the preceding write
// over same-edge OLD_DATA. Ordinary misses never activate the data read.
// Local Q1/Q2/Q3 map to CPU Q103/Q104/Q105 for ordinary requests.

`include "src/common/rtl/macros.vh"

module n2l_cache_pipe #(
    parameter bit DATA_SIDE = 1'b1,
    // Set index address[LSB_SET +: SET_ADRS_WIDTH]; the tag is every address
    // bit above it. Each side has its own geometry (n2l_cache_pkg "Geometry")
    parameter int SET_ADRS_WIDTH = DATA_SIDE ? n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH
                                             : n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    // log2 of the way count
    parameter int WAY_WIDTH      = DATA_SIDE ? n2l_cache_pkg::DCACHE_WAY_WIDTH
                                             : n2l_cache_pkg::ICACHE_WAY_WIDTH,
    // Derived from SET_ADRS_WIDTH and WAY_WIDTH for the array port widths;
    // never overridden
    parameter int TAG_WIDTH       = n2l_cache_pkg::CACHE_CL_ADRS_WIDTH - SET_ADRS_WIDTH,
    parameter int SET_WIDTH       = (2 ** WAY_WIDTH) * (TAG_WIDTH + 3),
    parameter int DATA_ADRS_WIDTH = SET_ADRS_WIDTH + WAY_WIDTH
) (
    input  logic                                 clk,
    input  logic                                 rst,
    // D side (#304): the Q2H core lookup is cancelled (an older access
    // starts a core hold in Q3H; n2l_dcache re-issues it). Applied at the
    // sinks only: no tag-array write, no TQ admission, no tag answer, and an
    // invalid Q3H. Tied low on the I side.
    input  logic                                 lu_kill_Q2H,
    // TQ interface
    input  n2l_cache_pkg::t_cache_lu_req          pipe_lu_req_Q1H,
    output n2l_cache_pkg::t_cache_early_lu_rsp    pipe_early_lu_rsp_Q2H,
    // The registered lookup in Q2H, and the TQ's admission of it (data
    // side: the entry and merge of a core lookup; tied off on the I side)
    output n2l_cache_pkg::t_cache_lu_req          pipe_lu_req_Q2H,
    input  n2l_cache_pkg::t_cache_lu_admit        pipe_lu_admit_Q2H,
    output n2l_cache_pkg::t_cache_lu_rsp          pipe_lu_rsp_Q3H,
    // The Q3H answer for the requester (the core's Q105H word)
    output n2l_cache_pkg::t_cache_tag_rsp pipe_tag_rsp_Q2H,
    output logic                                 pipe_hit_Q3H,
    output logic                                 pipe_miss_Q3H,
    output n2l_cache_pkg::t_cache_word            pipe_rd_word_Q3H,
    output n2l_cache_pkg::t_cache_cl              pipe_rd_line_Q3H,
    output n2l_cache_pkg::t_cache_req_tag         pipe_tag_Q3H,
    output n2l_cache_pkg::t_cache_lu_opcode       pipe_lu_op_Q3H,
    output logic                                 pipe_probe_Q3H,
    // Far-memory requests
    output n2l_cache_pkg::t_cache_fm_req          cache2fm_req_Q3H,
    // Tag array: one entry {tags, valid, modified, mru} per set
    output logic [SET_ADRS_WIDTH-1:0]            rd_set_Q1H,
    input  logic [SET_WIDTH-1:0]                 pre_rd_data_set_rsp_Q2H,
    output logic                                 wr_set_en_Q2H,
    output logic [SET_ADRS_WIDTH-1:0]            wr_set_Q2H,
    output logic [SET_WIDTH-1:0]                 wr_set_data_Q2H,
    // Selected synchronous line read, following the tag comparison
    output logic                                rd_line_en_Q2H,
    output logic [DATA_ADRS_WIDTH-1:0]          rd_line_address_Q2H,
    input  n2l_cache_pkg::t_cache_cl              pre_rd_line_Q3H,
    // Line write of the data array, addressed by {set, way}
    output logic                                 wr_line_en_Q3H,
    output logic [DATA_ADRS_WIDTH-1:0]           wr_line_address_Q3H,
    output n2l_cache_pkg::t_cache_cl              wr_line_data_Q3H
);

    //----------------------------------------------------------
    // Set-count dependent records
    //----------------------------------------------------------

    localparam int NUM_WAYS = 2 ** WAY_WIDTH;

    typedef logic [TAG_WIDTH-1:0]                t_tag;
    typedef logic [SET_ADRS_WIDTH-1:0]           t_set_address;
    typedef logic [NUM_WAYS-1:0]                 t_ways;
    typedef logic [NUM_WAYS-1:0][TAG_WIDTH-1:0]  t_way_tags;

    typedef struct packed {
        t_way_tags                  tags;
        t_ways valid;
        t_ways modified;
        t_ways mru;
    } t_set_rd_rsp;

    typedef struct packed {
        logic                       en;
        t_set_address               set;
        t_way_tags                  tags;
        t_ways valid;
        t_ways modified;
        t_ways mru;
    } t_set_wr_req;

    typedef struct packed {
        logic                     valid;
        logic [DATA_ADRS_WIDTH-1:0] data_array_address;
        n2l_cache_pkg::t_cache_cl data;
    } t_cl_wr_req;

    // The lookup pipe bus
    typedef struct packed {
        logic                                        lu_valid;
        n2l_cache_pkg::t_cache_offset                lu_offset;
        t_set_address                                lu_set;
        t_tag                                        lu_tag;
        n2l_cache_pkg::t_cache_lu_opcode             lu_op;
        n2l_cache_pkg::t_cache_tq_id                 lu_tq_id;
        logic                                        hit;
        logic                                        miss;
        logic                                        mb_hit_cancel;
        t_ways                  set_ways_valid;
        t_ways                  set_ways_modified;
        t_ways                  set_ways_mru;
        t_way_tags                                   set_ways_tags;
        t_ways                  set_ways_victim;
        t_ways                  set_ways_hit;
        logic [WAY_WIDTH-1:0]   set_ways_enc_hit;
        n2l_cache_pkg::t_cache_cl                    cl_data;
        n2l_cache_pkg::t_cache_word                  data;
        logic                                        fill_modified;
        logic                                        fill_rd;
        n2l_cache_pkg::t_cache_req_tag               tag;
        logic                                        dirty_evict;
        logic [DATA_ADRS_WIDTH-1:0]                  data_array_address;
        logic                                        rd_indication;
        logic [3:0]                                  byte_en;
        logic                                        sign_extend;
        logic                                        probe;
    } t_pipe_bus;

    // Address split: tag | set | offset
    localparam int MSB_SET = n2l_cache_pkg::CACHE_LSB_SET + SET_ADRS_WIDTH - 1;
    localparam int LSB_TAG = MSB_SET + 1;

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    t_pipe_bus                                     pre_cache_pipe_lu_Q2H;
    t_pipe_bus                                     pre_cache_pipe_lu_Q3H;
    t_pipe_bus                                     cache_pipe_lu_Q1H;
    t_pipe_bus                                     cache_pipe_lu_Q2H;
    t_pipe_bus                                     cache_pipe_lu_Q3H;
    t_set_rd_rsp                                   pre_rd_set_rsp_Q2H;
    t_set_rd_rsp                                   rd_data_set_rsp_Q2H;
    t_set_rd_rsp                                   hazard_rd_data_set_rsp_Q3H;
    t_set_wr_req                                   wr_data_set_Q2H;
    t_set_wr_req                                   wr_data_set_Q3H;
    t_cl_wr_req                                    wr_data_cl_Q3H;
    t_cl_wr_req                                    wr_data_cl_Q4H;

    t_ways                    way_tag_match_Q2H;
    logic [WAY_WIDTH-1:0]     way_tag_enc_match_Q2H;
    t_ways                    set_ways_mru_Q2H;
    t_ways                    set_ways_victim_Q2H;
    t_ways                    set_ways_modified_Q2H;
    t_ways                    set_ways_valid_Q2H;
    t_way_tags                                     set_ways_tags_Q2H;
    t_way_tags                                     og_set_ways_tags_Q2H;
    t_way_tags                                     og_set_ways_tags_Q3H;
    logic [WAY_WIDTH-1:0]     set_ways_enc_victim_Q2H;
    logic [WAY_WIDTH-1:0]     set_ways_enc_victim_Q3H;
    t_ways                    set_ways_lru_Q2H;
    t_ways                    set_ways_free_Q2H;
    t_ways                    first_free_way_Q2H;
    t_ways                    first_lru_way_Q2H;
    t_ways                    plru_victim_Q2H;
    t_ways                    plru_touched_Q2H;
    t_ways                    victim_and_modified_Q2H;
    logic                           dirty_evict_Q2H;
    logic                           any_free_way_Q2H;
    logic                           any_lru_way_Q2H;
    logic                           hazard_detected_Q2H;
    logic                           hit_Q2H;
    logic                           is_fill_Q2H;
    logic                           is_clean_Q2H;
    t_ways                          clean_way_Q2H;
    t_ways                          set_ways_dirty_Q2H;
    logic                           clean_more_Q2H;
    logic                           is_rd_Q2H;
    logic                           is_wr_Q2H;

    n2l_cache_pkg::t_cache_cl hit_line_Q3H;
    n2l_cache_pkg::t_cache_cl victim_line_Q3H;
    n2l_cache_pkg::t_cache_cl selected_line_Q3H;
    logic [n2l_cache_pkg::CACHE_NUM_WORDS_IN_CL-1:0][n2l_cache_pkg::CACHE_WORD_WIDTH-1:0] data_array_data_Q3H;
    n2l_cache_pkg::t_cache_word_offset             lu_word_offset_Q3H;
    logic                           wr_match_in_pipe_q1_Q3H;
    logic                           wr_match_in_pipe_q2_Q3H;

    //----------------------------------------------------------
    // Q1H: set lookup
    //----------------------------------------------------------

    assign rd_set_Q1H = pipe_lu_req_Q1H.address[MSB_SET:n2l_cache_pkg::CACHE_LSB_SET];
    assign rd_line_address_Q2H = cache_pipe_lu_Q2H.data_array_address;
    // One physical logical read port: selected hit or dirty victim only
    // (a fill's victim, or the first dirty way of a clean).
    // (a cancelled lookup reads nothing: the data RAM output stays the older
    // answer's, #304)
    assign rd_line_en_Q2H = !rst && pre_cache_pipe_lu_Q2H.lu_valid && !lu_kill_Q2H &&
                            ((is_fill_Q2H || is_clean_Q2H) ? dirty_evict_Q2H : hit_Q2H);

    always_comb begin
        cache_pipe_lu_Q1H = '0;
        cache_pipe_lu_Q1H.lu_valid      = pipe_lu_req_Q1H.valid;
        cache_pipe_lu_Q1H.tag           = pipe_lu_req_Q1H.tag;
        cache_pipe_lu_Q1H.lu_offset     = pipe_lu_req_Q1H.address[n2l_cache_pkg::CACHE_MSB_OFFSET:n2l_cache_pkg::CACHE_LSB_OFFSET];
        cache_pipe_lu_Q1H.lu_set        = pipe_lu_req_Q1H.address[MSB_SET:n2l_cache_pkg::CACHE_LSB_SET];
        cache_pipe_lu_Q1H.lu_tag        = pipe_lu_req_Q1H.address[n2l_cache_pkg::CACHE_MSB_TAG:LSB_TAG];
        cache_pipe_lu_Q1H.lu_op         = pipe_lu_req_Q1H.lu_op;
        cache_pipe_lu_Q1H.cl_data       = pipe_lu_req_Q1H.cl_data;
        cache_pipe_lu_Q1H.data          = pipe_lu_req_Q1H.data;
        cache_pipe_lu_Q1H.mb_hit_cancel = pipe_lu_req_Q1H.mb_hit_cancel;
        cache_pipe_lu_Q1H.lu_tq_id      = pipe_lu_req_Q1H.tq_id;
        cache_pipe_lu_Q1H.fill_modified = DATA_SIDE && pipe_lu_req_Q1H.wr_indication &&
                                          (pipe_lu_req_Q1H.lu_op == n2l_cache_pkg::CACHE_FILL_LU);
        cache_pipe_lu_Q1H.fill_rd       = pipe_lu_req_Q1H.rd_indication && (pipe_lu_req_Q1H.lu_op == n2l_cache_pkg::CACHE_FILL_LU);
        cache_pipe_lu_Q1H.rd_indication = pipe_lu_req_Q1H.rd_indication;
        cache_pipe_lu_Q1H.byte_en       = pipe_lu_req_Q1H.byte_en;
        cache_pipe_lu_Q1H.sign_extend   = pipe_lu_req_Q1H.sign_extend;
        cache_pipe_lu_Q1H.probe         = pipe_lu_req_Q1H.probe;
    end

    `N2A_DFF_RST(pre_cache_pipe_lu_Q2H, cache_pipe_lu_Q1H, clk, rst)

    //----------------------------------------------------------
    // Q2H: tag compare, victim, set update
    //----------------------------------------------------------

    // Same-set hazard: the Q3H set write has not landed for the Q2H read
    assign hazard_detected_Q2H = (pre_cache_pipe_lu_Q2H.lu_set == pre_cache_pipe_lu_Q3H.lu_set) &&
                                 pre_cache_pipe_lu_Q3H.lu_valid && pre_cache_pipe_lu_Q2H.lu_valid;
    assign hazard_rd_data_set_rsp_Q3H.valid    = wr_data_set_Q3H.valid;
    assign hazard_rd_data_set_rsp_Q3H.tags     = wr_data_set_Q3H.tags;
    assign hazard_rd_data_set_rsp_Q3H.modified = wr_data_set_Q3H.modified;
    assign hazard_rd_data_set_rsp_Q3H.mru      = wr_data_set_Q3H.mru;
    assign pre_rd_set_rsp_Q2H  = pre_rd_data_set_rsp_Q2H;
    assign rd_data_set_rsp_Q2H = hazard_detected_Q2H ? hazard_rd_data_set_rsp_Q3H : pre_rd_set_rsp_Q2H;

    // Tag compare per way
    always_comb begin
        for (int way = 0; way < NUM_WAYS; way++) begin
            way_tag_match_Q2H[way] = (rd_data_set_rsp_Q2H.tags[way] == pre_cache_pipe_lu_Q2H.lu_tag) &&
                                     rd_data_set_rsp_Q2H.valid[way] && pre_cache_pipe_lu_Q2H.lu_valid && !is_clean_Q2H;
        end
    end

    // Raw Q2H terms (the assembled bus below reads these, never the reverse)
    assign hit_Q2H     = |way_tag_match_Q2H;
    assign is_fill_Q2H = pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_FILL_LU;
    assign is_rd_Q2H   = pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_RD_LU;
    assign is_wr_Q2H   = pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_WR_LU;
    // A clean (D side, fence.i) names a set, never hits, and writes back its
    // first dirty way (none: nothing); clean_more tells the D sequencer that
    // another dirty way remains, so it looks the same set up again
    assign is_clean_Q2H = DATA_SIDE && pre_cache_pipe_lu_Q2H.lu_valid &&
                          (pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_CLEAN_LU);
    assign set_ways_dirty_Q2H = rd_data_set_rsp_Q2H.valid & rd_data_set_rsp_Q2H.modified;
    assign clean_way_Q2H      = set_ways_dirty_Q2H & (~set_ways_dirty_Q2H + 1'b1);
    assign clean_more_Q2H     = is_clean_Q2H && (|(set_ways_dirty_Q2H & ~clean_way_Q2H));

    // Victim for a fill: the first invalid way, else the replacement choice.
    // D side: the first way whose MRU bit is clear (the MRU bit flip). I side:
    // tree-PLRU. The record's mru field then holds NUM_WAYS-1 tree bits in heap
    // order: node n has children 2n+1 and 2n+2, the leaves after the last
    // node are the ways, a clear bit sends the victim search to the left
    // subtree and a set bit to the right. The field's top bit is unused (0).
    // Each elaborated level selects only among its own 2^level tree bits.
    // Its prefix has exactly level+1 bits, so there is no loop-carried index
    // into the complete record. The final prefix is the victim way.
    genvar plru_level;
    generate
    for (plru_level = 0; plru_level < WAY_WIDTH; plru_level++) begin : plru_victim
        logic [plru_level:0] prefix;
        if (plru_level == 0) begin : root
            assign prefix = rd_data_set_rsp_Q2H.mru[0];
        end else begin : branch
            logic [(1 << plru_level)-1:0] plru_level_bits;
            assign plru_level_bits = rd_data_set_rsp_Q2H.mru[(1 << plru_level)-1 +: (1 << plru_level)];
            assign prefix = {plru_victim[plru_level-1].prefix,
                             plru_level_bits[plru_victim[plru_level-1].prefix]};
        end
    end
    endgenerate
    always_comb begin
        plru_victim_Q2H = '0;
        plru_victim_Q2H[plru_victim[WAY_WIDTH-1].prefix] = 1'b1;
    end
    // An access (the hit way, else the fill victim) points every node on its
    // path away from itself
    always_comb begin : plru_touch
        logic [WAY_WIDTH-1:0] way, prefix, node;
        way = hit_Q2H ? way_tag_enc_match_Q2H : set_ways_enc_victim_Q2H;
        plru_touched_Q2H = rd_data_set_rsp_Q2H.mru;
        prefix = '0;
        for (int level = 0; level < WAY_WIDTH; level++) begin
            node   = WAY_WIDTH'((1 << level) - 1) + prefix;
            plru_touched_Q2H[node] = !way[WAY_WIDTH-1-level];
            prefix = (prefix << 1) | WAY_WIDTH'(way[WAY_WIDTH-1-level]);
        end
    end
    assign set_ways_lru_Q2H  = DATA_SIDE ? ~rd_data_set_rsp_Q2H.mru : plru_victim_Q2H;
    assign set_ways_free_Q2H = ~rd_data_set_rsp_Q2H.valid;
    always_comb begin
        first_free_way_Q2H = '0;
        for (int bit_index = 0; bit_index < NUM_WAYS; bit_index++)
            first_free_way_Q2H[bit_index] = set_ways_free_Q2H[bit_index] & (!(|first_free_way_Q2H));
    end
    always_comb begin
        first_lru_way_Q2H = '0;
        for (int bit_index = 0; bit_index < NUM_WAYS; bit_index++)
            first_lru_way_Q2H[bit_index] = set_ways_lru_Q2H[bit_index] & (!(|first_lru_way_Q2H));
    end

    always_comb begin : fill_victim_way
        set_ways_victim_Q2H = '0;
        any_free_way_Q2H    = |set_ways_free_Q2H;
        any_lru_way_Q2H     = |first_lru_way_Q2H;
        if (is_fill_Q2H)
            set_ways_victim_Q2H = any_free_way_Q2H ? first_free_way_Q2H :
                                  any_lru_way_Q2H  ? first_lru_way_Q2H  : '0;
        if (is_clean_Q2H)
            set_ways_victim_Q2H = clean_way_Q2H;
        // A modified victim is written back before the fill overwrites it
        // (or, for a clean, before the line is marked unmodified)
        victim_and_modified_Q2H = rd_data_set_rsp_Q2H.valid & rd_data_set_rsp_Q2H.modified & set_ways_victim_Q2H;
        dirty_evict_Q2H         = DATA_SIDE && (|victim_and_modified_Q2H);
    end

    // Set update: replacement state on a read or write hit, modified on a
    // write hit, tag/valid/replacement/modified on a fill; on the D side the
    // MRU bit flip when all are MRU, on the I side the tree-PLRU touch
    always_comb begin
        set_ways_valid_Q2H    = rd_data_set_rsp_Q2H.valid;
        set_ways_mru_Q2H      = rd_data_set_rsp_Q2H.mru;
        set_ways_modified_Q2H = rd_data_set_rsp_Q2H.modified;
        set_ways_tags_Q2H     = rd_data_set_rsp_Q2H.tags;
        og_set_ways_tags_Q2H  = rd_data_set_rsp_Q2H.tags;
        if (is_rd_Q2H && hit_Q2H)
            set_ways_mru_Q2H = DATA_SIDE ? (way_tag_match_Q2H | rd_data_set_rsp_Q2H.mru) : plru_touched_Q2H;
        if (DATA_SIDE && is_wr_Q2H && hit_Q2H) begin
            set_ways_mru_Q2H      = way_tag_match_Q2H | rd_data_set_rsp_Q2H.mru;
            set_ways_modified_Q2H = way_tag_match_Q2H | rd_data_set_rsp_Q2H.modified;
        end
        if (is_fill_Q2H) begin
            set_ways_mru_Q2H                          = DATA_SIDE ? (set_ways_victim_Q2H | rd_data_set_rsp_Q2H.mru)
                                                                  : plru_touched_Q2H;
            set_ways_valid_Q2H                        = set_ways_victim_Q2H | rd_data_set_rsp_Q2H.valid;
            set_ways_tags_Q2H[set_ways_enc_victim_Q2H] = pre_cache_pipe_lu_Q2H.lu_tag;
            if (pre_cache_pipe_lu_Q2H.fill_modified)
                set_ways_modified_Q2H = set_ways_victim_Q2H | rd_data_set_rsp_Q2H.modified;
            else
                set_ways_modified_Q2H = ~set_ways_victim_Q2H & rd_data_set_rsp_Q2H.modified;
        end
        // A clean keeps the line valid with its tag and replacement state
        // and only clears its modified bit (the line is written back in Q3H)
        if (is_clean_Q2H)
            set_ways_modified_Q2H = ~set_ways_victim_Q2H & rd_data_set_rsp_Q2H.modified;
        if (DATA_SIDE && (&set_ways_mru_Q2H))
            set_ways_mru_Q2H = hit_Q2H ? way_tag_match_Q2H : set_ways_victim_Q2H;
    end

    // The tag-array write of this lookup (a probe that misses changes nothing)
    always_comb begin : tag_array_update_assignment
        wr_data_set_Q2H.en       = pre_cache_pipe_lu_Q2H.lu_valid && !lu_kill_Q2H &&
                                   !(pre_cache_pipe_lu_Q2H.probe && !hit_Q2H);
        wr_data_set_Q2H.set      = pre_cache_pipe_lu_Q2H.lu_set;
        wr_data_set_Q2H.tags     = set_ways_tags_Q2H;
        wr_data_set_Q2H.valid    = set_ways_valid_Q2H;
        wr_data_set_Q2H.modified = set_ways_modified_Q2H;
        wr_data_set_Q2H.mru      = set_ways_mru_Q2H;
    end
    assign wr_set_en_Q2H   = wr_data_set_Q2H.en;
    assign wr_set_Q2H      = wr_data_set_Q2H.set;
    assign wr_set_data_Q2H = {wr_data_set_Q2H.tags, wr_data_set_Q2H.valid, wr_data_set_Q2H.modified, wr_data_set_Q2H.mru};

    // Forwarding source for the same-set hazard
    `N2A_DFF(wr_data_set_Q3H, wr_data_set_Q2H, clk)

    // Way encodings
    always_comb begin
        way_tag_enc_match_Q2H = '0;
        for (int way = 0; way < NUM_WAYS; way++)
            if (way_tag_match_Q2H[way]) way_tag_enc_match_Q2H = way[WAY_WIDTH-1:0];
    end
    always_comb begin
        set_ways_enc_victim_Q2H = '0;
        for (int way = 0; way < NUM_WAYS; way++)
            if (set_ways_victim_Q2H[way]) set_ways_enc_victim_Q2H = way[WAY_WIDTH-1:0];
    end

    // The registered lookup, as the TQ admits it (its flops only)
    always_comb begin
        pipe_lu_req_Q2H               = '0;
        pipe_lu_req_Q2H.valid         = pre_cache_pipe_lu_Q2H.lu_valid && !lu_kill_Q2H;
        pipe_lu_req_Q2H.lu_op         = pre_cache_pipe_lu_Q2H.lu_op;
        pipe_lu_req_Q2H.tq_id         = pre_cache_pipe_lu_Q2H.lu_tq_id;
        pipe_lu_req_Q2H.address       = {pre_cache_pipe_lu_Q2H.lu_tag, pre_cache_pipe_lu_Q2H.lu_set,
                                         pre_cache_pipe_lu_Q2H.lu_offset};
        pipe_lu_req_Q2H.data          = pre_cache_pipe_lu_Q2H.data;
        pipe_lu_req_Q2H.rd_indication = pre_cache_pipe_lu_Q2H.rd_indication;
        pipe_lu_req_Q2H.wr_indication = pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_WR_LU;
        pipe_lu_req_Q2H.tag           = pre_cache_pipe_lu_Q2H.tag;
        pipe_lu_req_Q2H.byte_en       = pre_cache_pipe_lu_Q2H.byte_en;
        pipe_lu_req_Q2H.sign_extend   = pre_cache_pipe_lu_Q2H.sign_extend;
        pipe_lu_req_Q2H.probe         = pre_cache_pipe_lu_Q2H.probe;
    end

    always_comb begin
        cache_pipe_lu_Q2H                    = pre_cache_pipe_lu_Q2H;
        // The data-side TQ admits a core lookup in Q2H: its entry and merge
        if (DATA_SIDE && pipe_lu_admit_Q2H.valid && (pre_cache_pipe_lu_Q2H.lu_op != n2l_cache_pkg::CACHE_FILL_LU)) begin
            cache_pipe_lu_Q2H.lu_tq_id       = pipe_lu_admit_Q2H.tq_id;
            cache_pipe_lu_Q2H.mb_hit_cancel  = pipe_lu_admit_Q2H.mb_hit_cancel;
        end
        cache_pipe_lu_Q2H.set_ways_valid     = set_ways_valid_Q2H;
        cache_pipe_lu_Q2H.set_ways_tags      = set_ways_tags_Q2H;
        cache_pipe_lu_Q2H.set_ways_mru       = set_ways_mru_Q2H;
        cache_pipe_lu_Q2H.set_ways_hit       = way_tag_match_Q2H;
        cache_pipe_lu_Q2H.set_ways_enc_hit   = way_tag_enc_match_Q2H;
        cache_pipe_lu_Q2H.set_ways_victim    = set_ways_victim_Q2H;
        cache_pipe_lu_Q2H.set_ways_modified  = set_ways_modified_Q2H;
        cache_pipe_lu_Q2H.hit                = hit_Q2H;
        cache_pipe_lu_Q2H.miss               = !hit_Q2H && pre_cache_pipe_lu_Q2H.lu_valid && !is_clean_Q2H;
        cache_pipe_lu_Q2H.data_array_address = (is_fill_Q2H || is_clean_Q2H)
                                               ? {pre_cache_pipe_lu_Q2H.lu_set, set_ways_enc_victim_Q2H}
                                               : {pre_cache_pipe_lu_Q2H.lu_set, way_tag_enc_match_Q2H};
        cache_pipe_lu_Q2H.dirty_evict        = dirty_evict_Q2H;
    end

    //----------------------------------------------------------
    // Q2H: the lines of the set with the pending-write forwarding
    //----------------------------------------------------------

    // The selected read at the Q2->Q3 edge sees OLD_DATA on collision.
    // Q4 is the write that landed at that edge, so forward its new line.
    always_comb begin
        selected_line_Q3H = pre_rd_line_Q3H;
        if (wr_data_cl_Q4H.valid &&
            wr_data_cl_Q4H.data_array_address == pre_cache_pipe_lu_Q3H.data_array_address)
            selected_line_Q3H = wr_data_cl_Q4H.data;
    end
    assign hit_line_Q3H = selected_line_Q3H;
    assign victim_line_Q3H = selected_line_Q3H;
    assign pipe_hit_Q3H = cache_pipe_lu_Q3H.lu_valid && cache_pipe_lu_Q3H.hit &&
                          (cache_pipe_lu_Q3H.lu_op != n2l_cache_pkg::CACHE_FILL_LU);
    assign pipe_miss_Q3H = cache_pipe_lu_Q3H.miss &&
                           (cache_pipe_lu_Q3H.lu_op != n2l_cache_pkg::CACHE_FILL_LU);
    assign pipe_rd_word_Q3H = n2l_cache_pkg::cache_word_of_line(hit_line_Q3H, lu_word_offset_Q3H);
    assign pipe_rd_line_Q3H = hit_line_Q3H;
    assign pipe_tag_Q3H = cache_pipe_lu_Q3H.tag;
    assign pipe_lu_op_Q3H = cache_pipe_lu_Q3H.lu_op;
    assign pipe_probe_Q3H = cache_pipe_lu_Q3H.probe;

    always_comb begin
        pipe_tag_rsp_Q2H.valid = cache_pipe_lu_Q2H.lu_valid && !lu_kill_Q2H;
        pipe_tag_rsp_Q2H.hit = cache_pipe_lu_Q2H.hit;
        pipe_tag_rsp_Q2H.tag = cache_pipe_lu_Q2H.tag;
        pipe_tag_rsp_Q2H.lu_op = cache_pipe_lu_Q2H.lu_op;
        pipe_tag_rsp_Q2H.probe = cache_pipe_lu_Q2H.probe;
        pipe_tag_rsp_Q2H.dirty_evict = cache_pipe_lu_Q2H.lu_valid && cache_pipe_lu_Q2H.dirty_evict;
        pipe_tag_rsp_Q2H.clean_more  = clean_more_Q2H;
    end

    // Early answer for the TQ's cancel/reissue path (a probe never fills)
    assign pipe_early_lu_rsp_Q2H.rd_miss       = cache_pipe_lu_Q2H.miss && !lu_kill_Q2H && (cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_RD_LU) &&
                                                 cache_pipe_lu_Q2H.lu_valid && !cache_pipe_lu_Q2H.probe;
    assign pipe_early_lu_rsp_Q2H.alloc_rd_fill = cache_pipe_lu_Q2H.fill_rd && cache_pipe_lu_Q2H.lu_valid;
    assign pipe_early_lu_rsp_Q2H.lu_tq_id      = cache_pipe_lu_Q2H.lu_tq_id;
    assign pipe_early_lu_rsp_Q2H.cl_address    = {cache_pipe_lu_Q2H.lu_tag, cache_pipe_lu_Q2H.lu_set};

    // A cancelled lookup enters Q3H invalid: no answer, fill request, data
    // write or forwarding source
    t_pipe_bus cache_pipe_lu_Q2H_to_Q3H;
    always_comb begin
        cache_pipe_lu_Q2H_to_Q3H = cache_pipe_lu_Q2H;
        if (lu_kill_Q2H) begin
            cache_pipe_lu_Q2H_to_Q3H.lu_valid = 1'b0;
            cache_pipe_lu_Q2H_to_Q3H.hit      = 1'b0;
            cache_pipe_lu_Q2H_to_Q3H.miss     = 1'b0;
        end
    end
    `N2A_DFF_RST(pre_cache_pipe_lu_Q3H, cache_pipe_lu_Q2H_to_Q3H, clk, rst)
    `N2A_DFF(og_set_ways_tags_Q3H, og_set_ways_tags_Q2H, clk)
    `N2A_DFF(set_ways_enc_victim_Q3H, set_ways_enc_victim_Q2H, clk)

    //----------------------------------------------------------
    // Q3H: response, far-memory requests, data-array write
    //----------------------------------------------------------

    always_comb begin
        cache_pipe_lu_Q3H = pre_cache_pipe_lu_Q3H;
    end

    // A clean answers nobody (the dcache counts its write-back)
    assign pipe_lu_rsp_Q3H.valid            = cache_pipe_lu_Q3H.lu_valid &&
                                              !(DATA_SIDE && (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_CLEAN_LU));
    assign pipe_lu_rsp_Q3H.lu_op            = cache_pipe_lu_Q3H.lu_op;
    assign pipe_lu_rsp_Q3H.lu_result        = (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) ? n2l_cache_pkg::CACHE_FILL :
                                              cache_pipe_lu_Q3H.hit                      ? n2l_cache_pkg::CACHE_HIT  :
                                              cache_pipe_lu_Q3H.miss                     ? n2l_cache_pkg::CACHE_MISS :
                                                                                           n2l_cache_pkg::CACHE_NO_RSP;
    assign pipe_lu_rsp_Q3H.tq_id            = cache_pipe_lu_Q3H.lu_tq_id;
    assign pipe_lu_rsp_Q3H.cl_data          = (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) ? cache_pipe_lu_Q3H.cl_data :
                                              ((cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_RD_LU) && cache_pipe_lu_Q3H.hit)
                                                                                         ? hit_line_Q3H : '0;
    assign pipe_lu_rsp_Q3H.address          = {cache_pipe_lu_Q3H.lu_tag, cache_pipe_lu_Q3H.lu_set, cache_pipe_lu_Q3H.lu_offset};
    assign pipe_lu_rsp_Q3H.tag              = cache_pipe_lu_Q3H.tag;
    assign pipe_lu_rsp_Q3H.rd_indication    = cache_pipe_lu_Q3H.rd_indication;
    assign pipe_lu_rsp_Q3H.byte_en          = cache_pipe_lu_Q3H.byte_en;
    assign pipe_lu_rsp_Q3H.sign_extend      = cache_pipe_lu_Q3H.sign_extend;
    assign pipe_lu_rsp_Q3H.probe            = cache_pipe_lu_Q3H.probe;
    assign pipe_lu_rsp_Q3H.mb_hit_cancel    = cache_pipe_lu_Q3H.mb_hit_cancel;

    // Two writes to one line in flight
    assign wr_match_in_pipe_q2_Q3H =
        ({cache_pipe_lu_Q3H.lu_tag, cache_pipe_lu_Q3H.lu_set} == {cache_pipe_lu_Q2H.lu_tag, cache_pipe_lu_Q2H.lu_set}) &&
        cache_pipe_lu_Q3H.lu_valid && cache_pipe_lu_Q2H.lu_valid &&
        (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_WR_LU) && (cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_WR_LU);
    assign wr_match_in_pipe_q1_Q3H =
        ({cache_pipe_lu_Q3H.lu_tag, cache_pipe_lu_Q3H.lu_set} == {cache_pipe_lu_Q1H.lu_tag, cache_pipe_lu_Q1H.lu_set}) &&
        cache_pipe_lu_Q3H.lu_valid && cache_pipe_lu_Q1H.lu_valid &&
        (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_WR_LU) && (cache_pipe_lu_Q1H.lu_op == n2l_cache_pkg::CACHE_WR_LU);
    assign pipe_lu_rsp_Q3H.wr_match_in_pipe = DATA_SIDE && (wr_match_in_pipe_q1_Q3H || wr_match_in_pipe_q2_Q3H);

    // Far memory: the dirty eviction of a fill's modified victim (its line
    // as read with the set, before the fill overwrites it) or of a clean's
    // modified way, else the fill request of a miss; a probe or a
    // merge-buffer hit requests nothing
    always_comb begin
        cache2fm_req_Q3H = '0;
        if (DATA_SIDE && cache_pipe_lu_Q3H.dirty_evict &&
            ((cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) ||
             (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_CLEAN_LU))) begin
            cache2fm_req_Q3H.valid   = cache_pipe_lu_Q3H.lu_valid;
            cache2fm_req_Q3H.address = {og_set_ways_tags_Q3H[set_ways_enc_victim_Q3H], cache_pipe_lu_Q3H.lu_set,
                                        {n2l_cache_pkg::CACHE_OFFSET_WIDTH{1'b0}}};
            cache2fm_req_Q3H.tq_id   = cache_pipe_lu_Q3H.lu_tq_id;
            cache2fm_req_Q3H.data    = victim_line_Q3H;
            cache2fm_req_Q3H.opcode  = n2l_cache_pkg::CACHE_DIRTY_EVICT_OP;
        end
        if (cache_pipe_lu_Q3H.miss && (cache_pipe_lu_Q3H.lu_op != n2l_cache_pkg::CACHE_FILL_LU) &&
            !cache_pipe_lu_Q3H.mb_hit_cancel && !cache_pipe_lu_Q3H.probe) begin
            cache2fm_req_Q3H.valid   = cache_pipe_lu_Q3H.lu_valid;
            cache2fm_req_Q3H.address = {cache_pipe_lu_Q3H.lu_tag, cache_pipe_lu_Q3H.lu_set, cache_pipe_lu_Q3H.lu_offset};
            cache2fm_req_Q3H.tq_id   = cache_pipe_lu_Q3H.lu_tq_id;
            cache2fm_req_Q3H.data    = '0;
            cache2fm_req_Q3H.opcode  = n2l_cache_pkg::CACHE_FILL_REQ_OP;
        end
    end

    // Data-array write: the byte lanes of a write hit merged into the hit
    // line, or the fill line
    assign lu_word_offset_Q3H = cache_pipe_lu_Q3H.lu_offset[n2l_cache_pkg::CACHE_MSB_WORD_OFFSET:n2l_cache_pkg::CACHE_LSB_WORD_OFFSET];
    always_comb begin
        data_array_data_Q3H = hit_line_Q3H;
        for (int b = 0; b < 4; b++) begin
            if (cache_pipe_lu_Q3H.byte_en[b])
                data_array_data_Q3H[lu_word_offset_Q3H][b*8 +: 8] = cache_pipe_lu_Q3H.data[b*8 +: 8];
        end
        wr_data_cl_Q3H                    = '0;
        wr_data_cl_Q3H.data               = (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU) ? cache_pipe_lu_Q3H.cl_data :
                                            (DATA_SIDE && (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_WR_LU) && cache_pipe_lu_Q3H.hit)
                                                                                       ? data_array_data_Q3H : '0;
        wr_data_cl_Q3H.data_array_address = cache_pipe_lu_Q3H.data_array_address;
        wr_data_cl_Q3H.valid              = (cache_pipe_lu_Q3H.lu_valid && DATA_SIDE &&
                                             (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_WR_LU) && cache_pipe_lu_Q3H.hit) ||
                                            (cache_pipe_lu_Q3H.lu_valid && (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU));
    end

    assign wr_line_en_Q3H      = wr_data_cl_Q3H.valid;
    assign wr_line_address_Q3H = wr_data_cl_Q3H.data_array_address;
    assign wr_line_data_Q3H    = wr_data_cl_Q3H.data;

    `N2A_DFF(wr_data_cl_Q4H, wr_data_cl_Q3H, clk)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    // Static geometry, per side. Both sides need at least two sets and two
    // ways (the MRU bit flip). The data side stays virtually indexable: one
    // way (sets x line bytes) spans at most one 4 KiB Sv32 page, so its set
    // index lies inside the page offset. The instruction side is physically
    // indexed (the fetch address is translated before the lookup) and has no
    // page rule. The derived widths are never overridden.
    `N2A_ASSERT_PARAM(g_cache_geometry,
        (SET_ADRS_WIDTH >= 1) && (WAY_WIDTH >= 1),
        "n2l_cache_pipe: a cache needs at least two sets and two ways")
    `N2A_ASSERT_PARAM(g_dcache_way_fits_page,
        !DATA_SIDE ||
        ((2 ** SET_ADRS_WIDTH) * n2l_cache_pkg::CACHE_NUM_BYTES_IN_CL <= n2l_cache_pkg::CACHE_WAY_BYTES_MAX),
        "n2l_cache_pipe: a D-cache way (sets x line bytes) must not exceed the 4 KiB page (CACHE_WAY_BYTES_MAX)")
    `N2A_ASSERT_PARAM(g_cache_derived_widths,
        (TAG_WIDTH == n2l_cache_pkg::CACHE_CL_ADRS_WIDTH - SET_ADRS_WIDTH) &&
        (SET_WIDTH == NUM_WAYS * (TAG_WIDTH + 3)) &&
        (DATA_ADRS_WIDTH == SET_ADRS_WIDTH + WAY_WIDTH),
        "n2l_cache_pipe: TAG_WIDTH, SET_WIDTH and DATA_ADRS_WIDTH derive from SET_ADRS_WIDTH and WAY_WIDTH")

    `N2A_ASSERT_ERROR_KNOWN(cache_pipe_lu_valid_known, clk, rst, pipe_lu_req_Q1H.valid)
    // The admission answers exactly the Q2H core lookup (data side) and is
    // never driven on the I side
    `N2A_ASSERT_ERROR(cache_pipe_admit_matches_lookup, clk, rst,
                 pipe_lu_admit_Q2H.valid |-> (DATA_SIDE && pre_cache_pipe_lu_Q2H.lu_valid &&
                                              (pre_cache_pipe_lu_Q2H.lu_op != n2l_cache_pkg::CACHE_FILL_LU)))
    `N2A_ASSERT_ERROR(cache_pipe_read_requires_selected_line, clk, rst,
        rd_line_en_Q2H |-> (hit_Q2H || ((is_fill_Q2H || is_clean_Q2H) && dirty_evict_Q2H)))
    // A clean is D-side only, never hits or misses, and changes only the
    // modified bit of its way: valid, tags and replacement state are kept
    // A cancel names a D-side core read or write lookup in Q2H
    `N2A_ASSERT_ERROR(cache_pipe_kill_core_lookup, clk, rst,
        lu_kill_Q2H |-> (DATA_SIDE && pre_cache_pipe_lu_Q2H.lu_valid &&
                         ((pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_RD_LU) ||
                          (pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_WR_LU))))
    `N2A_ASSERT_ERROR_NEVER(cache_pipe_i_side_clean, clk, rst,
        !DATA_SIDE && pre_cache_pipe_lu_Q2H.lu_valid && (pre_cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_CLEAN_LU))
    `N2A_ASSERT_ERROR(cache_pipe_clean_keeps_line, clk, rst,
        is_clean_Q2H |-> (!hit_Q2H && !cache_pipe_lu_Q2H.miss &&
                          (set_ways_valid_Q2H == rd_data_set_rsp_Q2H.valid) &&
                          (set_ways_tags_Q2H == rd_data_set_rsp_Q2H.tags) &&
                          (set_ways_mru_Q2H == rd_data_set_rsp_Q2H.mru) &&
                          ((set_ways_modified_Q2H & set_ways_victim_Q2H) == '0) &&
                          ((set_ways_modified_Q2H & ~set_ways_victim_Q2H) == (rd_data_set_rsp_Q2H.modified & ~set_ways_victim_Q2H))))
    // One way at most holds a line; a fill always finds a victim
    `N2A_ASSERT_ERROR(cache_pipe_hit_onehot0, clk, rst, $onehot0(way_tag_match_Q2H))
    `N2A_ASSERT_ERROR(cache_pipe_fill_has_victim, clk, rst,
                 (cache_pipe_lu_Q2H.lu_valid && (cache_pipe_lu_Q2H.lu_op == n2l_cache_pkg::CACHE_FILL_LU)) |->
                     $onehot(set_ways_victim_Q2H))
    // The D-side MRU vector never saturates after an update (the bit flip);
    // the I side keeps the unused top bit of its tree-PLRU field clear and
    // never marks a line modified
    `N2A_ASSERT_ERROR(cache_pipe_mru_not_saturated, clk, rst,
                 (DATA_SIDE && wr_data_set_Q2H.en) |-> !(&wr_data_set_Q2H.mru))
    `N2A_ASSERT_ERROR(cache_pipe_plru_top_bit_clear, clk, rst,
                 (!DATA_SIDE && wr_data_set_Q2H.en) |-> !wr_data_set_Q2H.mru[NUM_WAYS-1])
    `N2A_ASSERT_ERROR_NEVER(cache_pipe_i_side_modified, clk, rst,
                       !DATA_SIDE && wr_data_set_Q2H.en && (|wr_data_set_Q2H.modified))
    // A probe never asks far memory and never changes the set on a miss
    `N2A_ASSERT_ERROR_NEVER(cache_pipe_probe_requests_fill, clk, rst,
                       cache2fm_req_Q3H.valid && cache_pipe_lu_Q3H.probe &&
                       (cache2fm_req_Q3H.opcode == n2l_cache_pkg::CACHE_FILL_REQ_OP))
    // The I side never writes or evicts
    `N2A_ASSERT_ERROR_NEVER(cache_pipe_i_side_write, clk, rst,
                       !DATA_SIDE && pipe_lu_req_Q1H.valid && (pipe_lu_req_Q1H.lu_op == n2l_cache_pkg::CACHE_WR_LU))
    `N2A_ASSERT_ERROR_NEVER(cache_pipe_i_side_dirty_evict, clk, rst,
                       !DATA_SIDE && cache2fm_req_Q3H.valid && (cache2fm_req_Q3H.opcode == n2l_cache_pkg::CACHE_DIRTY_EVICT_OP))
    // A dirty eviction carries the victim's line and precedes the fill's
    // data-array write of the same cycle (the write lands at the edge); a
    // clean's write-back writes no data
    `N2A_ASSERT_ERROR(cache_pipe_evict_is_fill_cycle, clk, rst,
                 (cache2fm_req_Q3H.valid && (cache2fm_req_Q3H.opcode == n2l_cache_pkg::CACHE_DIRTY_EVICT_OP)) |->
                     ((wr_data_cl_Q3H.valid && (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_FILL_LU)) ||
                      (!wr_data_cl_Q3H.valid && (cache_pipe_lu_Q3H.lu_op == n2l_cache_pkg::CACHE_CLEAN_LU))))

endmodule
