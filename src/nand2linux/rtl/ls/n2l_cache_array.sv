`include "src/common/rtl/macros.vh"
// Cache tag/data array (issue #50, adapted from src/rtl/mafia/memory/mafia_array.sv)
//----------------------------------------------------------
// 1. One synchronous read port and one write port: the common same-clock
//    enabled simple-dual-port contract (n2a_sdp_ram_enabled, read-first on a same-edge
//    collision); the source list selects its portable or Intel backend.
// 2. CLEAR_ON_RESET arrays (the tag arrays) sweep every entry to zero after
//    reset and hold init_done low meanwhile; `clear` restarts the sweep (the
//    I-cache invalidation of fence.i).
// 3. Data arrays do not reset; rd_en activates only an initialized valid line.
//----------------------------------------------------------
// Changes against MAFIA: the `clear` input and the assertion names.
// The block has no pipeline stage of its own (BKM-RTL.md local _Q1H form).
//----------------------------------------------------------


module n2l_cache_array #(
    parameter int WORD_WIDTH     = 32,
    parameter int ADRS_WIDTH     = 8,
    parameter bit CLEAR_ON_RESET = 1'b0
) (
    input  logic                  clk,
    input  logic                  rst,
    // Restart the clearing sweep (tag arrays only; ignored without CLEAR_ON_RESET)
    input  logic                  clear,
    input  logic                  wr_en,
    input  logic                  rd_en,
    input  logic [ADRS_WIDTH-1:0] wr_address,
    input  logic [WORD_WIDTH-1:0] wr_data,
    input  logic [ADRS_WIDTH-1:0] rd_address,
    output logic [WORD_WIDTH-1:0] q,
    output logic                  init_done
);
    localparam int DEPTH = 2 ** ADRS_WIDTH;

    logic                  clearing_Q1H;
    logic                  next_clearing_Q1H;
    logic [ADRS_WIDTH-1:0] clear_index_Q1H;
    logic [ADRS_WIDTH-1:0] next_clear_index_Q1H;
    logic                  mem_wr_en;
    logic [ADRS_WIDTH-1:0] mem_wr_address;
    logic [WORD_WIDTH-1:0] mem_wr_data;

    assign init_done = !rst && !clearing_Q1H;
    // The sweep walks every entry once; a clear restarts it from entry 0
    assign next_clear_index_Q1H = (clear && CLEAR_ON_RESET) ? '0 :
                                  clearing_Q1H              ? clear_index_Q1H + 1'b1 :
                                                              clear_index_Q1H;
    assign next_clearing_Q1H = (clear && CLEAR_ON_RESET) ||
                               (clearing_Q1H && (clear_index_Q1H != ADRS_WIDTH'(DEPTH - 1)));

    `N2A_DFF_RST(clear_index_Q1H, next_clear_index_Q1H, clk, rst)
    `N2A_DFF_RST_VAL(clearing_Q1H, next_clearing_Q1H, clk, rst, CLEAR_ON_RESET)

    // One synchronous read and one write port on the common simple-dual-port
    // contract. The clearing sweep owns the write port while it runs; nothing
    // is written in reset. A same-edge read of the written entry returns the
    // old data (read-first), which the contract guarantees in both backends.
    assign mem_wr_en      = !rst && (clearing_Q1H || wr_en);
    assign mem_wr_address = clearing_Q1H ? clear_index_Q1H : wr_address;
    assign mem_wr_data    = clearing_Q1H ? '0 : wr_data;
    n2a_sdp_ram_enabled #(.DATA_WIDTH(WORD_WIDTH), .DEPTH(DEPTH)) u_ram (
        .clk_i(clk),
        .read_enable_i(rd_en && init_done && !clear),
        .write_enable_i(mem_wr_en),
        .write_address_i(mem_wr_address),
        .write_data_i(mem_wr_data),
        .read_address_i(rd_address),
        .read_data_o(q)
    );

    `N2A_ASSERT_ERROR(cache_array_geometry, clk, rst, (WORD_WIDTH > 0) && (ADRS_WIDTH > 0) && (ADRS_WIDTH < 31))
    `N2A_ASSERT_ERROR_KNOWN(cache_array_write_control, clk, rst, {wr_en, clearing_Q1H, clear})
    // A write during the sweep would be lost: the owner waits for init_done
    `N2A_ASSERT_ERROR_NEVER(cache_array_write_while_clearing, clk, rst, wr_en && clearing_Q1H)
endmodule
