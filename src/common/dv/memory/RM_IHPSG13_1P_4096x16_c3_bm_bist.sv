// DV-only Verilator behavioral model of the IHP SG13G2 single-port SRAM macro
// RM_IHPSG13_1P_4096x16_c3_bm_bist (port list as the PDK cell). Written from
// the datasheet operation table (IHP-Open-PDK libs.ref/sg13g2_sram/doc), not
// copied from the vendor model. Only the functional mode is modelled:
//   MEN=0, or MEN=1 with REN=WEN=0  no operation, A_DOUT holds;
//   REN=1, WEN=0                    read: A_DOUT = word, one edge later;
//   REN=0, WEN=1                    masked write, A_DOUT holds;
//   REN=1, WEN=1                    write-through: A_DOUT = the new word.
// BIST must stay disabled and A_DLY tied 1 (datasheet mandate); both are
// checked on every edge. Never listed by a synthesis source list.
module RM_IHPSG13_1P_4096x16_c3_bm_bist (
    input  logic        A_CLK,
    input  logic        A_MEN,
    input  logic        A_WEN,
    input  logic        A_REN,
    input  logic [11:0] A_ADDR,
    input  logic [15:0] A_DIN,
    input  logic        A_DLY,
    output logic [15:0] A_DOUT,
    input  logic [15:0] A_BM,
    input  logic        A_BIST_CLK,
    input  logic        A_BIST_EN,
    input  logic        A_BIST_MEN,
    input  logic        A_BIST_WEN,
    input  logic        A_BIST_REN,
    input  logic [11:0] A_BIST_ADDR,
    input  logic [15:0] A_BIST_DIN,
    input  logic [15:0] A_BIST_BM
);
    logic [15:0] memory [0:4095];
    logic [15:0] merged;

    assign merged = (memory[A_ADDR] & ~A_BM) | (A_DIN & A_BM);

    always_ff @(posedge A_CLK) begin
        if (A_BIST_EN !== 1'b0 || A_DLY !== 1'b1) begin
            $fatal(1, "IHP 1P SRAM model: BIST_EN must be 0 and DLY 1");
        end
        if (A_MEN) begin
            if (A_WEN) begin
                memory[A_ADDR] <= merged;
            end
            if (A_REN) begin
                A_DOUT <= A_WEN ? merged : memory[A_ADDR];
            end
        end
    end

    logic unused_bist;
    assign unused_bist = ^{A_BIST_CLK, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
                           A_BIST_ADDR, A_BIST_DIN, A_BIST_BM};
endmodule
