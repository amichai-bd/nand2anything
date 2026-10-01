// Decode and register-address stage (Q101H to Q102H)
//----------------------------------------------------------
// 1. Capture source-register addresses for the execute stage.
// 2. Build the immediate value selected by decode control.
// 3. Read source operands during the execute stage.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_dec
(
    input  logic                 clk,
    input  logic                 rst,
    input  n2l_pkg::t_dec_ctrl            ctrl,
    input  logic                 ready_Q101H,  // stage advance enable from rv_ctrl
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q101H,
    input  logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q101H,
    input  n2l_pkg::t_wb2rf_req           wb2rf_req_Q105H,

    output logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q102H,
    output logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   rs1_data_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   rs2_data_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   imm_Q102H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    logic [n2l_pkg::RV_REG_IDX_W-1:0] rs1_addr_Q102H;
    logic [n2l_pkg::RV_REG_IDX_W-1:0] rs2_addr_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] imm_Q101H;

    // Short alias keeps the immediate bit slicing below readable
    logic [n2l_pkg::RV_INSN_W-1:0] insn_Q101H;

    //----------------------------------------------------------
    // Immediate generator
    //----------------------------------------------------------

    assign insn_Q101H = instruction_Q101H;

    // Each RISC-V format scatters the immediate bits differently, and B/J drop
    // bit 0 because their targets are always 2-byte aligned
    always_comb begin
        unique case (ctrl.imm_sel)
            n2l_pkg::IMM_I_TYPE: imm_Q101H = {{20{insn_Q101H[31]}}, insn_Q101H[31:20]};
            n2l_pkg::IMM_S_TYPE: imm_Q101H = {{20{insn_Q101H[31]}}, insn_Q101H[31:25], insn_Q101H[11:7]};
            n2l_pkg::IMM_B_TYPE: imm_Q101H = {{19{insn_Q101H[31]}}, insn_Q101H[31], insn_Q101H[7], insn_Q101H[30:25], insn_Q101H[11:8], 1'b0};
            n2l_pkg::IMM_U_TYPE: imm_Q101H = {insn_Q101H[31:12], 12'b0};
            n2l_pkg::IMM_J_TYPE: imm_Q101H = {{11{insn_Q101H[31]}}, insn_Q101H[31], insn_Q101H[19:12], insn_Q101H[20], insn_Q101H[30:21], 1'b0};
            default:    imm_Q101H = '0;
        endcase
    end

    //----------------------------------------------------------
    // Register file read/write
    //----------------------------------------------------------

    n2l_regfile u_rv_regfile (
        .clk              (clk),
        .rst              (rst),
        .rs1_addr_Q102H   (rs1_addr_Q102H),
        .rs2_addr_Q102H   (rs2_addr_Q102H),
        .wb2rf_req_Q105H  (wb2rf_req_Q105H),
        .rs1_data_Q102H   (rs1_data_Q102H),
        .rs2_data_Q102H   (rs2_data_Q102H)
    );

    //----------------------------------------------------------
    // Pipeline registers
    //----------------------------------------------------------

    // Q101H -> Q102H, held in place while rv_ctrl stalls this stage
    `N2A_DFF_RST_EN(pc_Q102H, pc_Q101H, clk, ready_Q101H, rst, '0)
    `N2A_DFF_RST_EN(instruction_Q102H, instruction_Q101H, clk, ready_Q101H, rst, '0)
    logic [n2l_pkg::RV_REG_IDX_W-1:0] next_rs1_addr_Q102H;
    assign next_rs1_addr_Q102H = ctrl.rs1;
    `N2A_DFF_RST_EN(rs1_addr_Q102H, next_rs1_addr_Q102H, clk, ready_Q101H, rst, '0)
    logic [n2l_pkg::RV_REG_IDX_W-1:0] next_rs2_addr_Q102H;
    assign next_rs2_addr_Q102H = ctrl.rs2;
    `N2A_DFF_RST_EN(rs2_addr_Q102H, next_rs2_addr_Q102H, clk, ready_Q101H, rst, '0)
    `N2A_DFF_RST_EN(imm_Q102H, imm_Q101H, clk, ready_Q101H, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(decode_instruction_known, clk, rst, instruction_Q101H)
    `N2A_ASSERT_ERROR_KNOWN(decode_imm_known, clk, rst, imm_Q101H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(decode_address_stable_when_held, clk, rst,
                             !ready_Q101H, rs1_addr_Q102H)

endmodule
