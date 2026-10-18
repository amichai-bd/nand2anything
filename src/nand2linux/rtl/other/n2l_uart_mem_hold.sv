`include "src/common/rtl/macros.vh"

// A loader hold is stronger than debug halt: preserve dirty data, drain all
// admitted work, then discard clean cache copies before granting SDRAM access.
// The hart remains halted while the caches reinitialize. Release never abandons
// an accepted endpoint transaction, including one whose UART reply timed out.
module n2l_uart_mem_hold #(
    parameter int WAIT_CYCLES = 1_000_000
) (
    input  logic clk,
    input  logic rst,
    input  logic hold_req,
    input  logic cpu_held,
    input  logic caches_drained,
    input  logic memory_drained,
    input  logic caches_initialized,
    input  logic port_busy,
    output logic halt_req,
    output logic clean_start,
    output logic cache_reset,
    output logic held,
    output logic failed
);
    localparam logic [2:0] IDLE = 3'd0, HALT = 3'd1, CLEAN = 3'd2,
        DRAIN = 3'd3, INVALIDATE = 3'd4, INITIALIZE = 3'd5, HELD = 3'd6,
        FAULT = 3'd7;
    logic [2:0] state_q, state_d;
    logic [31:0] elapsed_q, elapsed_d;
    logic waiting;

    assign halt_req = hold_req || state_q != IDLE;
    assign clean_start = state_q == CLEAN;
    assign cache_reset = state_q == INVALIDATE;
    assign held = state_q == HELD && hold_req;
    assign failed = state_q == FAULT;
    assign waiting = state_q == HALT || state_q == DRAIN || state_q == INITIALIZE ||
        (state_q == HELD && !hold_req);
    assign elapsed_d = !waiting || state_d != state_q ? 32'd0 : elapsed_q + 32'd1;

    always_comb begin
        state_d = state_q;
        case (state_q)
            IDLE: if (hold_req) state_d = HALT;
            HALT: if (cpu_held && caches_initialized) state_d = CLEAN;
            CLEAN: state_d = DRAIN;
            DRAIN: if (caches_drained && memory_drained) state_d = INVALIDATE;
            INVALIDATE: state_d = INITIALIZE;
            INITIALIZE: if (caches_initialized) state_d = HELD;
            HELD: if (!hold_req && !port_busy && memory_drained) state_d = IDLE;
            FAULT: state_d = FAULT;
            default: state_d = IDLE;
        endcase
        if (waiting && elapsed_q == 32'(WAIT_CYCLES - 1)) state_d = FAULT;
    end
    `N2A_DFF_RST_VAL(state_q, state_d, clk, rst, IDLE)
    `N2A_DFF_RST(elapsed_q, elapsed_d, clk, rst)

    `N2A_ASSERT_PARAM(n2l_uart_mem_hold_bound, WAIT_CYCLES > 0,
        "loader hold needs a positive wait bound")
    `N2A_ASSERT_ERROR(n2l_uart_mem_hold_quiet_reset, clk, rst,
        cache_reset |-> cpu_held && caches_drained && memory_drained)
    `N2A_ASSERT_ERROR(n2l_uart_mem_hold_ack, clk, rst,
        held |-> cpu_held && caches_initialized)
endmodule
