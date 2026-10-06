// Simulation-only diagnostic: continuously observed public commits, no DUT taps.
module n2l_memset_shadow (
    input logic clk, rst,
    input logic [63:0] cycles, retire_count,
    input logic retire_valid,
    input logic rf_write_en, trap,
    input logic [4:0] rf_rd,
    input logic [31:0] rf_data, pc, instruction,
    output logic [31:0] code_base, code_end,
    // Low word first: ra, t0, a0, a1, a2, a3. Unknown until written.
    output logic [191:0] registers,
    output logic [5:0] known,
    // Entry operands are PRE-entry-instruction state: ra, a0, a1, a2.
    output logic [127:0] entry_registers,
    output logic [3:0] entry_known,
    output logic entry_seen,
    output logic [63:0] entry_cycle, entry_count,
    // Last in-range commit and POST-commit state, independent of valid pulses.
    output logic inside_seen,
    output logic [63:0] inside_cycle, inside_count,
    output logic [31:0] inside_pc,
    output logic [191:0] inside_registers,
    output logic [5:0] inside_known
);
    timeunit 1ns;
    timeprecision 1ps;
    // These exact constants are checked against the pinned ELF contract by DV.
    assign code_base = 32'hc02be020;
    assign code_end = 32'hc02be130;
    logic [191:0] next_registers;
    logic [5:0] next_known;
    always_comb begin
        next_registers = registers;
        next_known = known;
        if (retire_valid && rf_write_en) begin
            case (rf_rd)
                5'd1: begin next_registers[31:0] = rf_data; next_known[0] = 1'b1; end
                5'd5: begin next_registers[63:32] = rf_data; next_known[1] = 1'b1; end
                5'd10: begin next_registers[95:64] = rf_data; next_known[2] = 1'b1; end
                5'd11: begin next_registers[127:96] = rf_data; next_known[3] = 1'b1; end
                5'd12: begin next_registers[159:128] = rf_data; next_known[4] = 1'b1; end
                5'd13: begin next_registers[191:160] = rf_data; next_known[5] = 1'b1; end
                default: begin end
            endcase
        end
    end
    always @(posedge clk) begin
        if (rst) begin
            registers <= '0; known <= '0;
            entry_registers <= '0; entry_known <= '0; entry_seen <= 1'b0;
            entry_cycle <= '0; entry_count <= '0;
            inside_seen <= 1'b0; inside_cycle <= '0; inside_count <= '0;
            inside_pc <= '0; inside_registers <= '0; inside_known <= '0;
        end else begin
            registers <= next_registers; known <= next_known;
            if (retire_valid && !trap && pc >= code_base &&
                pc < code_end && pc[1:0] == 2'b00) begin
                inside_seen <= 1'b1;
                inside_cycle <= cycles + 64'd1;
                inside_count <= retire_count + 64'd1;
                inside_pc <= pc;
                inside_registers <= next_registers;
                inside_known <= next_known;
                if (pc == code_base && instruction == 32'h00050293) begin
                    entry_seen <= 1'b1;
                    entry_cycle <= cycles + 64'd1;
                    entry_count <= retire_count + 64'd1;
                    entry_registers <= {registers[159:64], registers[31:0]};
                    entry_known <= {known[4:2], known[0]};
                end
            end
        end
    end
endmodule
