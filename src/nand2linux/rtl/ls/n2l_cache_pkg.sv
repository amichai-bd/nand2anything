// Cache micro-architecture package (issue #50, MAS_cache.md "MAFIA Adaptation Plan")
//----------------------------------------------------------
// Adapted from the MAFIA big-core caches (src/rtl/mafia/i_cache/
// mafia_i_cache_pkg.sv and src/rtl/mafia/d_cache/mafia_d_cache_pkg.sv,
// FPGA-MAFIA/fpga_mafia revision 0939fe75, MIT; src/rtl/mafia/PROVENANCE.md).
// One package serves both sides: the address path is widened from MAFIA's
// 20 bits to the 32-bit physical address (the tag covers everything above
// the set index), the set count, way count, and transaction-queue depth are
// parameters, and the I-only and D-only records are merged (the I-cache
// ignores the write-path fields). The `reg_id` of MAFIA becomes an opaque
// requester tag the adapters use, and a non-allocating `probe` lookup is
// added (the I-cache refill and host reads look through the D-cache).
//----------------------------------------------------------

package n2l_cache_pkg;

    //----------------------------------------------------------
    // Geometry
    //----------------------------------------------------------

    parameter int CACHE_WORD_WIDTH      = 32;
    parameter int CACHE_NUM_WORDS_IN_CL = 4;
    parameter int CACHE_NUM_BYTES_IN_CL = 16;
    parameter int CACHE_CL_WIDTH        = CACHE_WORD_WIDTH * CACHE_NUM_WORDS_IN_CL;   // 128
    parameter int CACHE_ADDRESS_WIDTH   = 32;                                        // the physical address (MAFIA: 20)
    parameter int CACHE_OFFSET_WIDTH    = 4;                                         // log2(16 bytes)
    // Sets per side: 64 sets x 4 ways x 16 B = 4 KiB (the issue's default);
    // MAFIA's 8 (256 sets, 16 KiB) stays selectable
    parameter int CACHE_SET_ADRS_WIDTH  = 6;
    parameter int CACHE_WAY_WIDTH       = 2;
    parameter int CACHE_NUM_WAYS        = 2 ** CACHE_WAY_WIDTH;                       // 4, MRU replacement
    parameter int CACHE_TAG_WIDTH       = CACHE_ADDRESS_WIDTH - CACHE_OFFSET_WIDTH - CACHE_SET_ADRS_WIDTH; // 22
    parameter int CACHE_CL_ADRS_WIDTH   = CACHE_TAG_WIDTH + CACHE_SET_ADRS_WIDTH;    // the line address, address[31:4]
    parameter int CACHE_NUM_SET         = 2 ** CACHE_SET_ADRS_WIDTH;
    parameter int CACHE_WAY_ENTRY_SIZE  = CACHE_TAG_WIDTH + 3;                        // {tag, valid, modified, mru}
    parameter int CACHE_SET_WIDTH       = CACHE_WAY_ENTRY_SIZE * CACHE_NUM_WAYS;
    parameter int CACHE_DATA_ADRS_WIDTH = CACHE_SET_ADRS_WIDTH + CACHE_WAY_WIDTH;     // {set, way}

    // Address bit positions
    parameter int CACHE_LSB_OFFSET      = 0;
    parameter int CACHE_MSB_OFFSET      = CACHE_OFFSET_WIDTH - 1;                     // 3
    parameter int CACHE_LSB_BYTE_OFFSET = 0;
    parameter int CACHE_MSB_BYTE_OFFSET = 1;
    parameter int CACHE_LSB_WORD_OFFSET = 2;
    parameter int CACHE_MSB_WORD_OFFSET = 3;
    parameter int CACHE_LSB_SET         = CACHE_OFFSET_WIDTH;                         // 4
    parameter int CACHE_MSB_SET         = CACHE_LSB_SET + CACHE_SET_ADRS_WIDTH - 1;   // 9
    parameter int CACHE_LSB_TAG         = CACHE_MSB_SET + 1;                          // 10
    parameter int CACHE_MSB_TAG         = CACHE_ADDRESS_WIDTH - 1;                    // 31

    // Transaction queue: the blocking data-side adapter admits one core
    // request plus its fill lookup, the fetch-side adapter one demand lookup
    // plus one next-line prefetch; MAFIA's tq_full needs one spare entry
    parameter int CACHE_TQ_ID_WIDTH     = 2;
    parameter int CACHE_NUM_TQ_ENTRY    = 2 ** CACHE_TQ_ID_WIDTH;                     // 4 (MAFIA: 8)

    // Requester tag carried through a lookup (MAFIA's reg_id): who asked
    parameter int CACHE_TAG_ID_WIDTH    = 3;
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_CORE     = 3'd0;  // the core's Q103H access
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_PTE      = 3'd1;  // the walker's PTE read
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_WARM     = 3'd2;  // an atomic's warm-up lookup
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_IPROBE   = 3'd3;  // the I-cache refill probe
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_HOST     = 3'd4;  // a host-port read
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_DEMAND   = 3'd5;  // a demand fetch (I side)
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_PREFETCH = 3'd6;  // a next-line prefetch (I side)

    typedef logic [CACHE_CL_WIDTH-1:0]                        t_cache_cl;
    typedef logic [CACHE_TAG_ID_WIDTH-1:0]                    t_cache_req_tag;
    typedef logic [CACHE_CL_ADRS_WIDTH-1:0]                   t_cache_cl_address;
    typedef logic [CACHE_TAG_WIDTH-1:0]                       t_cache_tag;
    typedef logic [CACHE_SET_ADRS_WIDTH-1:0]                  t_cache_set_address;
    typedef logic [CACHE_SET_WIDTH-1:0]                       t_cache_set_data;
    typedef logic [CACHE_ADDRESS_WIDTH-1:0]                   t_cache_address;
    typedef logic [CACHE_TQ_ID_WIDTH-1:0]                     t_cache_tq_id;
    typedef logic [CACHE_WORD_WIDTH-1:0]                      t_cache_word;
    typedef logic [CACHE_MSB_OFFSET:0]                        t_cache_offset;
    typedef logic [CACHE_MSB_WORD_OFFSET:CACHE_LSB_WORD_OFFSET] t_cache_word_offset;
    typedef logic [CACHE_MSB_BYTE_OFFSET:CACHE_LSB_BYTE_OFFSET] t_cache_byte_offset;
    typedef logic [CACHE_NUM_WAYS-1:0]                        t_cache_ways;
    typedef logic [CACHE_NUM_WAYS-1:0][CACHE_TAG_WIDTH-1:0]   t_cache_way_tags;
    typedef logic [CACHE_NUM_WAYS-1:0][CACHE_CL_WIDTH-1:0]    t_cache_way_lines;

    //----------------------------------------------------------
    // Enumerations (MAFIA's, one copy)
    //----------------------------------------------------------

    typedef enum logic [2:0] {
        CACHE_S_IDLE          = 3'h0,
        CACHE_S_LU_CORE       = 3'h1,
        CACHE_S_MB_WAIT_FILL  = 3'h2,
        CACHE_S_MB_FILL_READY = 3'h3,
        CACHE_S_ERROR         = 3'h7
    } t_cache_tq_state;

    typedef enum logic {
        CACHE_RD_OP = 1'b0,
        CACHE_WR_OP = 1'b1
    } t_cache_opcode;

    typedef enum logic [1:0] {
        CACHE_NO_RSP = 2'b00,
        CACHE_HIT    = 2'b01,
        CACHE_FILL   = 2'b10,
        CACHE_MISS   = 2'b11
    } t_cache_lu_result;

    typedef enum logic [1:0] {
        CACHE_NO_LU   = 2'b00,
        CACHE_RD_LU   = 2'b01,
        CACHE_WR_LU   = 2'b10,
        CACHE_FILL_LU = 2'b11
    } t_cache_lu_opcode;

    typedef enum logic [1:0] {
        CACHE_NO_FM_REQ      = 2'b00,
        CACHE_DIRTY_EVICT_OP = 2'b01,
        CACHE_FILL_REQ_OP    = 2'b11
    } t_cache_fm_req_op;

    //----------------------------------------------------------
    // Records
    //----------------------------------------------------------

    // Cache -> far memory: a line fill request or a dirty eviction (with data)
    typedef struct packed {
        logic             valid;
        t_cache_tq_id     tq_id;
        t_cache_address   address;
        t_cache_cl        data;
        t_cache_fm_req_op opcode;
    } t_cache_fm_req;

    // Far memory -> cache: the filled line, matched by line address
    typedef struct packed {
        logic           valid;
        t_cache_address address;
        t_cache_cl      data;
    } t_cache_fm_rd_rsp;

    // Requester -> cache. `probe`: look up without allocating on a miss (the
    // I-cache refill and host reads through the D-cache)
    typedef struct packed {
        logic           valid;
        t_cache_req_tag tag;
        t_cache_opcode  opcode;
        t_cache_address address;
        t_cache_word    data;
        logic [3:0]     byte_en;
        logic           sign_extend;
        logic           probe;
    } t_cache_req;

    // Cache -> requester read response (the word and the whole line)
    typedef struct packed {
        logic           valid;
        t_cache_address address;
        t_cache_word    data;
        t_cache_cl      cl_data;
        t_cache_req_tag tag;
        logic           probe_miss;   // a probe found nothing (no fill started)
    } t_cache_rd_rsp;

    typedef struct packed {
        logic             valid;
        t_cache_lu_opcode lu_op;
        t_cache_tq_id     tq_id;
        t_cache_address   address;
        t_cache_cl        cl_data;      // fill data
        t_cache_word      data;         // core write data
        logic             mb_hit_cancel;
        logic             rd_indication;
        logic             wr_indication;
        t_cache_req_tag   tag;
        logic [3:0]       byte_en;
        logic             sign_extend;
        logic             probe;
    } t_cache_lu_req;

    // Tag-stage classification, before the selected synchronous data read.
    // Admission uses registered lookup identity, never live request readiness.
    typedef struct packed {
        logic valid;
        logic hit;
        t_cache_req_tag tag;
        t_cache_lu_opcode lu_op;
        logic probe;
    } t_cache_tag_rsp;


    typedef struct packed {
        logic             valid;
        t_cache_lu_result lu_result;
        t_cache_lu_opcode lu_op;
        t_cache_tq_id     tq_id;
        t_cache_cl        cl_data;
        t_cache_req_tag   tag;
        t_cache_address   address;
        logic             rd_indication;
        logic             wr_match_in_pipe;
        logic [3:0]       byte_en;
        logic             sign_extend;
        logic             probe;
        logic             mb_hit_cancel;   // the lookup merged into a waiting entry
    } t_cache_lu_rsp;

    typedef struct packed {
        t_cache_set_address set;
    } t_cache_set_rd_req;

    typedef struct packed {
        t_cache_way_tags tags;
        t_cache_ways     valid;
        t_cache_ways     modified;
        t_cache_ways     mru;
    } t_cache_set_rd_rsp;

    typedef struct packed {
        logic               en;
        t_cache_set_address set;
        t_cache_way_tags    tags;
        t_cache_ways        valid;
        t_cache_ways        modified;
        t_cache_ways        mru;
    } t_cache_set_wr_req;

    typedef struct packed {
        logic                             valid;
        logic [CACHE_DATA_ADRS_WIDTH-1:0] data_array_address;
        t_cache_cl                        data;
    } t_cache_cl_wr_req;

    // The lookup pipe bus (MAFIA's t_*_pipe_bus)
    typedef struct packed {
        logic                             lu_valid;
        t_cache_offset                    lu_offset;
        t_cache_set_address               lu_set;
        t_cache_tag                       lu_tag;
        t_cache_lu_opcode                 lu_op;
        t_cache_tq_id                     lu_tq_id;
        logic                             hit;
        logic                             miss;
        logic                             mb_hit_cancel;
        t_cache_ways                      set_ways_valid;
        t_cache_ways                      set_ways_modified;
        t_cache_ways                      set_ways_mru;
        t_cache_way_tags                  set_ways_tags;
        t_cache_ways                      set_ways_victim;
        t_cache_ways                      set_ways_hit;
        logic [CACHE_WAY_WIDTH-1:0]       set_ways_enc_hit;
        t_cache_cl                        cl_data;
        t_cache_word                      data;
        logic                             fill_modified;
        logic                             fill_rd;
        t_cache_req_tag                   tag;
        logic                             dirty_evict;
        logic [CACHE_DATA_ADRS_WIDTH-1:0] data_array_address;
        logic                             rd_indication;
        logic [3:0]                       byte_en;
        logic                             sign_extend;
        logic                             probe;
    } t_cache_pipe_bus;

    // The early (Q2H) lookup answer the TQ uses for the cancel/reissue path
    typedef struct packed {
        logic              rd_miss;
        logic              alloc_rd_fill;
        t_cache_tq_id      lu_tq_id;
        t_cache_cl_address cl_address;
    } t_cache_early_lu_rsp;

    // One TQ entry of the data side (the merge buffer holds the write bytes
    // of a write-allocate until the fill merges them)
    typedef struct packed {
        t_cache_tq_state                   state;
        logic [CACHE_NUM_BYTES_IN_CL-1:0]  merge_buffer_e_modified;
        t_cache_cl                         merge_buffer_data;
        t_cache_cl_address                 cl_address;
        t_cache_word_offset                cl_word_offset;
        t_cache_byte_offset                cl_byte_offset;
        logic                              rd_indication;
        logic                              wr_indication;
        t_cache_req_tag                    tag;
        logic [3:0]                        byte_en;
        logic                              sign_extend;
        logic                              probe;
    } t_cache_tq_entry;

    //----------------------------------------------------------
    // Helpers
    //----------------------------------------------------------

    function automatic t_cache_cl_address cache_cl_address(input t_cache_address address);
        return address[CACHE_MSB_TAG:CACHE_LSB_SET];
    endfunction

    function automatic t_cache_word cache_word_of_line(input t_cache_cl line, input t_cache_word_offset word);
        return line[word*CACHE_WORD_WIDTH +: CACHE_WORD_WIDTH];
    endfunction

endpackage
