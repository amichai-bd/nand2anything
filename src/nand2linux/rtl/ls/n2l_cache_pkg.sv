// Cache micro-architecture package (MAS_cache.md)
//----------------------------------------------------------
// One package serves both instruction and data sides: the address path is
// the 32-bit physical address (the tag covers everything above the set
// index), the set count, way count, and transaction-queue depth are
// parameters, and the I-only and D-only records are merged (the I-cache
// ignores the write-path fields). The requester tag is an opaque
// tag the adapters use, and a non-allocating `probe` lookup is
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
    parameter int CACHE_ADDRESS_WIDTH   = 32;                                        // the physical address width
    parameter int CACHE_OFFSET_WIDTH    = 4;                                         // log2(16 bytes)
    parameter int CACHE_CL_ADRS_WIDTH   = CACHE_ADDRESS_WIDTH - CACHE_OFFSET_WIDTH;  // the line address, address[31:4]
    // Each side has its own set count and way count: lookup-pipe parameters
    // (n2l_cache_pipe_wrap) that the board top selects per side through
    // n2l_soc. The defaults are the product geometry: D 256 sets x 4 ways x
    // 16 B = 16 KiB, I 512 sets x 8 ways x 16 B = 64 KiB. The tag width,
    // set-entry width and {set, way} data address derive from them inside
    // the pipe. Replacement: the MRU bit flip on the D side, tree-PLRU on
    // the I side.
    //  - D side: virtually indexable, so one way never spans more than one
    //    Sv32 page (sets x 16 B <= CACHE_WAY_BYTES_MAX, tag = address[31:12]
    //    at 256 sets); growth adds ways, never set-index bits.
    //  - I side: physically indexed and tagged (the fetch address is
    //    translated before the lookup), so it has no page rule.
    parameter int DCACHE_SET_ADRS_WIDTH = 8;
    parameter int DCACHE_WAY_WIDTH      = 2;
    parameter int ICACHE_SET_ADRS_WIDTH = 9;
    parameter int ICACHE_WAY_WIDTH      = 3;
    // The D-side page rule
    parameter int CACHE_WAY_BYTES_MAX   = 4096;

    // Address bit positions that do not depend on the set count
    parameter int CACHE_LSB_OFFSET      = 0;
    parameter int CACHE_MSB_OFFSET      = CACHE_OFFSET_WIDTH - 1;                     // 3
    parameter int CACHE_LSB_BYTE_OFFSET = 0;
    parameter int CACHE_MSB_BYTE_OFFSET = 1;
    parameter int CACHE_LSB_WORD_OFFSET = 2;
    parameter int CACHE_MSB_WORD_OFFSET = 3;
    parameter int CACHE_LSB_SET         = CACHE_OFFSET_WIDTH;                         // 4
    parameter int CACHE_MSB_TAG         = CACHE_ADDRESS_WIDTH - 1;                    // 31

    // Shared lookup records can name every D-side owner. I-side storage
    // remains four entries; widening the ID does not widen its queue depth.
    parameter int CACHE_NUM_TQ_ENTRY    = 4;  // instruction side
    parameter int DCACHE_NUM_TQ_ENTRY   = 8;  // four stores, demand, maintenance, two pipeline credits
    parameter int CACHE_TQ_ID_WIDTH     = $clog2(DCACHE_NUM_TQ_ENTRY);

    // Requester tag carried through a lookup: who asked
    parameter int CACHE_TAG_ID_WIDTH    = 3;
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_CORE     = 3'd0;  // the core's Q103H access
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_PTE      = 3'd1;  // the walker's PTE read
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_WARM     = 3'd2;  // an atomic's warm-up lookup
    // (3'd3 was the removed I-cache refill probe)
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_HOST     = 3'd4;  // a host-port read
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_DEMAND   = 3'd5;  // a demand fetch (I side)
    parameter logic [CACHE_TAG_ID_WIDTH-1:0] CACHE_REQ_PREFETCH = 3'd6;  // a next-line prefetch (I side)

    typedef logic [CACHE_CL_WIDTH-1:0]                        t_cache_cl;
    typedef logic [CACHE_TAG_ID_WIDTH-1:0]                    t_cache_req_tag;
    typedef logic [CACHE_CL_ADRS_WIDTH-1:0]                   t_cache_cl_address;
    typedef logic [CACHE_ADDRESS_WIDTH-1:0]                   t_cache_address;
    typedef logic [CACHE_TQ_ID_WIDTH-1:0]                     t_cache_tq_id;
    typedef logic [CACHE_WORD_WIDTH-1:0]                      t_cache_word;
    typedef logic [CACHE_MSB_OFFSET:0]                        t_cache_offset;
    typedef logic [CACHE_MSB_WORD_OFFSET:CACHE_LSB_WORD_OFFSET] t_cache_word_offset;
    typedef logic [CACHE_MSB_BYTE_OFFSET:CACHE_LSB_BYTE_OFFSET] t_cache_byte_offset;

    // Fixed product fetch storage. Verification retention-only compositions
    // change their isolated source, never the product partition at runtime.
    parameter int FETCH_RETAINED_LINES = 8;
    parameter int FETCH_SLOT_W = $clog2(FETCH_RETAINED_LINES);
    typedef logic [FETCH_SLOT_W-1:0] t_fetch_slot;
    typedef enum logic [2:0] {
        OWN_FREE = 3'd0, OWN_LOOKUP = 3'd1,
        OWN_WAIT_RAM = 3'd4, OWN_RAM = 3'd5, OWN_RESPONSE = 3'd6, OWN_INSTALL = 3'd7
    } t_fetch_owner_state;
    typedef struct packed {
        t_fetch_owner_state state;
        logic speculative;
        logic demand;
        logic ahead; // Additional hit-only lookup; original identity stays fixed.
        t_cache_cl_address line;
        t_cache_cl data;
    } t_fetch_owner;
    typedef struct packed {
        logic wanted;
        logic valid;
        logic transfer;
        t_cache_cl_address line;
        t_cache_cl data;
    } t_fetch_ahead;
    typedef enum logic [1:0] {INV_IDLE, INV_DRAIN, INV_CLEAR} t_fetch_inv_state;

    //----------------------------------------------------------
    // Enumerations (one shared copy)
    //----------------------------------------------------------

    typedef enum logic [2:0] {
        CACHE_S_IDLE          = 3'h0,
        CACHE_S_LU_CORE       = 3'h1,
        CACHE_S_MB_WAIT_FILL  = 3'h2,
        CACHE_S_MB_FILL_READY = 3'h3,
        CACHE_S_MB_INSTALL    = 3'h4,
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
        // D side only (fence.i): write back the first dirty way of the set
        // and keep it valid
        CACHE_CLEAN_LU = 2'b00,
        CACHE_RD_LU    = 2'b01,
        CACHE_WR_LU    = 2'b10,
        CACHE_FILL_LU  = 2'b11
    } t_cache_lu_opcode;

    // n2l_dcache's fence.i clean sequencer (wiki/src/nand2linux/platform/MAS.md
    // "D-cache clean"): drain older work, then sweep the sets until the last
    // clean has left Q3H
    typedef enum logic [1:0] {
        CACHE_CLEAN_IDLE   = 2'd0,
        CACHE_CLEAN_DRAIN  = 2'd1,
        CACHE_CLEAN_SWEEP  = 2'd2
    } t_cache_clean_state;

    // The MC's free write-buffer count (n2l_mem_ctrl wr_free; its width,
    // n2l_sdram_pkg::MC_WB_CNT_W, is checked in n2l_soc) as the D-cache's
    // fence.i clean reads it
    typedef logic [2:0] t_cache_wr_free;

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

    // The data-side TQ's Q2H admission of the pipe's registered core lookup:
    // the entry it allocated or joined, and whether it joined (merged into)
    // a waiting entry. Overrides the lookup's Q1H tq_id/mb_hit_cancel.
    typedef struct packed {
        logic         valid;
        t_cache_tq_id tq_id;
        logic         mb_hit_cancel;
    } t_cache_lu_admit;

    // Tag-stage classification, before the selected synchronous data read.
    // Admission uses registered lookup identity, never live request readiness.
    typedef struct packed {
        logic valid;
        logic hit;
        t_cache_req_tag tag;
        t_cache_lu_opcode lu_op;
        logic probe;
        logic dirty_evict; // a fill's or clean's modified victim is written back in Q3H
        logic clean_more;  // a clean leaves another dirty way in its set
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

    // The set-entry, array-write and lookup-pipe records carry the tag and
    // set index, so their widths follow the set count: n2l_cache_pipe owns
    // them for its SET_ADRS_WIDTH.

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
