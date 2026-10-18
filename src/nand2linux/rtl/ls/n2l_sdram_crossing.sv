// Synchronous 25:100 MHz controller-side line mailbox (platform/MAS.md).
// All slow requests are first registered; the fast take is aligned and
// sequence-qualified. Only aligned-edge hold views return to the slow side.
`include "src/common/rtl/macros.vh"

module n2l_sdram_crossing (
    input logic clk_cpu, clk_mem, rst,
    input logic request_valid, request_write,
    input logic [25:0] request_address,
    input logic [127:0] request_data,
    input logic [15:0] request_mask,
    output logic request_ready, response_valid,
    output logic [127:0] response_data,
    output logic idle, initialized,
    output logic drained,
    output logic [31:0] refresh_count,
    input logic quiesce, commit_pending, reset_commit,
    output logic memory_safe, reinit_done, engine_ready,
    output logic ctrl_valid, ctrl_write,
    output logic [25:0] ctrl_address,
    output logic [127:0] ctrl_data,
    output logic [15:0] ctrl_mask,
    input logic ctrl_ready, ctrl_response,
    input logic [127:0] ctrl_line,
    input logic ctrl_idle, ctrl_initialized,
    input logic [31:0] ctrl_refresh_count,
    input logic ctrl_safe, ctrl_done, ctrl_engine_ready,
    output logic ctrl_commit, ctrl_pending,
    output logic mem_last
);
    import n2l_sdram_pkg::*;
    logic phase_toggle_q, phase_toggle_d, phase_copy_q;
    logic [1:0] phase_q, phase_d;
    logic last_d;
    assign phase_toggle_d = !phase_toggle_q;
    `N2A_DFF_ARST_VAL(phase_toggle_q, phase_toggle_d, clk_cpu, rst, 1'b0)
    `N2A_DFF_ARST_VAL(phase_copy_q, phase_toggle_q, clk_mem, rst, 1'b0)
    assign phase_d = (phase_toggle_q != phase_copy_q) ? 2'd1 : phase_q + 2'd1;
    assign last_d = (phase_d == 2'd3);
    `N2A_DFF_ARST_VAL(phase_q, phase_d, clk_mem, rst, 2'd0)
    `N2A_DFF_ARST_VAL(mem_last, last_d, clk_mem, rst, 1'b0)

    t_sdram_cross_request request_q, request_d;
    t_sdram_cross_view xdom_hold_view, view_d;
    logic slow_take;
    assign request_ready = !rst && xdom_hold_view.credit &&
                          (!request_q.valid || xdom_hold_view.done) && !quiesce;
    assign slow_take = request_valid && request_ready;
    always_comb begin
        request_d = request_q;
        if (xdom_hold_view.done) request_d.valid = 1'b0;
        if (slow_take) begin
            request_d.valid = 1'b1;
            request_d.sequence_bit = !request_q.sequence_bit;
            request_d.write = request_write;
            request_d.address = request_address;
            request_d.data = request_data;
            request_d.mask = request_mask;
        end
    end
    `N2A_DFF_ARST_VAL(request_q, request_d, clk_cpu, rst, '0)

    logic seen_q, seen_d, active_q, active_d, write_q, write_d;
    logic fast_take, complete, read_complete;
    assign ctrl_valid = !rst && mem_last && request_q.valid &&
                        (request_q.sequence_bit != seen_q) && !active_q;
    assign ctrl_write = request_q.write;
    assign ctrl_address = request_q.address;
    assign ctrl_data = request_q.data;
    assign ctrl_mask = request_q.mask;
    assign fast_take = ctrl_valid && ctrl_ready;
    assign read_complete = active_q && !write_q && ctrl_response;
    assign complete = read_complete || (active_q && write_q && (ctrl_ready || ctrl_idle));
    assign seen_d = fast_take ? request_q.sequence_bit : seen_q;
    assign active_d = fast_take || (active_q && !complete);
    assign write_d = fast_take ? request_q.write : write_q;
    `N2A_DFF_ARST_VAL(seen_q, seen_d, clk_mem, rst, 1'b0)
    `N2A_DFF_ARST_VAL(active_q, active_d, clk_mem, rst, 1'b0)
    `N2A_DFF_ARST_VAL(write_q, write_d, clk_mem, rst, 1'b0)

    logic done_q, done_d, response_q, response_d, reinit_q, reinit_d;
    logic [127:0] line_q, line_d;
    assign done_d = !mem_last && (done_q || complete);
    assign response_d = !mem_last && (response_q || read_complete);
    assign reinit_d = !mem_last && (reinit_q || ctrl_done);
    assign line_d = read_complete ? ctrl_line : line_q;
    `N2A_DFF_ARST_VAL(done_q, done_d, clk_mem, rst, 1'b0)
    `N2A_DFF_ARST_VAL(response_q, response_d, clk_mem, rst, 1'b0)
    `N2A_DFF_ARST_VAL(reinit_q, reinit_d, clk_mem, rst, 1'b0)
    `N2A_DFF_ARST_VAL(line_q, line_d, clk_mem, rst, '0)
    always_comb begin
        view_d = xdom_hold_view;
        view_d.credit = !active_d && ctrl_initialized && ctrl_engine_ready && !quiesce;
        view_d.done = done_q || complete;
        view_d.response = response_q || read_complete;
        view_d.line = read_complete ? ctrl_line : line_q;
        view_d.reinit_done = reinit_q || ctrl_done;
        view_d.idle = ctrl_idle;
        view_d.initialized = ctrl_initialized;
        view_d.refresh_count = ctrl_refresh_count;
        view_d.safe = ctrl_safe;
        view_d.ready = ctrl_engine_ready;
    end
    `N2A_DFF_ARST_EN(xdom_hold_view, view_d, clk_mem, mem_last, rst, '0)
    assign response_valid = !rst && xdom_hold_view.response;
    assign response_data = xdom_hold_view.line;
    assign idle = !rst && xdom_hold_view.idle && (!request_q.valid || xdom_hold_view.done);
    assign initialized = !rst && xdom_hold_view.initialized;
    assign refresh_count = xdom_hold_view.refresh_count;
    assign memory_safe = !rst && xdom_hold_view.safe && commit_pending;
    assign reinit_done = !rst && xdom_hold_view.reinit_done;
    assign engine_ready = !rst && xdom_hold_view.ready;
    // Stronger than idle: no request, completion or response remains in
    // either direction. Preserve this crossing across bench functional reset;
    // clearing a mailbox is never a substitute for consuming its old epoch.
    logic drained_fast_q, drained_fast_d;
    assign drained_fast_d = !active_q && !fast_take && !complete &&
        !done_q && !response_q && !ctrl_response && !ctrl_valid;
    `N2A_DFF_ARST_EN(drained_fast_q, drained_fast_d, clk_mem, mem_last, rst, 1'b0)
    assign drained = !rst && !request_q.valid && !request_valid &&
        drained_fast_q && !xdom_hold_view.done && !xdom_hold_view.response;
    assign ctrl_commit = !rst && mem_last && reset_commit;
    // Intent remains registered on the slow side while commit awaits its
    // aligned consumption. Do not let optional refresh start in that gap.
    // Both sources retain their actual single-cycle paths, without an SDC
    // exception: reset_commit is also a next-edge intent level here.
    assign ctrl_pending = commit_pending || reset_commit;

    `N2A_ASSERT_ERROR_NEVER(cross_response_overrun, clk_mem, rst, ctrl_response && (response_q || (xdom_hold_view.response && !mem_last)))
    `N2A_ASSERT_ERROR_NEVER(cross_completion_overrun, clk_mem, rst, complete && (done_q || (xdom_hold_view.done && !mem_last)))
    `N2A_ASSERT_ERROR_NEVER(cross_reinit_overrun, clk_mem, rst, ctrl_done && (reinit_q || (xdom_hold_view.reinit_done && !mem_last)))
    `N2A_ASSERT_ERROR(cross_response_owner, clk_mem, rst, ctrl_response |-> (active_q && !write_q))
    `N2A_ASSERT_ERROR(cross_take_aligned, clk_mem, rst, fast_take |-> mem_last)
    `N2A_ASSERT_ERROR(cross_no_duplicate_take, clk_mem, rst, fast_take |-> (request_q.sequence_bit != seen_q))
    `N2A_ASSERT_ERROR(cross_pending_payload, clk_cpu, rst,
        (request_q.valid && !xdom_hold_view.done) |=> $stable({request_q.sequence_bit, request_q.write, request_q.address, request_q.data, request_q.mask}))
    `N2A_ASSERT_ERROR(cross_hold_view_stable, clk_mem, rst, !mem_last |=> $stable(xdom_hold_view))
`ifndef N2A_DISABLE_ASSERTIONS
    logic commit_permission_q, commit_permission_d;
    assign commit_permission_d = xdom_hold_view.safe && commit_pending;
    `N2A_DFF_ARST_VAL(commit_permission_q, commit_permission_d, clk_cpu, rst, 1'b0)
    `N2A_ASSERT_ERROR(cross_commit_safe, clk_mem, rst, ctrl_commit |-> commit_permission_q)
`endif
    `N2A_ASSERT_ERROR(cross_phase_spacing, clk_mem, rst, mem_last == (phase_q == 2'd3))
endmodule
