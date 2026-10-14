// DV-only, independently written from the official IHP macro datasheet:
// https://github.com/IHP-GmbH/IHP-Open-PDK/blob/main/ihp-sg13g2/libs.ref/sg13g2_sram/doc/RM_IHPSG13_2P_1024x16_c2_bm_bist.txt
// Models only the edge backend's supported wiring: same clock, A full-word
// writes, B reads, no BIST, DLY=1. Deliberately FATAL on every simultaneous
// same-address access; passing proves the wrapper avoids undefined macro
// collisions rather than inheriting this model's NBA ordering. This is not
// a vendor model, a timing model, or evidence of silicon qualification.
/* verilator lint_off DECLFILENAME */
module RM_IHPSG13_2P_1024x16_c2_bm_bist (
    input logic A_CLK,
    input logic A_MEN,
    input logic A_WEN,
    input logic A_REN,
    input logic [9:0] A_ADDR,
    input logic [15:0] A_DIN,
    input logic A_DLY,
    output logic [15:0] A_DOUT,
    input logic [15:0] A_BM,
    input logic A_BIST_CLK,
    input logic A_BIST_EN,
    input logic A_BIST_MEN,
    input logic A_BIST_WEN,
    input logic A_BIST_REN,
    input logic [9:0] A_BIST_ADDR,
    input logic [15:0] A_BIST_DIN,
    input logic [15:0] A_BIST_BM,
    input logic B_CLK,
    input logic B_MEN,
    input logic B_WEN,
    input logic B_REN,
    input logic [9:0] B_ADDR,
    input logic [15:0] B_DIN,
    input logic B_DLY,
    output logic [15:0] B_DOUT,
    input logic [15:0] B_BM,
    input logic B_BIST_CLK,
    input logic B_BIST_EN,
    input logic B_BIST_MEN,
    input logic B_BIST_WEN,
    input logic B_BIST_REN,
    input logic [9:0] B_BIST_ADDR,
    input logic [15:0] B_BIST_DIN,
    input logic [15:0] B_BIST_BM
);
  logic [15:0] memory [0:1023];
  assign A_DOUT = 16'b0; // A_REN is forbidden in this restricted model.
  always @(posedge A_CLK) begin
    if (B_CLK !== 1'b1 || A_DLY !== 1'b1 || B_DLY !== 1'b1 ||
        A_REN !== 1'b0 || B_WEN !== 1'b0 || A_WEN !== 1'b1 || B_REN !== 1'b1 ||
        A_BM !== 16'hffff || B_BM !== 16'b0 || B_DIN !== 16'b0 ||
        {A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
         A_BIST_ADDR, A_BIST_DIN, A_BIST_BM,
         B_BIST_CLK, B_BIST_EN, B_BIST_MEN, B_BIST_WEN, B_BIST_REN,
         B_BIST_ADDR, B_BIST_DIN, B_BIST_BM} !== '0)
      $fatal(1, "IHP edge DV model: unsupported macro wiring");
    if (A_MEN && B_MEN && A_ADDR == B_ADDR)
      $fatal(1, "IHP edge DV model: simultaneous same-address physical access");
    if (A_MEN) memory[A_ADDR] <= A_DIN;
    if (B_MEN) B_DOUT <= memory[B_ADDR];
  end
endmodule
