// DV-only Verilator behavioral model of the IHP SG13G2 two-port SRAM macro
// RM_IHPSG13_2P_1024x16_c2_bm_bist (port list as the PDK cell). Written from
// the datasheet (IHP-Open-PDK libs.ref/sg13g2_sram/doc), not copied from the
// vendor model. Each port has its own clock and the single-port operation
// table: no operation / read / masked write / write-through, A_DOUT and
// B_DOUT one edge later and held otherwise. The datasheet states "there is
// no conflict handling": this model fails on any same-address access of both
// ports at the same simulation instant, so a consumer that relies on time
// separation (n2a_sdp_ram_ihp) proves it never collides. BIST must stay
// disabled and *_DLY tied 1. Never listed by a synthesis source list.
module RM_IHPSG13_2P_1024x16_c2_bm_bist (
    input  logic        A_CLK,
    input  logic        A_MEN,
    input  logic        A_WEN,
    input  logic        A_REN,
    input  logic [9:0]  A_ADDR,
    input  logic [15:0] A_DIN,
    input  logic        A_DLY,
    output logic [15:0] A_DOUT,
    input  logic [15:0] A_BM,
    input  logic        A_BIST_CLK,
    input  logic        A_BIST_EN,
    input  logic        A_BIST_MEN,
    input  logic        A_BIST_WEN,
    input  logic        A_BIST_REN,
    input  logic [9:0]  A_BIST_ADDR,
    input  logic [15:0] A_BIST_DIN,
    input  logic [15:0] A_BIST_BM,
    input  logic        B_CLK,
    input  logic        B_MEN,
    input  logic        B_WEN,
    input  logic        B_REN,
    input  logic [9:0]  B_ADDR,
    input  logic [15:0] B_DIN,
    input  logic        B_DLY,
    output logic [15:0] B_DOUT,
    input  logic [15:0] B_BM,
    input  logic        B_BIST_CLK,
    input  logic        B_BIST_EN,
    input  logic        B_BIST_MEN,
    input  logic        B_BIST_WEN,
    input  logic        B_BIST_REN,
    input  logic [9:0]  B_BIST_ADDR,
    input  logic [15:0] B_BIST_DIN,
    input  logic [15:0] B_BIST_BM
);
    // Both ports write one array, each on its own clock (a true two-port
    // macro), so the array has two clocked drivers by construction.
    /* verilator lint_off MULTIDRIVEN */
    logic [15:0] memory [0:1023];
    /* verilator lint_on MULTIDRIVEN */
    logic [15:0] a_merged;
    logic [15:0] b_merged;
    // Last access instant and address of each port, for the collision check.
    time         a_time;
    time         b_time;
    logic [9:0]  a_last;
    logic [9:0]  b_last;
    logic        a_any;
    logic        b_any;

    initial begin
        a_any = 1'b0;
        b_any = 1'b0;
    end

    assign a_merged = (memory[A_ADDR] & ~A_BM) | (A_DIN & A_BM);
    assign b_merged = (memory[B_ADDR] & ~B_BM) | (B_DIN & B_BM);

    always @(posedge A_CLK) begin
        if (A_BIST_EN !== 1'b0 || A_DLY !== 1'b1) begin
            $fatal(1, "IHP 2P SRAM model: A_BIST_EN must be 0 and A_DLY 1");
        end
        if (A_MEN && (A_WEN || A_REN)) begin
            a_any <= 1'b1;
            a_time <= $time;
            a_last <= A_ADDR;
            if (A_WEN) begin
                memory[A_ADDR] <= a_merged;
            end
            if (A_REN) begin
                A_DOUT <= A_WEN ? a_merged : memory[A_ADDR];
            end
        end
    end

    always @(posedge B_CLK) begin
        if (B_BIST_EN !== 1'b0 || B_DLY !== 1'b1) begin
            $fatal(1, "IHP 2P SRAM model: B_BIST_EN must be 0 and B_DLY 1");
        end
        if (B_MEN && (B_WEN || B_REN)) begin
            b_any <= 1'b1;
            b_time <= $time;
            b_last <= B_ADDR;
            if (B_WEN) begin
                memory[B_ADDR] <= b_merged;
            end
            if (B_REN) begin
                B_DOUT <= B_WEN ? b_merged : memory[B_ADDR];
            end
        end
    end

    // Both ports clocked at one instant on one address: undefined in silicon.
    always_comb begin
        if (a_any && b_any && a_time == b_time && a_last == b_last) begin
            $fatal(1, "IHP 2P SRAM model: ports A and B hit address %0d at one instant", a_last);
        end
    end

    logic unused_bist;
    assign unused_bist = ^{A_BIST_CLK, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
                           A_BIST_ADDR, A_BIST_DIN, A_BIST_BM,
                           B_BIST_CLK, B_BIST_MEN, B_BIST_WEN, B_BIST_REN,
                           B_BIST_ADDR, B_BIST_DIN, B_BIST_BM};
endmodule
