// MC50 -> controller100 boundary (memory-clock-domain.md).
// The MC (or boot owner) hands one request to an MC50 request register at its
// edge; the controller takes that registered snapshot at its next edge, so
// every MC50 signal entering controller decode leaves an MC50 flop. A sequence
// bit marks a new request; the controller records the last sequence taken, so
// one request is taken exactly once. The handoff pops a write from the WB, so
// later merges allocate a new entry. Return publication adds20ns.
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
    logic handoff, req_pending;
    logic req_seq_q, taken_seq_q, req_write_q;
    logic [SDRAM_ADDR_W-1:0] req_address_q;
    logic [SDRAM_LINE_W-1:0] req_data_q;
    logic [SDRAM_MASK_W-1:0] req_mask_q;
    assign physical_ready = !rst && phase_valid && ctrl_initialized && ctrl_engine_ready;
    // A request is pending from its MC50 handoff until the controller takes it.
    assign req_pending = req_seq_q != taken_seq_q;
    // MC-side handoff: the register is free and the controller can accept work.
    // A request already handed off still issues if quiesce rises later.
    assign request_ready = physical_ready && !req_pending && ctrl_ready && !quiesce;
    assign handoff = request_valid && request_ready;
    `N2A_DFF_ARST_VAL(req_seq_q, req_seq_q ^ handoff, clk_mc, rst, 1'b0)
    // The aligned view published at the handoff edge predates the handoff, so
    // the MC must not read its idle/drain for one MC cycle. The next view is
    // captured after the controller take (or still sees it pending).
    logic handoff_q;
    `N2A_DFF_ARST_VAL(handoff_q, handoff, clk_mc, rst, 1'b0)
    `N2A_DFF_ARST_EN(req_write_q, request_write, clk_mc, handoff, rst, 1'b0)
    `N2A_DFF_ARST_EN(req_address_q, request_address, clk_mc, handoff, rst, '0)
    `N2A_DFF_ARST_EN(req_data_q, request_data, clk_mc, handoff, rst, '0)
    `N2A_DFF_ARST_EN(req_mask_q, request_mask, clk_mc, handoff, rst, '0)
    // Controller side: take the registered snapshot at the next ready edge.
    assign ctrl_valid = req_pending && physical_ready;
    assign ctrl_write = req_write_q;
    assign ctrl_address = req_address_q;
    assign ctrl_data = req_data_q;
    assign ctrl_mask = req_mask_q;
    assign physical_take = ctrl_valid && ctrl_ready;
    `N2A_DFF_ARST_EN(taken_seq_q, req_seq_q, clk_ctrl, physical_take, rst, 1'b0)
    assign read_active_d = (physical_take && !req_write_q) ||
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
        // A pending (handed-off, untaken) or just-taken request invalidates
        // the old idle status, so the MC/boot owner cannot complete a WRITE on
        // stale idle while the controller is about to burst it.
        view_d.idle = ctrl_idle && !req_pending;
        view_d.initialized = ctrl_initialized;
        view_d.ready = ctrl_engine_ready;
        view_d.refresh_count = ctrl_refresh_count;
    end
    `N2A_DFF_ARST_VAL(pending_q, pending_d, clk_ctrl, rst, '0)
    `N2A_DFF_ARST_EN(xdom_hold_view, view_d, clk_ctrl, ctrl_mc_last, rst, '0)
    assign response_valid = !rst && xdom_hold_view.response;
    assign response_data = xdom_hold_view.line;
    assign idle = !rst && xdom_hold_view.idle && !handoff_q;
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
    assign drained = !rst && (xdom_hold_view.idle || ctrl_parked_empty) && !request_valid && !req_pending && !handoff_q && !read_active_q &&
                     !pending_q.response && !xdom_hold_view.response;
    // Pending/quiesce remain registered upstream next10ns controls. Commit is
    // a20ns MC-level offer consumed once at the aligned physical edge.
    assign ctrl_commit = !rst && phase_valid && ctrl_mc_last && reset_commit;
    assign ctrl_pending = commit_pending || reset_commit;
    `N2A_ASSERT_ERROR(mc_engine_pending_take, clk_ctrl, rst,
        physical_take |-> req_pending)
    `N2A_ASSERT_ERROR(mc_engine_handoff_free, clk_mc, rst,
        handoff |-> !req_pending)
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
