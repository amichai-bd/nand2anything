// Q105H writeback and retirement observation
//----------------------------------------------------------
// 1. Write the committed destination register from the Q105H record.
// 2. Publish the Q105H record as the registered observation port: one
//    valid pulse per ordinary retirement or precise trap, in program order.
//----------------------------------------------------------

module n2d_wb (
    input  n2d_core_pkg::t_retire q105_i,

    output logic        rf_write_enable_o,
    output logic [4:0]  rf_write_index_o,
    output logic [31:0] rf_write_data_o,

    output logic        observation_valid_o,
    output logic [63:0] observation_order_o,
    output logic [31:0] observation_pc_o,
    output logic [31:0] observation_instruction_o,
    output logic [31:0] observation_next_pc_o,
    output logic [4:0]  observation_rd_address_o,
    output logic        observation_rd_write_o,
    output logic [31:0] observation_rd_write_data_o,
    output logic        observation_memory_valid_o,
    output logic        observation_memory_write_o,
    output logic [31:0] observation_memory_address_o,
    output logic [31:0] observation_memory_read_data_o,
    output logic [31:0] observation_memory_write_data_o,
    output logic [3:0]  observation_memory_read_mask_o,
    output logic [3:0]  observation_memory_write_mask_o,
    output logic        observation_trap_o,
    output logic [31:0] observation_cause_o,
    output logic [31:0] observation_trap_value_o
);
    always_comb begin
        rf_write_enable_o = q105_i.valid && q105_i.rd_write;
        rf_write_index_o = q105_i.rd_address;
        rf_write_data_o = q105_i.rd_write_data;

        observation_valid_o = q105_i.valid;
        observation_order_o = q105_i.order;
        observation_pc_o = q105_i.pc;
        observation_instruction_o = q105_i.instruction;
        observation_next_pc_o = q105_i.next_pc;
        observation_rd_address_o = q105_i.rd_address;
        observation_rd_write_o = q105_i.rd_write;
        observation_rd_write_data_o = q105_i.rd_write_data;
        observation_memory_valid_o = q105_i.memory_valid;
        observation_memory_write_o = q105_i.memory_write;
        observation_memory_address_o = q105_i.memory_address;
        observation_memory_read_data_o = q105_i.memory_read_data;
        observation_memory_write_data_o = q105_i.memory_write_data;
        observation_memory_read_mask_o = q105_i.memory_read_mask;
        observation_memory_write_mask_o = q105_i.memory_write_mask;
        observation_trap_o = q105_i.trap;
        observation_cause_o = q105_i.cause;
        observation_trap_value_o = q105_i.trap_value;
    end

    logic unused_wb;
    assign unused_wb = ^{q105_i.suppress_instret, q105_i.is_mul};
endmodule
