`include "src/common/rtl/macros.vh"

// Exercises every register-array, memory-port, and assertion form added to
// the canonical headers beyond the six basic DFF forms.
module n2a_register_forms_fixture #(
  parameter int unsigned WIDTH = 8
) (
  input  logic        clk_i,
  input  logic        reset_i,
  input  logic        reset_async_i,
  input  logic        enable_i,
  input  logic        write_i,
  input  logic        read_i,
  input  logic [1:0]  address_i,
  input  logic [1:0]  lanes_i,
  input  logic [7:0]  data_i,
  input  logic [15:0] word_i,
  input  logic        check_ok_i,
  input  logic        fatal_ok_i,
  input  logic        guard_i,
  output logic [7:0]  q_arst_en_o,
  output logic [7:0]  q_hold_o,
  output logic [7:0]  array_first_o,
  output logic [7:0]  array_last_o,
  output logic [7:0]  array_en_last_o,
  output logic [7:0]  bank_first_o,
  output logic [7:0]  bank_last_o,
  output logic [7:0]  bank0_last_o,
  output logic [7:0]  bank_always_last_o,
  output logic [15:0] mem_read_o,
  output logic [15:0] mem_read_en_o,
  output logic [15:0] mem_word_read_o,
  output logic [7:0]  regfile_o
);
  logic [7:0]  array_q [0:3];
  logic [7:0]  array_en_q [0:3];
  logic [7:0]  array_d [0:3];
  logic [7:0]  bank_reset_q [1:4];
  logic [7:0]  bank_no_reset_q [1:4];
  logic [7:0]  bank_d [1:4];
  logic [7:0]  bank_always_q [1:4];
  logic [15:0] lane_memory [0:3];
  logic [15:0] word_memory [0:3];
  logic [7:0]  regfile_q [1:3];
  logic [1:0]  regfile_index;

  `N2A_ASSERT_PARAM(g_invalid_width, WIDTH == 8,
      "n2a_register_forms_fixture WIDTH must be 8")

  always_comb begin
    for (int i = 0; i < 4; i++) begin
      array_d[i] = data_i + 8'(i);
    end
    for (int i = 1; i <= 4; i++) begin
      bank_d[i] = data_i + 8'(i);
    end
    regfile_index = (address_i == 2'd0) ? 2'd1 : address_i;
    regfile_o = regfile_q[regfile_index];
  end

  `N2A_DFF_ARST_EN(q_arst_en_o, data_i, clk_i, enable_i, reset_async_i, 8'h77)
  `N2A_DFF_RST_EN(q_hold_o, data_i, clk_i, enable_i, reset_i, 8'h00)
  `N2A_DFF_ARRAY_RST_EN(array_q, array_d, clk_i, enable_i, reset_i)
  `N2A_DFF_ARRAY_EN(array_en_q, array_d, clk_i, enable_i)
  // Actual named banks retain non-zero element bounds [1:4] through the
  // explicit-bound forms: one has the reset sweep, the other has none.
  `N2A_DFF_ARRAY_RST_EN_RANGE(bank_reset_q, bank_d, clk_i, enable_i, reset_i, 1, 4)
  `N2A_DFF_ARRAY_EN_RANGE(bank_no_reset_q, bank_d, clk_i, enable_i, 1, 4)
  assign bank_first_o = bank_reset_q[1];
  assign bank_last_o = bank_reset_q[4];
  assign bank0_last_o = bank_no_reset_q[4];
  // Enable-less explicit-bound reset form (captures every edge outside reset).
  `N2A_DFF_ARRAY_RST_RANGE(bank_always_q, bank_d, clk_i, reset_i, 1, 4)
  assign bank_always_last_o = bank_always_q[4];
  assign array_first_o = array_q[0];
  assign array_last_o = array_q[3];
  assign array_en_last_o = array_en_q[3];

  `N2A_MEM_WRITE_LANES(lane_memory, clk_i, write_i, address_i, word_i, lanes_i, 8)
  `N2A_MEM_READ(mem_read_o, lane_memory, clk_i, address_i)
  `N2A_MEM_READ_EN(mem_read_en_o, lane_memory, clk_i, read_i, address_i)

  `N2A_MEM_WRITE(word_memory, clk_i, write_i, address_i, word_i)
  `N2A_MEM_READ(mem_word_read_o, word_memory, clk_i, address_i)

  logic regfile_q_update_enable;
  assign regfile_q_update_enable = (write_i && (address_i != 2'd0));
  `N2A_MEM_WRITE_RST(regfile_q, clk_i, regfile_q_update_enable, address_i, data_i, reset_i)

  // Assertion forms on passing conditions; the deliberate-failure test drives
  // fatal_ok_i low to prove the clocked fatal form terminates the run.
  `N2A_ASSERT_PROPERTY(p_property, clk_i, reset_i, check_ok_i)
  `N2A_ASSERT_PROPERTY_NO_RESET(p_property_no_reset, clk_i, 1'b1)
  `N2A_ASSERT_CLOCKED(clk_i, reset_i, check_ok_i)
  `N2A_ASSERT_CLOCKED_WHEN(clk_i, reset_i, guard_i, check_ok_i)
  `N2A_ASSERT_CLOCKED_FATAL(clk_i, reset_i, fatal_ok_i,
      "register forms fixture clocked fatal")
  `N2A_ASSERT_CLOCKED_FATAL_WHEN(clk_i, reset_i, guard_i, check_ok_i,
      "register forms fixture clocked fatal when")
  `N2A_ASSERT_CLOCKED_ERROR(clk_i, reset_i, check_ok_i,
      "register forms fixture clocked error")
  `N2A_ASSERT_CLOCKED_ERROR_WHEN(clk_i, reset_i, guard_i, check_ok_i,
      "register forms fixture clocked error when")
  `N2A_ASSERT_CLOCKED_FATAL_UNGUARDED(clk_i, 1'b0, 1'b1,
      "register forms fixture unguarded fatal")
  `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, reset_i, check_ok_i,
      "register forms fixture unguarded error")
  `N2A_ASSERT_CLOCKED_ARST(clk_i, reset_async_i, check_ok_i)
  `N2A_ASSERT_CLOCKED_ARST_WHEN(clk_i, reset_async_i, guard_i, check_ok_i)
  `N2A_ASSERT_CLOCKED_ARST_FATAL(clk_i, reset_async_i, check_ok_i,
      "register forms fixture async fatal")
  `N2A_ASSERT_CLOCKED_ARST_FATAL_WHEN(clk_i, reset_async_i, guard_i, check_ok_i,
      "register forms fixture async fatal when")
  `N2A_ASSERT_AFTER_RESET(p_after_reset, clk_i, reset_async_i, check_ok_i)
  `N2A_ASSERT_HISTORY_RST(logic [7:0], cycles_q, cycles_q + 8'd1, clk_i, reset_i)
  `N2A_ASSERT(p_history_bounded, clk_i, reset_i, cycles_q < 8'd200)
  `N2A_ASSERT_INITIAL(WIDTH == 8)

  `N2A_ASSERT_ERROR(e_ok, clk_i, reset_i, check_ok_i)
  `N2A_ASSERT_ERROR_NO_RESET(e_ok_no_reset, clk_i, 1'b1)
  `N2A_ASSERT_ERROR_NEVER(e_never, clk_i, reset_i, !check_ok_i)
  `N2A_ASSERT_ERROR_KNOWN(e_known, clk_i, reset_i, data_i)
  `N2A_ASSERT_ERROR_STABLE_WHEN(e_hold_stable, clk_i, reset_i, !enable_i, q_hold_o)
endmodule
