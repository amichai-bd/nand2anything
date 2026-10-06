// RV32M multiply/divide unit
//----------------------------------------------------------
// 1. Multiply: issue_i with a MUL-class funct3 on the Q102H-to-Q103H edge
//    registers the operands; mul_result_o is the selected product word in
//    Q103H, registered into Q104H by the pipeline.
// 2. Divide: issue_i with a DIV-class funct3 while the Q102H slot holds its
//    operands starts a restoring divider. busy_o stays high for the 32
//    iterations; result_valid_o then holds the sign-corrected quotient or
//    remainder until the slot leaves Q102H (consume_i) or is killed.
//----------------------------------------------------------
// Divide-by-zero returns all ones (quotient) or the dividend (remainder);
// signed 0x80000000 / -1 returns 0x80000000 with remainder zero.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2d_muldiv (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        issue_i,
    input  logic [2:0]  funct3_i,
    input  logic [31:0] rs1_i,
    input  logic [31:0] rs2_i,
    // The Q102H divide leaves Q102H with its result (clears result_valid_o)
    input  logic        consume_i,
    // The Q102H divide was flushed: abandon it
    input  logic        kill_i,
    output logic        busy_o,
    output logic        result_valid_o,
    output logic [31:0] div_result_o,
    output logic [31:0] mul_result_o
);

    typedef struct packed {
        logic [2:0]  mul_funct3;
        logic [31:0] mul_rs1;
        logic [31:0] mul_rs2;
        logic        div_busy;
        logic        div_done;
        logic        div_remainder_op;
        logic [4:0]  div_count;
        logic [31:0] div_quotient;
        logic [31:0] div_remainder;
        logic [31:0] div_divisor;
        logic        div_negative_quotient;
        logic        div_negative_remainder;
        logic [31:0] div_result;
    } t_muldiv_regs;

    t_muldiv_regs md_q, md_d;
    logic        div_issue;
    logic        mul_issue;
    logic        div_signed;
    logic [31:0] quotient_next;
    logic [32:0] remainder_next;
    logic [63:0] product;

    // One restoring step per cycle shares the arithmetic for DIV[U]/REM[U].
    always_comb begin
        remainder_next = {md_q.div_remainder, md_q.div_quotient[31]};
        quotient_next = {md_q.div_quotient[30:0], 1'b0};
        if (remainder_next >= {1'b0, md_q.div_divisor}) begin
            remainder_next = remainder_next - {1'b0, md_q.div_divisor};
            quotient_next[0] = 1'b1;
        end
    end

    always_comb begin
        mul_issue = issue_i && !funct3_i[2];
        div_issue = issue_i && funct3_i[2];
        div_signed = !funct3_i[0];

        md_d = md_q;
        if (mul_issue) begin
            md_d.mul_funct3 = funct3_i;
            md_d.mul_rs1 = rs1_i;
            md_d.mul_rs2 = rs2_i;
        end

        if (kill_i) begin
            md_d.div_busy = 1'b0;
            md_d.div_done = 1'b0;
        end else if (div_issue) begin
            md_d.div_busy = 1'b1;
            md_d.div_done = 1'b0;
            md_d.div_count = 5'd0;
            md_d.div_remainder_op = funct3_i[1];
            md_d.div_quotient = (div_signed && rs1_i[31]) ? -rs1_i : rs1_i;
            md_d.div_divisor = (div_signed && rs2_i[31]) ? -rs2_i : rs2_i;
            md_d.div_remainder = 32'b0;
            md_d.div_negative_quotient = div_signed && (rs1_i[31] ^ rs2_i[31]) && (rs2_i != 32'b0);
            md_d.div_negative_remainder = div_signed && rs1_i[31];
        end else if (md_q.div_busy) begin
            md_d.div_quotient = quotient_next;
            md_d.div_remainder = remainder_next[31:0];
            md_d.div_count = md_q.div_count + 5'd1;
            if (md_q.div_count == 5'd31) begin
                md_d.div_busy = 1'b0;
                md_d.div_done = 1'b1;
                if (md_q.div_remainder_op)
                    md_d.div_result = md_q.div_negative_remainder ?
                        -remainder_next[31:0] : remainder_next[31:0];
                else
                    md_d.div_result = md_q.div_negative_quotient ? -quotient_next : quotient_next;
            end
        end else if (consume_i) begin
            md_d.div_done = 1'b0;
        end

        case (md_q.mul_funct3[1:0])
            2'b01: product = $signed({{32{md_q.mul_rs1[31]}}, md_q.mul_rs1}) *
                             $signed({{32{md_q.mul_rs2[31]}}, md_q.mul_rs2});
            2'b10: product = $signed({{32{md_q.mul_rs1[31]}}, md_q.mul_rs1}) *
                             $signed({32'b0, md_q.mul_rs2});
            // MUL and MULHU: the low word is identical for either signedness.
            default: product = {32'b0, md_q.mul_rs1} * {32'b0, md_q.mul_rs2};
        endcase
        mul_result_o = (md_q.mul_funct3[1:0] == 2'b00) ? product[31:0] : product[63:32];

        busy_o = md_q.div_busy;
        result_valid_o = md_q.div_done;
        div_result_o = md_q.div_result;
    end

    `N2A_DFF_RST(md_q, md_d, clk_i, rst_i)

    `N2A_ASSERT_NEVER(muldiv_divide_issue_while_busy, clk_i, rst_i,
        div_issue && (md_q.div_busy || md_q.div_done) && !kill_i)
endmodule
