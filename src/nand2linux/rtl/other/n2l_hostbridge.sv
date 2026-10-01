`include "src/common/rtl/macros.vh"
// nand2linux UART host bridge, run-mode core (issue #161, hostbridge/HAS.md)
//----------------------------------------------------------
// Executes the 16-byte host packets the mux validates from the console wire
// while Linux keeps running, and answers each with one response block:
//
//  PING              claims / refreshes / releases the ownership token
//                    (data != 0 claims when free or equal; data == 0 with
//                    address == token releases) and reports version, mode
//                    and ownership; never needs ownership.
//  READ              one aligned word of the run-mode window (vga_text)
//  READ_BURST        1..16 v1 / 1..64 v2 words, payload + CRC16
//  FRAME             ten sequential VGA text chunks plus explicit terminal
//  everything else   DECODE_MISS (WRITE*, the loader ops: part 2, #167)
//
// Ownership: every op but PING needs the claimed token, else BUSY. The lease
// is refreshed only by the owner's own packets and lapses after
// TOKEN_TIMEOUT_CYCLES of owner silence, so a dead host never blocks the
// next one and a stranger's PING cannot keep it alive. The run-mode filter
// admits only the vga_text window; the host bus port answers ERROR to
// anything else (MEMORY_ERROR). Memory goes through the SoC's existing host
// port (t_host_mem_req, DONE/ERROR the next cycle for the VGA window). The
// mux delivers a whole CRC-valid packet in one pulse (pkt_rx_valid with
// pkt_rx_bytes) and takes response bytes one per pkt_tx_ready. Registers are
// the repository's N2A_DFF macros over next-state logic; the CRC and the
// header bytes come from n2l_hostbridge_pkg.
//----------------------------------------------------------
module n2l_hostbridge #(
    parameter int          TOKEN_TIMEOUT_CYCLES = 25_000_000,   // 2 s at 12.5 MHz
    parameter int          MEM_TIMEOUT_CYCLES = 64
)
(
    input  logic        clk,
    input  logic        rst,

    // A complete, CRC-valid packet from the mux
    input  logic        pkt_rx_valid,
    input  logic [7:0]  pkt_rx_bytes [0:15],

    input logic bulk_rx_valid,
    input logic [7:0] bulk_rx_byte,
    input logic bulk_rx_abort,
    output logic bulk_rx_fault, bulk_rx_admit, bulk_rx_cancel,

    // Response bytes to the mux
    output logic        pkt_tx_busy,
    output logic        pkt_tx_valid,
    output logic [7:0]  pkt_tx_byte,
    input  logic        pkt_tx_ready,

    // SoC host memory port
    output n2l_pkg::t_host_mem_req  host_req,
    input  logic                   host_req_ready,
    input  n2l_pkg::t_host_mem_resp host_resp,

    output logic        owned,              // a host holds the token (the mux escapes console framing bytes)
    output logic [31:0] token
);
    import n2l_hostbridge_pkg::*;
    import n2l_pkg::MEM_CMD_NONE;
    import n2l_pkg::MEM_CMD_READ;
    import n2l_pkg::MEM_CMD_WRITE;
    import n2l_pkg::HOST_MEM_STATUS_DONE;
    import n2l_pkg::HOST_MEM_STATUS_ERROR;

    //------------------------------------------------------------------
    // Request capture (the mux validated the CRC); fields as wires
    //------------------------------------------------------------------
    logic [127:0] req_Q1H, req_next;                    // byte i at [8*i +: 8]
    logic [31:0]  req_addr, req_data;
    logic [7:0]   req_opcode, req_seq, req_byte_en, req_burst, req_version;
    always_comb begin
        req_next = req_Q1H;
        if (pkt_rx_valid && ex_Q1H == EX_IDLE) for (int i = 0; i < 16; i++) req_next[8*i +: 8] = pkt_rx_bytes[i];
        if (take_pending) req_next = pending_Q1H;
        else if (ex_Q1H == EX_STREAM_NEXT || ex_Q1H == EX_STREAM_RESUME) req_next = frame_req_Q1H;
    end
    `N2A_DFF_RST(req_Q1H, req_next, clk, rst)
    assign req_version = req_Q1H[8*HB_B_VERSION +: 8];
    assign req_opcode  = req_Q1H[8*HB_B_OPCODE +: 8];
    assign req_seq     = req_Q1H[8*HB_B_SEQ +: 8];
    assign req_addr    = req_Q1H[8*HB_B_ADDR +: 32];
    assign req_data    = req_Q1H[8*HB_B_DATA +: 32];
    assign req_byte_en = req_Q1H[8*HB_B_BYTE_EN +: 8];
    assign req_burst   = req_Q1H[8*HB_B_BURST +: 8];

    //------------------------------------------------------------------
    // State
    //------------------------------------------------------------------
    typedef enum logic [3:0] {EX_IDLE, EX_DECODE, EX_MEM_ISSUE, EX_MEM_WAIT, EX_PREP,
                              EX_SEND_HDR, EX_SEND_PAYLOAD, EX_SEND_CRC, EX_RECV, EX_STREAM_NEXT, EX_STREAM_RESUME} t_ex_state;
    t_ex_state   ex_Q1H, ex_next;
    logic [31:0] token_Q1H, token_next;
    logic [31:0] lease_Q1H, lease_next;
    logic [111:0] resp_Q1H, resp_next;                 // header bytes 0..13 at [8*i +: 8]
    logic [31:0] words_Q1H [0:HB_MAX_BURST_WORDS-1];  // burst payload words
    logic        word_write;
    logic [6:0]  word_count_Q1H, word_count_next, word_index_Q1H, word_index_next;
    logic [8:0]  tx_index_Q1H, tx_index_next;
    logic [15:0] tx_crc_Q1H, tx_crc_next;
    logic [6:0]  mem_wait_Q1H, mem_wait_next;
    logic        payload_Q1H, payload_next;
    logic [7:0]  status_Q1H, status_next;
    logic [31:0] resp_data_Q1H, resp_data_next;

    // One sequentially sampled frame reuses the existing 64-word staging RAM.
    // One auxiliary packet may wait for a chunk boundary; no unbounded queue.
    logic frame_Q1H, frame_next, aux_Q1H, aux_next, release_Q1H, release_next;
    logic [127:0] frame_req_Q1H, pending_Q1H, pending_next;
    logic pending_valid_Q1H, pending_valid_next, take_pending, reject_bulk;
    logic [11:0] frame_offset_Q1H, frame_offset_next;
    logic [7:0] frame_stop_Q1H, frame_stop_next;
    logic [31:0] response_addr;
    assign response_addr = req_addr + ((frame_Q1H && !aux_Q1H) ? 32'(frame_offset_Q1H) : 32'd0);
    assign take_pending = pending_valid_Q1H &&
        ((ex_Q1H == EX_STREAM_NEXT && frame_stop_Q1H == HB_ST_OK && frame_offset_Q1H < 12'd2400 && lease_Q1H < 32'(TOKEN_TIMEOUT_CYCLES)) ||
         ex_Q1H == EX_IDLE ||
         (ex_Q1H == EX_SEND_HDR && pkt_tx_ready && tx_index_Q1H == 9'd15 && frame_Q1H && !aux_Q1H && !payload_Q1H));
    always_comb begin
        pending_next = pending_Q1H;
        pending_valid_next = pending_valid_Q1H;
        if (take_pending) pending_valid_next = 1'b0;
        if (pkt_rx_valid && frame_Q1H && (!pending_valid_Q1H || take_pending)) begin
            for (int i = 0; i < 16; i++) pending_next[8*i +: 8] = pkt_rx_bytes[i];
            pending_valid_next = 1'b1;
        end
    end
    assign reject_bulk = pkt_rx_valid && frame_Q1H && pending_valid_Q1H && !take_pending &&
        pkt_rx_bytes[HB_B_OPCODE] == HB_CMD_WRITE_BURST && pkt_rx_bytes[HB_B_VERSION] == HB_BULK_VERSION;
    `N2A_DFF_RST(pending_Q1H, pending_next, clk, rst)
    `N2A_DFF_RST(pending_valid_Q1H, pending_valid_next, clk, rst)
    logic frame_req_Q1H_update_enable;
    assign frame_req_Q1H_update_enable = ex_Q1H == EX_DECODE && !frame_Q1H;
    `N2A_DFF_RST_EN(frame_req_Q1H, req_Q1H, clk, frame_req_Q1H_update_enable, rst, 128'd0)
    `N2A_DFF_RST(frame_Q1H, frame_next, clk, rst)
    `N2A_DFF_RST(aux_Q1H, aux_next, clk, rst)
    `N2A_DFF_RST(release_Q1H, release_next, clk, rst)
    `N2A_DFF_RST(frame_offset_Q1H, frame_offset_next, clk, rst)
    `N2A_DFF_RST(frame_stop_Q1H, frame_stop_next, clk, rst)

    logic version_ok, addr_in_window, addr_writable, addr_aligned, burst_ok, burst_in_window, owner_packet, byte_en_ok;
    assign version_ok = req_version == HB_VERSION || (req_version == HB_BULK_VERSION &&
        (req_opcode == HB_CMD_READ_BURST || req_opcode == HB_CMD_WRITE_BURST ||
         req_opcode == HB_CMD_FRAME || req_opcode == HB_CMD_FRAME_CANCEL));
    assign addr_aligned    = req_addr[1:0] == 2'b00;
    assign addr_in_window  = hb_run_readable(req_addr);            // run-mode readable windows (package filter)
    assign addr_writable   = hb_run_writable(req_addr);
    assign byte_en_ok      = (req_byte_en[3:0] != 4'h0) && (req_byte_en[7:4] == 4'h0);
    assign burst_ok        = (req_burst != 8'd0) && (req_burst <= ((req_version == HB_BULK_VERSION) ? 8'(HB_MAX_BURST_WORDS) : 8'd16));
    assign burst_in_window = hb_run_burst_readable(req_addr, req_burst);
    assign owned           = token_Q1H != 32'd0;
    assign token           = token_Q1H;
    assign owner_packet    = owned && (req_opcode != HB_CMD_PING || req_data == token_Q1H ||
                                       (req_data == 32'd0 && req_addr == token_Q1H));

    // Response byte now on the wire
    logic [7:0]  tx_byte_now;
    logic [31:0] payload_word;
    assign payload_word = words_Q1H[tx_index_Q1H[7:2]];
    always_comb begin
        case (ex_Q1H)
            EX_SEND_HDR:     tx_byte_now = (tx_index_Q1H < 9'd14) ? resp_Q1H[8*tx_index_Q1H[3:0] +: 8] :
                                           (tx_index_Q1H == 9'd14) ? tx_crc_Q1H[15:8] : tx_crc_Q1H[7:0];
            EX_SEND_PAYLOAD: tx_byte_now = payload_word[8*tx_index_Q1H[1:0] +: 8];
            EX_SEND_CRC:     tx_byte_now = (tx_index_Q1H == 9'd0) ? tx_crc_Q1H[15:8] : tx_crc_Q1H[7:0];
            default:         tx_byte_now = 8'h00;
        endcase
    end
    assign pkt_tx_busy  = (ex_Q1H == EX_SEND_HDR) || (ex_Q1H == EX_SEND_PAYLOAD) || (ex_Q1H == EX_SEND_CRC);
    assign pkt_tx_valid = pkt_tx_busy;
    assign pkt_tx_byte  = tx_byte_now;

    // A WRITE issues one host word write with the request's lanes; reads are whole words
    assign host_req.cmd     = (ex_Q1H != EX_MEM_ISSUE || (frame_Q1H && (frame_stop_Q1H != HB_ST_OK || lease_Q1H >= 32'(TOKEN_TIMEOUT_CYCLES)))) ? MEM_CMD_NONE : ((req_opcode == HB_CMD_WRITE || req_opcode == HB_CMD_WRITE_BURST) ? MEM_CMD_WRITE : MEM_CMD_READ);
    assign host_req.address = response_addr + 32'(word_index_Q1H) * 32'd4;
    assign host_req.wr_data = (req_opcode == HB_CMD_WRITE) ? req_data : ((req_opcode == HB_CMD_WRITE_BURST) ? burst_word : 32'd0);
    assign host_req.byte_en = (req_opcode == HB_CMD_WRITE) ? req_byte_en[3:0] : 4'hf;
    assign word_write   = req_opcode != HB_CMD_WRITE_BURST && (ex_Q1H == EX_MEM_WAIT) && (host_resp.status == HOST_MEM_STATUS_DONE);

    //------------------------------------------------------------------
    // Next state
    //------------------------------------------------------------------
    always_comb begin
        frame_next = frame_Q1H;
        aux_next = aux_Q1H;
        release_next = release_Q1H;
        frame_offset_next = frame_offset_Q1H;
        frame_stop_next = frame_stop_Q1H;
        ex_next           = ex_Q1H;
        token_next        = token_Q1H;
        lease_next        = owned ? lease_Q1H + 32'd1 : 32'd0;
        resp_next         = resp_Q1H;
        word_count_next   = word_count_Q1H;
        word_index_next   = word_index_Q1H;
        tx_index_next     = tx_index_Q1H;
        tx_crc_next       = tx_crc_Q1H;
        mem_wait_next     = mem_wait_Q1H;
        payload_next      = payload_Q1H;
        status_next       = status_Q1H;
        resp_data_next    = resp_data_Q1H;
        // Lease: only the owner's own valid packets refresh it; silence lapses it
        if (owned && lease_Q1H >= 32'(TOKEN_TIMEOUT_CYCLES)) begin
            if (frame_Q1H) begin
                frame_stop_next = HB_ST_BUSY;
                release_next = 1'b1; // retain console escaping through the terminal header
            end else begin token_next = 32'd0; lease_next = 32'd0; end
        end
        if (frame_Q1H && !aux_Q1H && frame_stop_Q1H == HB_ST_OK && pkt_tx_ready) lease_next = 32'd0;
        case (ex_Q1H)
            EX_IDLE: if (pkt_rx_valid || take_pending) begin ex_next = EX_DECODE; aux_next = take_pending; end
            EX_DECODE: begin
                status_next = HB_ST_OK;
                word_count_next = 7'd0; word_index_next = 7'd0; payload_next = 1'b0;
                resp_data_next  = (req_opcode == HB_CMD_FRAME_CANCEL) ? req_data : 32'd0; tx_index_next = 9'd0; mem_wait_next = 7'd0;
                if (owner_packet && version_ok) lease_next = 32'd0;   // only an accepted packet refreshes
                if (!version_ok) begin
                    status_next = HB_ST_UNSUPPORTED_VERSION; ex_next = EX_PREP;
                end else if (req_opcode == HB_CMD_APPLICATION_INPUT) begin
                    status_next = HB_ST_UNKNOWN_OPCODE; ex_next = EX_PREP;
                end else if (frame_Q1H && frame_stop_next != HB_ST_OK) begin
                    status_next = HB_ST_BUSY; ex_next = EX_PREP;
                end else if (req_opcode == HB_CMD_PING) begin
                    ex_next = EX_PREP;
                    if (req_data == 32'd0) begin                                 // release, or a plain question
                        if (owned && token_Q1H == req_addr) begin
                            if (frame_Q1H) begin frame_stop_next = HB_ST_FRAME_CANCELLED; release_next = 1'b1; end
                            else begin token_next = 32'd0; lease_next = 32'd0; end
                        end
                        status_next    = HB_ST_OK;
                        resp_data_next = {12'd0, 1'b1, 1'b1, (owned && token_Q1H != req_addr), 1'b0, HB_MODE_RUN, HB_VERSION};
                    end else if (!owned || token_Q1H == req_data) begin        // claim / refresh
                        token_next = req_data; lease_next = 32'd0;
                        status_next    = HB_ST_OK;
                        resp_data_next = {12'd0, 1'b1, 1'b1, 1'b0, 1'b1, HB_MODE_RUN, HB_VERSION};
                    end else begin                                               // another host owns it
                        status_next    = HB_ST_BUSY;
                        resp_data_next = {12'd0, 1'b1, 1'b1, 1'b1, 1'b0, HB_MODE_RUN, HB_VERSION};
                    end
                end else if (aux_Q1H && req_opcode != HB_CMD_FRAME_CANCEL) begin
                    status_next = HB_ST_BUSY; ex_next = EX_PREP;
                end else if (!owned) begin
                    status_next = HB_ST_BUSY; ex_next = EX_PREP;
                end else begin
                    case (req_opcode)
                        HB_CMD_FRAME: begin
                            if (req_version != HB_BULK_VERSION) begin status_next = HB_ST_UNSUPPORTED_VERSION; ex_next = EX_PREP; end
                            else if (req_addr != n2l_pkg::N2L_N2L_VGA_TEXT_BASE_ADDR) begin status_next = HB_ST_DECODE_MISS; ex_next = EX_PREP; end
                            else if (req_byte_en != 8'h0f || req_burst != 8'd0 || req_data == 32'd0) begin status_next = HB_ST_MALFORMED; ex_next = EX_PREP; end
                            else begin
                                frame_next = 1'b1; aux_next = 1'b0; release_next = 1'b0;
                                frame_offset_next = 12'd0; frame_stop_next = HB_ST_OK;
                                word_count_next = 7'd64; payload_next = 1'b1; ex_next = EX_MEM_ISSUE;
                            end
                        end
                        HB_CMD_FRAME_CANCEL: begin
                            ex_next = EX_PREP;
                            if (req_version != HB_BULK_VERSION || !frame_Q1H || !aux_Q1H ||
                                req_addr != frame_req_Q1H[8*HB_B_ADDR +: 32] || req_data != frame_req_Q1H[8*HB_B_DATA +: 32] ||
                                req_byte_en != 8'd0 || req_burst != 8'd0) status_next = HB_ST_MALFORMED;
                            else frame_stop_next = HB_ST_FRAME_CANCELLED;
                        end
                        HB_CMD_READ: begin
                            if (req_byte_en != 8'h0f) begin status_next = HB_ST_ILLEGAL_BYTE_EN; ex_next = EX_PREP; end
                            else if (!addr_aligned) begin status_next = HB_ST_MISALIGNED_ADDR; ex_next = EX_PREP; end
                            else if (!addr_in_window) begin status_next = HB_ST_DECODE_MISS; ex_next = EX_PREP; end
                            else begin word_count_next = 7'd1; ex_next = EX_MEM_ISSUE; end
                        end
                        HB_CMD_READ_BURST: begin
                            if (!addr_aligned) begin status_next = HB_ST_MISALIGNED_ADDR; ex_next = EX_PREP; end
                            else if (!burst_ok) begin status_next = HB_ST_MALFORMED; ex_next = EX_PREP; end
                            else if (!burst_in_window) begin status_next = HB_ST_DECODE_MISS; ex_next = EX_PREP; end
                            else begin word_count_next = req_burst[6:0]; payload_next = 1'b1; ex_next = EX_MEM_ISSUE; end
                        end
                        HB_CMD_WRITE: begin                       // one word into the shared window or the mailbox (#167)
                            if (!byte_en_ok) begin status_next = HB_ST_ILLEGAL_BYTE_EN; ex_next = EX_PREP; end
                            else if (!addr_aligned) begin status_next = HB_ST_MISALIGNED_ADDR; ex_next = EX_PREP; end
                            else if (!addr_writable) begin status_next = HB_ST_READ_ONLY_WRITE; ex_next = EX_PREP; end
                            else begin word_count_next = 7'd1; ex_next = EX_MEM_ISSUE; end
                        end
                        HB_CMD_WRITE_BURST: begin
                            if (req_version != HB_BULK_VERSION) status_next = HB_ST_DECODE_MISS;
                            else if (!burst_ok) status_next = HB_ST_MALFORMED;
                            else if (req_byte_en != 8'h0f) status_next = HB_ST_ILLEGAL_BYTE_EN;
                            else if (!addr_aligned) status_next = HB_ST_MISALIGNED_ADDR;
                            else if (!n2l_pkg::bus_addr_is_hostwin(req_addr) || !burst_in_window) status_next = HB_ST_READ_ONLY_WRITE;
                            else status_next = HB_ST_BULK_READY;
                            word_count_next = req_burst[6:0]; ex_next = EX_PREP;
                        end
                        HB_CMD_HALT, HB_CMD_RESET_PC, HB_CMD_RESUME, HB_CMD_LOAD_IMAGE: begin
                            status_next = HB_ST_DECODE_MISS; ex_next = EX_PREP;   // part 2 (#167, second change)
                        end
                        default: begin status_next = HB_ST_UNKNOWN_OPCODE; ex_next = EX_PREP; end
                    endcase
                end
            end
            EX_RECV: begin
                if (bulk_rx_valid && owned) lease_next = 32'd0; // admitted payload is owner traffic
                if (bulk_rx_abort) begin status_next = HB_ST_MALFORMED; ex_next = EX_PREP; end
                else if (bulk_rx_valid && rx_index_Q1H == 11'(req_burst)*11'd4 + 11'd1) begin
                    if (rx_crc_Q1H != {rx_crc_hi_Q1H, bulk_rx_byte}) begin status_next = HB_ST_CRC_ERROR; ex_next = EX_PREP; end
                    else if (!owned) begin status_next = HB_ST_BUSY; ex_next = EX_PREP; end
                    else if (status_Q1H != HB_ST_OK) ex_next = EX_PREP;
                    else begin ex_next = EX_MEM_ISSUE; lease_next = 32'd0; end
                end
            end
            EX_STREAM_NEXT, EX_STREAM_RESUME: begin
                aux_next = 1'b0;
                payload_next = 1'b0;
                resp_data_next = frame_req_Q1H[8*HB_B_DATA +: 32];
                if (frame_stop_next != HB_ST_OK || frame_offset_Q1H == 12'd2400) begin
                    status_next = (frame_stop_next != HB_ST_OK) ? frame_stop_next : HB_ST_FRAME_DONE;
                    ex_next = EX_PREP;
                end else if (take_pending) begin aux_next = 1'b1; ex_next = EX_DECODE; end
                else begin
                    word_index_next = 7'd0; mem_wait_next = 7'd0;
                    word_count_next = (frame_offset_Q1H == 12'd2304) ? 7'd24 : 7'd64;
                    payload_next = 1'b1; ex_next = EX_MEM_ISSUE;
                end
            end
            EX_MEM_ISSUE: begin
                // Keep this exact address/control until accepted; a concurrent
                // guest VGA access may own the shared memory port this cycle.
                if (frame_Q1H && frame_stop_next != HB_ST_OK) begin
                    status_next = frame_stop_next; payload_next = 1'b0; ex_next = EX_PREP;
                end else if (host_req_ready) begin
                    mem_wait_next = 7'd0; ex_next = EX_MEM_WAIT;
                end else if (mem_wait_Q1H >= 7'(MEM_TIMEOUT_CYCLES)) begin
                    status_next = HB_ST_MEMORY_ERROR; payload_next = 1'b0; ex_next = EX_PREP;
                end else mem_wait_next = mem_wait_Q1H + 7'd1;
            end
            EX_MEM_WAIT: begin
                if (host_resp.status == HOST_MEM_STATUS_DONE) begin
                    mem_wait_next = 7'd0;
                    if (word_index_Q1H == 7'd0) resp_data_next = (req_opcode == HB_CMD_WRITE) ? req_data : host_resp.rd_data;   // READ answers in the header, WRITE echoes
                    word_index_next = word_index_Q1H + 7'd1;
                    if (word_index_Q1H + 7'd1 == word_count_Q1H) begin
                        status_next = HB_ST_OK; ex_next = EX_PREP;
                    end else ex_next = EX_MEM_ISSUE;
                end else if (host_resp.status == HOST_MEM_STATUS_ERROR || mem_wait_Q1H >= 7'(MEM_TIMEOUT_CYCLES)) begin
                    status_next = HB_ST_MEMORY_ERROR; payload_next = 1'b0; ex_next = EX_PREP;
                end else mem_wait_next = mem_wait_Q1H + 7'd1;
            end
            EX_PREP: begin
                // Latch the header once (one cycle before the first slot) so bytes and CRC agree
                for (int i = 0; i < 14; i++)
                    resp_next[8*i +: 8] = hb_header_byte(i, status_Q1H, req_seq, response_addr,
                        (frame_Q1H && !aux_Q1H) ? req_data : resp_data_Q1H, req_byte_en,
                        (status_Q1H == HB_ST_OK && payload_Q1H) ? 8'(word_count_Q1H) : 8'd0);
                tx_crc_next   = HB_CRC16_INIT;
                tx_index_next = 9'd0;
                ex_next       = EX_SEND_HDR;
            end
            EX_SEND_HDR: if (pkt_tx_ready) begin
                if (tx_index_Q1H < 9'd14) tx_crc_next = hb_crc16_byte(tx_crc_Q1H, tx_byte_now);
                if (tx_index_Q1H == 9'd15) begin
                    tx_index_next = 9'd0;
                    tx_crc_next   = HB_CRC16_INIT;
                    if (status_Q1H == HB_ST_BULK_READY) begin ex_next = EX_RECV; status_next = HB_ST_OK; end
                    else if (status_Q1H == HB_ST_OK && payload_Q1H) ex_next = EX_SEND_PAYLOAD;
                    else if (frame_Q1H && aux_Q1H) ex_next = EX_STREAM_RESUME;
                    else begin
                        ex_next = take_pending ? EX_DECODE : EX_IDLE;
                        aux_next = take_pending;
                        if (frame_Q1H) begin
                            frame_next = 1'b0;
                            if (release_Q1H) begin token_next = 32'd0; lease_next = 32'd0; end
                        end
                    end
                end else tx_index_next = tx_index_Q1H + 9'd1;
            end
            EX_SEND_PAYLOAD: if (pkt_tx_ready) begin
                tx_crc_next = hb_crc16_byte(tx_crc_Q1H, tx_byte_now);
                if (tx_index_Q1H + 9'd1 == 9'(word_count_Q1H) * 9'd4) begin
                    tx_index_next = 9'd0; ex_next = EX_SEND_CRC;
                end else tx_index_next = tx_index_Q1H + 9'd1;
            end
            EX_SEND_CRC: if (pkt_tx_ready) begin
                if (tx_index_Q1H == 9'd1) begin
                    tx_index_next = 9'd0;
                    ex_next = frame_Q1H ? EX_STREAM_NEXT : EX_IDLE;
                    if (frame_Q1H) frame_offset_next = frame_offset_Q1H + 12'(word_count_Q1H) * 12'd4;
                end
                else tx_index_next = 9'd1;
            end
            default: ex_next = EX_IDLE;
        endcase
    end

    // Four byte planes: at most256 bytes staged; no memory write before CRC.
    logic [31:0] burst_word;
    logic [10:0] rx_index_Q1H;
    logic [15:0] rx_crc_Q1H;
    logic [7:0] rx_crc_hi_Q1H;
    logic rx_data;
    assign bulk_rx_admit = ex_Q1H == EX_SEND_HDR && pkt_tx_ready && tx_index_Q1H == 9'd15 && status_Q1H == HB_ST_BULK_READY;
    assign bulk_rx_cancel = reject_bulk || (ex_Q1H == EX_PREP && status_Q1H != HB_ST_BULK_READY && req_opcode == HB_CMD_WRITE_BURST && req_version == HB_BULK_VERSION);
    assign bulk_rx_fault = ex_Q1H != EX_RECV || status_Q1H != HB_ST_OK || !owned || rx_crc_Q1H != {rx_crc_hi_Q1H, bulk_rx_byte};
    assign rx_data = ex_Q1H == EX_RECV && bulk_rx_valid && rx_index_Q1H < 11'(req_burst)*11'd4;
    genvar lane;
    generate
    for (lane = 0; lane < 4; lane = lane + 1) begin : g_burst
        // Each lane owns one byte RAM and exposes only its selected byte.
        logic [7:0] burst_bytes_Q1H [0:HB_MAX_BURST_WORDS-1];
        logic burst_write_enable;
        logic [5:0] burst_write_address;
        assign burst_write_enable = rx_data && rx_index_Q1H < 11'd256 &&
                                    rx_index_Q1H[1:0] == 2'(lane);
        assign burst_write_address = rx_index_Q1H[7:2];
        assign burst_word[8*lane +: 8] = burst_bytes_Q1H[word_index_Q1H[5:0]];
        `N2A_MEM_WRITE(burst_bytes_Q1H, clk, burst_write_enable, burst_write_address, bulk_rx_byte)
    end
    endgenerate
    logic [10:0] rx_index_Q1H_next;
    assign rx_index_Q1H_next = (ex_Q1H == EX_DECODE) ? 11'd0 : rx_index_Q1H + 11'(ex_Q1H == EX_RECV && bulk_rx_valid);
    `N2A_DFF_RST(rx_index_Q1H, rx_index_Q1H_next, clk, rst)
    logic [15:0] rx_crc_Q1H_next;
    assign rx_crc_Q1H_next = (ex_Q1H == EX_DECODE) ? HB_CRC16_INIT : (rx_data ? hb_crc16_byte(rx_crc_Q1H, bulk_rx_byte) : rx_crc_Q1H);
    `N2A_DFF_RST_VAL(rx_crc_Q1H, rx_crc_Q1H_next, clk, rst, HB_CRC16_INIT)
    logic [7:0] rx_crc_hi_Q1H_next;
    assign rx_crc_hi_Q1H_next = (ex_Q1H == EX_RECV && bulk_rx_valid && rx_index_Q1H == 11'(req_burst)*11'd4) ? bulk_rx_byte : rx_crc_hi_Q1H;
    `N2A_DFF_RST(rx_crc_hi_Q1H, rx_crc_hi_Q1H_next, clk, rst)
    `N2A_DFF_RST_VAL(ex_Q1H, ex_next, clk, rst, EX_IDLE)
    `N2A_DFF_RST(token_Q1H, token_next, clk, rst)
    `N2A_DFF_RST(lease_Q1H, lease_next, clk, rst)
    `N2A_DFF_RST(resp_Q1H, resp_next, clk, rst)
    `N2A_DFF_RST(word_count_Q1H, word_count_next, clk, rst)
    `N2A_DFF_RST(word_index_Q1H, word_index_next, clk, rst)
    `N2A_DFF_RST(tx_index_Q1H, tx_index_next, clk, rst)
    `N2A_DFF_RST_VAL(tx_crc_Q1H, tx_crc_next, clk, rst, HB_CRC16_INIT)
    `N2A_DFF_RST(mem_wait_Q1H, mem_wait_next, clk, rst)
    `N2A_DFF_RST(payload_Q1H, payload_next, clk, rst)
    `N2A_DFF_RST_VAL(status_Q1H, status_next, clk, rst, HB_ST_OK)
    `N2A_DFF_RST(resp_data_Q1H, resp_data_next, clk, rst)
    logic [5:0] word_write_address;
    assign word_write_address = word_index_Q1H[5:0];
    logic [31:0] word_write_data;
    assign word_write_data = host_resp.rd_data;
    `N2A_MEM_WRITE(words_Q1H, clk, word_write, word_write_address, word_write_data)

    `N2A_ASSERT_ERROR_NEVER(n2l_hostbridge_frame_offset, clk, rst, frame_Q1H && frame_offset_Q1H > 12'd2400)
    `N2A_ASSERT_ERROR_NEVER(n2l_hostbridge_frame_write, clk, rst, frame_Q1H && host_req.cmd == MEM_CMD_WRITE)
    `N2A_ASSERT_ERROR_NEVER(n2l_hostbridge_word_index_overflow, clk, rst, word_index_Q1H > 7'(HB_MAX_BURST_WORDS))
endmodule
