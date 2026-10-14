// G3 controller-only boundary; no storage backdoor, retained controller or CPU.
// A second model instance (probe_*) takes test-driven command pins on the same
// device clock with its truncation fatal off, in reset unless probe_enable: the test proves the model's
// read-launch edge and its truncating-PRECHARGE rule there.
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
    output logic dram_clk,
    output logic [3:0] dram_dqm,
    output logic [31:0] dram_data,
    output int model_refreshes, model_reads, model_writes, model_unwritten,
    input logic probe_enable,
    input logic [12:0] probe_addr,
    input logic [1:0] probe_bank,
    input logic probe_ras_n, probe_cas_n, probe_we_n,
    output logic probe_drive,
    output int probe_reads, probe_truncations
);
    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

    tri [31:0] probe_unused_dq;
    int probe_unused_refreshes, probe_unused_writes, probe_unused_unwritten;
    int probe_unused_events, probe_unused_offset;
    logic probe_unused_write;
    tri [31:0] dram_dq;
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
        .DRAM_DQM(dram_dqm), .DRAM_DQ(dram_dq), .DRAM_DQ_i('0), .DRAM_DQ_o(unused_split_dq_output), .DRAM_DQ_oe(unused_split_dq_enable)
    );
    n2l_sdram_model #(.ALLOW_UNWRITTEN(1'b0)) u_device (
        .rst(rst), .dram_clk(dram_clk), .addr(dram_addr), .bank(dram_bank),
        .ras_n(dram_ras_n), .cas_n(dram_cas_n), .we_n(dram_we_n),
        .cke(dram_cke), .cs_n(dram_cs_n), .dqm(dram_dqm),
        .dq(dram_dq), .refreshes(model_refreshes), .reads(model_reads),
        .writes(model_writes), .unwritten_reads(model_unwritten),
        .event_count(unused_events), .event_write(unused_write), .event_offset(unused_offset)
    );
    n2l_sdram_model #(.FATAL_TRUNCATE(1'b0)) u_probe (
        .rst(!probe_enable), .dram_clk(dram_clk), .addr(probe_addr), .bank(probe_bank),
        .ras_n(probe_ras_n), .cas_n(probe_cas_n), .we_n(probe_we_n),
        .cke(1'b1), .cs_n(1'b0), .dqm(4'b0),
        .dq(probe_unused_dq), .refreshes(probe_unused_refreshes), .reads(probe_reads),
        .writes(probe_unused_writes), .unwritten_reads(probe_unused_unwritten),
        .event_count(probe_unused_events), .event_write(probe_unused_write),
        .event_offset(probe_unused_offset)
    );
    // The probe's internal drive and truncation count (DV hierarchy reads)
    assign probe_drive       = u_probe.device_drive;
    assign probe_truncations = u_probe.truncating_precharges;
endmodule
