`include "src/common/rtl/macros.vh"
// nand2linux board reset synchroniser (issue #52, MAS_fpga_wrappers.md)
//----------------------------------------------------------
// Assertion is asynchronous so the KEY0 button (or a lost PLL lock) takes
// effect at once; deassertion passes through two flops in the destination
// clock domain. Adapted from the legacy rv_button_reset_sync (that board
// project is removed by #106); one instance per clock domain.
//----------------------------------------------------------

module n2l_reset_sync (
    input  logic clk,
    input  logic async_reset,
    (* ASYNC_REG = "TRUE" *) output logic rst
);

    (* ASYNC_REG = "TRUE" *) logic reset_meta;

    // Asynchronous assertion, two-flop synchronous release
    `N2A_DFF_ARST_VAL(reset_meta, 1'b0, clk, async_reset, 1'b1)
    `N2A_DFF_ARST_VAL(rst, reset_meta, clk, async_reset, 1'b1)

endmodule
