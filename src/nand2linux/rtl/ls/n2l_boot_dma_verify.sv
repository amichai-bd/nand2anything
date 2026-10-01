`include "src/common/rtl/macros.vh"

// V requests a full stored-SDRAM scan; v reports all three actual digests.
// Scan ownership and digest comparison remain in n2l_boot_dma_scan.
module n2l_boot_dma_verify #(
    parameter int RX_GAP_CYCLES = 12_500_000,
    parameter int DRAIN_TIMEOUT_CYCLES = 12_500_000,
    parameter int SCAN_TIMEOUT_CYCLES = 250_000_000,
    parameter int TX_STALL_CYCLES = 12_500_000
) (
    input  logic         clk,
    input  logic         rst,
    input  logic         start,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_errors,
    input  logic         link_fault,
    input  logic         manifest_valid,
    input  logic [31:0]  generation,
    input  logic         image_complete,
    input  logic [1:0]   credits,
    input  logic         writes_drained,
    input  logic         earlier_replies_drained,
    input  logic         sdram_idle,
    input  logic         uart_rx_idle,
    input  logic         scan_ready,
    output logic         scan_start,
    input  logic         scan_valid,
    output logic         scan_ack,
    input  logic         scan_verified,
    input  logic         scan_fault,
    input  logic [127:0] firmware_actual,
    input  logic [127:0] kernel_actual,
    input  logic [127:0] dtb_actual,
    input  logic [31:0]  write_wait_cycles,
    input  logic [31:0]  scan_wait_cycles,
    output logic         ready,
    output logic         rx_done,
    output logic         tx_valid,
    output logic [7:0]   tx_byte,
    input  logic         tx_ready,
    input  logic         tx_drained,
    output logic         busy,
    output logic         fault
);
    typedef enum logic [2:0] {
        VF_IDLE, VF_RECEIVE, VF_DRAIN, VF_SCAN, VF_SEND, VF_TX_DRAIN, VF_FAULT
    } t_phase;
    typedef struct packed {
        t_phase phase;
        logic [3:0] rx_index;
        logic [6:0] tx_index;
        logic [31:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] query_generation;
        logic [527:0] reply_payload;
        logic [31:0] tx_crc;
    } t_state;
    t_state state_q, state_d;
    logic [31:0] complete_crc, final_tx_crc;

    `N2A_ASSERT_PARAM(g_verify_rx_gap,
        RX_GAP_CYCLES >= 2 && RX_GAP_CYCLES <= 16_777_215,
        "verify RX gap must fit 24 bits")
    `N2A_ASSERT_PARAM(g_verify_drain,
        DRAIN_TIMEOUT_CYCLES >= 2 && DRAIN_TIMEOUT_CYCLES <= 16_777_215,
        "verify drain timeout must fit 24 bits")
    `N2A_ASSERT_PARAM(g_verify_scan,
        SCAN_TIMEOUT_CYCLES >= 2 && SCAN_TIMEOUT_CYCLES <= 2_147_483_647,
        "verify scan timeout must fit signed parameter")
    `N2A_ASSERT_PARAM(g_verify_tx,
        TX_STALL_CYCLES >= 2 && TX_STALL_CYCLES <= 16_777_215,
        "verify TX stall must fit 24 bits")

    assign complete_crc = {rx_byte, state_q.received_crc[23:0]};
    assign final_tx_crc = ~state_q.tx_crc;
    assign fault = state_q.phase == VF_FAULT || rx_errors != 16'b0 ||
                   link_fault || scan_fault;
    assign ready = !rst && state_q.phase == VF_IDLE && !fault;
    assign rx_done = state_q.phase == VF_RECEIVE &&
                     state_q.rx_index == 4'd8 && rx_valid && !fault;
    assign busy = state_q.phase != VF_IDLE;
    assign scan_start = state_q.phase == VF_DRAIN && !fault &&
                        manifest_valid && generation == state_q.query_generation &&
                        image_complete && writes_drained &&
                        earlier_replies_drained && credits == 2'd2 &&
                        sdram_idle && uart_rx_idle && scan_ready;
    assign scan_ack = state_q.phase == VF_TX_DRAIN && !fault &&
                      scan_valid && tx_drained;
    assign tx_valid = state_q.phase == VF_SEND && !fault;
    assign tx_byte = state_q.tx_index <= 7'd65 ?
                     state_q.reply_payload[8*int'(state_q.tx_index) +: 8] :
                     final_tx_crc[8*(int'(state_q.tx_index)-66) +: 8];

    always_comb begin
        state_d = state_q;
        if (rx_errors != 16'b0 || link_fault || scan_fault ||
            (start && !ready)) state_d.phase = VF_FAULT;
        else if (!fault) begin
            case (state_q.phase)
                VF_IDLE: begin
                    if (rx_valid) state_d.phase = VF_FAULT;
                    else if (start) begin
                        if (!manifest_valid || generation == 32'b0)
                            state_d.phase = VF_FAULT;
                        else begin
                            state_d.phase = VF_RECEIVE;
                            state_d.rx_index = 4'd1;
                            state_d.age = 32'b0;
                            state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                                32'hffffffff, 8'h56);
                            state_d.query_generation = 32'b0;
                            state_d.received_crc = 32'b0;
                        end
                    end
                end
                VF_RECEIVE: begin
                    if (!manifest_valid || generation == 32'b0)
                        state_d.phase = VF_FAULT;
                    else if (!rx_valid) begin
                        if (state_q.age >= 32'(RX_GAP_CYCLES - 1))
                            state_d.phase = VF_FAULT;
                        else state_d.age = state_q.age + 32'd1;
                    end else begin
                        state_d.age = 32'b0;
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
                                state_d.phase = VF_FAULT;
                            else state_d.phase = VF_DRAIN;
                        end else state_d.rx_index = state_q.rx_index + 4'd1;
                    end
                end
                VF_DRAIN: begin
                    if (rx_valid || !manifest_valid ||
                        generation != state_q.query_generation)
                        state_d.phase = VF_FAULT;
                    else if (scan_start) begin
                        state_d.phase = VF_SCAN;
                        state_d.age = 32'b0;
                    end else if (state_q.age >= 32'(DRAIN_TIMEOUT_CYCLES - 1))
                        state_d.phase = VF_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                VF_SCAN: begin
                    if (rx_valid || !manifest_valid ||
                        generation != state_q.query_generation)
                        state_d.phase = VF_FAULT;
                    else if (scan_valid) begin
                        state_d.reply_payload = {state_q.age, scan_wait_cycles,
                            write_wait_cycles, dtb_actual, kernel_actual,
                            firmware_actual, {7'b0, scan_verified},
                            state_q.query_generation, 8'h76};
                        state_d.tx_index = 7'b0;
                        state_d.tx_crc = 32'hffffffff;
                        state_d.age = 32'b0;
                        state_d.phase = VF_SEND;
                    end else if (state_q.age >= 32'(SCAN_TIMEOUT_CYCLES - 1))
                        state_d.phase = VF_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                VF_SEND: begin
                    if (rx_valid || !scan_valid || !manifest_valid ||
                        generation != state_q.query_generation)
                        state_d.phase = VF_FAULT;
                    else if (tx_ready) begin
                        state_d.age = 32'b0;
                        if (state_q.tx_index <= 7'd65)
                            state_d.tx_crc = n2l_boot_dma_pkg::crc32_byte(
                                state_q.tx_crc, tx_byte);
                        if (state_q.tx_index == 7'd69)
                            state_d.phase = VF_TX_DRAIN;
                        else state_d.tx_index = state_q.tx_index + 6'd1;
                    end else if (state_q.age >= 32'(TX_STALL_CYCLES - 1))
                        state_d.phase = VF_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                VF_TX_DRAIN: begin
                    if (rx_valid || !scan_valid || !manifest_valid ||
                        generation != state_q.query_generation)
                        state_d.phase = VF_FAULT;
                    else if (scan_ack) state_d.phase = VF_IDLE;
                    else if (state_q.age >= 32'(TX_STALL_CYCLES - 1))
                        state_d.phase = VF_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                default: state_d.phase = VF_FAULT;
            endcase
        end
    end

    `N2A_DFF_RST(state_q, state_d, clk, rst)
endmodule
