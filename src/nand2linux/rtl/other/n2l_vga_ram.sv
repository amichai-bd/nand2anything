`include "src/common/rtl/macros.vh"
// VGA dual-clock byte-lane RAM (issue #74, adapted from
// src/rtl/rv_cpu/rv_vga_subsystem/rv_vga_text_ram.sv and the MAX 10 lane
// realization recorded in cfg/cached/provenance/vga/PROVENANCE.md)
//----------------------------------------------------------
// 1. 4096 bytes as four 1024 x 8 lanes: the bus side writes any lane subset
//    of one word and reads one word per cycle on clk; the scan-out side reads
//    one byte per cycle on pix_clk.
// 2. Explicit replication through the common memory contracts: each lane is
//    one n2a_sync_ram_held (bus port: masked write plus enabled, held read on
//    clk) and one n2a_sdp_ram_dc replica written identically on clk and read
//    on pix_clk. The source list selects the portable or Intel backend; no
//    vendor primitive or MIF appears here and software initializes the
//    contents.
// 3. The bus read register advances only under rd_en, which the owner
//    derives from ready_Q103H so the Q104H word holds while the core stalls.
// 4. Same-address read-during-write on the bus port returns the old byte;
//    a cross-domain same-byte collision on a pixel replica yields unspecified
//    pixel data for that read only (common collision-undefined class).
// 5. rst qualifies the assertions only: storage writes, enabled reads and the
//    held word behave identically with rst high or low; no storage is reset
//    or initialized here.
//----------------------------------------------------------


module n2l_vga_ram
(
    input  logic                                  clk,
    input  logic                                  rst,
    input  logic                                  wr_en,
    input  logic [n2l_pkg::N2L_VGA_WORD_IDX_W-1:0] word_idx,
    input  logic [3:0]                            lane_wr_en,
    input  logic [n2l_pkg::RV_XLEN-1:0]            wr_word,
    input  logic                                  rd_en,
    output logic [n2l_pkg::RV_XLEN-1:0]            rd_word,

    input  logic                                  pix_clk,
    input  logic [n2l_pkg::N2L_VGA_BYTE_IDX_W-1:0] pix_byte_addr,
    output logic [7:0]                            pix_byte
);

    localparam int DEPTH = n2l_pkg::N2L_VGA_TEXT_SIZE_WORDS;
    localparam int WORD_LSB = 2;

    // Per lane: one held bus-port RAM and one independent-clock pixel replica,
    // both written by the same masked lane write. Explicit replication keeps
    // the bus read-first/hold contract on the bus copy and confines the
    // unspecified cross-clock collision to the pixel copy.
    logic [n2l_pkg::RV_XLEN-1:0] pix_word;
    logic [1:0] pix_lane_Q1H;
    logic [n2l_pkg::N2L_VGA_WORD_IDX_W-1:0] pix_word_idx;

    assign pix_word_idx = pix_byte_addr[n2l_pkg::N2L_VGA_BYTE_IDX_W-1:WORD_LSB];

    genvar lane_index;
    generate
        for (lane_index = 0; lane_index < 4; lane_index = lane_index + 1) begin : g_lane
            // Bus port: masked write, enabled read that holds while rd_en is
            // low (the Q104H word holds while the core stalls), OLD byte on a
            // same-address read/write edge.
            n2a_sync_ram_held #(.DATA_WIDTH(8), .DEPTH(DEPTH)) u_bus (
                .clk_i(clk),
                .write_enable_i(wr_en && lane_wr_en[lane_index]),
                .address_i(word_idx),
                .write_data_i(wr_word[lane_index*8 +: 8]),
                .read_enable_i(rd_en),
                .read_data_o(rd_word[lane_index*8 +: 8])
            );
            // Scan-out replica: the same lane write on clk, one synchronous
            // byte read per pixel clock.
            n2a_sdp_ram_dc #(.DATA_WIDTH(8), .DEPTH(DEPTH)) u_pix (
                .write_clk_i(clk),
                .write_enable_i(wr_en && lane_wr_en[lane_index]),
                .write_address_i(word_idx),
                .write_data_i(wr_word[lane_index*8 +: 8]),
                .read_clk_i(pix_clk),
                .read_address_i(pix_word_idx),
                .read_data_o(pix_word[lane_index*8 +: 8])
            );
        end
    endgenerate

    // The pixel side selects its lane one cycle later, in step with the
    // registered lane read
    logic [1:0] pix_lane_Q1H_next;
    assign pix_lane_Q1H_next = pix_byte_addr[1:0];
    `N2A_DFF(pix_lane_Q1H, pix_lane_Q1H_next, pix_clk)
    always_comb begin
        case (pix_lane_Q1H)
            2'd0:    pix_byte = pix_word[7:0];
            2'd1:    pix_byte = pix_word[15:8];
            2'd2:    pix_byte = pix_word[23:16];
            default: pix_byte = pix_word[31:24];
        endcase
    end

    `N2A_ASSERT_ERROR_NEVER(vga_ram_write_without_lanes, clk, rst,
                       wr_en && (lane_wr_en == n2l_pkg::MEM_BYTE_EN_NONE))
    `N2A_ASSERT_ERROR_KNOWN(vga_ram_bus_controls_known, clk, rst, {wr_en, rd_en})

endmodule
