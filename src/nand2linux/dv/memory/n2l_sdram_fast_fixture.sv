// Public fast-memory acceptance boundary, including the real cold-release
// synchronizer, synchronous mailbox and production controller. Python owns
// the independent timed device; no Quartus-generated simulation model.
module n2l_sdram_fast_fixture #(
    // DV-only peer faults; production RTL has no injection interface.
    parameter int FAULT_KIND = 0
) (
    input logic clk, clk_cpu, rst,
    input logic request_valid, request_write,
    input logic [25:0] request_address,
    input logic [127:0] request_data,
    input logic [15:0] request_mask,
    input logic device_drive,
    input logic [31:0] device_data,
    input logic quiesce, commit_pending, reset_commit,
    output logic request_ready, response_valid, idle, initialized,
    output logic [127:0] response_data,
    output logic [31:0] refresh_count,
    output logic memory_safe, reinit_done, engine_ready,
    output logic qualified_rst, mem_last, io_drive,
    output logic [12:0] dram_addr,
    output logic [1:0] dram_bank,
    output logic dram_ras_n, dram_cas_n, dram_we_n, dram_cke, dram_cs_n,
    output logic dram_clk,
    output logic [3:0] dram_dqm,
    output logic [31:0] dram_data
);
    logic unused_628_drained_0;

    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

    tri [31:0] dram_dq;
    logic valid, write, ready, response, ctrl_idle, ctrl_initialized;
    logic [25:0] address;
    logic [127:0] data, line;
    logic [15:0] mask;
    logic [31:0] ctrl_refresh;
    logic ctrl_commit, ctrl_pending, ctrl_safe, ctrl_done, ctrl_engine_ready;
    logic fault_block;
    assign fault_block = (FAULT_KIND == 3) && commit_pending;
    n2l_reset_sync u_release (.clk(clk_cpu), .async_reset(rst), .rst(qualified_rst));
    assign dram_dq = device_drive ? device_data : 32'bz;
    assign dram_data = dram_dq;
    assign io_drive = u_controller.drive_data;
    n2l_sdram_crossing u_crossing (
            .drained(unused_628_drained_0),
        .clk_cpu(clk_cpu), .clk_mem(clk), .rst(qualified_rst),
        .request_valid, .request_write, .request_address, .request_data, .request_mask,
        .request_ready, .response_valid, .response_data, .idle, .initialized, .refresh_count,
        .quiesce, .commit_pending, .reset_commit, .memory_safe, .reinit_done, .engine_ready,
        .ctrl_valid(valid), .ctrl_write(write), .ctrl_address(address),
        .ctrl_data(data), .ctrl_mask(mask), .ctrl_ready(ready && !fault_block),
        .ctrl_response(response || ((FAULT_KIND == 1) && quiesce)),
        .ctrl_line(line), .ctrl_idle(ctrl_idle), .ctrl_initialized(ctrl_initialized),
        .ctrl_refresh_count(ctrl_refresh), .ctrl_safe(ctrl_safe), .ctrl_done(ctrl_done || ((FAULT_KIND == 2) && quiesce)),
        .ctrl_engine_ready(ctrl_engine_ready), .ctrl_commit(ctrl_commit), .ctrl_pending(ctrl_pending), .mem_last
    );
    n2l_sdram_ctrl #(.FAST_IO(1'b1)) u_controller (
        .clk(clk), .rst(qualified_rst), .request_valid(valid && !fault_block), .request_write(write),
        .request_address(address), .request_data(data), .request_mask(mask),
        .request_ready(ready), .response_valid(response), .response_data(line),
        .idle(ctrl_idle), .initialized(ctrl_initialized), .refresh_count(ctrl_refresh),
        .mem_quiesce(quiesce), .commit_pending(ctrl_pending), .reset_commit(ctrl_commit),
        .memory_safe(ctrl_safe), .reinit_done(ctrl_done), .engine_ready(ctrl_engine_ready),
        .DRAM_ADDR(dram_addr), .DRAM_BA(dram_bank), .DRAM_RAS_N(dram_ras_n),
        .DRAM_CAS_N(dram_cas_n), .DRAM_WE_N(dram_we_n), .DRAM_CKE(dram_cke),
        .DRAM_CS_N(dram_cs_n), .DRAM_CLK(dram_clk), .DRAM_DQM(dram_dqm), .DRAM_DQ(dram_dq), .DRAM_DQ_i('0), .DRAM_DQ_o(unused_split_dq_output), .DRAM_DQ_oe(unused_split_dq_enable)
    );
endmodule
