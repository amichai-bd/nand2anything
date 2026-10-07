// #312 study prototype (simulation only; not a product contract): the
// synchronous integer-ratio crossing between the 25 MHz SoC clock `clk` and
// an edge-aligned SDRAM-domain clock `fclk` = RATIO x clk
// (wiki/src/nand2linux/platform/sdram-clock-domain.md, Proposed).
//----------------------------------------------------------
// n2l_study_xdom_enable: the fast-domain "last fast cycle before a slow edge"
// enable. A clk-domain toggle and its fclk-domain copy differ exactly in the
// first fast cycle after each slow edge; a fast counter restarted there
// marks the RATIO-th fast cycle. Every slow-to-fast valid, pulse and
// handshake is qualified with `last`, so the fast side acts once per slow
// cycle, at the same edge the slow side samples the result.
//----------------------------------------------------------
// n2l_study_xdom_pulse: a fast-domain one-cycle pulse with its payload,
// delayed XLAT fast cycles (crossing-cost sensitivity), held until the next
// `last` and presented there for exactly one slow cycle.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

// Two small study modules share this one prototype file
/* verilator lint_off DECLFILENAME */

module n2l_study_xdom_enable #(
    parameter int RATIO = 2
) (
    input  logic clk,
    input  logic fclk,
    input  logic rst,
    output logic last
);
    logic       toggle, toggle_f, next_toggle;
    logic [2:0] count, next_count;
    assign next_toggle = !toggle;
    `N2A_DFF_RST(toggle, next_toggle, clk, rst)
    `N2A_DFF_RST(toggle_f, toggle, fclk, rst)
    // count = k during the (k+1)-th fast cycle of a slow cycle
    assign next_count = (toggle != toggle_f) ? 3'd1 : count + 3'd1;
    `N2A_DFF_RST(count, next_count, fclk, rst)
    // Quartus feasibility copy: `last` is a register, predicted one cycle
    // ahead (the cycle before the last one), so its fan-out starts at a flop
    logic last_q, next_last;
    assign next_last = (toggle != toggle_f) ? (RATIO == 2) : (count == 3'(RATIO - 2));
    `N2A_DFF_RST(last_q, next_last, fclk, rst)
    assign last = (RATIO == 1) || last_q;
endmodule

module n2l_study_xdom_pulse #(
    parameter int W    = 1,
    parameter int XLAT = 0
) (
    input  logic         fclk,
    input  logic         rst,
    input  logic         last,
    input  logic         in_valid,
    input  logic [W-1:0] in_data,
    output logic         out_valid,
    output logic [W-1:0] out_data
);
    logic         v;
    logic [W-1:0] d;
    // Quartus feasibility copy: XLAT = 0 only (no delay line)
    assign v = in_valid;
    assign d = in_data;
    logic         pend, next_pend;
    logic [W-1:0] held, next_held;
    assign next_pend = (pend || v) && !last;
    assign next_held = v ? d : held;
    `N2A_DFF_RST(pend, next_pend, fclk, rst)
    `N2A_DFF(held, next_held, fclk)
    assign out_valid = last && (pend || v);
    assign out_data  = v ? d : held;
    // One pulse per slow cycle at most (else a response would be lost)
    `N2A_ASSERT_ERROR_NEVER(xdom_pulse_overrun, fclk, rst, pend && v)
endmodule
