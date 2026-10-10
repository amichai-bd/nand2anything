// Public-port MC composition with the unchanged CL2 controller/model child.
module n2l_mc_g3_fixture (
    output n2l_pkg::t_pmon_events pmon_events,
    input logic clk, rst, mc_reset,
    input n2l_pkg::t_mem_line_req fetch_req, data_req, fill_req,
    input logic [2:0] fetch_req_id, fill_req_id,
    input logic fill_req_demand, fill_promote_valid,
    input logic [27:0] fill_promote_line,
    output logic fetch_req_ready, data_req_ready, fill_req_ready,
    output logic [2:0] fetch_late_id, fill_late_id,
    output logic [27:0] fill_late_addr,
    input n2l_pkg::t_mem_word_req word_req,
    input n2l_pkg::t_mem_line_wr line_req,
    output n2l_pkg::t_mem_line_resp fetch_resp, data_resp, fill_resp,
    output logic fetch_late, data_late, fill_late,
    output logic [127:0] fetch_line, data_line, fill_line,
    output logic wr_ready, resp_same_cycle, writes_pending,
    output logic request_valid, request_write,
    output logic [25:0] request_address,
    output logic [127:0] request_data,
    output logic [15:0] request_mask,
    output logic request_ready, response_valid, idle, initialized,
    output logic [127:0] response_data,
    output logic [31:0] refresh_count,
    output logic [12:0] dram_addr,
    output logic [1:0] dram_bank,
    output logic dram_ras_n, dram_cas_n, dram_we_n, dram_cke, dram_cs_n,
    output logic dram_clk,
    output logic [3:0] dram_dqm,
    output logic [31:0] dram_data,
    output int model_refreshes, model_reads, model_writes, model_unwritten
);
    logic unused_drained;
    // The child's probe model instance stays in reset (G3 directed test only)
    logic unused_probe_drive;
    int unused_probe_reads, unused_probe_truncations;
    logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] unused_wr_free;
    logic [1:0] unused_fetch_queue_count;
    logic [2:0] unused_fill_queue_count;
    n2l_mem_ctrl u_memory (
        .return_delivered(3'b000), .posted_write_permission(1'b0), .cpu_tick(1'b1), .fetch_queue_count(unused_fetch_queue_count), .fill_queue_count(unused_fill_queue_count),
        .fetch_req_ready(fetch_req_ready), .data_req_ready(data_req_ready), .fill_req_ready(fill_req_ready),
        .fetch_req_id(fetch_req_id), .fill_req_id(fill_req_id), .fill_req_demand(fill_req_demand),
        .fill_promote_valid(fill_promote_valid), .fill_promote_line(fill_promote_line),
        .fetch_late_id(fetch_late_id), .fill_late_id(fill_late_id), .fill_late_addr(fill_late_addr),
        .pmon_events (pmon_events),
        .clk(clk), .rst(rst || mc_reset),
        .quiesce(1'b0), .drained(unused_drained),
        .fetch_line_req(fetch_req), .fetch_line_resp(fetch_resp),
        .fetch_late(fetch_late), .fetch_late_line(fetch_line),
        .data_line_req(data_req), .data_line_resp(data_resp),
        .data_late(data_late), .data_late_line(data_line),
        .fill_line_req(fill_req), .fill_line_resp(fill_resp),
        .fill_late(fill_late), .fill_late_line(fill_line),
        .wr_req_Q103H(word_req), .wr_line_req(line_req),
        .wr_ready(wr_ready), .wr_free(unused_wr_free), .resp_same_cycle(resp_same_cycle), .writes_pending(writes_pending),
        .sdram_req_valid(request_valid), .sdram_req_write(request_write),
        .sdram_req_address(request_address), .sdram_req_data(request_data),
        .sdram_req_mask(request_mask), .sdram_req_ready(request_ready),
        .sdram_resp_valid(response_valid), .sdram_resp_data(response_data),
        .sdram_idle(idle), .sdram_initialized(initialized), .sdram_refresh_count(refresh_count)
    );
    n2l_sdram_g3_fixture u_sdram (
        .clk(clk), .rst(rst), .request_valid(request_valid), .request_write(request_write),
        .request_address(request_address), .request_data(request_data), .request_mask(request_mask),
        .request_ready(request_ready), .response_valid(response_valid), .response_data(response_data),
        .idle(idle), .initialized(initialized), .refresh_count(refresh_count),
        .dram_addr(dram_addr), .dram_bank(dram_bank), .dram_ras_n(dram_ras_n),
        .dram_cas_n(dram_cas_n), .dram_we_n(dram_we_n), .dram_cke(dram_cke),
        .dram_cs_n(dram_cs_n), .dram_clk(dram_clk), .dram_dqm(dram_dqm), .dram_data(dram_data), .model_refreshes(model_refreshes),
        .model_reads(model_reads), .model_writes(model_writes), .model_unwritten(model_unwritten),
        .probe_enable(1'b0), .probe_addr('0), .probe_bank('0),
        .probe_ras_n(1'b1), .probe_cas_n(1'b1), .probe_we_n(1'b1),
        .probe_drive(unused_probe_drive), .probe_reads(unused_probe_reads),
        .probe_truncations(unused_probe_truncations)
    );
endmodule
