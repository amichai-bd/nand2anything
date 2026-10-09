// Actual CPU25 boot mailbox/owner50/controller100 boundary; abstract backend.
`include "src/common/rtl/macros.vh"
module n2l_mc50_owner_fixture #(parameter bit STALE_IDLE = 1'b0) (
    output logic clk_cpu, clk_mc, clk_ctrl,
    input logic rst, quiesce, warm_reset, verified_release,
    input logic dma_valid, dma_write,
    input logic [25:0] dma_address,
    input logic [127:0] dma_data,
    input logic [15:0] dma_mask,
    output logic dma_ready, dma_response,
    output logic [127:0] dma_line,
    output logic owner_cpu_run, cpu_run_view, owner_drained, mailbox_idle, boundary_drained,
    output logic owner_write_done, owner_pending, owner_read_pending, drained,
    output logic physical_valid, physical_write,
    output logic [25:0] physical_address,
    output logic [127:0] physical_data,
    output logic [15:0] physical_mask,
    input logic backend_ready, backend_idle, backend_response,
    input logic [127:0] backend_line
);
    initial begin clk_cpu=0; #20; forever #20 clk_cpu=!clk_cpu; end
    initial begin clk_mc=0; #10; forever #10 clk_mc=!clk_mc; end
    initial begin clk_ctrl=0; #5; forever #5 clk_ctrl=!clk_ctrl; end
    logic phase_valid, cpu_last;
    n2l_memory_phase u_cpu_phase (.clk_slow(clk_cpu), .clk_fast(clk_mc), .rst(rst),
        .phase_valid(phase_valid), .fast_last(cpu_last));
    logic fast_valid, fast_write, fast_ready, fast_response;
    logic [25:0] fast_address;
    logic [127:0] fast_data, fast_line;
    logic [15:0] fast_mask;
    logic engine_valid, engine_write, engine_ready, engine_response, engine_idle, engine_initialized;
    logic [25:0] engine_address;
    logic [127:0] engine_data, engine_line;
    logic [15:0] engine_mask;
    logic unused_mailbox_ready, unused_initialized, unused_safe, unused_done, unused_engine_ready;
    logic unused_write_ready, unused_cpu_response, unused_commit, unused_pending;
    logic [127:0] unused_cpu_line;
    logic [31:0] unused_refresh;
    logic owner_fault;
    logic unused_boundary_safe, unused_boundary_done, unused_boundary_ready, unused_boundary_commit, unused_boundary_pending;
    logic [31:0] unused_boundary_refresh;
    logic cpu_run_hold_q;
    logic unused_ctrl_phase, unused_ctrl_last, unused_mailbox_last;
    logic stale_idle_q, owner_idle;
    `N2A_DFF_ARST_EN(stale_idle_q, backend_idle, clk_ctrl, unused_ctrl_last, rst, 1'b0)
    assign owner_idle=STALE_IDLE ? stale_idle_q : engine_idle;
    assign drained = mailbox_idle && owner_drained && boundary_drained;
    `N2A_DFF_ARST_EN(cpu_run_hold_q, owner_cpu_run, clk_mc, cpu_last, rst, 1'b0)
    assign cpu_run_view=cpu_run_hold_q && !warm_reset;
    n2l_sdram_crossing #(.CLOCK_RATIO(2)) u_mailbox (
        .clk_cpu(clk_cpu), .clk_mem(clk_mc), .rst(rst),
        .request_valid(dma_valid && phase_valid && !cpu_run_view && !owner_fault), .request_write(dma_write),
        .request_address(dma_address), .request_data(dma_data), .request_mask(dma_mask),
        .request_ready(unused_mailbox_ready), .response_valid(dma_response), .response_data(dma_line),
        .idle(mailbox_idle), .initialized(unused_initialized), .refresh_count(unused_refresh),
        .quiesce(quiesce), .commit_pending(1'b0), .reset_commit(1'b0),
        .memory_safe(unused_safe), .reinit_done(unused_done), .engine_ready(unused_engine_ready),
        .ctrl_valid(fast_valid), .ctrl_write(fast_write), .ctrl_address(fast_address), .ctrl_data(fast_data),
        .ctrl_mask(fast_mask), .ctrl_ready(fast_ready), .ctrl_response(fast_response), .ctrl_line(fast_line),
        .ctrl_idle(owner_idle), .ctrl_initialized(engine_initialized), .ctrl_refresh_count('0),
        .ctrl_safe(1'b0), .ctrl_done(1'b0), .ctrl_engine_ready(1'b1),
        .ctrl_commit(unused_commit), .ctrl_pending(unused_pending), .mem_last(unused_mailbox_last)
    );
    assign dma_ready=phase_valid && !cpu_run_view && !owner_fault && unused_mailbox_ready;
    n2l_boot_sdram_mux u_owner (
        .clk(clk_mc), .rst(rst || warm_reset), .verified_release(verified_release && cpu_last),
        .cpu_run(owner_cpu_run), .dma_drained(owner_drained), .protocol_fault(owner_fault),
        .dma_req_valid(fast_valid), .dma_req_write(fast_write), .dma_req_address(fast_address),
        .dma_req_data(fast_data), .dma_req_mask(fast_mask), .dma_req_ready(fast_ready),
        .dma_resp_valid(fast_response), .dma_resp_data(fast_line), .cpu_req_valid(1'b0),
        .cpu_req_write(1'b0), .cpu_req_address('0), .cpu_req_data('0), .cpu_req_mask('0),
        .cpu_req_ready(unused_write_ready), .cpu_resp_valid(unused_cpu_response), .cpu_resp_data(unused_cpu_line),
        .ctrl_req_valid(engine_valid), .ctrl_req_write(engine_write), .ctrl_req_address(engine_address),
        .ctrl_req_data(engine_data), .ctrl_req_mask(engine_mask), .ctrl_req_ready(engine_ready),
        .ctrl_resp_valid(engine_response), .ctrl_resp_data(engine_line), .ctrl_idle(owner_idle),
        .ctrl_initialized(engine_initialized)
    );
    assign owner_write_done=u_owner.dma_write_complete;
    assign owner_pending=u_owner.pending_Q1H;
    assign owner_read_pending=u_owner.pending_read_Q1H;
    n2l_mc_sdram_crossing u_boundary (
        .clk_mc(clk_mc), .clk_ctrl(clk_ctrl), .rst(rst), .request_valid(engine_valid), .request_write(engine_write),
        .request_address(engine_address), .request_data(engine_data), .request_mask(engine_mask),
        .request_ready(engine_ready), .response_valid(engine_response), .response_data(engine_line),
        .idle(engine_idle), .initialized(engine_initialized), .memory_safe(unused_boundary_safe), .reinit_done(unused_boundary_done), .engine_ready(unused_boundary_ready),
        .refresh_count(unused_boundary_refresh), .quiesce(quiesce), .commit_pending(1'b0), .reset_commit(1'b0),
        .ctrl_valid(physical_valid), .ctrl_write(physical_write), .ctrl_address(physical_address),
        .ctrl_data(physical_data), .ctrl_mask(physical_mask), .ctrl_ready(backend_ready),
        .ctrl_response(backend_response), .ctrl_line(backend_line), .ctrl_idle(backend_idle),
        .ctrl_initialized(1'b1), .ctrl_safe(1'b0), .ctrl_parked_empty(1'b0), .ctrl_done(1'b0), .ctrl_engine_ready(1'b1), .ctrl_refresh_count('0),
        .ctrl_commit(unused_boundary_commit), .ctrl_pending(unused_boundary_pending), .phase_valid(unused_ctrl_phase), .ctrl_mc_last(unused_ctrl_last),
        .drained(boundary_drained)
    );
    logic unused_outputs;
    assign unused_outputs=^{unused_initialized,unused_safe,unused_done,unused_engine_ready,unused_refresh,
        unused_write_ready,unused_cpu_response,unused_cpu_line,unused_commit,unused_pending,
        unused_mailbox_last,unused_ctrl_phase,unused_ctrl_last,unused_boundary_safe,unused_boundary_done,
        unused_boundary_ready,unused_boundary_refresh,unused_boundary_commit,unused_boundary_pending};
endmodule
