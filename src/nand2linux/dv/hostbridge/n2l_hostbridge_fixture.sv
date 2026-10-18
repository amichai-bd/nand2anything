`include "src/common/rtl/macros.vh"
// UART host bridge unit fixture (hostbridge/DV.md "Unit contract"):
// the product n2l_uart_mux and n2l_hostbridge composed around a model of the
// SoC host port (a 1024-word vga_text image answering DONE the next cycle for
// the window and ERROR elsewhere, exactly the bus's timing). The test drives the wire bytes the
// PHY would deliver (wire_rx_*), the 16550's output bytes (con_tx_*) and reads
// the wire bytes the PHY would send (wire_tx_*) and the console input bytes
// (con_rx_*). FAST pacing (one byte per clock) keeps the test short; the
// board's character pacing is a parameter of the mux, not of this contract.
module n2l_hostbridge_fixture #(
    parameter int TOKEN_TIMEOUT_CYCLES = 4000,
    parameter bit PACED = 1'b0,           // 1: paced byte interface
    parameter bit EXACT_2M = 1'b0         // DV-only: 12.5 MHz divisor 6, alternating 62/63 clocks per byte
) (
    input  logic        clk_i,
    input  logic        reset_i,
    input  logic        tx_hold_i,
    input  logic        mem_error_i,
    // Host -> board wire bytes (what the PHY receives)
    input  logic        wire_rx_valid_i,
    input  logic [7:0]  wire_rx_byte_i,
    // Board -> host wire bytes (what the PHY transmits)
    output logic        wire_tx_valid_o,
    output logic [7:0]  wire_tx_byte_o,
    // The 16550's byte sides
    input  logic        con_tx_valid_i,
    input  logic [7:0]  con_tx_byte_i,
    output logic        con_rx_valid_o,
    output logic [7:0]  con_rx_byte_o,
    // vga_text image preload (word index into the 4 KiB window)
    input  logic        mem_wr_valid_i,
    input  logic [9:0]  mem_wr_index_i,
    input  logic [31:0] mem_wr_data_i,
    // Observation
    output logic        owned_o,
    output logic [31:0] token_o,
    output logic [15:0] con_tx_dropped_o,
    output logic [15:0] con_rx_dropped_o,
    output logic [23:0] char_clks_o,
    output logic [7:0]  host_status_o,
    output logic        pkt_rx_flush_o,
    output logic        mailbox_irq_o
);
    logic unused_628_con_tx_ready_0;
    logic unused_628_project_idle_1;

    import n2l_pkg::*;

    localparam logic [31:0] WINDOW_BASE = N2L_N2L_VGA_TEXT_BASE_ADDR;
    localparam int          WINDOW_BYTES = N2L_N2L_VGA_TEXT_SIZE_BYTES;

    logic        pkt_rx_valid, pkt_rx_flush;
    logic bulk_rx_valid, bulk_rx_abort, bulk_rx_fault, bulk_rx_admit, bulk_rx_cancel;
    logic [7:0] bulk_rx_byte;
    logic [7:0]  pkt_rx_bytes [0:15];
    logic        pkt_tx_busy, pkt_tx_valid, pkt_tx_ready, mux_tx_ready;
    logic [7:0]  pkt_tx_byte;
    t_host_mem_req  host_req;
    t_host_mem_resp host_resp;

    n2l_uart_mux #(.FAST (!PACED), .BULK_TIMEOUT_CYCLES(8192),
                   .EXACT_2M_DIVISOR6 (EXACT_2M)) u_mux (
        .clk (clk_i), .rst (reset_i), .bit_clks (EXACT_2M ? 20'd6 : PACED ? 20'd2 : 20'd0), .escape_i (owned_o),
        .con_tx_ready(unused_628_con_tx_ready_0),
        .con_tx_valid (con_tx_valid_i), .con_tx_byte (con_tx_byte_i),
        .con_rx_valid (con_rx_valid_o), .con_rx_byte (con_rx_byte_o),
        .phy_tx_valid (wire_tx_valid_o), .phy_tx_byte (wire_tx_byte_o),
        .phy_tx_ready(1'b1), .project_idle(unused_628_project_idle_1),
        .phy_rx_valid (wire_rx_valid_i), .phy_rx_byte (wire_rx_byte_i),
        .pkt_rx_valid (pkt_rx_valid), .bulk_rx_valid(bulk_rx_valid), .bulk_rx_byte(bulk_rx_byte), .bulk_rx_abort(bulk_rx_abort), .bulk_rx_fault(bulk_rx_fault), .bulk_rx_admit(bulk_rx_admit), .bulk_rx_cancel(bulk_rx_cancel), .pkt_rx_bytes (pkt_rx_bytes), .pkt_rx_flush (pkt_rx_flush),
        .pkt_tx_busy (pkt_tx_busy), .pkt_tx_valid (pkt_tx_valid && !tx_hold_i), .pkt_tx_byte (pkt_tx_byte), .pkt_tx_ready (mux_tx_ready),
        .con_tx_dropped (con_tx_dropped_o), .con_rx_dropped (con_rx_dropped_o), .char_clks (char_clks_o));

    assign pkt_tx_ready = mux_tx_ready && !tx_hold_i;

    n2l_hostbridge #(
        .TOKEN_TIMEOUT_CYCLES (TOKEN_TIMEOUT_CYCLES)
    ) u_bridge (
        .clk (clk_i), .rst (reset_i),
        .pkt_rx_valid (pkt_rx_valid), .bulk_rx_valid(bulk_rx_valid), .bulk_rx_byte(bulk_rx_byte), .bulk_rx_abort(bulk_rx_abort), .bulk_rx_fault(bulk_rx_fault), .bulk_rx_admit(bulk_rx_admit), .bulk_rx_cancel(bulk_rx_cancel), .pkt_rx_bytes (pkt_rx_bytes),
        .pkt_tx_busy (pkt_tx_busy), .pkt_tx_valid (pkt_tx_valid), .pkt_tx_byte (pkt_tx_byte), .pkt_tx_ready (pkt_tx_ready),
        .host_req (host_req), .host_req_ready (1'b1), .host_resp (host_resp),
        .owned (owned_o), .token (token_o));

    assign pkt_rx_flush_o = pkt_rx_flush;

    //------------------------------------------------------------------
    // Host port model: the bus answers the cycle after a request. The VGA
    // text window is a preloaded read-only image; the shared window and the
    // mailbox are the product n2l_hostwin behind the bus's host-arm shape
    // (window-local word index, positioned lanes, one-cycle answer); a
    // window write from the model's view is what n2l_bus would forward.
    //------------------------------------------------------------------
    logic [31:0] image [0:1023];
    logic        in_window, in_hostwin, in_mailbox, word_read, host_write;
    logic        done_Q1H, error_Q1H, read_image_Q1H, read_hostwin_Q1H, read_mailbox_Q1H;
    logic [31:0] rd_word_Q1H;
    logic [9:0]  word_index;
    t_mem_word_req host_win_req, host_mbx_req;
    logic [31:0]   host_win_rd_word, host_mbx_rd_word, core_win_word_unused, core_mbx_word_unused;
    t_mem_word_req core_none;
    assign core_none  = '{rd_en: 1'b0, wr_en: 1'b0, word_idx: '0, lane_wr_en: MEM_BYTE_EN_NONE, wr_word: '0};
    assign in_window  = (host_req.address >= WINDOW_BASE) && (host_req.address < WINDOW_BASE + 32'(WINDOW_BYTES));
    assign in_hostwin = bus_addr_is_hostwin(host_req.address);
    assign in_mailbox = bus_addr_is_mailbox(host_req.address);
    assign word_index = host_req.address[11:2];
    // The bridge issues whole-word reads with no write data, or lane writes into the two device windows
    assign word_read  = (host_req.cmd == MEM_CMD_READ) && (host_req.byte_en == 4'hf) && (host_req.wr_data == 32'd0);
    assign host_write = (host_req.cmd == MEM_CMD_WRITE) && (host_req.byte_en != 4'h0) && (in_hostwin || in_mailbox);
    assign host_win_req = '{rd_en: word_read && in_hostwin, wr_en: host_write && in_hostwin,
                            word_idx: mem_word_index(host_req.address, N2L_N2L_HOSTWIN_BASE_ADDR),
                            lane_wr_en: (host_write && in_hostwin) ? host_req.byte_en : MEM_BYTE_EN_NONE, wr_word: host_req.wr_data};
    assign host_mbx_req = '{rd_en: word_read && in_mailbox, wr_en: host_write && in_mailbox,
                            word_idx: mem_word_index(host_req.address, N2L_N2L_MAILBOX_BASE_ADDR),
                            lane_wr_en: (host_write && in_mailbox) ? host_req.byte_en : MEM_BYTE_EN_NONE, wr_word: host_req.wr_data};
    n2l_hostwin u_hostwin (
        .clk (clk_i), .rst (reset_i), .ready_Q103H (1'b0),
        .win_req_Q103H (core_none), .mbx_req_Q103H (core_none),
        .win_rd_word_Q104H (core_win_word_unused), .mbx_rd_word_Q104H (core_mbx_word_unused),
        .host_win_req (host_win_req), .host_mbx_req (host_mbx_req),
        .host_win_rd_word (host_win_rd_word), .host_mbx_rd_word (host_mbx_rd_word),
        .mailbox_irq (mailbox_irq_o));
    `N2A_MEM_WRITE(image, clk_i, mem_wr_valid_i, mem_wr_index_i, mem_wr_data_i)
    logic done_Q1H_next;
    assign done_Q1H_next = (word_read && (in_window || in_hostwin || in_mailbox)) || host_write;
    `N2A_DFF_RST(done_Q1H, done_Q1H_next, clk_i, reset_i)
    logic error_Q1H_next;
    assign error_Q1H_next = (host_req.cmd != MEM_CMD_NONE) && !((word_read && (in_window || in_hostwin || in_mailbox)) || host_write);
    `N2A_DFF_RST(error_Q1H, error_Q1H_next, clk_i, reset_i)
    logic read_image_Q1H_next;
    assign read_image_Q1H_next = word_read && in_window;
    `N2A_DFF_RST(read_image_Q1H, read_image_Q1H_next, clk_i, reset_i)
    logic read_hostwin_Q1H_next;
    assign read_hostwin_Q1H_next = word_read && in_hostwin;
    `N2A_DFF_RST(read_hostwin_Q1H, read_hostwin_Q1H_next, clk_i, reset_i)
    logic read_mailbox_Q1H_next;
    assign read_mailbox_Q1H_next = word_read && in_mailbox;
    `N2A_DFF_RST(read_mailbox_Q1H, read_mailbox_Q1H_next, clk_i, reset_i)
    logic [31:0] rd_word_Q1H_next;
    assign rd_word_Q1H_next = image[word_index];
    `N2A_DFF_RST(rd_word_Q1H, rd_word_Q1H_next, clk_i, reset_i)
    assign host_resp.status  = mem_error_i ? HOST_MEM_STATUS_ERROR : done_Q1H ? HOST_MEM_STATUS_DONE : error_Q1H ? HOST_MEM_STATUS_ERROR : HOST_MEM_STATUS_IDLE;
    assign host_resp.rd_data = read_image_Q1H ? rd_word_Q1H : read_hostwin_Q1H ? host_win_rd_word : read_mailbox_Q1H ? host_mbx_rd_word : '0;
    assign host_status_o     = host_resp.status;
    logic unused_core_words;
    assign unused_core_words = ^{core_win_word_unused, core_mbx_word_unused};
endmodule
