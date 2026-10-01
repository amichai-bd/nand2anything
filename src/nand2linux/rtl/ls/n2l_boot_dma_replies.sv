`include "src/common/rtl/macros.vh"

// Two ordered write-result slots are paired with the two physical RX slots.
// A logical credit returns only after its a reply has left the UART shifter.
// M uses the same TX port and grants both credits after its reply drains.
module n2l_boot_dma_replies #(
    parameter int TX_STALL_CYCLES = 12_500_000
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        manifest_result_valid,
    input  logic        manifest_result_accepted,
    input  logic [31:0] manifest_result_generation,
    input  logic        write_start,
    input  logic [31:0] write_generation,
    input  logic        write_frame_done,
    input  logic        write_frame_accepted,
    input  logic [15:0] write_frame_sequence,
    input  logic        reject_valid,
    input  logic [15:0] reject_sequence,
    output logic        reject_ready,
    input  logic        commit_valid,
    input  logic [31:0] commit_generation,
    input  logic [15:0] commit_sequence,
    output logic        commit_ready,
    input  logic [15:0] rx_errors,
    input  logic        link_fault,
    output logic [1:0]  credits,
    output logic        queue_empty,
    output logic        idle,
    output logic        manifest_reply_done,
    output logic        tx_valid,
    output logic [7:0]  tx_byte,
    input  logic        tx_ready,
    input  logic        tx_drained,
    output logic        fault
);
    typedef enum logic [2:0] {
        TX_IDLE, TX_MANIFEST, TX_WRITE, TX_DRAIN_MANIFEST,
        TX_DRAIN_WRITE
    } t_tx_phase;
    typedef struct packed {
        logic        complete;
        logic        accepted;
        logic        ready;
        logic        reject_cleared;
        logic [15:0] seq_num;
        logic [31:0] generation;
    } t_entry;
    typedef struct packed {
        t_entry [1:0] entry;
        logic        head;
        logic        tail;
        logic        rx_slot;
        logic        rx_busy;
        logic [1:0]  count;
        logic [1:0]  credits;
        logic        manifest_pending;
        logic        manifest_accepted;
        logic [31:0] manifest_generation;
        t_tx_phase   tx_phase;
        logic [3:0]  tx_index;
        logic [31:0] tx_crc;
        logic [23:0] tx_age;
        logic        fault;
    } t_state;

    t_state state_q, state_d;
    logic [31:0] final_crc;

    `N2A_ASSERT_PARAM(g_reply_timeout,
        TX_STALL_CYCLES >= 2 && TX_STALL_CYCLES <= 16_777_215,
        "boot DMA TX timeout must fit 24 bits")

    assign credits = state_q.fault ? 2'b0 : state_q.credits;
    assign fault = state_q.fault || rx_errors != 16'b0 || link_fault;
    assign queue_empty = !fault && state_q.tx_phase == TX_IDLE &&
                  !state_q.manifest_pending && state_q.count == 2'b0 &&
                  !state_q.rx_busy;
    assign idle = queue_empty && tx_drained;
    assign manifest_reply_done = !fault &&
        state_q.tx_phase == TX_DRAIN_MANIFEST && tx_drained;
    assign tx_valid = !fault &&
        (state_q.tx_phase == TX_MANIFEST || state_q.tx_phase == TX_WRITE);
    assign final_crc = ~state_q.tx_crc;

    always_comb begin
        reject_ready = 1'b0;
        commit_ready = 1'b0;
        for (int slot = 0; slot < 2; slot++) begin
            if (reject_valid && !fault && state_q.entry[slot].complete &&
                !state_q.entry[slot].accepted &&
                !state_q.entry[slot].reject_cleared &&
                state_q.entry[slot].seq_num == reject_sequence)
                reject_ready = 1'b1;
            if (commit_valid && !fault && state_q.entry[slot].complete &&
                state_q.entry[slot].accepted && !state_q.entry[slot].ready &&
                state_q.entry[slot].seq_num == commit_sequence &&
                state_q.entry[slot].generation == commit_generation)
                commit_ready = 1'b1;
        end
    end

    always_comb begin
        tx_byte = 8'b0;
        if (state_q.tx_phase == TX_MANIFEST) begin
            case (state_q.tx_index)
                4'd0: tx_byte = 8'h6d;
                4'd1: tx_byte = {7'b0, state_q.manifest_accepted};
                4'd2, 4'd3, 4'd4, 4'd5:
                    tx_byte = state_q.manifest_generation[
                        8*(int'(state_q.tx_index)-2) +: 8];
                4'd6: tx_byte = state_q.manifest_accepted ? 8'd2 : 8'd0;
                4'd7, 4'd8, 4'd9, 4'd10:
                    tx_byte = final_crc[8*(int'(state_q.tx_index)-7) +: 8];
                default: ;
            endcase
        end else if (state_q.tx_phase == TX_WRITE) begin
            case (state_q.tx_index)
                4'd0: tx_byte = 8'h61;
                4'd1, 4'd2, 4'd3, 4'd4:
                    tx_byte = state_q.entry[state_q.head].generation[
                        8*(int'(state_q.tx_index)-1) +: 8];
                4'd5, 4'd6:
                    tx_byte = state_q.entry[state_q.head].seq_num[
                        8*(int'(state_q.tx_index)-5) +: 8];
                4'd7: tx_byte = {7'b0, state_q.entry[state_q.head].accepted};
                4'd8: tx_byte = 8'd1;
                4'd9, 4'd10, 4'd11, 4'd12:
                    tx_byte = final_crc[8*(int'(state_q.tx_index)-9) +: 8];
                default: ;
            endcase
        end
    end

    always_comb begin
        state_d = state_q;
        if (rx_errors != 16'b0 || link_fault) state_d.fault = 1'b1;
        if (!fault) begin
            if (manifest_result_valid) begin
                if (state_q.manifest_pending || state_q.tx_phase != TX_IDLE ||
                    state_q.count != 2'b0 || state_q.rx_busy ||
                    (manifest_result_accepted &&
                     manifest_result_generation == 32'b0) ||
                    (!manifest_result_accepted &&
                     manifest_result_generation != 32'b0))
                    state_d.fault = 1'b1;
                else begin
                    state_d.manifest_pending = 1'b1;
                    state_d.manifest_accepted = manifest_result_accepted;
                    state_d.manifest_generation = manifest_result_generation;
                    state_d.credits = 2'b0;
                end
            end

            if (reject_valid) begin
                if (!reject_ready) state_d.fault = 1'b1;
                else begin
                    for (int slot = 0; slot < 2; slot++)
                        if (state_q.entry[slot].complete &&
                            !state_q.entry[slot].accepted &&
                            !state_q.entry[slot].reject_cleared &&
                            state_q.entry[slot].seq_num == reject_sequence)
                            state_d.entry[slot].reject_cleared = 1'b1;
                end
            end
            if (commit_valid) begin
                if (!commit_ready) state_d.fault = 1'b1;
                else begin
                    for (int slot = 0; slot < 2; slot++)
                        if (state_q.entry[slot].complete &&
                            state_q.entry[slot].accepted &&
                            !state_q.entry[slot].ready &&
                            state_q.entry[slot].seq_num == commit_sequence &&
                            state_q.entry[slot].generation == commit_generation)
                            state_d.entry[slot].ready = 1'b1;
                end
            end
            if (write_frame_done) begin
                if (!state_q.rx_busy) state_d.fault = 1'b1;
                else begin
                    for (int slot = 0; slot < 2; slot++)
                        if (slot != int'(state_q.rx_slot) &&
                            state_q.entry[slot].complete &&
                            state_q.entry[slot].seq_num == write_frame_sequence)
                            state_d.fault = 1'b1;
                    state_d.entry[state_q.rx_slot].complete = 1'b1;
                    state_d.entry[state_q.rx_slot].accepted = write_frame_accepted;
                    state_d.entry[state_q.rx_slot].seq_num = write_frame_sequence;
                    state_d.entry[state_q.rx_slot].ready = !write_frame_accepted;
                    state_d.rx_busy = 1'b0;
                end
            end

            case (state_q.tx_phase)
                TX_IDLE: begin
                    if (state_q.manifest_pending) begin
                        state_d.tx_phase = TX_MANIFEST;
                        state_d.tx_index = 4'b0;
                        state_d.tx_crc = 32'hffffffff;
                        state_d.tx_age = 24'b0;
                    end else if (state_q.count != 2'b0 &&
                                 state_q.entry[state_q.head].complete &&
                                 state_q.entry[state_q.head].ready &&
                                 (state_q.entry[state_q.head].accepted ||
                                  state_q.entry[state_q.head].reject_cleared)) begin
                        state_d.tx_phase = TX_WRITE;
                        state_d.tx_index = 4'b0;
                        state_d.tx_crc = 32'hffffffff;
                        state_d.tx_age = 24'b0;
                    end else if (state_q.count != 2'b0) begin
                        if (state_q.tx_age >= 24'(TX_STALL_CYCLES - 1))
                            state_d.fault = 1'b1;
                        else state_d.tx_age = state_q.tx_age + 24'd1;
                    end else begin
                        state_d.tx_age = 24'b0;
                    end
                end
                TX_MANIFEST, TX_WRITE: begin
                    if (tx_ready) begin
                        state_d.tx_age = 24'b0;
                        if ((state_q.tx_phase == TX_MANIFEST &&
                             state_q.tx_index <= 4'd6) ||
                            (state_q.tx_phase == TX_WRITE &&
                             state_q.tx_index <= 4'd8))
                            state_d.tx_crc = n2l_boot_dma_pkg::crc32_byte(
                                state_q.tx_crc, tx_byte);
                        if (state_q.tx_phase == TX_MANIFEST &&
                            state_q.tx_index == 4'd10)
                            state_d.tx_phase = TX_DRAIN_MANIFEST;
                        else if (state_q.tx_phase == TX_WRITE &&
                                 state_q.tx_index == 4'd12)
                            state_d.tx_phase = TX_DRAIN_WRITE;
                        else state_d.tx_index = state_q.tx_index + 4'd1;
                    end else if (state_q.tx_age >= 24'(TX_STALL_CYCLES - 1))
                        state_d.fault = 1'b1;
                    else state_d.tx_age = state_q.tx_age + 24'd1;
                end
                TX_DRAIN_MANIFEST: begin
                    if (tx_drained) begin
                        state_d.manifest_pending = 1'b0;
                        state_d.credits = state_q.manifest_accepted ? 2'd2 : 2'd0;
                        state_d.tx_phase = TX_IDLE;
                        state_d.tx_age = 24'b0;
                    end else if (state_q.tx_age >= 24'(TX_STALL_CYCLES - 1))
                        state_d.fault = 1'b1;
                    else state_d.tx_age = state_q.tx_age + 24'd1;
                end
                TX_DRAIN_WRITE: begin
                    if (tx_drained) begin
                        state_d.entry[state_q.head] = '0;
                        state_d.head = ~state_q.head;
                        state_d.count = state_q.count - 2'd1;
                        state_d.credits = state_q.credits + 2'd1;
                        state_d.tx_phase = TX_IDLE;
                        state_d.tx_age = 24'b0;
                    end else if (state_q.tx_age >= 24'(TX_STALL_CYCLES - 1))
                        state_d.fault = 1'b1;
                    else state_d.tx_age = state_q.tx_age + 24'd1;
                end
                default: state_d.fault = 1'b1;
            endcase

            if (write_start) begin
                if (state_q.credits == 2'b0 || state_q.count == 2'd2 ||
                    state_q.rx_busy || state_q.manifest_pending ||
                    state_q.tx_phase == TX_MANIFEST ||
                    state_q.tx_phase == TX_DRAIN_MANIFEST ||
                    write_generation == 32'b0 ||
                    write_generation != state_q.manifest_generation ||
                    manifest_result_valid)
                    state_d.fault = 1'b1;
                else begin
                    state_d.entry[state_q.tail] = '0;
                    state_d.entry[state_q.tail].generation = write_generation;
                    state_d.rx_slot = state_q.tail;
                    state_d.rx_busy = 1'b1;
                    state_d.tail = ~state_q.tail;
                    state_d.count = state_d.count + 2'd1;
                    state_d.credits = state_d.credits - 2'd1;
                end
            end
        end
    end

    `N2A_DFF_RST(state_q, state_d, clk, rst)
    `N2A_ASSERT_ERROR_NEVER(boot_reply_credit_bound, clk, rst,
                            state_q.credits > 2'd2 || state_q.count > 2'd2)
    `N2A_ASSERT_ERROR_NEVER(boot_reply_capacity, clk, rst,
                            {1'b0, state_q.credits} +
                            {1'b0, state_q.count} > 3'd2)
endmodule
