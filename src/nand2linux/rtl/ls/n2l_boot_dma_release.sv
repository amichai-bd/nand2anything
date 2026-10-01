`include "src/common/rtl/macros.vh"

// Final boot-only G/g/C exchange. The record is valid only after the quiet
// guard and the one-way SDRAM mux sees the release pulse on that same edge.
module n2l_boot_dma_release #(
    parameter int RX_GAP_CYCLES = 12_500_000,
    parameter int DRAIN_TIMEOUT_CYCLES = 12_500_000,
    parameter int WAIT_COMMIT_CYCLES = 12_500_000,
    parameter int TX_STALL_CYCLES = 12_500_000,
    parameter int QUIET_CYCLES = 80,
    parameter int QUIET_TIMEOUT_CYCLES = 12_500_000
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        start_g,
    input  logic        start_c,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    input  logic        rx_idle,
    input  logic [15:0] rx_errors,
    input  logic        link_fault,
    input  logic        manifest_valid,
    input  logic [31:0] generation,
    input  logic        verified,
    input  logic [31:0] verified_generation,
    input  logic [1:0]  credits,
    input  logic        writes_drained,
    input  logic        earlier_replies_drained,
    input  logic        sdram_idle,
    input  logic        dma_drained,
    input  logic [31:0] entry_addr,
    input  logic [31:0] dtb_addr,
    output logic        ready_g,
    output logic        ready_c,
    output logic        rx_done,
    output logic        tx_valid,
    output logic [7:0]  tx_byte,
    input  logic        tx_ready,
    input  logic        tx_drained,
    output logic        busy,
    output logic        fault,
    output logic        verified_release,
    output logic        record_valid,
    output logic [31:0] record_generation,
    output logic [31:0] record_entry,
    output logic [31:0] record_dtb
);
    typedef enum logic [3:0] {
        RL_IDLE, RL_G_RX, RL_G_DRAIN, RL_G_TX, RL_G_TX_DRAIN,
        RL_WAIT_C, RL_C_RX, RL_QUIET, RL_RELEASED, RL_FAULT
    } t_phase;
    typedef struct packed {
        t_phase phase;
        logic [3:0] rx_index;
        logic [3:0] tx_index;
        logic [31:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] command_generation;
        logic [31:0] entry;
        logic [31:0] dtb;
    } t_state;
    t_state state_q, state_d;
    logic [47:0] reply_payload;
    logic [31:0] reply_crc;
    logic [31:0] complete_crc;
    logic epoch_healthy;
    logic epoch_stable;
    logic drain_ready;

    `N2A_ASSERT_PARAM(g_release_rx_gap, RX_GAP_CYCLES >= 2, "RX gap must be bounded")
    `N2A_ASSERT_PARAM(g_release_drain, DRAIN_TIMEOUT_CYCLES >= 2, "drain timeout must be bounded")
    `N2A_ASSERT_PARAM(g_release_commit, WAIT_COMMIT_CYCLES >= 2, "commit timeout must be bounded")
    `N2A_ASSERT_PARAM(g_release_tx, TX_STALL_CYCLES >= 2, "TX stall must be bounded")
    `N2A_ASSERT_PARAM(g_release_quiet, QUIET_CYCLES >= 64, "quiet guard must exceed one 2 Mbaud character")
    `N2A_ASSERT_PARAM(g_release_quiet_timeout, QUIET_TIMEOUT_CYCLES > QUIET_CYCLES,
                      "quiet completion must have a finite wait")

    assign epoch_healthy = manifest_valid && generation != 32'b0 &&
                           verified && verified_generation == generation;
    assign epoch_stable = epoch_healthy && credits == 2'd2 &&
                          writes_drained && earlier_replies_drained;
    assign drain_ready = epoch_stable && sdram_idle && dma_drained;
    // After ownership moves to the CPU, UART activity is no longer a boot
    // protocol input. The boot record remains latched until cold reset.
    assign fault = state_q.phase == RL_FAULT ||
                   (state_q.phase != RL_RELEASED &&
                    (rx_errors != 16'b0 || link_fault));
    assign ready_g = !rst && state_q.phase == RL_IDLE && !fault &&
                     epoch_stable && tx_drained && rx_idle;
    assign ready_c = !rst && state_q.phase == RL_WAIT_C && !fault &&
                     epoch_stable && tx_drained && rx_idle;
    assign busy = state_q.phase != RL_IDLE;
    assign rx_done = (state_q.phase == RL_G_RX || state_q.phase == RL_C_RX) &&
                     state_q.rx_index == 4'd8 && rx_valid && !fault;
    assign reply_payload = {8'd1, state_q.command_generation, 8'h67};
    always_comb begin
        reply_crc = 32'hffffffff;
        for (int i = 0; i < 6; i++)
            reply_crc = n2l_boot_dma_pkg::crc32_byte(reply_crc,
                                                      reply_payload[8*i +: 8]);
        reply_crc = ~reply_crc;
    end
    assign tx_valid = state_q.phase == RL_G_TX && !fault;
    assign tx_byte = state_q.tx_index < 4'd6 ?
                     reply_payload[8*int'(state_q.tx_index) +: 8] :
                     reply_crc[8*(int'(state_q.tx_index)-6) +: 8];
    assign complete_crc = {rx_byte, state_q.received_crc[23:0]};
    assign verified_release = !rst && state_q.phase == RL_QUIET &&
                              state_q.age >= 32'(QUIET_CYCLES - 1) &&
                              !fault && drain_ready &&
                              rx_idle && tx_drained && !rx_valid;
    assign record_valid = !rst && state_q.phase == RL_RELEASED;
    assign record_generation = record_valid ? state_q.command_generation : 32'b0;
    assign record_entry = record_valid ? state_q.entry : 32'b0;
    assign record_dtb = record_valid ? state_q.dtb : 32'b0;

    always_comb begin
        state_d = state_q;
        if (state_q.phase == RL_RELEASED) begin
            // CPU-owned bytes and warm-reset activity cannot revoke the
            // cold-reset-stable handoff record.
        end else if (rx_errors != 16'b0 || link_fault ||
            (start_g && !ready_g) || (start_c && !ready_c))
            state_d.phase = RL_FAULT;
        else if (!fault) begin
            case (state_q.phase)
                RL_IDLE: begin
                    if (rx_valid && !start_g) state_d.phase = RL_FAULT;
                    else if (start_g) begin
                        state_d.phase = RL_G_RX;
                        state_d.rx_index = 4'd1;
                        state_d.age = 32'b0;
                        state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                            32'hffffffff, 8'h47);
                        state_d.received_crc = 32'b0;
                        state_d.command_generation = 32'b0;
                    end
                end
                RL_G_RX, RL_C_RX: begin
                    if (!epoch_stable)
                        state_d.phase = RL_FAULT;
                    else if (!rx_valid) begin
                        if (state_q.age >= 32'(RX_GAP_CYCLES - 1))
                            state_d.phase = RL_FAULT;
                        else state_d.age = state_q.age + 32'd1;
                    end else begin
                        state_d.age = 32'b0;
                        if (state_q.rx_index <= 4'd4) begin
                            state_d.command_generation[
                                8*(int'(state_q.rx_index)-1) +: 8] = rx_byte;
                            state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                                state_q.rx_crc, rx_byte);
                        end else state_d.received_crc[
                            8*(int'(state_q.rx_index)-5) +: 8] = rx_byte;
                        if (state_q.rx_index == 4'd8) begin
                            if (complete_crc != ~state_q.rx_crc ||
                                state_q.command_generation != generation)
                                state_d.phase = RL_FAULT;
                            else if (state_q.phase == RL_G_RX) begin
                                state_d.phase = RL_G_DRAIN;
                                state_d.entry = entry_addr;
                                state_d.dtb = dtb_addr;
                            end else state_d.phase = RL_QUIET;
                        end else state_d.rx_index = state_q.rx_index + 4'd1;
                    end
                end
                RL_G_DRAIN: begin
                    if (!epoch_stable || rx_valid)
                        state_d.phase = RL_FAULT;
                    else if (drain_ready && rx_idle && tx_drained) begin
                        state_d.phase = RL_G_TX;
                        state_d.tx_index = 4'd0;
                        state_d.age = 32'b0;
                    end else if (state_q.age >= 32'(DRAIN_TIMEOUT_CYCLES - 1))
                        state_d.phase = RL_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RL_G_TX: begin
                    if (!epoch_stable || rx_valid)
                        state_d.phase = RL_FAULT;
                    else if (tx_ready) begin
                        state_d.age = 32'b0;
                        if (state_q.tx_index == 4'd9) state_d.phase = RL_G_TX_DRAIN;
                        else state_d.tx_index = state_q.tx_index + 4'd1;
                    end else if (state_q.age >= 32'(TX_STALL_CYCLES - 1))
                        state_d.phase = RL_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RL_G_TX_DRAIN: begin
                    if (!epoch_stable || rx_valid)
                        state_d.phase = RL_FAULT;
                    else if (tx_drained) begin
                        state_d.phase = RL_WAIT_C;
                        state_d.age = 32'b0;
                    end else if (state_q.age >= 32'(TX_STALL_CYCLES - 1))
                        state_d.phase = RL_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RL_WAIT_C: begin
                    if (!epoch_stable ||
                        (rx_valid && !start_c)) state_d.phase = RL_FAULT;
                    else if (start_c) begin
                        state_d.phase = RL_C_RX;
                        state_d.rx_index = 4'd1;
                        state_d.age = 32'b0;
                        state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                            32'hffffffff, 8'h43);
                        state_d.received_crc = 32'b0;
                        state_d.command_generation = 32'b0;
                    end else if (state_q.age >= 32'(WAIT_COMMIT_CYCLES - 1))
                        state_d.phase = RL_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RL_QUIET: begin
                    if (!epoch_stable || !rx_idle ||
                        !tx_drained || rx_valid)
                        state_d.phase = RL_FAULT;
                    else if (verified_release) state_d.phase = RL_RELEASED;
                    else if (state_q.age >= 32'(QUIET_TIMEOUT_CYCLES - 1))
                        state_d.phase = RL_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RL_RELEASED: begin end
                default: state_d.phase = RL_FAULT;
            endcase
        end
    end

    `N2A_DFF_RST(state_q, state_d, clk, rst)
    `N2A_ASSERT_ERROR(release_requires_verified_epoch, clk, rst,
                      verified_release |-> epoch_healthy)
    `N2A_ASSERT_ERROR(release_requires_drain, clk, rst,
                      verified_release |-> drain_ready)
    `N2A_ASSERT_ERROR(release_record_follows_release, clk, rst,
                      record_valid |-> !verified_release)
endmodule
