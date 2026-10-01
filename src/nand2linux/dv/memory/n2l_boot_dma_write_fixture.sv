`include "src/common/rtl/macros.vh"

// Public-port byte receiver plus writer against a bounded accepting controller.
// Each accepted line makes the controller busy for three clocks before idle.
module n2l_boot_dma_write_fixture (
    input  logic         clk,
    input  logic         rst,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_errors,
    input  logic [31:0]  firmware_len,
    input  logic [31:0]  kernel_len,
    input  logic [31:0]  dtb_len,
    input  logic [1:0]   expected_role,
    input  logic [15:0]  expected_seq_num,
    input  logic [31:0]  expected_generation,
    input  logic [31:0]  expected_offset,
    input  logic         ctrl_allow,
    input  logic         initialized,
    input  logic         commit_ready,
    input  logic         reject_ready,
    output logic [1:0]   credits,
    output logic         reject_valid,
    output logic [15:0]  reject_seq_num,
    output logic         commit_valid,
    output logic [15:0]  commit_seq_num,
    output logic [31:0]  commit_address,
    output logic [15:0]  commit_length,
    output logic         accepted_valid,
    output logic [25:0]  accepted_address,
    output logic [127:0] accepted_data,
    output logic [15:0]  accepted_mask,
    output logic         rx_fault,
    output logic         writer_fault,
    output logic         partial_unknown,
    output logic [31:0]  line_writes,
    output logic [31:0]  wait_cycles,
    output logic         frame_accepted_valid,
    output logic [1:0]   frame_accepted_role,
    output logic [15:0]  frame_accepted_seq_num,
    output logic [31:0]  frame_accepted_generation,
    output logic [31:0]  frame_accepted_address,
    output logic [15:0]  frame_accepted_length,
    output logic         frame_done
);
    logic frame_valid;
    logic frame_slot;
    logic [1:0] frame_role;
    logic [15:0] frame_seq_num;
    logic [31:0] frame_generation;
    logic [31:0] frame_address;
    logic [15:0] frame_length;
    logic read_slot;
    logic [11:0] read_offset;
    logic [7:0] read_byte;
    logic done_valid;
    logic done_slot;
    logic [1:0] commit_role;
    logic [31:0] commit_generation;
    logic request_valid;
    logic request_write;
    logic [25:0] request_address;
    logic [127:0] request_data;
    logic [15:0] request_mask;
    logic request_ready;
    logic [2:0] busy_Q1H;
    logic [2:0] next_busy;
    logic sdram_idle;

    n2l_boot_dma_rx u_rx (
        .clk(clk), .rst(rst), .rx_valid(rx_valid), .rx_byte(rx_byte),
        .rx_errors(rx_errors), .firmware_len(firmware_len),
        .kernel_len(kernel_len), .dtb_len(dtb_len),
        .expected_role(expected_role), .expected_seq_num(expected_seq_num),
        .expected_seq_exhausted(1'b0),
        .expected_generation(expected_generation),
        .expected_offset(expected_offset), .credits(credits),
        .frame_valid(frame_valid), .frame_slot(frame_slot),
        .frame_role(frame_role), .frame_seq_num(frame_seq_num),
        .frame_generation(frame_generation), .frame_address(frame_address),
        .frame_length(frame_length), .done_valid(done_valid),
        .accepted_valid(frame_accepted_valid),
        .accepted_role(frame_accepted_role),
        .accepted_seq_num(frame_accepted_seq_num),
        .accepted_generation(frame_accepted_generation),
        .accepted_address(frame_accepted_address),
        .accepted_length(frame_accepted_length),
        .frame_done(frame_done),
        .done_slot(done_slot), .read_slot(read_slot),
        .read_offset(read_offset), .read_byte(read_byte),
        .reject_valid(reject_valid), .reject_ready(reject_ready),
        .reject_seq_num(reject_seq_num), .fault(rx_fault)
    );

    n2l_boot_dma_writer u_writer (
        .clk(clk), .rst(rst), .rx_fault(rx_fault),
        .frame_valid(frame_valid), .frame_slot(frame_slot),
        .frame_role(frame_role), .frame_seq_num(frame_seq_num),
        .frame_generation(frame_generation),
        .frame_address(frame_address), .frame_length(frame_length),
        .read_slot(read_slot), .read_offset(read_offset),
        .read_byte(read_byte), .done_valid(done_valid),
        .done_slot(done_slot), .commit_valid(commit_valid),
        .commit_ready(commit_ready), .commit_role(commit_role),
        .commit_seq_num(commit_seq_num),
        .commit_generation(commit_generation),
        .commit_address(commit_address), .commit_length(commit_length),
        .request_valid(request_valid), .request_write(request_write),
        .request_address(request_address), .request_data(request_data),
        .request_mask(request_mask), .request_ready(request_ready),
        .response_valid(1'b0), .sdram_idle(sdram_idle),
        .sdram_initialized(initialized), .fault(writer_fault),
        .partial_unknown(partial_unknown), .line_writes(line_writes),
        .wait_cycles(wait_cycles)
    );

    assign sdram_idle = busy_Q1H == 3'b0;
    assign request_ready = ctrl_allow && initialized && sdram_idle;
    assign accepted_valid = request_valid && request_ready;
    assign accepted_address = request_address;
    assign accepted_data = request_data;
    assign accepted_mask = request_mask;
    always_comb begin
        next_busy = busy_Q1H;
        if (accepted_valid) next_busy = 3'd3;
        else if (busy_Q1H != 3'b0) next_busy = busy_Q1H - 3'd1;
    end
    `N2A_DFF_RST(busy_Q1H, next_busy, clk, rst)
endmodule
