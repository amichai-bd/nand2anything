// Related-clock alignment, learned from a registered slow-domain toggle.
// Prediction is registered one fast edge before the shared sampling edge.
`include "src/common/rtl/macros.vh"

module n2l_memory_phase #(
    parameter int CLOCK_RATIO = n2l_sdram_pkg::MC_CPU_CLOCK_RATIO
) (
    input logic clk_slow, clk_fast, rst,
    output logic phase_valid, fast_last
);
    localparam int PHASE_W = $clog2(CLOCK_RATIO);
    `N2A_ASSERT_PARAM(g_memory_phase_ratio, CLOCK_RATIO == 2 || CLOCK_RATIO == 4,
        "memory phase supports related integer ratios2/4")
    logic toggle_q, toggle_d, copy_q, changed;
    logic [PHASE_W-1:0] phase_q, phase_d;
    logic valid_d, last_d;
    assign toggle_d = !toggle_q;
    `N2A_DFF_ARST_VAL(toggle_q, toggle_d, clk_slow, rst, 1'b0)
    `N2A_DFF_ARST_VAL(copy_q, toggle_q, clk_fast, rst, 1'b0)
    assign changed = toggle_q != copy_q;
    assign phase_d = changed ? PHASE_W'(1) : phase_q + PHASE_W'(1);
    assign valid_d = phase_valid || changed;
    assign last_d = valid_d && phase_d == PHASE_W'(CLOCK_RATIO-1);
    `N2A_DFF_ARST_VAL(phase_q, phase_d, clk_fast, rst, '0)
    `N2A_DFF_ARST_VAL(phase_valid, valid_d, clk_fast, rst, 1'b0)
    `N2A_DFF_ARST_VAL(fast_last, last_d, clk_fast, rst, 1'b0)
    `N2A_ASSERT_ERROR(memory_phase_prediction, clk_fast, rst,
        fast_last == (phase_valid && phase_q == PHASE_W'(CLOCK_RATIO-1)))
endmodule
