// Bounded CPU25/MC50/controller100 public-port composition; abstract backend.
module n2l_mc50_feasibility_fixture #(parameter bit WRONG_TAKE_PHASE = 1'b0, parameter bit DROP_RESPONSE = 1'b0) (
    output logic [2:0] return_delivered,
    output logic clk_mem, mem_last, clk_ctrl, cpu_phase_valid, ctrl_phase_valid, ctrl_mc_last,
    output logic physical_valid, physical_write, physical_commit, physical_pending, boundary_drained,
    output logic mc_write_done, mc_inflight_write, mc_backend_drained,
    output logic [25:0] physical_address,
    output logic [127:0] physical_data,
    output logic [15:0] physical_mask,
    input logic backend_ready, backend_response, backend_idle, backend_initialized, backend_engine_ready, backend_safe, backend_done,
    input logic [127:0] backend_line,
    input logic [31:0] backend_refresh_count,
    input logic commit_pending, reset_commit,
    output logic mc_fetch_accept, mc_fill_accept, mc_data_accept,
    output logic mc_word_post, mc_line_post, mc_promote_pulse,
    output logic [1:0] fetch_queue_count,
    output logic [2:0] fill_queue_count,
    output n2l_pkg::t_pmon_events pmon_events,
    output logic                            clk,
    input  logic                            rst,

    // Line-read channels of the instruction and data caches (n2l_ram contract)
    input  n2l_pkg::t_mem_line_req           fetch_line_req,
    output n2l_pkg::t_mem_line_resp          fetch_line_resp,
    output logic                            fetch_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] fetch_late_line,
    input  n2l_pkg::t_mem_line_req           data_line_req,
    output n2l_pkg::t_mem_line_resp          data_line_resp,
    output logic                            data_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] data_late_line,
    input  n2l_pkg::t_mem_line_req           fill_line_req,
    output n2l_pkg::t_mem_line_resp          fill_line_resp,
    output logic                            fill_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] fill_late_line,
    // Queued reads retain producer IDs through the registered response.
    output logic fetch_req_ready, data_req_ready, fill_req_ready,
    input logic [2:0] fetch_req_id, fill_req_id,
    input logic fill_req_demand,
    input logic fill_promote_valid,
    input logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_promote_line,
    output logic [2:0] fetch_late_id, fill_late_id,
    output logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_late_addr,
    // Posted word write (bypass stores) and posted line write (dirty evictions)
    input  n2l_pkg::t_mem_word_req           wr_req_Q103H,
    input  n2l_pkg::t_mem_line_wr            wr_line_req,
    // The buffer takes a write next cycle and the one after
    output logic                            wr_ready,
    // Free write-buffer entries (registered): the D-cache's fence.i clean
    // reserves one per clean in flight (wiki platform/MAS.md "D-cache clean")
    output logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] wr_free,
    // Never: every response is a late one
    output logic                            resp_same_cycle,
    // A posted write is not yet in the device (buffered or bursting): the
    // DV backdoor contract of platform/MAS.md "SDRAM command sequencer" (a backdoor read of
    // the device alone is stale while this is set; the harness merges the
    // buffered and in-flight bytes instead)
    output logic                            writes_pending,
    // Warm reset (wiki/src/nand2linux/reset/MAS.md): no new arbitration
    // while quiesced (a held decision still completes); nothing buffered, in
    // flight, held or waiting in a read slot (a producers_stopped term)
    input  logic                            quiesce,
    output logic                            drained,

    // The SDRAM controller
    output logic                                      sdram_req_valid,
    output logic                                      sdram_req_write,
    output logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    sdram_req_address,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    sdram_req_data,
    output logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    sdram_req_mask,
    output  logic                                      sdram_req_ready,
    output  logic                                      sdram_resp_valid,
    output  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    sdram_resp_data,
    output  logic                                      sdram_idle,
    output  logic                                      sdram_initialized,
    output  logic [31:0]                               sdram_refresh_count
);
    // Common HDL edge schedule; no external cocotb clock driver. CPU rises
    // at40ns multiples, MC at20ns multiples, controller at10ns multiples.
    initial begin clk = 0; #20; forever #20 clk = !clk; end
    initial begin clk_mem = 0; #10; forever #10 clk_mem = !clk_mem; end
    initial begin clk_ctrl = 0; #5; forever #5 clk_ctrl = !clk_ctrl; end
    n2l_memory_phase u_cpu_mc_phase (
        .clk_slow(clk), .clk_fast(clk_mem), .rst(rst),
        .phase_valid(cpu_phase_valid), .fast_last(mem_last)
    );
    n2l_mc_cross_fixture #(.FAST_PIPE(1'b1)) u_mc_fixture (.*);
    assign mc_write_done = u_mc_fixture.u_mc.write_done;
    assign mc_inflight_write = u_mc_fixture.u_mc.inflight_Q1H && u_mc_fixture.u_mc.inflight_write_Q1H;
    assign mc_backend_drained = u_mc_fixture.mc_drained && boundary_drained;
    logic qualified_valid, unused_safe, unused_done, unused_ready;
    assign physical_valid = WRONG_TAKE_PHASE ?
        (sdram_req_valid && ctrl_phase_valid && !ctrl_mc_last && !rst) : qualified_valid;
    n2l_mc_sdram_crossing u_engine_crossing (
        .clk_mc(clk_mem), .clk_ctrl(clk_ctrl), .rst(rst),
        .request_valid(sdram_req_valid), .request_write(sdram_req_write),
        .request_address(sdram_req_address), .request_data(sdram_req_data), .request_mask(sdram_req_mask),
        .request_ready(sdram_req_ready), .response_valid(sdram_resp_valid), .response_data(sdram_resp_data),
        .idle(sdram_idle), .initialized(sdram_initialized), .memory_safe(unused_safe),
        .reinit_done(unused_done), .engine_ready(unused_ready), .refresh_count(sdram_refresh_count),
        .quiesce(quiesce), .commit_pending(commit_pending), .reset_commit(reset_commit),
        .ctrl_valid(qualified_valid), .ctrl_write(physical_write), .ctrl_address(physical_address),
        .ctrl_data(physical_data), .ctrl_mask(physical_mask),
        .ctrl_ready(backend_ready), .ctrl_response(backend_response && !DROP_RESPONSE), .ctrl_line(backend_line),
        .ctrl_idle(backend_idle), .ctrl_initialized(backend_initialized), .ctrl_safe(backend_safe), .ctrl_parked_empty(1'b0),
        .ctrl_done(backend_done), .ctrl_engine_ready(backend_engine_ready), .ctrl_refresh_count(backend_refresh_count),
        .ctrl_commit(physical_commit), .ctrl_pending(physical_pending), .phase_valid(ctrl_phase_valid),
        .ctrl_mc_last(ctrl_mc_last), .drained(boundary_drained)
    );
endmodule
