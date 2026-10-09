// MC50 -> controller100 feasibility boundary (memory-clock-domain.md).
// Physical take is the SAME common edge as MC take. No request snapshot:
// legal WB merges may change live payload before that edge, then the existing
// controller captures its immutable operation. Return publication adds20ns.
`include "src/common/rtl/macros.vh"

module n2l_mc_sdram_crossing (
    input logic clk_mc, clk_ctrl, rst,
    input logic request_valid, request_write,
    input logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] request_address,
    input logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] request_data,
    input logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0] request_mask,
    output logic request_ready, response_valid,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] response_data,
    output logic idle, initialized, memory_safe, reinit_done, engine_ready,
    output logic [31:0] refresh_count,
    input logic quiesce, commit_pending, reset_commit,
    output logic ctrl_valid, ctrl_write,
    output logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] ctrl_address,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] ctrl_data,
    output logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0] ctrl_mask,
    input logic ctrl_ready, ctrl_response,
    input logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] ctrl_line,
    input logic ctrl_idle, ctrl_initialized, ctrl_safe, ctrl_done, ctrl_engine_ready, ctrl_parked_empty,
    input logic [31:0] ctrl_refresh_count,
    output logic ctrl_commit, ctrl_pending, phase_valid, ctrl_mc_last,
    output logic drained
);
    import n2l_sdram_pkg::*;
    n2l_memory_phase #(.CLOCK_RATIO(MC_CONTROLLER_CLOCK_RATIO)) u_phase (
        .clk_slow(clk_mc), .clk_fast(clk_ctrl), .rst(rst),
        .phase_valid(phase_valid), .fast_last(ctrl_mc_last)
    );
    logic physical_ready, physical_take, read_active_q, read_active_d;
    assign physical_ready = !rst && phase_valid && ctrl_mc_last &&
                            ctrl_initialized && ctrl_engine_ready;
    assign ctrl_valid = request_valid && physical_ready;
    assign request_ready = physical_ready && ctrl_ready && !quiesce;
    assign ctrl_write = request_write;
    assign ctrl_address = request_address;
    assign ctrl_data = request_data;
    assign ctrl_mask = request_mask;
    assign physical_take = ctrl_valid && ctrl_ready && !quiesce;
    assign read_active_d = (physical_take && !request_write) ||
                          (read_active_q && !ctrl_response);
    `N2A_DFF_ARST_VAL(read_active_q, read_active_d, clk_ctrl, rst, 1'b0)

    t_mc_engine_pending pending_q, pending_d;
    t_mc_engine_view xdom_hold_view, view_d;
    always_comb begin
        pending_d = pending_q;
        if (ctrl_mc_last) begin
            pending_d.response = 1'b0;
            pending_d.reinit_done = 1'b0;
        end else begin
            pending_d.response = pending_q.response || ctrl_response;
            pending_d.reinit_done = pending_q.reinit_done || ctrl_done;
        end
        if (ctrl_response) pending_d.line = ctrl_line;
        view_d = '0;
        view_d.response = pending_q.response || ctrl_response;
        view_d.reinit_done = pending_q.reinit_done || ctrl_done;
        view_d.line = ctrl_response ? ctrl_line : pending_q.line;
        // A take at this publication edge invalidates the old idle status.
        // Otherwise MC/boot owner could complete a WRITE on stale idle one
        // MC period later while the controller is still bursting it.
        view_d.idle = ctrl_idle && !physical_take;
        view_d.initialized = ctrl_initialized;
        view_d.ready = ctrl_engine_ready;
        view_d.refresh_count = ctrl_refresh_count;
    end
    `N2A_DFF_ARST_VAL(pending_q, pending_d, clk_ctrl, rst, '0)
    `N2A_DFF_ARST_EN(xdom_hold_view, view_d, clk_ctrl, ctrl_mc_last, rst, '0)
    assign response_valid = !rst && xdom_hold_view.response;
    assign response_data = xdom_hold_view.line;
    assign idle = !rst && xdom_hold_view.idle;
    assign initialized = !rst && xdom_hold_view.initialized;
    // This is a separately inventoried REGISTERED controller next10ns control,
    // not a data return. An extra held-view period would age the safe offer.
    assign memory_safe = !rst && ctrl_safe;
    assign reinit_done = !rst && xdom_hold_view.reinit_done;
    assign engine_ready = !rst && xdom_hold_view.ready;
    assign refresh_count = xdom_hold_view.refresh_count;
    // Registered controller phase proves parked-empty even after offer expiry.
    // It qualifies only drain: operational idle/write completion stays unchanged.
    // Controller100-origin control remains next-edge timed, without exceptions.
    assign drained = !rst && (xdom_hold_view.idle || ctrl_parked_empty) && !request_valid && !read_active_q &&
                     !pending_q.response && !xdom_hold_view.response;
    // Pending/quiesce remain registered upstream next10ns controls. Commit is
    // a20ns MC-level offer consumed once at the aligned physical edge.
    assign ctrl_commit = !rst && phase_valid && ctrl_mc_last && reset_commit;
    assign ctrl_pending = commit_pending || reset_commit;
    `N2A_ASSERT_ERROR(mc_engine_phase_take, clk_ctrl, rst,
        physical_take |-> (phase_valid && ctrl_mc_last))
    `N2A_ASSERT_ERROR(mc_engine_ready_take, clk_ctrl, rst,
        physical_take |-> (ctrl_initialized && ctrl_engine_ready))
    `N2A_ASSERT_ERROR(mc_engine_response_owner, clk_ctrl, rst,
        ctrl_response |-> read_active_q)
    `N2A_ASSERT_ERROR_NEVER(mc_engine_response_overrun, clk_ctrl, rst,
        ctrl_response && (pending_q.response || (xdom_hold_view.response && !ctrl_mc_last)))
    `N2A_ASSERT_ERROR_NEVER(mc_engine_reinit_overrun, clk_ctrl, rst,
        ctrl_done && (pending_q.reinit_done || (xdom_hold_view.reinit_done && !ctrl_mc_last)))
    `N2A_ASSERT_ERROR(mc_engine_hold_stable, clk_ctrl, rst,
        !ctrl_mc_last |=> $stable(xdom_hold_view))
endmodule
