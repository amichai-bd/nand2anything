// nand2linux shared host window and mailbox (issue #167,
// wiki/src/nand2linux/hostbridge/HAS.md "Shared window" and "Mailbox")
//----------------------------------------------------------
// 1. Present two n2l_bus device windows: the 64 KiB on-chip host window
//    (N2L_N2L_HOSTWIN_*) and the mailbox register block (N2L_N2L_MAILBOX_*).
//    Both follow the bus device contract: window-local word index, positioned
//    byte lanes, one Q104H word answer for the core, a host word answered the
//    next cycle.
// 2. Window: the host port and the core both read and write it with byte
//    lanes: four 8-bit byte planes, each one common `n2a_tdp_ram` (same-clock
//    true dual-port, port A = host, port B = core; the source list selects
//    the portable or Intel backend, no vendor primitive appears here). A lane
//    write is a plane write on that port; every port reads on every edge with
//    one-edge latency, so the host word is the plane outputs in the cycle
//    after the request and the core's Q104H word is the plane outputs held
//    while ready_Q103H is low (the n2a_sync_ram_held pattern, as the VGA
//    RAM). Same-edge collisions on one port or across the ports read the old
//    byte. On-chip RAM, never seen by the caches, so a write from either side
//    is visible to the other's next read with no maintenance. Software keeps
//    the two directions in disjoint areas; a same-word write from both sides
//    in one cycle has no defined winner (the contract forbids it and the
//    mailbox protocol never produces one).
// 3. Mailbox: the host describes a drop (SIZE, OFFSET, NAME, SHA256) and
//    commits it by writing SEQ, which raises `pending` (level interrupt on
//    PLIC source 3). The core reads the registers and writes the SEQ it
//    consumed to ACK; an ACK equal to SEQ clears pending. The core's writes to
//    every other word are ignored; every other word reads zero.
// 4. Style: next-state logic and the repository's N2A macros only.
//----------------------------------------------------------
`include "src/common/rtl/macros.vh"

module n2l_hostwin (
    input  logic                         clk,
    input  logic                         rst,

    // Core side (n2l_bus, Q103H request, Q104H answer)
    input  logic                         ready_Q103H,
    input  n2l_pkg::t_mem_word_req        win_req_Q103H,
    input  n2l_pkg::t_mem_word_req        mbx_req_Q103H,
    output logic [n2l_pkg::RV_XLEN-1:0]   win_rd_word_Q104H,
    output logic [n2l_pkg::RV_XLEN-1:0]   mbx_rd_word_Q104H,

    // Host side (n2l_bus host arm: one request at a time, answered next cycle)
    input  n2l_pkg::t_mem_word_req        host_win_req,
    input  n2l_pkg::t_mem_word_req        host_mbx_req,
    output logic [n2l_pkg::RV_XLEN-1:0]   host_win_rd_word,
    output logic [n2l_pkg::RV_XLEN-1:0]   host_mbx_rd_word,

    // Level interrupt: a committed drop the core has not acknowledged
    output logic                         mailbox_irq
);

    localparam int WIN_WORDS  = n2l_pkg::N2L_N2L_HOSTWIN_SIZE_BYTES / 4;
    localparam int WIN_IDX_W  = $clog2(WIN_WORDS);
    localparam int NAME_WORDS = 8;
    localparam int SHA_WORDS  = 8;

    //----------------------------------------------------------
    // Window RAM: four byte planes, each one common true-dual-port RAM
    // (port A = host, port B = core); a lane write is a plane write on that
    // port, every port reads on every edge with one-edge latency
    //----------------------------------------------------------
    logic [WIN_IDX_W-1:0] host_win_idx, core_win_idx;
    logic                 host_win_write, core_win_write, core_win_read;
    logic [31:0]          core_win_word, core_win_word_held;
    logic                 core_win_read_Q104H;

    assign host_win_idx   = host_win_req.word_idx[WIN_IDX_W-1:0];
    assign core_win_idx   = win_req_Q103H.word_idx[WIN_IDX_W-1:0];
    assign host_win_write = host_win_req.wr_en;
    assign core_win_write = ready_Q103H && win_req_Q103H.wr_en;
    assign core_win_read  = ready_Q103H && win_req_Q103H.rd_en;

    genvar lane_index;
    generate
        for (lane_index = 0; lane_index < 4; lane_index = lane_index + 1) begin : g_lane
            n2a_tdp_ram #(.DATA_WIDTH(8), .DEPTH(WIN_WORDS)) u_plane (
                .clk_i            (clk),
                .a_write_enable_i (host_win_write && host_win_req.lane_wr_en[lane_index]),
                .a_address_i      (host_win_idx),
                .a_write_data_i   (host_win_req.wr_word[lane_index*8 +: 8]),
                .a_read_data_o    (host_win_rd_word[lane_index*8 +: 8]),
                .b_write_enable_i (core_win_write && win_req_Q103H.lane_wr_en[lane_index]),
                .b_address_i      (core_win_idx),
                .b_write_data_i   (win_req_Q103H.wr_word[lane_index*8 +: 8]),
                .b_read_data_o    (core_win_word[lane_index*8 +: 8])
            );
        end
    endgenerate

    // The host word is the plane outputs in the cycle after the request (the
    // host arm samples it exactly then). The core's Q104H word advances only
    // under an accepted read and holds while the core stalls, the
    // n2a_sync_ram_held pattern: the raw plane word in the cycle after the
    // accepted read, the last such word otherwise.
    `N2A_DFF(core_win_read_Q104H, core_win_read, clk)
    `N2A_DFF_EN(core_win_word_held, core_win_word, clk, core_win_read_Q104H)
    assign win_rd_word_Q104H = core_win_read_Q104H ? core_win_word : core_win_word_held;

    //----------------------------------------------------------
    // Mailbox registers
    //----------------------------------------------------------
    localparam logic [31:0] W_SEQ        = n2l_pkg::N2L_MAILBOX_SEQ_OFFSET >> 2;
    localparam logic [31:0] W_ACK        = n2l_pkg::N2L_MAILBOX_ACK_OFFSET >> 2;
    localparam logic [31:0] W_SIZE       = n2l_pkg::N2L_MAILBOX_SIZE_OFFSET >> 2;
    localparam logic [31:0] W_OFFSET     = n2l_pkg::N2L_MAILBOX_OFFSET_OFFSET >> 2;
    localparam logic [31:0] W_NAME       = n2l_pkg::N2L_MAILBOX_NAME_OFFSET >> 2;
    localparam logic [31:0] W_SHA        = n2l_pkg::N2L_MAILBOX_SHA256_OFFSET >> 2;

    logic [31:0] seq_Q1H, seq_next, size_Q1H, size_next, offset_Q1H, offset_next;
    logic [31:0] name_Q1H [0:NAME_WORDS-1];
    logic [31:0] name_next [0:NAME_WORDS-1];
    logic [31:0] sha_Q1H [0:SHA_WORDS-1];
    logic [31:0] sha_next [0:SHA_WORDS-1];
    logic        pending_Q1H, pending_next;
    logic        host_mbx_write, core_ack;
    logic [31:0] host_lanes;
    logic [31:0] core_mbx_word, host_mbx_word;
    logic [8*32-1:0] name_flat, sha_flat;                  // packed views for the package read function

    assign host_mbx_write = host_mbx_req.wr_en && (host_mbx_req.lane_wr_en != n2l_pkg::MEM_BYTE_EN_NONE);
    assign host_lanes     = {{8{host_mbx_req.lane_wr_en[3]}}, {8{host_mbx_req.lane_wr_en[2]}},
                             {8{host_mbx_req.lane_wr_en[1]}}, {8{host_mbx_req.lane_wr_en[0]}}};
    // The core's only write: ACK with the consumed sequence (full word)
    assign core_ack = ready_Q103H && mbx_req_Q103H.wr_en && (mbx_req_Q103H.word_idx == W_ACK) &&
                      (mbx_req_Q103H.lane_wr_en == n2l_pkg::MEM_BYTE_EN_WORD);

    always_comb begin
        seq_next     = seq_Q1H;
        size_next    = size_Q1H;
        offset_next  = offset_Q1H;
        name_next    = name_Q1H;
        sha_next     = sha_Q1H;
        pending_next = pending_Q1H;
        if (host_mbx_write) begin
            if (host_mbx_req.word_idx == W_SEQ) begin
                seq_next     = (seq_Q1H & ~host_lanes) | (host_mbx_req.wr_word & host_lanes);
                pending_next = 1'b1;                       // the commit
            end
            if (host_mbx_req.word_idx == W_SIZE)   size_next   = (size_Q1H & ~host_lanes) | (host_mbx_req.wr_word & host_lanes);
            if (host_mbx_req.word_idx == W_OFFSET) offset_next = (offset_Q1H & ~host_lanes) | (host_mbx_req.wr_word & host_lanes);
            for (int i = 0; i < NAME_WORDS; i++)
                if (host_mbx_req.word_idx == W_NAME + 32'(i)) name_next[i] = (name_Q1H[i] & ~host_lanes) | (host_mbx_req.wr_word & host_lanes);
            for (int i = 0; i < SHA_WORDS; i++)
                if (host_mbx_req.word_idx == W_SHA + 32'(i)) sha_next[i] = (sha_Q1H[i] & ~host_lanes) | (host_mbx_req.wr_word & host_lanes);
        end
        // An acknowledged commit lowers the interrupt; a commit in the same
        // cycle as a stale ACK wins (the host's newer sequence stays pending)
        if (core_ack && (mbx_req_Q103H.wr_word == seq_Q1H) && !(host_mbx_write && (host_mbx_req.word_idx == W_SEQ)))
            pending_next = 1'b0;
    end

    `N2A_DFF_RST(seq_Q1H, seq_next, clk, rst)
    `N2A_DFF_RST(size_Q1H, size_next, clk, rst)
    `N2A_DFF_RST(offset_Q1H, offset_next, clk, rst)
    `N2A_DFF_ARRAY_RST_EN(name_Q1H, name_next, clk, host_mbx_write, rst)
    `N2A_DFF_ARRAY_RST_EN(sha_Q1H, sha_next, clk, host_mbx_write, rst)
    `N2A_DFF_RST(pending_Q1H, pending_next, clk, rst)
    assign mailbox_irq = pending_Q1H;

    // Read view shared by the core and the host (no read side effects): n2l_hostbridge_pkg::hb_mailbox_word
    always_comb begin
        for (int i = 0; i < NAME_WORDS; i++) name_flat[32*i +: 32] = name_Q1H[i];
        for (int i = 0; i < SHA_WORDS; i++)  sha_flat[32*i +: 32]  = sha_Q1H[i];
    end
    assign core_mbx_word = n2l_hostbridge_pkg::hb_mailbox_word(mbx_req_Q103H.word_idx, pending_Q1H, seq_Q1H, size_Q1H, offset_Q1H, name_flat, sha_flat);
    assign host_mbx_word = n2l_hostbridge_pkg::hb_mailbox_word(host_mbx_req.word_idx, pending_Q1H, seq_Q1H, size_Q1H, offset_Q1H, name_flat, sha_flat);
    logic mbx_rd_word_Q104H_update_enable;
    assign mbx_rd_word_Q104H_update_enable = ready_Q103H && mbx_req_Q103H.rd_en;
    `N2A_DFF_RST_EN(mbx_rd_word_Q104H, core_mbx_word, clk, mbx_rd_word_Q104H_update_enable, rst, '0)
    logic host_mbx_rd_word_update_enable;
    assign host_mbx_rd_word_update_enable = host_mbx_req.rd_en;
    `N2A_DFF_RST_EN(host_mbx_rd_word, host_mbx_word, clk, host_mbx_rd_word_update_enable, rst, '0)

    // Both indices are window-local (project idiom: the upper bits witnessed, not waived)
    logic unused_request_fields;
    assign unused_request_fields = ^{win_req_Q103H.word_idx[n2l_pkg::RV_ADDR_W-1:WIN_IDX_W],
                                     host_win_req.word_idx[n2l_pkg::RV_ADDR_W-1:WIN_IDX_W]};

    `N2A_ASSERT_ERROR_KNOWN(n2l_hostwin_host_known, clk, rst, {host_win_req.rd_en, host_win_req.wr_en, host_mbx_req.rd_en, host_mbx_req.wr_en})
endmodule
