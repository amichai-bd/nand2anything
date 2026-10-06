// G3 controller-only boundary; no storage backdoor, retained controller or CPU.
module n2l_sdram_g3_fixture (
    input logic clk, rst,
    input logic request_valid, request_write,
    input logic [25:0] request_address,
    input logic [127:0] request_data,
    input logic [15:0] request_mask,
    output logic request_ready, response_valid, idle, initialized,
    output logic [127:0] response_data,
    output logic [31:0] refresh_count,
    output logic [12:0] dram_addr,
    output logic [1:0] dram_bank,
    output logic dram_ras_n, dram_cas_n, dram_we_n, dram_cke, dram_cs_n,
    output logic dram_clk, dram_dqml, dram_dqmh,
    output logic [15:0] dram_data,
    output int model_refreshes, model_reads, model_writes, model_unwritten
);
    tri [15:0] dram_dq;
    int unused_events, unused_offset;
    logic unused_write;
    logic unused_memory_safe, unused_reinit_done, unused_engine_ready;
    assign dram_data = dram_dq;
    n2l_sdram_ctrl #(
        .REFRESH_INTERVAL(160), .REFRESH_DEADLINE(195), .READ_CAPTURE(n2l_sdram_pkg::SDRAM_READ_CAPTURE)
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
        .DRAM_DQML(dram_dqml), .DRAM_DQMH(dram_dqmh), .DRAM_DQ(dram_dq)
    );
    n2l_sdram_model #(.ALLOW_UNWRITTEN(1'b0)) u_device (
        .rst(rst), .dram_clk(dram_clk), .addr(dram_addr), .bank(dram_bank),
        .ras_n(dram_ras_n), .cas_n(dram_cas_n), .we_n(dram_we_n),
        .cke(dram_cke), .cs_n(dram_cs_n), .dqml(dram_dqml), .dqmh(dram_dqmh),
        .dq(dram_dq), .refreshes(model_refreshes), .reads(model_reads),
        .writes(model_writes), .unwritten_reads(model_unwritten),
        .event_count(unused_events), .event_write(unused_write), .event_offset(unused_offset)
    );
endmodule
