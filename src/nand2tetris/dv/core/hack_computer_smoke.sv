`include "src/common/rtl/macros.vh"

module hack_computer_smoke (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic [15:0] instruction_i,
    output logic [14:0] instruction_address_o,
    output logic [14:0] memory_address_o,
    output logic [15:0] memory_write_data_o,
    output logic        memory_write_enable_o,
    output logic [15:0] memory_read_data_o,
    output logic [15:0] a_o,
    output logic [15:0] d_o
);
    logic [14:0] cpu_memory_address;
    logic [15:0] cpu_memory_write_data;
    logic        cpu_memory_write_enable;
    logic        memory_source_instruction;

    assign memory_source_instruction = instruction_i[15] && instruction_i[12];
    assign memory_address_o = cpu_memory_address;
    assign memory_write_data_o = cpu_memory_write_data;
    assign memory_write_enable_o = cpu_memory_write_enable;

    hack_cpu u_cpu (
        .clk_i                (clk_i),
        .rst_i                (rst_i),
        .step_i               (1'b1),
        .instruction_i        (instruction_i),
        .memory_read_data_i   (memory_read_data_o),
        .instruction_address_o(instruction_address_o),
        .memory_address_o     (cpu_memory_address),
        .memory_write_data_o  (cpu_memory_write_data),
        .memory_write_enable_o(cpu_memory_write_enable),
        .a_o                  (a_o),
        .d_o                  (d_o)
    );

    n2a_sync_ram #(
        .DATA_WIDTH(16),
        .DEPTH     (256),
        .ADDR_WIDTH(8)
    ) u_data_ram (
        .clk_i         (clk_i),
        .write_enable_i(cpu_memory_write_enable),
        .address_i     (cpu_memory_address[7:0]),
        .write_data_i  (cpu_memory_write_data),
        .read_data_o   (memory_read_data_o)
    );

    `N2A_ASSERT_NEVER(
        memory_address_out_of_range,
        clk_i,
        rst_i,
        (cpu_memory_write_enable || memory_source_instruction) &&
            |cpu_memory_address[14:8]
    )
    `N2A_ASSERT_NEVER(
        synchronous_ram_used_as_ready_operand,
        clk_i,
        rst_i,
        memory_source_instruction
    )
endmodule
