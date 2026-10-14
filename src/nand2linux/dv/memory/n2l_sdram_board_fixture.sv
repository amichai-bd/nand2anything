// Public resolved-pin boundary for the independent Python board-phase device.
// Capture2 is a deliberate negative-control top, not the board configuration.
module n2l_sdram_board_fixture #(
    parameter bit FAST_IO = 1'b0,
    parameter bit DQ_SPLIT = 1'b0,
    parameter int CAPTURE = FAST_IO ? 3 : 1,
    // Refresh scheduling in fixture clocks: the 12.5 MHz board values by
    // default, 160/195 for a 25 MHz fixture
    parameter int REFRESH_INTERVAL = 62,
    parameter int REFRESH_DEADLINE = 97
) (
    input logic clk, rst, request_valid, request_write,
    input logic [25:0] request_address,
    input logic [127:0] request_data,
    input logic [15:0] request_mask,
    input logic device_drive,
    input logic [31:0] device_data,
    output logic request_ready, response_valid, idle, initialized,
    output logic [127:0] response_data,
    output logic [31:0] refresh_count,
    output logic [12:0] dram_addr,
    output logic [1:0] dram_bank,
    output logic dram_ras_n, dram_cas_n, dram_we_n, dram_cke, dram_cs_n,
    output logic dram_clk,
    output logic [3:0] dram_dqm,
    output logic [31:0] dram_data
);
    tri [31:0] dram_dq;
    logic [31:0] split_data;
    logic split_enable;
    logic unused_memory_safe, unused_reinit_done, unused_engine_ready;
    assign dram_dq = device_drive ? device_data : 32'bz;
    assign dram_data = DQ_SPLIT ? (split_enable ? split_data : device_data) : dram_dq;
    n2l_sdram_ctrl #(
        .FAST_IO(FAST_IO), .DQ_SPLIT(DQ_SPLIT), .REFRESH_INTERVAL(REFRESH_INTERVAL), .REFRESH_DEADLINE(REFRESH_DEADLINE), .READ_CAPTURE(CAPTURE)
    ) u_controller (
        .clk(clk), .rst(rst), .request_valid(request_valid),
        .mem_quiesce(1'b0), .commit_pending(1'b0), .reset_commit(1'b0),
        .memory_safe(unused_memory_safe), .reinit_done(unused_reinit_done),
        .engine_ready(unused_engine_ready),
        .request_write(request_write), .request_address(request_address),
        .request_data(request_data), .request_mask(request_mask),
        .request_ready(request_ready), .response_valid(response_valid),
        .response_data(response_data), .idle(idle), .initialized(initialized),
        .refresh_count(refresh_count), .DRAM_ADDR(dram_addr), .DRAM_BA(dram_bank),
        .DRAM_RAS_N(dram_ras_n), .DRAM_CAS_N(dram_cas_n), .DRAM_WE_N(dram_we_n),
        .DRAM_CKE(dram_cke), .DRAM_CS_N(dram_cs_n), .DRAM_CLK(dram_clk),
        .DRAM_DQM(dram_dqm), .DRAM_DQ(dram_dq), .DRAM_DQ_i(device_data), .DRAM_DQ_o(split_data), .DRAM_DQ_oe(split_enable)
    );
endmodule
