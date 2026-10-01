module n2l_shared_regfile_consumer (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        state_update_valid_i,
    input  logic [4:0]  state_update_index_i,
    input  logic [31:0] state_update_data_i,
    input  logic [4:0]  observe_a_index_i,
    output logic [31:0] observe_a_data_o,
    input  logic [4:0]  observe_b_index_i,
    output logic [31:0] observe_b_data_o
);
    // Linux policy stays in this wrapper; common owns only register state.
    n2a_rv32_regfile shared_register_file (
        .clk_i(clk_i),
        .rst_i(rst_i),
        .read_a_index_i(observe_a_index_i),
        .read_a_data_o(observe_a_data_o),
        .read_b_index_i(observe_b_index_i),
        .read_b_data_o(observe_b_data_o),
        .write_enable_i(state_update_valid_i),
        .write_index_i(state_update_index_i),
        .write_data_i(state_update_data_i)
    );
endmodule
