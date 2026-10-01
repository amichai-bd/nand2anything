module n2l_atomic_boundary_fixture (
    input logic clk, rst, start, advance, clear_reservation,
    input logic [3:0] operation,
    input logic [31:0] address, vaddr, operand, loaded_word,
    output logic busy, done, request_valid,
    output logic [1:0] request_command, effect_command,
    output logic [31:0] request_address, request_data, result,
    output logic [31:0] effect_address, effect_data,
    output logic [3:0] request_bytes, effect_bytes,
    output logic request_signed, effect_signed
);
    n2l_pkg::t_core2mem_req request, effect;
    n2l_atomic u_atomic (
        .clk(clk), .rst(rst), .atomic_req_valid_Q102H(start),
        .ready_Q102H(advance),
        .atomic_op_Q102H(n2l_pkg::t_atomic_op'(operation)),
        .address_Q102H(address), .vaddr_Q102H(vaddr),
        .rs2_data_Q102H(operand), .mem_rd_data_Q105H(loaded_word),
        .reservation_clear(clear_reservation), .atomic_busy_Q102H(busy),
        .atomic_result_valid_Q102H(done), .atomic_result_Q102H(result),
        .atomic_mem_req_Q103H(request), .atomic_mem_req_valid_Q103H(request_valid),
        .atomic_effect_Q102H(effect)
    );
    assign request_command = request.cmd;
    assign request_address = request.address;
    assign request_data = request.wr_data;
    assign request_bytes = request.byte_en;
    assign request_signed = request.is_signed;
    assign effect_command = effect.cmd;
    assign effect_address = effect.address;
    assign effect_data = effect.wr_data;
    assign effect_bytes = effect.byte_en;
    assign effect_signed = effect.is_signed;
endmodule
