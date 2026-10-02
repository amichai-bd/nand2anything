`include "src/common/rtl/macros.vh"

module hack_cpu (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        step_i,
    input  logic [15:0] instruction_i,
    input  logic [15:0] memory_read_data_i,
    output logic [14:0] instruction_address_o,
    output logic [14:0] memory_address_o,
    output logic [15:0] memory_write_data_o,
    output logic        memory_write_enable_o,
    output logic [15:0] a_o,
    output logic [15:0] d_o
);
    logic [15:0] a_q;
    logic [15:0] d_q;
    logic [14:0] pc_q;
    logic [15:0] a_d;
    logic [15:0] d_d;
    logic [14:0] pc_d;
    logic [15:0] alu_y;
    logic [15:0] alu_result;
    logic        alu_zero;
    logic        alu_negative;
    logic        is_c_instruction;
    logic        jump_taken;

    assign is_c_instruction = instruction_i[15];
    assign alu_y = instruction_i[12] ? memory_read_data_i : a_q;

    hack_alu u_alu (
        .x_i  (d_q),
        .y_i  (alu_y),
        .zx_i (instruction_i[11]),
        .nx_i (instruction_i[10]),
        .zy_i (instruction_i[9]),
        .ny_i (instruction_i[8]),
        .f_i  (instruction_i[7]),
        .no_i (instruction_i[6]),
        .out_o(alu_result),
        .zr_o (alu_zero),
        .ng_o (alu_negative)
    );

    always_comb begin
        unique case (instruction_i[2:0])
            3'b000: jump_taken = 1'b0;
            3'b001: jump_taken = !alu_negative && !alu_zero;
            3'b010: jump_taken = alu_zero;
            3'b011: jump_taken = !alu_negative;
            3'b100: jump_taken = alu_negative;
            3'b101: jump_taken = !alu_zero;
            3'b110: jump_taken = alu_negative || alu_zero;
            3'b111: jump_taken = 1'b1;
            default: jump_taken = 1'b0;
        endcase
    end

    assign instruction_address_o = pc_q;
    assign memory_address_o = a_q[14:0];
    assign memory_write_data_o = alu_result;
    // step_i gates every architectural effect: while it is low the presented
    // instruction is neither retired nor allowed to write memory, so an
    // integration may hold the CPU between instructions (two-cycle fetch /
    // execute, or a debug stall). Tied high, the CPU retires one instruction
    // per edge.
    assign memory_write_enable_o =
        !rst_i && step_i && is_c_instruction && instruction_i[3];
    assign a_o = a_q;
    assign d_o = d_q;

    // A-instruction loads A and advances; a C-instruction commits ALU
    // destinations and jumps to the pre-update A when the condition holds.
    always_comb begin
        a_d = a_q;
        d_d = d_q;
        pc_d = pc_q + 15'd1;
        if (!is_c_instruction) begin
            a_d = {1'b0, instruction_i[14:0]};
        end else begin
            if (instruction_i[5]) begin
                a_d = alu_result;
            end
            if (instruction_i[4]) begin
                d_d = alu_result;
            end
            if (jump_taken) begin
                pc_d = a_q[14:0];
            end
        end
    end

    `N2A_DFF_RST_EN(a_q, a_d, clk_i, step_i, rst_i, '0)
    `N2A_DFF_RST_EN(d_q, d_d, clk_i, step_i, rst_i, '0)
    `N2A_DFF_RST_EN(pc_q, pc_d, clk_i, step_i, rst_i, '0)

    `N2A_ASSERT_KNOWN(step_known, clk_i, rst_i, step_i)
    `N2A_ASSERT(
        instruction_known,
        clk_i,
        rst_i,
        !step_i || !$isunknown(instruction_i)
    )
    `N2A_ASSERT(
        selected_memory_operand_known,
        clk_i,
        rst_i,
        !(step_i && is_c_instruction && instruction_i[12]) ||
            !$isunknown(memory_read_data_i)
    )
endmodule
