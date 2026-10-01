`include "src/common/rtl/macros.vh"

// CPU-free UART byte-stream to 16-byte SDRAM-line DMA. Full receive
// buffers make the announced credits real storage reservations. The byte
// transport is supplied by a UART PHY in the integration fixture/top.
module n2p_dma #(
    parameter int BIT_CLOCKS = 13,
    parameter int SLOT_COUNT = 2
) (
    input  logic         clk,
    input  logic         rst,
    input  logic         initialized,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_frame_errors,
    output logic         tx_valid,
    output logic [7:0]   tx_byte,
    output logic         fault,
    output logic         request_valid,
    output logic         request_write,
    output logic [25:0]  request_address,
    output logic [127:0] request_data,
    output logic [15:0]  request_mask,
    input  logic         request_ready,
    input  logic         response_valid,
    input  logic [127:0] response_data,
    input  logic         sdram_idle,
    output logic [31:0]  committed_frames,
    output logic [31:0]  line_writes,
    output logic [31:0]  line_reads,
    output logic [31:0]  wait_cycles,
    output logic         verified
);
    import n2p_dma_pkg::*;

    localparam int CHAR_CLOCKS = BIT_CLOCKS * 10;
    localparam int SLOT_W = $clog2(SLOT_COUNT);
    localparam logic [7:0] CMD_WRITE = 8'h57;
    localparam logic [7:0] CMD_READ = 8'h52;
    localparam logic [7:0] CMD_VERIFY = 8'h56;
    localparam logic [7:0] RSP_CREDIT = 8'h43;
    localparam logic [7:0] RSP_ACK = 8'h41;
    localparam logic [7:0] RSP_NAK = 8'h4e;
    localparam logic [7:0] RSP_DATA = 8'h44;
    localparam logic [7:0] RSP_VERIFY = 8'h76;

    typedef enum logic [3:0] {
        RX_OP, RX_SEQ, RX_ADDR, RX_LEN, RX_DATA, RX_EXPECT, RX_CRC
    } t_rx_phase;
    typedef enum logic [3:0] {
        ENG_IDLE, ENG_W_RAM, ENG_W_CAPTURE, ENG_W_REQ, ENG_W_WAIT,
        ENG_R_REQ, ENG_R_WAIT, ENG_V_REQ, ENG_V_WAIT, ENG_V_BYTES
    } t_eng_phase;
    typedef enum logic [3:0] {
        TX_IDLE, TX_INIT_COUNT, TX_ACK_SEQ, TX_ACK_CREDIT,
        TX_R_SEQ, TX_R_LEN0, TX_R_LEN1, TX_R_DATA,
        TX_R_CRC0, TX_R_CRC1, TX_R_CRC2, TX_R_CRC3, TX_V_BYTES
    } t_tx_phase;

    typedef struct packed {
        t_rx_phase rx_phase;
        logic rx_is_write;
        logic rx_is_verify;
        logic [SLOT_W-1:0] rx_slot;
        logic [7:0] rx_seq;
        logic [31:0] rx_addr;
        logic [15:0] rx_len;
        logic [31:0] rx_verify_len;
        logic [127:0] rx_verify_expected;
        logic [8:0] rx_count;
        logic [2:0] rx_field;
        logic [31:0] rx_crc;
        logic [31:0] rx_expected;
        logic [7:0] next_write_seq;
        logic [SLOT_COUNT-1:0] slot_free;
        logic [SLOT_COUNT-1:0] slot_pending;
        logic [SLOT_COUNT-1:0] reply_pending;
        logic [SLOT_COUNT-1:0] reply_nak;
        logic [SLOT_COUNT-1:0][7:0] slot_seq;
        logic [SLOT_COUNT-1:0][25:0] slot_addr;
        logic [SLOT_W-1:0] alloc_slot;
        logic [SLOT_W-1:0] commit_slot;
        logic [SLOT_W-1:0] reply_slot;
        t_eng_phase eng_phase;
        logic [SLOT_W-1:0] eng_slot;
        logic [8:0] eng_index;
        logic [127:0] eng_line;
        logic eng_saw_busy;
        logic [31:0] committed_frames;
        logic [31:0] line_writes;
        logic [31:0] line_reads;
        logic [31:0] wait_cycles;
        logic read_pending;
        logic read_active;
        logic [7:0] read_seq;
        logic [25:0] read_addr;
        logic [15:0] read_len;
        logic [15:0] read_sent;
        logic read_line_valid;
        logic [127:0] read_line;
        logic [31:0] read_crc;
        logic verify_pending;
        logic verify_active;
        logic verify_reply;
        logic verified;
        logic [7:0] verify_seq;
        logic [25:0] verify_addr;
        logic [31:0] verify_len;
        logic [31:0] verify_scanned;
        logic [31:0] verify_epoch;
        logic [127:0] verify_expected;
        logic [127:0] verify_digest;
        logic [127:0] verify_line;
        logic [3:0] verify_byte;
        logic [4:0] verify_tx_index;
        logic [31:0] verify_tx_crc;
        t_tx_phase tx_phase;
        logic [SLOT_W-1:0] tx_reply_slot;
        logic [15:0] tx_gap;
        logic announced;
        logic fault;
    } t_state;

    localparam t_state RESET_STATE = '{rx_phase:RX_OP, eng_phase:ENG_IDLE,
        tx_phase:TX_IDLE, slot_free:{SLOT_COUNT{1'b1}}, default:'0};
    t_state state_q;
    t_state state_d;
    logic [SLOT_W+7:0] ram_write_address;
    logic [SLOT_W+7:0] ram_read_address;
    logic [7:0] ram_read_data;
    logic ram_write_enable;
    logic [7:0] tx_next_byte;
    logic tx_next_valid;
    logic [31:0] received_crc;
    logic write_address_ok;
    logic read_address_ok;
    logic verify_address_ok;
    logic [7:0] verify_reply_byte;
    logic [31:0] verify_tx_crc_final;

    `N2A_ASSERT_PARAM(g_bit_clocks, BIT_CLOCKS >= 6 && BIT_CLOCKS <= 6553,
        "n2p_dma BIT_CLOCKS outside bounded UART experiment range")
    `N2A_ASSERT_PARAM(g_slots, SLOT_COUNT >= 2 && SLOT_COUNT <= 32 &&
        ((SLOT_COUNT & (SLOT_COUNT-1)) == 0),
        "n2p_dma SLOT_COUNT must be a power of two in [2,32]")

    assign ram_write_address = {state_q.rx_slot, state_q.rx_count[7:0]};
    assign ram_read_address = {state_q.eng_slot, state_q.eng_index[7:0]};
    assign ram_write_enable = rx_valid && !state_q.fault &&
                              state_q.rx_phase == RX_DATA && state_q.rx_is_write;
    n2a_sdp_ram #(.DATA_WIDTH(8), .DEPTH(SLOT_COUNT*FRAME_BYTES),
                   .ADDR_WIDTH(SLOT_W+8)) u_frame_ram (
        .clk_i(clk), .write_enable_i(ram_write_enable),
        .write_address_i(ram_write_address), .write_data_i(rx_byte),
        .read_address_i(ram_read_address), .read_data_o(ram_read_data)
    );

    assign received_crc = {rx_byte, state_q.rx_expected[23:0]};
    assign write_address_ok = state_q.rx_addr[31:26] == 6'b0 &&
                              state_q.rx_addr[7:0] == 8'b0 &&
                              state_q.rx_addr <= 32'(SDRAM_BYTES-FRAME_BYTES);
    assign read_address_ok = state_q.rx_addr[31:26] == 6'b0 &&
                             state_q.rx_addr[3:0] == 4'b0 &&
                             state_q.rx_len >= 16'd16 &&
                             state_q.rx_len[3:0] == 4'b0 &&
                             state_q.rx_addr + {16'b0,state_q.rx_len} < 32'(SDRAM_BYTES+1);
    assign verify_address_ok = state_q.rx_addr[31:26] == 6'b0 &&
        state_q.rx_addr[3:0] == 0 && state_q.rx_verify_len >= 32'd16 &&
        state_q.rx_verify_len[3:0] == 0 &&
        ({1'b0,state_q.rx_addr} + {1'b0,state_q.rx_verify_len}) <= 33'(SDRAM_BYTES);

    assign fault = state_q.fault;
    assign committed_frames = state_q.committed_frames;
    assign line_writes = state_q.line_writes;
    assign line_reads = state_q.line_reads;
    assign wait_cycles = state_q.wait_cycles;
    assign verified = state_q.verified;
    assign request_valid = state_q.eng_phase == ENG_W_REQ ||
                           state_q.eng_phase == ENG_R_REQ || state_q.eng_phase == ENG_V_REQ;
    assign request_write = state_q.eng_phase == ENG_W_REQ;
    assign request_address = request_write ?
        state_q.slot_addr[state_q.eng_slot] + 26'(state_q.eng_index - 9'(LINE_BYTES)) :
        state_q.eng_phase == ENG_R_REQ ? state_q.read_addr + 26'(state_q.read_sent) :
        state_q.verify_addr + 26'(state_q.verify_scanned);
    assign request_data = state_q.eng_line;
    assign request_mask = 16'hffff;
    assign tx_valid = tx_next_valid;
    assign tx_byte = tx_next_byte;
    assign verify_tx_crc_final = ~state_q.verify_tx_crc;

    always_comb begin
        verify_reply_byte = 8'b0;
        case (state_q.verify_tx_index)
            5'd0: verify_reply_byte = state_q.verify_seq;
            5'd1: verify_reply_byte = {7'b0, state_q.verify_digest == state_q.verify_expected};
            5'd2, 5'd3, 5'd4, 5'd5:
                verify_reply_byte = state_q.verify_epoch[8*(int'(state_q.verify_tx_index)-2) +: 8];
            5'd6, 5'd7, 5'd8, 5'd9, 5'd10, 5'd11, 5'd12, 5'd13,
            5'd14, 5'd15, 5'd16, 5'd17, 5'd18, 5'd19, 5'd20, 5'd21:
                verify_reply_byte = state_q.verify_digest[8*(int'(state_q.verify_tx_index)-6) +: 8];
            5'd22, 5'd23, 5'd24, 5'd25:
                verify_reply_byte = verify_tx_crc_final[8*(int'(state_q.verify_tx_index)-22) +: 8];
            default: ;
        endcase
    end

    always_comb begin
        state_d = state_q;
        tx_next_valid = 1'b0;
        tx_next_byte = 8'b0;

        if (state_q.tx_gap != 0) state_d.tx_gap = state_q.tx_gap - 16'd1;

        if (rx_frame_errors != 0) state_d.fault = 1'b1;
        if (rx_valid && initialized && !state_q.fault && rx_frame_errors == 0) begin
            case (state_q.rx_phase)
                RX_OP: begin
                    if (rx_byte == CMD_WRITE &&
                        state_q.slot_free[state_q.alloc_slot] &&
                        !state_q.reply_pending[state_q.alloc_slot] &&
                        !state_q.read_active && !state_q.read_pending &&
                        !state_q.verify_active) begin
                        state_d.rx_is_write = 1'b1;
                        state_d.rx_is_verify = 1'b0;
                        state_d.verified = 1'b0;
                        state_d.rx_slot = state_q.alloc_slot;
                        state_d.alloc_slot = state_q.alloc_slot + SLOT_W'(1);
                        state_d.slot_free[state_d.rx_slot] = 1'b0;
                        state_d.reply_nak[state_d.rx_slot] = 1'b0;
                        state_d.rx_phase = RX_SEQ;
                        state_d.rx_crc = 32'hffffffff;
                        state_d.rx_addr = 0;
                    end else if (rx_byte == CMD_READ && !state_q.read_active &&
                                 !state_q.read_pending && state_q.slot_free == {SLOT_COUNT{1'b1}} &&
                                 state_q.slot_pending == 0 && state_q.reply_pending == 0 &&
                                 !state_q.verify_active) begin
                        state_d.rx_is_write = 1'b0;
                        state_d.rx_is_verify = 1'b0;
                        state_d.rx_phase = RX_SEQ;
                        state_d.rx_crc = 32'hffffffff;
                        state_d.rx_addr = 0;
                    end else if (rx_byte == CMD_VERIFY && !state_q.read_active &&
                                 !state_q.read_pending && state_q.slot_free == {SLOT_COUNT{1'b1}} &&
                                 state_q.slot_pending == 0 && state_q.reply_pending == 0 &&
                                 !state_q.verify_active) begin
                        state_d.rx_is_write = 1'b0;
                        state_d.rx_is_verify = 1'b1;
                        state_d.rx_phase = RX_SEQ;
                        state_d.rx_crc = 32'hffffffff;
                        state_d.rx_addr = 0;
                        state_d.rx_verify_len = 0;
                    end else state_d.fault = 1'b1;
                end
                RX_SEQ: begin
                    state_d.rx_seq = rx_byte;
                    state_d.rx_crc = crc_byte(state_q.rx_crc, rx_byte);
                    state_d.rx_field = 0;
                    state_d.rx_phase = RX_ADDR;
                    if (state_q.rx_is_write && rx_byte != state_q.next_write_seq)
                        state_d.fault = 1'b1;
                end
                RX_ADDR: begin
                    state_d.rx_addr[8*state_q.rx_field +: 8] = rx_byte;
                    state_d.rx_crc = crc_byte(state_q.rx_crc, rx_byte);
                    if (state_q.rx_field == 3) begin
                        state_d.rx_field = 0;
                        state_d.rx_count = 0;
                        state_d.rx_phase = state_q.rx_is_write ? RX_DATA : RX_LEN;
                    end else state_d.rx_field = state_q.rx_field + 3'd1;
                end
                RX_LEN: begin
                    if (state_q.rx_is_verify)
                        state_d.rx_verify_len[8*state_q.rx_field +: 8] = rx_byte;
                    else state_d.rx_len[8*state_q.rx_field +: 8] = rx_byte;
                    state_d.rx_crc = crc_byte(state_q.rx_crc, rx_byte);
                    if (state_q.rx_field == (state_q.rx_is_verify ? 3'd3 : 3'd1)) begin
                        state_d.rx_field = 0;
                        state_d.rx_expected = 0;
                        state_d.rx_phase = state_q.rx_is_verify ? RX_EXPECT : RX_CRC;
                    end else state_d.rx_field = state_q.rx_field + 3'd1;
                end
                RX_EXPECT: begin
                    state_d.rx_verify_expected[8*state_q.rx_count[3:0] +: 8] = rx_byte;
                    state_d.rx_crc = crc_byte(state_q.rx_crc, rx_byte);
                    state_d.rx_count = state_q.rx_count + 9'd1;
                    if (state_q.rx_count == 9'd15) state_d.rx_phase = RX_CRC;
                end
                RX_DATA: begin
                    state_d.rx_crc = crc_byte(state_q.rx_crc, rx_byte);
                    if (state_q.rx_count == 9'(FRAME_BYTES-1)) begin
                        state_d.rx_field = 0;
                        state_d.rx_expected = 0;
                        state_d.rx_phase = RX_CRC;
                    end
                    state_d.rx_count = state_q.rx_count + 9'd1;
                end
                RX_CRC: begin
                    state_d.rx_expected[8*state_q.rx_field +: 8] = rx_byte;
                    if (state_q.rx_field == 3) begin
                        state_d.rx_phase = RX_OP;
                        if (state_q.rx_is_write) begin
                            state_d.slot_seq[state_q.rx_slot] = state_q.rx_seq;
                            state_d.next_write_seq = state_q.next_write_seq + 8'd1;
                            if ((received_crc == ~state_q.rx_crc) && write_address_ok) begin
                                state_d.slot_addr[state_q.rx_slot] = state_q.rx_addr[25:0];
                                state_d.slot_pending[state_q.rx_slot] = 1'b1;
                            end else begin
                                state_d.reply_nak[state_q.rx_slot] = 1'b1;
                                state_d.slot_pending[state_q.rx_slot] = 1'b1;
                            end
                        end else if (state_q.rx_is_verify &&
                                     received_crc == ~state_q.rx_crc && verify_address_ok) begin
                            state_d.verify_active = 1'b1;
                            state_d.verify_pending = 1'b1;
                            state_d.verify_seq = state_q.rx_seq;
                            state_d.verify_addr = state_q.rx_addr[25:0];
                            state_d.verify_len = state_q.rx_verify_len;
                            state_d.verify_scanned = 0;
                            state_d.verify_digest = 0;
                            state_d.verify_expected = state_q.rx_verify_expected;
                            state_d.verify_epoch = state_q.committed_frames;
                            state_d.verified = 1'b0;
                        end else if (!state_q.rx_is_verify &&
                                     received_crc == ~state_q.rx_crc && read_address_ok) begin
                            state_d.read_pending = 1'b1;
                            state_d.read_active = 1'b1;
                            state_d.read_seq = state_q.rx_seq;
                            state_d.read_addr = state_q.rx_addr[25:0];
                            state_d.read_len = state_q.rx_len;
                            state_d.read_sent = 0;
                            state_d.read_crc = 32'hffffffff;
                        end else state_d.fault = 1'b1;
                    end else state_d.rx_field = state_q.rx_field + 3'd1;
                end
                default: state_d.fault = 1'b1;
            endcase
        end else if (rx_valid && !initialized) state_d.fault = 1'b1;

        case (state_q.eng_phase)
            ENG_IDLE: begin
                if (state_q.slot_pending[state_q.commit_slot]) begin
                    state_d.eng_slot = state_q.commit_slot;
                    state_d.slot_pending[state_d.eng_slot] = 1'b0;
                    state_d.commit_slot = state_q.commit_slot + SLOT_W'(1);
                    if (state_q.reply_nak[state_d.eng_slot]) begin
                        state_d.slot_free[state_d.eng_slot] = 1'b1;
                        state_d.reply_pending[state_d.eng_slot] = 1'b1;
                    end else begin
                        state_d.eng_index = 0;
                        state_d.eng_line = 0;
                        state_d.eng_phase = ENG_W_RAM;
                    end
                end else if (state_q.read_pending && !state_q.read_line_valid) begin
                    state_d.eng_phase = ENG_R_REQ;
                    state_d.read_pending = 1'b0;
                end else if (state_q.verify_pending) begin
                    state_d.eng_phase = ENG_V_REQ;
                    state_d.verify_pending = 1'b0;
                end
            end
            ENG_W_RAM: state_d.eng_phase = ENG_W_CAPTURE;
            ENG_W_CAPTURE: begin
                state_d.eng_line[8*state_q.eng_index[3:0] +: 8] = ram_read_data;
                state_d.eng_index = state_q.eng_index + 9'd1;
                if (state_q.eng_index[3:0] == 4'd15) state_d.eng_phase = ENG_W_REQ;
                else state_d.eng_phase = ENG_W_RAM;
            end
            ENG_W_REQ: begin
                if (request_ready) begin
                    state_d.eng_saw_busy = 1'b0;
                    state_d.eng_phase = ENG_W_WAIT;
                    state_d.line_writes = state_q.line_writes + 32'd1;
                end else state_d.wait_cycles = state_q.wait_cycles + 32'd1;
            end
            ENG_W_WAIT: begin
                if (!sdram_idle) state_d.eng_saw_busy = 1'b1;
                if (state_q.eng_saw_busy && sdram_idle) begin
                    if (state_q.eng_index == 9'(FRAME_BYTES)) begin
                        state_d.slot_free[state_q.eng_slot] = 1'b1;
                        state_d.reply_nak[state_q.eng_slot] = 1'b0;
                        state_d.reply_pending[state_q.eng_slot] = 1'b1;
                        state_d.committed_frames = state_q.committed_frames + 32'd1;
                        state_d.eng_phase = ENG_IDLE;
                    end else begin
                        state_d.eng_line = 0;
                        state_d.eng_phase = ENG_W_RAM;
                    end
                end else state_d.wait_cycles = state_q.wait_cycles + 32'd1;
            end
            ENG_R_REQ: begin
                if (request_ready) begin
                    state_d.eng_phase = ENG_R_WAIT;
                    state_d.line_reads = state_q.line_reads + 32'd1;
                end else state_d.wait_cycles = state_q.wait_cycles + 32'd1;
            end
            ENG_R_WAIT: begin
                if (response_valid) begin
                    state_d.read_line = response_data;
                    state_d.read_line_valid = 1'b1;
                    state_d.eng_phase = ENG_IDLE;
                end else state_d.wait_cycles = state_q.wait_cycles + 32'd1;
            end
            ENG_V_REQ: begin
                if (request_ready) begin
                    state_d.eng_phase = ENG_V_WAIT;
                    state_d.line_reads = state_q.line_reads + 32'd1;
                end else state_d.wait_cycles = state_q.wait_cycles + 32'd1;
            end
            ENG_V_WAIT: begin
                if (response_valid) begin
                    state_d.verify_line = response_data;
                    state_d.verify_byte = 0;
                    state_d.eng_phase = ENG_V_BYTES;
                end else state_d.wait_cycles = state_q.wait_cycles + 32'd1;
            end
            ENG_V_BYTES: begin
                state_d.verify_digest = crc128_byte(state_q.verify_digest,
                    state_q.verify_line[8*state_q.verify_byte +: 8]);
                if (state_q.verify_byte == 4'd15) begin
                    state_d.verify_scanned = state_q.verify_scanned + 32'd16;
                    if (state_q.verify_scanned + 32'd16 == state_q.verify_len) begin
                        state_d.verify_reply = 1'b1;
                        state_d.verified = state_d.verify_digest == state_q.verify_expected;
                        state_d.eng_phase = ENG_IDLE;
                    end else state_d.eng_phase = ENG_V_REQ;
                end else state_d.verify_byte = state_q.verify_byte + 4'd1;
            end
            default: state_d.fault = 1'b1;
        endcase

        if (state_q.tx_gap == 0 && initialized && !state_q.fault) begin
            case (state_q.tx_phase)
                TX_IDLE: begin
                    if (!state_q.announced) begin
                        tx_next_valid = 1'b1;
                        tx_next_byte = RSP_CREDIT;
                        state_d.tx_phase = TX_INIT_COUNT;
                    end else if (state_q.reply_pending[state_q.reply_slot]) begin
                        state_d.tx_reply_slot = state_q.reply_slot;
                        tx_next_valid = 1'b1;
                        tx_next_byte = state_q.reply_nak[state_d.tx_reply_slot] ? RSP_NAK : RSP_ACK;
                        state_d.tx_phase = TX_ACK_SEQ;
                    end else if (state_q.read_active && state_q.read_sent == 0) begin
                        tx_next_valid = 1'b1;
                        tx_next_byte = RSP_DATA;
                        state_d.tx_phase = TX_R_SEQ;
                    end else if (state_q.verify_reply) begin
                        tx_next_valid = 1'b1;
                        tx_next_byte = RSP_VERIFY;
                        state_d.verify_tx_index = 0;
                        state_d.verify_tx_crc = 32'hffffffff;
                        state_d.tx_phase = TX_V_BYTES;
                    end
                end
                TX_INIT_COUNT: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = 8'(SLOT_COUNT);
                    state_d.announced = 1'b1;
                    state_d.tx_phase = TX_IDLE;
                end
                TX_ACK_SEQ: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = state_q.slot_seq[state_q.tx_reply_slot];
                    state_d.tx_phase = TX_ACK_CREDIT;
                end
                TX_ACK_CREDIT: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = 8'd1;
                    state_d.reply_pending[state_q.tx_reply_slot] = 1'b0;
                    state_d.reply_slot = state_q.reply_slot + SLOT_W'(1);
                    state_d.tx_phase = TX_IDLE;
                end
                TX_R_SEQ: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = state_q.read_seq;
                    state_d.read_crc = crc_byte(state_q.read_crc, tx_next_byte);
                    state_d.tx_phase = TX_R_LEN0;
                end
                TX_R_LEN0: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = state_q.read_len[7:0];
                    state_d.read_crc = crc_byte(state_q.read_crc, tx_next_byte);
                    state_d.tx_phase = TX_R_LEN1;
                end
                TX_R_LEN1: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = state_q.read_len[15:8];
                    state_d.read_crc = crc_byte(state_q.read_crc, tx_next_byte);
                    state_d.tx_phase = TX_R_DATA;
                end
                TX_R_DATA: begin
                    if (state_q.read_line_valid) begin
                        tx_next_valid = 1'b1;
                        tx_next_byte = state_q.read_line[8*state_q.read_sent[3:0] +: 8];
                        state_d.read_crc = crc_byte(state_q.read_crc, tx_next_byte);
                        state_d.read_sent = state_q.read_sent + 16'd1;
                        if (state_q.read_sent[3:0] == 4'd15) begin
                            state_d.read_line_valid = 1'b0;
                            if (state_q.read_sent + 16'd1 < state_q.read_len)
                                state_d.read_pending = 1'b1;
                        end
                        if (state_q.read_sent + 16'd1 == state_q.read_len)
                            state_d.tx_phase = TX_R_CRC0;
                    end
                end
                TX_R_CRC0: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = ~state_q.read_crc[7:0];
                    state_d.tx_phase = TX_R_CRC1;
                end
                TX_R_CRC1: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = ~state_q.read_crc[15:8];
                    state_d.tx_phase = TX_R_CRC2;
                end
                TX_R_CRC2: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = ~state_q.read_crc[23:16];
                    state_d.tx_phase = TX_R_CRC3;
                end
                TX_R_CRC3: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = ~state_q.read_crc[31:24];
                    state_d.read_active = 1'b0;
                    state_d.tx_phase = TX_IDLE;
                end
                TX_V_BYTES: begin
                    tx_next_valid = 1'b1;
                    tx_next_byte = verify_reply_byte;
                    if (state_q.verify_tx_index < 5'd22)
                        state_d.verify_tx_crc = crc_byte(state_q.verify_tx_crc, tx_next_byte);
                    if (state_q.verify_tx_index == 5'd25) begin
                        state_d.verify_reply = 1'b0;
                        state_d.verify_active = 1'b0;
                        state_d.tx_phase = TX_IDLE;
                    end else state_d.verify_tx_index = state_q.verify_tx_index + 5'd1;
                end
                default: state_d.fault = 1'b1;
            endcase
            if (tx_next_valid) state_d.tx_gap = 16'(CHAR_CLOCKS-1);
        end
        if (state_d.fault) state_d.verified = 1'b0;
    end

    `N2A_DFF_RST_VAL(state_q, state_d, clk, rst, RESET_STATE)
endmodule
