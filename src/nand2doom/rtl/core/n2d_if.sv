// Fetch stage (Q100H) and two-entry instruction queue (Q101H)
//----------------------------------------------------------
// 1. Own the fetch PC and issue one word-aligned instruction request.
// 2. Track the single owed fetch response; a flush (redirect, predicted
//    redirect, trap, halt or resume) while it is owed marks it stale, so it
//    is dropped however many flushes happen before it arrives.
// 3. Queue responses in a two-entry skid buffer, because responses have no
//    ready. An empty queue bypasses a current response straight to
//    the Q101H slot so a one-edge hit reaches Q102H with no extra stage.
//    The Q101H slot never depends on this cycle's flush; n2d_ctrl gates
//    the take instead.
// 4. Issue only when every response already owed, plus the new one, has a
//    queue entry after this edge even if Q102H takes nothing more.
// 5. Predict the Q101H slot statically: a JAL or a backward conditional
//    branch (negative B immediate) with a word-aligned target is marked
//    predicted_taken and its target is published. n2d_ctrl turns that into
//    a flush and redirect on the edge the slot enters Q102H, so a correctly
//    predicted transfer costs one refill clock instead of two. A fetch
//    error or a misaligned target is never predicted: fetch stays on the
//    sequential path and Q102H traps or redirects as usual.
//----------------------------------------------------------
// The request may be withdrawn or its address changed only while it has not
// been accepted and only because of a flush (redirect, trap, halt or
// resume) or a fetch stop; a new request may be accepted on the edge that
// samples the previous response.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2d_if (
    input  logic                      clk_i,
    input  logic                      rst_i,
    input  logic                      enable_i,
    // RUN state without a halt request: new fetches may issue
    input  logic                      fetch_allow_i,
    // Drop the queue and every owed response (mark it stale)
    input  logic                      flush_i,
    // Load the fetch PC (a flush always accompanies a redirect)
    input  logic                      redirect_valid_i,
    input  logic [31:0]               redirect_pc_i,
    // Q102H takes the Q101H slot on this edge
    input  logic                      take_i,

    output logic                      instruction_request_valid_o,
    input  logic                      instruction_request_ready_i,
    output logic [31:0]               instruction_request_address_o,
    input  logic                      instruction_response_valid_i,
    input  logic [31:0]               instruction_response_data_i,
    input  logic                      instruction_response_error_i,

    output n2d_core_pkg::t_fetch_slot slot_Q101H_o,
    // Static prediction target of the Q101H slot (valid with predicted_taken)
    output logic [31:0]               predict_target_Q101H_o,
    // An accepted fetch whose response has not arrived (halt must wait)
    output logic                      fetch_owed_o
);
    import n2d_core_pkg::*;

    typedef struct packed {
        logic [31:0]               pc;
        logic                      outstanding;
        logic                      outstanding_stale;
        logic [31:0]               outstanding_pc;
        n2d_core_pkg::t_fetch_slot entry0;
        n2d_core_pkg::t_fetch_slot entry1;
    } t_if_regs;

    localparam t_if_regs IF_RESET = '{
        pc: 32'h0000_0000,
        outstanding: 1'b0,
        outstanding_stale: 1'b0,
        outstanding_pc: 32'h0000_0000,
        entry0: '0,
        entry1: '0};

    t_if_regs if_q, if_d;

    logic                      response_now;
    logic                      response_current;
    n2d_core_pkg::t_fetch_slot response_slot;
    logic                      pop;
    logic                      bypass;
    logic                      push;
    logic [1:0]                queued_count;
    logic [1:0]                queued_after;
    logic                      request_valid;
    logic                      request_accept;
    n2d_core_pkg::t_fetch_slot entry0_after_pop;
    n2d_core_pkg::t_fetch_slot entry1_after_pop;
    n2d_core_pkg::t_fetch_slot head_slot;
    logic                      predict_jal;
    logic                      predict_branch;
    logic                      predict_target_aligned;

    always_comb begin
        response_now = instruction_response_valid_i && if_q.outstanding;
        response_current = response_now && !if_q.outstanding_stale;

        response_slot.valid = response_current;
        response_slot.pc = if_q.outstanding_pc;
        response_slot.instruction = instruction_response_data_i;
        response_slot.fetch_error = instruction_response_error_i;
        response_slot.predicted_taken = 1'b0;

        head_slot = if_q.entry0.valid ? if_q.entry0 : response_slot;

        // Static backward-taken/forward-not-taken prediction of the head.
        // Fetch PCs are word aligned, so the target is aligned exactly when
        // bit 1 of the immediate is zero; only such transfers are predicted.
        predict_jal = head_slot.instruction[6:0] == OPCODE_JAL;
        predict_branch = (head_slot.instruction[6:0] == OPCODE_BRANCH) &&
            head_slot.instruction[31];
        predict_target_aligned = predict_jal ? !head_slot.instruction[21]
                                             : !head_slot.instruction[8];
        predict_target_Q101H_o = head_slot.pc +
            (predict_jal ? imm_j(head_slot.instruction) : imm_b(head_slot.instruction));

        slot_Q101H_o = head_slot;
        slot_Q101H_o.predicted_taken = head_slot.valid && !head_slot.fetch_error &&
            (predict_jal || predict_branch) && predict_target_aligned;
    end

    // Queue movement and issue depend on take_i, which n2d_ctrl derives
    // from the Q101H slot above.
    always_comb begin

        pop = take_i && if_q.entry0.valid;
        bypass = take_i && !if_q.entry0.valid;
        push = response_current && !flush_i && !bypass;

        queued_count = {1'b0, if_q.entry0.valid} + {1'b0, if_q.entry1.valid};
        queued_after = queued_count + {1'b0, push} - {1'b0, pop};

        // One outstanding fetch: a new one is accepted only when none is owed
        // or the owed one responds on this edge, and only when its response
        // will find a free queue entry without relying on a later take.
        request_valid = !rst_i && enable_i && fetch_allow_i && !flush_i &&
            (!if_q.outstanding || response_now) && (queued_after <= 2'd1);
        request_accept = request_valid && instruction_request_ready_i;

        instruction_request_valid_o = request_valid;
        instruction_request_address_o = if_q.pc;
        fetch_owed_o = if_q.outstanding;

        if_d = if_q;

        entry0_after_pop = pop ? if_q.entry1 : if_q.entry0;
        entry1_after_pop = pop ? '0 : if_q.entry1;
        if (flush_i) begin
            if_d.entry0 = '0;
            if_d.entry1 = '0;
        end else begin
            if_d.entry0 = entry0_after_pop;
            if_d.entry1 = entry1_after_pop;
            if (push) begin
                if (!entry0_after_pop.valid) if_d.entry0 = response_slot;
                else if_d.entry1 = response_slot;
            end
        end

        if (request_accept) begin
            if_d.outstanding = 1'b1;
            if_d.outstanding_stale = 1'b0;
            if_d.outstanding_pc = if_q.pc;
        end else if (response_now) begin
            if_d.outstanding = 1'b0;
            if_d.outstanding_stale = 1'b0;
        end else if (flush_i && if_q.outstanding) begin
            // Sticky: a predicted redirect and the Q102H mispredict of the
            // same branch can both flush before one slow response arrives.
            if_d.outstanding_stale = 1'b1;
        end

        if (redirect_valid_i) if_d.pc = redirect_pc_i;
        else if (request_accept) if_d.pc = if_q.pc + 32'd4;
    end

    `N2A_DFF_RST_VAL(if_q, if_d, clk_i, rst_i, IF_RESET)

    `N2A_ASSERT(if_queue_no_overflow, clk_i, rst_i,
        !(push && entry0_after_pop.valid && entry1_after_pop.valid && !flush_i))
    `N2A_ASSERT(if_take_needs_slot, clk_i, rst_i, !take_i || slot_Q101H_o.valid)
    `N2A_ASSERT(if_redirect_flushes, clk_i, rst_i, !redirect_valid_i || flush_i)
    `N2A_ASSERT(if_fetch_pc_aligned, clk_i, rst_i, if_q.pc[1:0] == 2'b00)
    `N2A_ASSERT(if_predicted_target_aligned, clk_i, rst_i,
        !slot_Q101H_o.predicted_taken || (predict_target_Q101H_o[1:0] == 2'b00))
endmodule
