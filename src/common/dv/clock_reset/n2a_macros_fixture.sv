`include "src/common/rtl/macros.vh"

module n2a_macros_fixture (
  input  logic       clk_i,
  input  logic       reset_sync_i,
  input  logic       reset_async_i,
  input  logic       enable_i,
  input  logic       must_be_one_i,
  input  logic       forbidden_i,
  input  logic [7:0] data_i,
  output logic [7:0] q_dff_o,
  output logic [7:0] q_dff_en_o,
  output logic [7:0] q_rst_o,
  output logic [7:0] q_rst_val_o,
  output logic [7:0] q_rst_en_o,
  output logic [7:0] q_arst_o
);
  `N2A_DFF(q_dff_o, data_i, clk_i)
  `N2A_DFF_EN(q_dff_en_o, data_i, clk_i, enable_i)
  `N2A_DFF_RST(q_rst_o, data_i, clk_i, reset_sync_i)
  `N2A_DFF_RST_VAL(q_rst_val_o, data_i, clk_i, reset_sync_i, 8'hA5)
  `N2A_DFF_RST_EN(q_rst_en_o, data_i, clk_i, enable_i, reset_sync_i, 8'h3C)
  `N2A_DFF_ARST_VAL(q_arst_o, data_i, clk_i, reset_async_i, 8'h5A)

  `N2A_ASSERT(p_must_be_one, clk_i, reset_sync_i, must_be_one_i)
  `N2A_ASSERT_NO_RESET(p_constant_true, clk_i, 1'b1)
  `N2A_ASSERT_NEVER(p_forbidden, clk_i, reset_sync_i, forbidden_i)
  `N2A_ASSERT_KNOWN(p_data_known, clk_i, reset_sync_i, data_i)
endmodule
