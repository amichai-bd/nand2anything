`include "src/common/rtl/macros.vh"

// Bench boot commit is distinct from DMA manifest verification. Only a
// successful Entry immediately followed by a successful, physically drained
// Release may start it. The endpoint and PHY remain outside functional reset.
module n2l_uart_mem_epoch #(
    parameter int WAIT_CYCLES = 1_000_000,
    parameter int RESET_CYCLES = 8
) (
    input logic clk, rst,
    input logic ep_hold, frame_start, frame_abort, header_valid, response_done,
    input logic [7:0] command, response_status,
    input logic rx_valid, rx_error, tx_drained, rx_idle,
    input logic coherent_held, transactions_drained, memory_safe,
    input logic pixel_reset_ack, caches_initialized, engine_ready,
    output logic hold_req, quiesce, functional_reset, admission_blocked,
    output logic bench_record, bench_run, failed, tx_block
);
    localparam logic [3:0] IDLE = 4'd0, RELEASE_DRAIN = 4'd1,
        PARK = 4'd2, RESET = 4'd3, RESET_RELEASE = 4'd4,
        UNPARK = 4'd5, FAULT = 4'd6;
    logic [3:0] state_q, state_d;
    logic held_q, held_d, armed_q, armed_d, candidate_q, candidate_d;
    logic record_q, record_d, run_q, run_d;
    logic control_reply_q, control_reply_d, tainted_q, tainted_d;
    logic [31:0] elapsed_q, elapsed_d;
    logic poison, waiting;
    assign poison = frame_abort || rx_error ||
        (header_valid && command != 8'h03) ||
        (response_done && response_status != 8'h00);
    assign waiting = state_q != IDLE && state_q != FAULT;
    assign elapsed_d = state_q != state_d || !waiting ? 32'd0 : elapsed_q + 32'd1;
    assign hold_req = held_q || ep_hold || state_q != IDLE;
    assign quiesce = state_q == PARK || state_q == RESET || state_q == RESET_RELEASE;
    assign functional_reset = state_q == RESET;
    assign admission_blocked = state_q != IDLE;
    assign bench_record = record_q;
    assign bench_run = run_q;
    assign failed = state_q == FAULT;
    assign tx_block = state_q != IDLE;

    always_comb begin
        state_d = state_q;
        held_d = held_q || ep_hold;
        armed_d = armed_q;
        candidate_d = candidate_q;
        record_d = record_q;
        run_d = run_q;
        control_reply_d = control_reply_q;
        tainted_d = tainted_q;
        if (frame_start || frame_abort) control_reply_d = 1'b0;
        if (header_valid) begin
            control_reply_d = command == 8'h03 || command == 8'h04;
            tainted_d = 1'b0;
        end else if (control_reply_q && (rx_valid || rx_error)) tainted_d = 1'b1;
        if (response_done) control_reply_d = 1'b0;
        if (poison) begin
            armed_d = 1'b0;
            candidate_d = 1'b0;
        end
        case (state_q)
            IDLE: begin
                if (response_done && command == 8'h04 && response_status == 8'h00 &&
                    coherent_held && control_reply_q && !tainted_d && !rx_error) armed_d = 1'b1;
                if (response_done && command == 8'h03 && response_status == 8'h00 &&
                    control_reply_q && !tainted_d && !rx_error) begin
                    candidate_d = armed_q;
                    armed_d = 1'b0;
                    state_d = RELEASE_DRAIN;
                end
            end
            RELEASE_DRAIN: begin
                // Bytes after response acceptance are not an implicit retry.
                // Cancel the boot arm; keep the hart held for an explicit new
                // exchange. No failed exchange leaves a latent reboot.
                if (rx_valid || rx_error || frame_start) begin
                    candidate_d = 1'b0;
                    state_d = IDLE;
                end else if (tx_drained && rx_idle && transactions_drained) begin
                    if (candidate_q) state_d = PARK;
                    else begin
                        held_d = 1'b0;
                        state_d = IDLE;
                    end
                end
            end
            PARK: if (coherent_held && transactions_drained && memory_safe) begin
                record_d = 1'b1;
                run_d = 1'b0;
                state_d = RESET;
            end
            RESET: if (elapsed_q >= 32'(RESET_CYCLES - 1) && pixel_reset_ack)
                state_d = RESET_RELEASE;
            RESET_RELEASE: if (!pixel_reset_ack && caches_initialized) state_d = UNPARK;
            // Drop quiesce first while admission remains blocked. SAFE_HOLD
            // cannot advertise engine_ready until it is allowed to leave.
            UNPARK: if (engine_ready && transactions_drained) begin
                run_d = 1'b1;
                held_d = 1'b0;
                candidate_d = 1'b0;
                state_d = IDLE;
            end
            FAULT: state_d = FAULT;
            default: state_d = FAULT;
        endcase
        if (waiting && elapsed_q == 32'(WAIT_CYCLES - 1)) begin
            state_d = FAULT;
            candidate_d = 1'b0;
            armed_d = 1'b0;
        end
    end
    `N2A_DFF_ARST_VAL(state_q, state_d, clk, rst, IDLE)
    `N2A_DFF_ARST_VAL(held_q, held_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(armed_q, armed_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(candidate_q, candidate_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(record_q, record_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(run_q, run_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(control_reply_q, control_reply_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(tainted_q, tainted_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(elapsed_q, elapsed_d, clk, rst, '0)
    `N2A_ASSERT_PARAM(n2l_uart_epoch_bounds, RESET_CYCLES >= 2 && WAIT_CYCLES > RESET_CYCLES,
        "bench reset needs bounded pixel synchronization")
    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk, rst, !functional_reset || (hold_req && quiesce),
        "bench reset without held and parked ownership")
endmodule
