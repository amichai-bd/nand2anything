`include "src/common/rtl/macros.vh"

module n2m_timebase (
  input  logic clk_i,
  input  logic reset_i,
  output logic machine_cycle_enable_o
);
  localparam logic [18:0] PHASE_INCREMENT = 19'd16384;
  localparam logic [18:0] PHASE_MODULUS = 19'd390625;

  logic [18:0] phase_q;
  logic [18:0] phase_d;
  logic [18:0] phase_sum;

  always_comb begin
    phase_sum = phase_q + PHASE_INCREMENT;
    if (phase_sum >= PHASE_MODULUS) begin
      phase_d = phase_sum - PHASE_MODULUS;
    end else begin
      phase_d = phase_sum;
    end
  end

  // Consumers sample the carry on a rising clk_i edge. The accumulator then
  // advances for the following edge; no clock is generated or gated here.
  assign machine_cycle_enable_o =
    !reset_i && (phase_sum >= PHASE_MODULUS);

  `N2A_DFF_RST(phase_q, phase_d, clk_i, reset_i)

  `N2A_ASSERT(n2m_timebase_phase_in_range, clk_i, reset_i,
    phase_q < PHASE_MODULUS)
  `N2A_ASSERT_KNOWN(n2m_timebase_enable_known, clk_i, reset_i,
    machine_cycle_enable_o)
endmodule
