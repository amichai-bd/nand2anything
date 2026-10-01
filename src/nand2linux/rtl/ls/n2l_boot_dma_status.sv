`include "src/common/rtl/macros.vh"

// A Q opcode is consumed by the dispatcher; bytes 1..8 enter here. A healthy
// query waits for all writes and older replies, then snapshots the committed
// cursor and streams one CRC-protected q reply. No admission while it is busy.
module n2l_boot_dma_status #(
    parameter int RX_GAP_CYCLES = 12_500_000,
    parameter int DRAIN_TIMEOUT_CYCLES = 12_500_000,
    parameter int TX_STALL_CYCLES = 12_500_000
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        start,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    input  logic [15:0] rx_errors,
    input  logic        link_fault,
    input  logic        manifest_valid,
    input  logic [31:0] generation,
    input  logic [31:0] committed_next_sequence,
    input  logic [1:0]  committed_next_role,
    input  logic [31:0] committed_next_offset,
    input  logic [1:0]  credits,
    input  logic        writes_drained,
    input  logic        earlier_replies_drained,
    input  logic        sdram_idle,
    input  logic        uart_rx_idle,
    output logic        ready,
    output logic        rx_done,
    output logic        tx_valid,
    output logic [7:0]  tx_byte,
    input  logic        tx_ready,
    output logic        tx_done,
    output logic        busy,
    output logic        fault
);
    typedef enum logic [2:0] {ST_IDLE, ST_RECEIVE, ST_DRAIN, ST_SEND, ST_FAULT} t_phase;
    typedef struct packed {
        t_phase phase;
        logic [3:0] rx_index;
        logic [4:0] tx_index;
        logic [23:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] query_generation;
        logic [31:0] reply_generation;
        logic [31:0] reply_sequence;
        logic [1:0]  reply_role;
        logic [31:0] reply_offset;
        logic [31:0] tx_crc;
    } t_state;

    t_state state_q, state_d;
    logic [31:0] complete_crc, final_tx_crc;

    `N2A_ASSERT_PARAM(g_status_gap,
        RX_GAP_CYCLES >= 2 && RX_GAP_CYCLES <= 16_777_215,
        "status RX gap must fit 24 bits")
    `N2A_ASSERT_PARAM(g_status_drain,
        DRAIN_TIMEOUT_CYCLES >= 2 && DRAIN_TIMEOUT_CYCLES <= 16_777_215,
        "status drain timeout must fit 24 bits")
    `N2A_ASSERT_PARAM(g_status_tx,
        TX_STALL_CYCLES >= 2 && TX_STALL_CYCLES <= 16_777_215,
        "status TX stall must fit 24 bits")

    assign complete_crc = {rx_byte, state_q.received_crc[23:0]};
    assign final_tx_crc = ~state_q.tx_crc;
    assign ready = !rst && state_q.phase == ST_IDLE &&
                   rx_errors == 16'b0 && !link_fault;
    assign rx_done = state_q.phase == ST_RECEIVE &&
                     state_q.rx_index == 4'd8 && rx_valid &&
                     rx_errors == 16'b0 && !link_fault;
    assign tx_valid = state_q.phase == ST_SEND && !fault;
    assign tx_done = tx_valid && tx_ready && state_q.tx_index == 5'd18;
    assign busy = state_q.phase != ST_IDLE;
    assign fault = state_q.phase == ST_FAULT ||
                   rx_errors != 16'b0 || link_fault;

    always_comb begin
        tx_byte = 8'b0;
        case (state_q.tx_index)
            5'd0: tx_byte = 8'h71;
            5'd1, 5'd2, 5'd3, 5'd4:
                tx_byte = state_q.reply_generation[
                    8*(int'(state_q.tx_index)-1) +: 8];
            5'd5, 5'd6, 5'd7, 5'd8:
                tx_byte = state_q.reply_sequence[
                    8*(int'(state_q.tx_index)-5) +: 8];
            5'd9: tx_byte = {6'b0, state_q.reply_role};
            5'd10, 5'd11, 5'd12, 5'd13:
                tx_byte = state_q.reply_offset[
                    8*(int'(state_q.tx_index)-10) +: 8];
            5'd14: tx_byte = 8'd2;
            5'd15, 5'd16, 5'd17, 5'd18:
                tx_byte = final_tx_crc[8*(int'(state_q.tx_index)-15) +: 8];
            default: ;
        endcase
    end

    always_comb begin
        state_d = state_q;
        if (rx_errors != 16'b0 || link_fault || (start && !ready))
            state_d.phase = ST_FAULT;
        else if (!fault) begin
            case (state_q.phase)
                ST_IDLE: begin
                    if (rx_valid) state_d.phase = ST_FAULT;
                    else if (start) begin
                        if (!manifest_valid || generation == 32'b0)
                            state_d.phase = ST_FAULT;
                        else begin
                            state_d.phase = ST_RECEIVE;
                            state_d.rx_index = 4'd1;
                            state_d.age = 24'b0;
                            state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                                32'hffffffff, 8'h51);
                            state_d.query_generation = 32'b0;
                            state_d.received_crc = 32'b0;
                        end
                    end
                end
                ST_RECEIVE: begin
                    if (!manifest_valid || generation == 32'b0) begin
                        state_d.phase = ST_FAULT;
                    end else if (!rx_valid) begin
                        if (state_q.age >= 24'(RX_GAP_CYCLES - 1))
                            state_d.phase = ST_FAULT;
                        else state_d.age = state_q.age + 24'd1;
                    end else begin
                        state_d.age = 24'b0;
                        if (state_q.rx_index <= 4'd4) begin
                            state_d.query_generation[
                                8*(int'(state_q.rx_index)-1) +: 8] = rx_byte;
                            state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                                state_q.rx_crc, rx_byte);
                        end else begin
                            state_d.received_crc[
                                8*(int'(state_q.rx_index)-5) +: 8] = rx_byte;
                        end
                        if (state_q.rx_index == 4'd8) begin
                            if (complete_crc != ~state_q.rx_crc ||
                                state_q.query_generation != generation)
                                state_d.phase = ST_FAULT;
                            else state_d.phase = ST_DRAIN;
                        end else state_d.rx_index = state_q.rx_index + 4'd1;
                    end
                end
                ST_DRAIN: begin
                    if (rx_valid || !manifest_valid ||
                        generation != state_q.query_generation)
                        state_d.phase = ST_FAULT;
                    else if (writes_drained && earlier_replies_drained &&
                             sdram_idle && uart_rx_idle && credits == 2'd2) begin
                        state_d.phase = ST_SEND;
                        state_d.reply_generation = generation;
                        state_d.reply_sequence = committed_next_sequence;
                        state_d.reply_role = committed_next_role;
                        state_d.reply_offset = committed_next_offset;
                        state_d.tx_index = 5'b0;
                        state_d.tx_crc = 32'hffffffff;
                        state_d.age = 24'b0;
                    end else if (state_q.age >= 24'(DRAIN_TIMEOUT_CYCLES - 1))
                        state_d.phase = ST_FAULT;
                    else state_d.age = state_q.age + 24'd1;
                end
                ST_SEND: begin
                    if (rx_valid || !manifest_valid ||
                        generation != state_q.reply_generation)
                        state_d.phase = ST_FAULT;
                    else if (tx_ready) begin
                        state_d.age = 24'b0;
                        if (state_q.tx_index <= 5'd14)
                            state_d.tx_crc = n2l_boot_dma_pkg::crc32_byte(
                                state_q.tx_crc, tx_byte);
                        if (state_q.tx_index == 5'd18)
                            state_d.phase = ST_IDLE;
                        else state_d.tx_index = state_q.tx_index + 5'd1;
                    end else if (state_q.age >= 24'(TX_STALL_CYCLES - 1))
                        state_d.phase = ST_FAULT;
                    else state_d.age = state_q.age + 24'd1;
                end
                default: state_d.phase = ST_FAULT;
            endcase
        end
    end

    `N2A_DFF_RST(state_q, state_d, clk, rst)
endmodule
