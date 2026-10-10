// Related-clock cache/TQ boundary, platform/memory-clock-domain.md step(c).
// Requests are mux/decode cones launched by inventoried CPU registers or
// aligned hold views. TQ and MC consume the SAME old request/credit at the
// common edge. Credits reserve this edge's take before publishing for the next.
// There is no extra request-transport register or slow-cycle latency.
`include "src/common/rtl/macros.vh"
module n2l_mc_crossing (
    input logic clk_cpu, clk_mem, rst, functional_reset, mem_last,
    input n2l_sdram_pkg::t_mc_cross_request cpu_request,
    output n2l_sdram_pkg::t_mc_cross_view cpu_view,
    output n2l_sdram_pkg::t_mc_cross_request mc_request,
    input n2l_sdram_pkg::t_mc_cross_response mc_response,
    input logic [1:0] fetch_count,
    input logic [2:0] fill_count,
    input logic data_ready,
    input logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] write_free,
    input logic writes_pending, drained,
    input n2l_pkg::t_pmon_events mc_events,
    output logic posted_write_permission,
    output logic [2:0] return_delivered
);
    import n2l_sdram_pkg::*;
    t_mc_cross_response pending_q, pending_d;
    t_mc_cross_view xdom_hold_view, view_d;
    t_mc_cross_response cpu_response_q;
    t_mc_cross_status status_q, status_d;
    n2l_pkg::t_pmon_events events_q, events_d;
    logic abort;
    assign abort = rst;
    always_comb begin
        mc_request = cpu_request;
        mc_request.fetch_req.valid = cpu_request.fetch_req.valid && cpu_view.fetch_ready && mem_last && !abort && !functional_reset;
        mc_request.data_req.valid = cpu_request.data_req.valid && mem_last && !abort && !functional_reset;
        mc_request.fill_req.valid = cpu_request.fill_req.valid && cpu_view.fill_ready && mem_last && !abort && !functional_reset;
        mc_request.word_write.wr_en = cpu_request.word_write.wr_en && mem_last && !abort && !functional_reset;
        mc_request.line_write.valid = cpu_request.line_write.valid && mem_last && !abort && !functional_reset;
        mc_request.promote = cpu_request.promote && mem_last && !abort && !functional_reset;
    end
    always_comb begin
        pending_d = pending_q;
        if (mem_last || functional_reset) pending_d = '0;
        else begin
            pending_d.fetch = pending_q.fetch || mc_response.fetch;
            pending_d.data = pending_q.data || mc_response.data;
            pending_d.fill = pending_q.fill || mc_response.fill;
            if (mc_response.fetch) begin
                pending_d.fetch_line = mc_response.fetch_line;
                pending_d.fetch_id = mc_response.fetch_id;
            end
            if (mc_response.data) pending_d.data_line = mc_response.data_line;
            if (mc_response.fill) begin
                pending_d.fill_line = mc_response.fill_line;
                pending_d.fill_id = mc_response.fill_id;
                pending_d.fill_addr = mc_response.fill_addr;
            end
        end
    end
    `N2A_DFF_ARST_VAL(pending_q, pending_d, clk_mem, abort, '0)
    assign events_d = (mem_last || functional_reset) ? '0 : events_q | mc_events;
    `N2A_DFF_ARST_VAL(events_q, events_d, clk_mem, abort, '0)
    logic [3:0] effective_fetch, effective_fill;
    logic [MC_WB_CNT_W:0] reserved_writes;
    assign effective_fetch = 4'(fetch_count) + 4'(mc_request.fetch_req.valid);
    assign effective_fill = 4'(fill_count) + 4'(mc_request.fill_req.valid);
    assign reserved_writes = (MC_WB_CNT_W+1)'(mc_request.word_write.wr_en || mc_request.line_write.valid);
    always_comb begin
        view_d = xdom_hold_view;
        view_d.response = pending_q;
        view_d.response.fetch = pending_q.fetch || mc_response.fetch;
        view_d.response.data = pending_q.data || mc_response.data;
        view_d.response.fill = pending_q.fill || mc_response.fill;
        if (mc_response.fetch) begin
            view_d.response.fetch_line = mc_response.fetch_line;
            view_d.response.fetch_id = mc_response.fetch_id;
        end
        if (mc_response.data) view_d.response.data_line = mc_response.data_line;
        if (mc_response.fill) begin
            view_d.response.fill_line = mc_response.fill_line;
            view_d.response.fill_id = mc_response.fill_id;
            view_d.response.fill_addr = mc_response.fill_addr;
        end
        view_d.fetch_ready = effective_fetch < 4'd2;
        view_d.fill_ready = effective_fill < 4'd5;
        view_d.data_ready = data_ready && !mc_request.data_req.valid;
        view_d.wr_free = (MC_WB_CNT_W+1)'(write_free) > reserved_writes ?
            write_free - MC_WB_CNT_W'(reserved_writes) : '0;
        view_d.wr_ready = view_d.wr_free >= MC_WB_CNT_W'(2);
        view_d.writes_pending = writes_pending || cpu_request.word_write.wr_en || cpu_request.line_write.valid;
        view_d.drained = drained && !cpu_request.fetch_req.valid && !cpu_request.data_req.valid &&
            !cpu_request.fill_req.valid && !cpu_request.word_write.wr_en && !cpu_request.line_write.valid &&
            !pending_q.fetch && !pending_q.data && !pending_q.fill &&
            !mc_response.fetch && !mc_response.data && !mc_response.fill;
        view_d.events = events_q | mc_events;
        if (functional_reset) view_d = '0;
    end
    logic view_enable;
    assign view_enable = mem_last || functional_reset;
    // Replace, rather than duplicate, the response members of the view bank.
    // PRE mem_last selects the same common edge on both clocks. Consumers and
    // return_delivered use the old response; CPU->MC hold remains timed.
    // functional_reset is a CPU-registered level held through a CPU edge.
    assign status_d = {view_d.fetch_ready, view_d.data_ready, view_d.fill_ready,
        view_d.wr_ready, view_d.wr_free, view_d.writes_pending, view_d.drained, view_d.events};
    // The existing response FFs preserve immediate public zero on cold or
    // registered functional assertion; release still follows an observed CPU
    // edge. This changes only their functional reset class, not publication.
    logic response_reset;
    assign response_reset = abort || functional_reset;
    `N2A_DFF_ARST_EN(cpu_response_q, view_d.response, clk_cpu, view_enable, response_reset, '0)
    // Status/credit/PMON publication is CPU-registered like the response bank:
    // view_enable is high only for the MC cycle ending at a common edge, so the
    // CPU25 FF captures exactly the value the MC50 FF captured at that edge, and
    // CPU-side consumers start from a CPU25 flop.
    `N2A_DFF_ARST_EN(status_q, status_d, clk_cpu, view_enable, abort, '0)
    assign xdom_hold_view = {cpu_response_q, status_q};
    always_comb begin
        cpu_view = xdom_hold_view;
        cpu_view.drained = xdom_hold_view.drained && !cpu_request.fetch_req.valid &&
            !cpu_request.data_req.valid && !cpu_request.fill_req.valid &&
            !cpu_request.word_write.wr_en && !cpu_request.line_write.valid &&
            !xdom_hold_view.response.fetch && !xdom_hold_view.response.data && !xdom_hold_view.response.fill;
        cpu_view.writes_pending = xdom_hold_view.writes_pending || cpu_request.word_write.wr_en || cpu_request.line_write.valid;
        if (abort || functional_reset) cpu_view = '0;
        // The response FF reset already zeros these bits after assertion
        // settles. Keep the status/credit/drain mask and delivery gates.
        cpu_view.response = cpu_response_q;
    end
    assign return_delivered = (!abort && !functional_reset && mem_last) ?
        {xdom_hold_view.response.fill, xdom_hold_view.response.data, xdom_hold_view.response.fetch} : '0;
    // Assertion-only history preserves the producer's slow admission grant.
    // Sampling fresh fast ready would reject a legal reserved next-cycle post.
`ifndef N2A_DISABLE_ASSERTIONS
    logic word_permission_q, word_permission_d;
    assign word_permission_d = cpu_view.wr_ready;
    `N2A_DFF_ARST_VAL(word_permission_q, word_permission_d, clk_cpu, rst, 1'b0)
    assign posted_write_permission = word_permission_q;
`else
    assign posted_write_permission = 1'b0;
`endif
    logic assertion_reset;
    assign assertion_reset = rst || functional_reset;
    `N2A_ASSERT_ERROR(mc_cross_fetch_shared_edge, clk_cpu, assertion_reset,
        (cpu_request.fetch_req.valid && cpu_view.fetch_ready) |-> mc_request.fetch_req.valid)
    `N2A_ASSERT_ERROR(mc_cross_fill_shared_edge, clk_cpu, assertion_reset,
        (cpu_request.fill_req.valid && cpu_view.fill_ready) |-> mc_request.fill_req.valid)
    `N2A_ASSERT_ERROR(mc_cross_phase_requests, clk_mem, assertion_reset,
        !mem_last |-> !(mc_request.fetch_req.valid || mc_request.fill_req.valid ||
            mc_request.data_req.valid || mc_request.promote || mc_request.word_write.wr_en || mc_request.line_write.valid))
    `N2A_ASSERT_ERROR(mc_cross_hold_stable, clk_mem, assertion_reset, !mem_last |=> $stable(xdom_hold_view))
    `N2A_ASSERT_ERROR_NEVER(mc_cross_fetch_overrun, clk_mem, assertion_reset,
        mc_response.fetch && (pending_q.fetch || (xdom_hold_view.response.fetch && !mem_last)))
    `N2A_ASSERT_ERROR_NEVER(mc_cross_data_overrun, clk_mem, assertion_reset,
        mc_response.data && (pending_q.data || (xdom_hold_view.response.data && !mem_last)))
    `N2A_ASSERT_ERROR_NEVER(mc_cross_fill_overrun, clk_mem, assertion_reset,
        mc_response.fill && (pending_q.fill || (xdom_hold_view.response.fill && !mem_last)))
    `N2A_ASSERT_ERROR(mc_cross_fetch_credit, clk_mem, assertion_reset,
        mc_request.fetch_req.valid |-> (fetch_count < 2))
    `N2A_ASSERT_ERROR(mc_cross_fill_credit, clk_mem, assertion_reset,
        mc_request.fill_req.valid |-> (fill_count < 5))
    `N2A_ASSERT_ERROR(mc_cross_data_credit, clk_mem, assertion_reset, mc_request.data_req.valid |-> data_ready)
    `N2A_ASSERT_ERROR(mc_cross_write_credit, clk_mem, assertion_reset,
        (mc_request.word_write.wr_en || mc_request.line_write.valid) |-> (write_free != '0))
endmodule
