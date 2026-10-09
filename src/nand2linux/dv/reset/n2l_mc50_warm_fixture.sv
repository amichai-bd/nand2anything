// Real supervisor25, mailbox50 and controller100; no traffic/device model.
// Only pin commands/reset recurrence are claimed; clock/reset STA is separate.
`include "src/common/rtl/macros.vh"
module n2l_mc50_warm_fixture #(parameter bit DELAY_SAFE = 1'b0) (
    output logic clk_cpu, clk_mc, clk_ctrl,
    input logic rst, hold_safe,
    input n2l_pkg::t_mem_word_req host_req,
    output logic [31:0] host_rd_word,
    output logic warm_busy, warm_failed, rst_warm, quiesce_req, epoch_blocked,
    output logic mem_quiesce, commit_pending, reset_commit,
    output logic safe_source, safe_to_mailbox, cpu_safe, physical_commit,
    output logic physical_pending, cpu_done, cpu_ready, cpu_mem_last,
    output logic ctrl_mc_last, ctrl_phase_valid,
    output logic [10:0] controller_age,
    output logic [3:0] controller_phase,
    output logic [12:0] dram_addr,
    output logic dram_cke, dram_cs_n, dram_ras_n, dram_cas_n, dram_we_n
);
    initial begin clk_cpu=0; #20; forever #20 clk_cpu=!clk_cpu; end
    initial begin clk_mc=0; #10; forever #10 clk_mc=!clk_mc; end
    initial begin clk_ctrl=0; #5; forever #5 clk_ctrl=!clk_ctrl; end
    logic unused_requests, unused_response, unused_ready, unused_idle, unused_initialized;
    logic [127:0] unused_line;
    logic [31:0] unused_word, unused_refresh;
    logic mc_ctrl_commit, mc_ctrl_pending, ctrl_done, ctrl_ready, ctrl_idle, ctrl_initialized, ctrl_engine_ready;
    logic controller_response, controller_safe_reg, controller_parked_empty;
    logic unused_mailbox_valid, unused_mailbox_write;
    logic [25:0] unused_mailbox_address;
    logic [127:0] unused_mailbox_data;
    logic [15:0] unused_mailbox_mask;
    logic [127:0] controller_line;
    logic [31:0] controller_refresh;
    logic mc_response, mc_idle, mc_initialized, mc_done, mc_ready;
    logic [127:0] mc_line;
    logic [31:0] mc_refresh;
    logic unused_ctrl_valid, unused_ctrl_write, unused_drained;
    logic [25:0] unused_address;
    logic [127:0] unused_data;
    logic [15:0] unused_mask;
    // DV-only stale-control negative:60ns latency, not a product transport.
    logic [2:0] delayed_safe_q;
    `N2A_DFF_ARST_VAL(delayed_safe_q, {delayed_safe_q[1:0], safe_source}, clk_mc, rst, '0)
    assign safe_to_mailbox = DELAY_SAFE ? delayed_safe_q[2] : safe_source;
    assign controller_age = u_ctrl.state_Q1H.refresh_age;
    assign controller_phase = u_ctrl.state_Q1H.phase;
    n2l_warm_reset #(.QUIESCE_BOUND_CYCLES(16), .SAFE_BOUND_CYCLES(128),
        .RESET_PULSE_CYCLES(2), .REINIT_BOUND_CYCLES(256), .READY_BOUND_CYCLES(256)) u_supervisor (
        .clk(clk_cpu), .rst_cold(rst), .ready_Q103H(1'b0), .req_Q103H('0), .host_req(host_req),
        .rd_word_Q104H(unused_word), .host_rd_word(host_rd_word), .cold_ready(cpu_ready),
        .producers_stopped(1'b1), .quiesce_req(quiesce_req), .mem_quiesce(mem_quiesce),
        .commit_pending(commit_pending), .memory_safe(cpu_safe && !hold_safe), .reset_commit(reset_commit),
        .rst_warm(rst_warm), .reinit_done(cpu_done), .epoch_blocked(epoch_blocked),
        .warm_busy(warm_busy), .warm_failed(warm_failed)
    );
    n2l_sdram_crossing #(.CLOCK_RATIO(2)) u_mailbox (
        .clk_cpu(clk_cpu), .clk_mem(clk_mc), .rst(rst), .request_valid(1'b0), .request_write(1'b0),
        .request_address('0), .request_data('0), .request_mask('0), .request_ready(unused_requests),
        .response_valid(unused_response), .response_data(unused_line), .idle(unused_idle),
        .initialized(unused_initialized), .refresh_count(unused_refresh), .quiesce(mem_quiesce),
        .commit_pending(commit_pending), .reset_commit(reset_commit), .memory_safe(cpu_safe),
        .reinit_done(cpu_done), .engine_ready(cpu_ready), .ctrl_valid(unused_mailbox_valid), .ctrl_write(unused_mailbox_write), .ctrl_address(unused_mailbox_address),
        .ctrl_data(unused_mailbox_data), .ctrl_mask(unused_mailbox_mask), .ctrl_ready(1'b0), .ctrl_response(mc_response), .ctrl_line(mc_line),
        .ctrl_idle(mc_idle), .ctrl_initialized(mc_initialized), .ctrl_refresh_count(mc_refresh),
        .ctrl_safe(safe_to_mailbox), .ctrl_done(mc_done), .ctrl_engine_ready(mc_ready),
        .ctrl_commit(mc_ctrl_commit), .ctrl_pending(mc_ctrl_pending), .mem_last(cpu_mem_last)
    );
    n2l_mc_sdram_crossing u_boundary (
        .clk_mc(clk_mc), .clk_ctrl(clk_ctrl), .rst(rst), .request_valid(1'b0), .request_write(1'b0),
        .request_address('0), .request_data('0), .request_mask('0), .request_ready(unused_ready),
        .response_valid(mc_response), .response_data(mc_line), .idle(mc_idle), .initialized(mc_initialized),
        .memory_safe(safe_source), .reinit_done(mc_done), .engine_ready(mc_ready), .refresh_count(mc_refresh),
        .quiesce(mem_quiesce), .commit_pending(mc_ctrl_pending), .reset_commit(mc_ctrl_commit),
        .ctrl_valid(unused_ctrl_valid), .ctrl_write(unused_ctrl_write), .ctrl_address(unused_address),
        .ctrl_data(unused_data), .ctrl_mask(unused_mask), .ctrl_ready(ctrl_ready),
        .ctrl_response(controller_response), .ctrl_line(controller_line), .ctrl_idle(ctrl_idle),
        .ctrl_initialized(ctrl_initialized), .ctrl_safe(controller_safe_reg), .ctrl_parked_empty(controller_parked_empty), .ctrl_done(ctrl_done),
        .ctrl_engine_ready(ctrl_engine_ready), .ctrl_refresh_count(controller_refresh),
        .ctrl_commit(physical_commit), .ctrl_pending(physical_pending), .phase_valid(ctrl_phase_valid),
        .ctrl_mc_last(ctrl_mc_last), .drained(unused_drained)
    );
    tri [31:0] dram_dq;
    logic [1:0] unused_ba;
    logic [3:0] unused_dqm;
    logic unused_dram_clk;
    n2l_sdram_ctrl #(.FAST_IO(1'b1)) u_ctrl (
        .clk(clk_ctrl), .rst(rst), .request_valid(1'b0), .request_write(1'b0), .request_address('0),
        .request_data('0), .request_mask('0), .request_ready(ctrl_ready), .response_valid(controller_response),
        .response_data(controller_line), .idle(ctrl_idle), .parked_empty(controller_parked_empty), .initialized(ctrl_initialized), .refresh_count(controller_refresh),
        .mem_quiesce(mem_quiesce), .commit_pending(physical_pending), .reset_commit(physical_commit),
        .memory_safe(controller_safe_reg), .reinit_done(ctrl_done), .engine_ready(ctrl_engine_ready),
        .DRAM_ADDR(dram_addr), .DRAM_BA(unused_ba), .DRAM_CAS_N(dram_cas_n), .DRAM_CKE(dram_cke),
        .DRAM_CLK(unused_dram_clk), .DRAM_CS_N(dram_cs_n), .DRAM_DQ(dram_dq), .DRAM_DQM(unused_dqm),
        .DRAM_RAS_N(dram_ras_n), .DRAM_WE_N(dram_we_n)
    );
    logic unused_outputs;
    assign unused_outputs=^{unused_requests,unused_response,unused_ready,unused_idle,unused_initialized,
        unused_line,unused_word,unused_refresh,unused_ctrl_valid,unused_ctrl_write,unused_drained,
        unused_mailbox_valid,unused_mailbox_write,unused_mailbox_address,unused_mailbox_data,unused_mailbox_mask,
        unused_address,unused_data,unused_mask,unused_ba,unused_dqm,unused_dram_clk,dram_dq};
endmodule
