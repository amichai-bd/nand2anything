`include "src/common/rtl/macros.vh"
// Independent public-bank reset observer; functional launch is a CPU FF.
module n2l_mc_response_reset_fixture (
    input logic clk_cpu, clk_mem, rst, mem_last, functional_request,
    input logic inject_stale_public,
    input n2l_sdram_pkg::t_mc_cross_response backend_response,
    output logic functional_reset,
    output n2l_sdram_pkg::t_mc_cross_response public_response,
    output n2l_sdram_pkg::t_mc_cross_status public_status,
    output logic [2:0] return_delivered,
    output logic [5:0] request_actions
);
    n2l_sdram_pkg::t_mc_cross_request cpu_request, mc_request;
    n2l_sdram_pkg::t_mc_cross_view cpu_view;
    logic unused_permission, unused_request_payload;
    assign unused_request_payload = ^mc_request;
    `N2A_DFF_ARST_VAL(functional_reset, functional_request, clk_cpu, rst, 1'b0)
    assign cpu_request = '0;
    n2l_mc_crossing u_crossing (
        .clk_cpu(clk_cpu), .clk_mem(clk_mem), .rst(rst),
        .functional_reset(functional_reset), .mem_last(mem_last),
        .cpu_request(cpu_request), .cpu_view(cpu_view), .mc_request(mc_request),
        .mc_response(backend_response), .fetch_count(2'd1), .fill_count(3'd1),
        .data_ready(1'b0), .write_free(n2l_sdram_pkg::MC_WB_CNT_W'(2)),
        .writes_pending(1'b1), .drained(1'b0), .mc_events('0),
        .posted_write_permission(unused_permission), .return_delivered(return_delivered)
    );
    // A DV-only stale-publication mutant exercises the independent zero oracle.
    assign public_response = inject_stale_public && functional_reset ? '1 : cpu_view.response;
    assign public_status = {cpu_view.fetch_ready, cpu_view.data_ready,
        cpu_view.fill_ready, cpu_view.wr_ready, cpu_view.wr_free,
        cpu_view.writes_pending, cpu_view.drained, cpu_view.events};
    assign request_actions = {mc_request.fetch_req.valid, mc_request.data_req.valid,
        mc_request.fill_req.valid, mc_request.word_write.wr_en,
        mc_request.line_write.valid, mc_request.promote};
endmodule
