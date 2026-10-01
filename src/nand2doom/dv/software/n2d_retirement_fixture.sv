// Verification-only public-port stimulus for the Python retirement observer.
module n2d_retirement_fixture (
    input logic clk_i,
    input logic [63:0] order_i,
    input logic [31:0] tick_i, address_i, data_i,
    input logic [3:0] mask_i,
    input logic valid_i, memory_valid_i, write_i, trap_i,
    output logic [63:0] observation_order_o,
    output logic [31:0] system_tick_o, observation_memory_address_o,
    output logic [31:0] observation_memory_write_data_o,
    output logic [3:0] observation_memory_write_mask_o,
    output logic observation_valid_o, observation_memory_valid_o,
    output logic observation_memory_write_o, observation_trap_o
);
    always_ff @(posedge clk_i) begin
        observation_order_o <= order_i;
        system_tick_o <= tick_i;
        observation_memory_address_o <= address_i;
        observation_memory_write_data_o <= data_i;
        observation_memory_write_mask_o <= mask_i;
        observation_valid_o <= valid_i;
        observation_memory_valid_o <= memory_valid_i;
        observation_memory_write_o <= write_i;
        observation_trap_o <= trap_i;
    end
endmodule
