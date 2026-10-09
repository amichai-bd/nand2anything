// Public-port related-clock MC/crossing composition. Backend is independently driven.
module n2l_mc_cross_fixture #(parameter bit FAST_PIPE = 1'b0, parameter bit RAW_CREDIT_MUTANT = 1'b0, parameter bit DROP_PREINIT_AUX = 1'b0, parameter bit WRONG_REQUEST_ENABLE = 1'b0) (
    output logic [2:0] return_delivered,
    input logic clk_mem, mem_last,
    output logic mc_fetch_accept, mc_fill_accept, mc_data_accept,
    output logic mc_word_post, mc_line_post, mc_promote_pulse,
    output logic [1:0] fetch_queue_count,
    output logic [2:0] fill_queue_count,
    output n2l_pkg::t_pmon_events pmon_events,
    input  logic                            clk,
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
    input  logic                                      sdram_req_ready,
    input  logic                                      sdram_resp_valid,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    sdram_resp_data,
    input  logic                                      sdram_idle,
    input  logic                                      sdram_initialized,
    input  logic [31:0]                               sdram_refresh_count
);
    logic posted_write_permission, checked_write_permission;
    assign checked_write_permission = RAW_CREDIT_MUTANT ? unused_wr_ready : posted_write_permission;
    n2l_sdram_pkg::t_mc_cross_request cpu_request, mc_request;
    n2l_sdram_pkg::t_mc_cross_response mc_response;
    n2l_sdram_pkg::t_mc_cross_view cpu_view;
    n2l_pkg::t_pmon_events mc_events;
    n2l_pkg::t_mem_line_resp unused_fetch_resp, unused_data_resp, unused_fill_resp;
    logic unused_fetch_ready, unused_fill_ready, unused_wr_ready;
    logic mc_data_ready, mc_writes_pending, mc_drained;
    logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] mc_wr_free;
    always_comb begin
        cpu_request = '0;
        cpu_request.fetch_req = fetch_line_req;
        cpu_request.data_req = data_line_req;
        if (DROP_PREINIT_AUX && !sdram_initialized) cpu_request.data_req.valid = 1'b0;
        cpu_request.fill_req = fill_line_req;
        cpu_request.fetch_id = fetch_req_id;
        cpu_request.fill_id = fill_req_id;
        cpu_request.fill_demand = fill_req_demand;
        cpu_request.promote = fill_promote_valid;
        cpu_request.promote_line = fill_promote_line;
        cpu_request.word_write = wr_req_Q103H;
        cpu_request.line_write = wr_line_req;
    end
    n2l_mc_crossing u_crossing (
        .clk_cpu(clk), .clk_mem(clk_mem), .rst(rst), .functional_reset(1'b0), .mem_last(WRONG_REQUEST_ENABLE ? !mem_last : mem_last),
        .cpu_request(cpu_request), .cpu_view(cpu_view), .mc_request(mc_request), .mc_response(mc_response),
        .fetch_count(fetch_queue_count), .fill_count(fill_queue_count), .data_ready(mc_data_ready),
        .write_free(mc_wr_free), .writes_pending(mc_writes_pending),
        .drained(mc_drained), .mc_events(mc_events), .posted_write_permission(posted_write_permission), .return_delivered(return_delivered)
    );
    assign mc_fetch_accept = mc_request.fetch_req.valid && unused_fetch_ready;
    assign mc_fill_accept = mc_request.fill_req.valid && unused_fill_ready;
    assign mc_data_accept = mc_request.data_req.valid && mc_data_ready;
    assign mc_word_post = mc_request.word_write.wr_en;
    assign mc_line_post = mc_request.line_write.valid;
    assign mc_promote_pulse = mc_request.promote;
    assign pmon_events = cpu_view.events;
    assign fetch_req_ready = cpu_view.fetch_ready;
    assign data_req_ready = cpu_view.data_ready;
    assign fill_req_ready = cpu_view.fill_ready;
    assign wr_ready = cpu_view.wr_ready;
    assign wr_free = cpu_view.wr_free;
    assign writes_pending = cpu_view.writes_pending;
    assign drained = cpu_view.drained;
    assign fetch_late = cpu_view.response.fetch;
    assign data_late = cpu_view.response.data;
    assign fill_late = cpu_view.response.fill;
    assign fetch_late_line = cpu_view.response.fetch_line;
    assign data_late_line = cpu_view.response.data_line;
    assign fill_late_line = cpu_view.response.fill_line;
    assign fetch_late_id = cpu_view.response.fetch_id;
    assign fill_late_id = cpu_view.response.fill_id;
    assign fill_late_addr = cpu_view.response.fill_addr;
    assign fetch_line_resp = {fetch_late, fetch_late_line};
    assign data_line_resp = {data_late, data_late_line};
    assign fill_line_resp = {fill_late, fill_late_line};
    n2l_mem_ctrl #(.FAST_PIPE(FAST_PIPE)) u_mc (
        .clk(clk_mem), .rst(rst), .posted_write_permission(checked_write_permission), .cpu_tick(mem_last), .return_delivered(return_delivered),
        .fetch_queue_count(fetch_queue_count), .fill_queue_count(fill_queue_count),
        .fetch_line_req(mc_request.fetch_req), .data_line_req(mc_request.data_req), .fill_line_req(mc_request.fill_req),
        .fetch_req_id(mc_request.fetch_id), .fill_req_id(mc_request.fill_id), .fill_req_demand(mc_request.fill_demand),
        .fill_promote_valid(mc_request.promote), .fill_promote_line(mc_request.promote_line),
        .wr_req_Q103H(mc_request.word_write), .wr_line_req(mc_request.line_write),
        .fetch_line_resp(unused_fetch_resp), .data_line_resp(unused_data_resp), .fill_line_resp(unused_fill_resp),
        .fetch_req_ready(unused_fetch_ready), .fill_req_ready(unused_fill_ready), .data_req_ready(mc_data_ready),
        .fetch_late(mc_response.fetch), .data_late(mc_response.data), .fill_late(mc_response.fill),
        .fetch_late_line(mc_response.fetch_line), .data_late_line(mc_response.data_line), .fill_late_line(mc_response.fill_line),
        .fetch_late_id(mc_response.fetch_id), .fill_late_id(mc_response.fill_id), .fill_late_addr(mc_response.fill_addr),
        .wr_ready(unused_wr_ready), .wr_free(mc_wr_free), .writes_pending(mc_writes_pending), .drained(mc_drained),
        .pmon_events(mc_events), .quiesce(quiesce), .resp_same_cycle(resp_same_cycle),
        .sdram_req_valid(sdram_req_valid), .sdram_req_write(sdram_req_write), .sdram_req_address(sdram_req_address),
        .sdram_req_data(sdram_req_data), .sdram_req_mask(sdram_req_mask), .sdram_req_ready(sdram_req_ready),
        .sdram_resp_valid(sdram_resp_valid), .sdram_resp_data(sdram_resp_data), .sdram_idle(sdram_idle),
        .sdram_initialized(sdram_initialized), .sdram_refresh_count(sdram_refresh_count)
    );
endmodule
