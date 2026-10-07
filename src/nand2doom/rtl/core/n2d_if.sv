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
// 6. Predict returns with a return-address stack. Taking a JAL or JALR
//    with rd = ra into Q102H pushes pc + 4; taking a return (exactly
//    JALR x0, 0(ra)) pops, and while the stack is not empty the return is
//    marked predicted_taken with the popped entry as its target. The stack
//    is a hint: Q102H checks every predicted return target, so stale or
//    overwritten entries cost a mispredict, never correctness. The stack
//    wraps on overflow (the oldest entry is overwritten) and an empty stack
//    predicts nothing. A trap clears it (ras_clear_i), because the only
//    instruction that can update it and then not retire is the one a trap
//    discards or the trapping one itself. RAS_DEPTH = 0 removes it.
// 7. Predict forward conditional branches and JALRs other than returns with
//    a direct-mapped branch target buffer indexed and tagged by the slot PC.
//    A hit marks the slot predicted_taken with the stored target. n2d_ctrl
//    writes an entry when such a transfer commits taken and invalidates a
//    matching entry when it commits not taken, so only retiring
//    instructions train it. Q102H checks every predicted target, so a
//    partial-tag alias or a stale target costs a mispredict, never
//    correctness. BTB_ENTRIES = 0 removes it.
// 8. The misaligned-target rule of item 5 is static prediction's only.
//    Stacked and buffered targets are word aligned but may be stale, so a
//    predicted return, forward branch or JALR whose resolved target is
//    misaligned is fetched along the stale aligned target until it traps
//    in Q102H; the trap has priority and the predicted path never retires.
//----------------------------------------------------------
// The request may be withdrawn or its address changed only while it has not
// been accepted and only because of a flush (redirect, trap, halt or
// resume) or a fetch stop; a new request may be accepted on the edge that
// samples the previous response.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2d_if #(
    // Return-address stack entries: 0 (disabled) or a power of two >= 2
    parameter int RAS_DEPTH = n2d_core_pkg::RAS_DEPTH_DEFAULT,
    // Branch target buffer entries: 0 (disabled) or a power of two >= 2
    parameter int BTB_ENTRIES = n2d_core_pkg::BTB_ENTRIES_DEFAULT
) (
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
    // Empty the return-address stack (a trap discarded or is the Q102H slot)
    input  logic                      ras_clear_i,
    // A forward branch or non-return JALR commits in Q102H: train the BTB
    input  logic                      btb_update_i,
    input  logic [31:0]               btb_update_pc_i,
    input  logic                      btb_update_taken_i,
    input  logic [31:0]               btb_update_target_i,

    output logic                      instruction_request_valid_o,
    input  logic                      instruction_request_ready_i,
    output logic [31:0]               instruction_request_address_o,
    input  logic                      instruction_response_valid_i,
    input  logic [31:0]               instruction_response_data_i,
    input  logic                      instruction_response_error_i,

    output n2d_core_pkg::t_fetch_slot slot_Q101H_o,
    // Prediction target of the Q101H slot (valid with predicted_taken)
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
    logic                      head_call;
    logic                      head_return;
    logic                      head_indirect;
    logic                      head_btb;
    logic                      ras_push;
    logic                      ras_pop;
    logic                      ras_valid;    // the stack holds an entry
    logic [31:0]               ras_top_target;
    logic                      btb_hit;      // the slot PC matches a valid entry
    logic [31:0]               btb_target;

    always_comb begin
        response_now = instruction_response_valid_i && if_q.outstanding;
        response_current = response_now && !if_q.outstanding_stale;

        response_slot.valid = response_current;
        response_slot.pc = if_q.outstanding_pc;
        response_slot.instruction = instruction_response_data_i;
        response_slot.fetch_error = instruction_response_error_i;
        response_slot.predicted_taken = 1'b0;
        response_slot.predicted_target = 32'b0;

        head_slot = if_q.entry0.valid ? if_q.entry0 : response_slot;
    end

    // Prediction of the head; a separate process from the head itself
    // because the BTB lookup reads the head PC and feeds the prediction.
    always_comb begin
        // Static backward-taken/forward-not-taken prediction of the head.
        // Fetch PCs are word aligned, so the target is aligned exactly when
        // bit 1 of the immediate is zero; only such transfers are predicted.
        predict_jal = head_slot.instruction[6:0] == OPCODE_JAL;
        predict_branch = (head_slot.instruction[6:0] == OPCODE_BRANCH) &&
            head_slot.instruction[31];
        predict_target_aligned = predict_jal ? !head_slot.instruction[21]
                                             : !head_slot.instruction[8];
        // Calls link through ra; only the canonical return pops. A return
        // with an empty stack is fetched sequentially (not predicted).
        head_call = head_slot.valid && !head_slot.fetch_error &&
            ((head_slot.instruction[6:0] == OPCODE_JAL) ||
             (head_slot.instruction[6:0] == OPCODE_JALR)) &&
            (head_slot.instruction[11:7] == REG_RA);
        head_return = head_slot.valid && !head_slot.fetch_error &&
            (head_slot.instruction == INSN_RET) && ras_valid;
        // The BTB covers what static prediction cannot: forward branches and
        // JALRs other than the canonical return.
        head_indirect = (head_slot.instruction[6:0] == OPCODE_JALR) &&
            (head_slot.instruction != INSN_RET);
        head_btb = head_slot.valid && !head_slot.fetch_error && btb_hit &&
            (((head_slot.instruction[6:0] == OPCODE_BRANCH) && !head_slot.instruction[31]) ||
             head_indirect);

        // Stack entries are pushed from word-aligned PCs and BTB targets are
        // stored word aligned, so every predicted target is word aligned.
        if (head_return) predict_target_Q101H_o = ras_top_target;
        else if (head_btb) predict_target_Q101H_o = btb_target;
        else predict_target_Q101H_o = head_slot.pc +
            (predict_jal ? imm_j(head_slot.instruction) : imm_b(head_slot.instruction));

        slot_Q101H_o = head_slot;
        slot_Q101H_o.predicted_taken = head_return || head_btb || (head_slot.valid &&
            !head_slot.fetch_error && (predict_jal || predict_branch) && predict_target_aligned);
        slot_Q101H_o.predicted_target = slot_Q101H_o.predicted_taken ? predict_target_Q101H_o
                                                                      : 32'b0;
    end

    // Queue movement and issue depend on take_i, which n2d_ctrl derives
    // from the Q101H slot above.
    always_comb begin

        pop = take_i && if_q.entry0.valid;
        // The return-address stack is updated as the slot enters Q102H.
        ras_push = take_i && head_call;
        ras_pop = take_i && head_return;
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

    //----------------------------------------------------------
    // Return-address stack: circular, so a push when full overwrites the
    // oldest entry; count says how many entries are live.
    //----------------------------------------------------------
    generate
    if (RAS_DEPTH > 0) begin : g_ras
        localparam int INDEX_BITS = $clog2(RAS_DEPTH);

        // Plain sized signals, no typedef: Quartus Standard sizes a packed
        // struct declared in a generate scope without the local INDEX_BITS.
        logic [INDEX_BITS-1:0] ras_top_q, ras_top_d;      // entry the next pop returns
        logic [INDEX_BITS:0]   ras_count_q, ras_count_d;  // live entries, 0..RAS_DEPTH
        logic [31:0] entry_q [RAS_DEPTH];
        logic [31:0] entry_d [RAS_DEPTH];
        logic [INDEX_BITS-1:0] push_index;

        // Lookup and update are separate processes: the update depends on the
        // take, which depends on the lookup through the prediction.
        always_comb begin
            ras_valid = ras_count_q != '0;
            ras_top_target = entry_q[ras_top_q];
        end

        always_comb begin
            push_index = ras_top_q + INDEX_BITS'(1);
            ras_top_d = ras_top_q;
            ras_count_d = ras_count_q;
            entry_d = entry_q;
            if (ras_clear_i) begin
                ras_count_d = '0;
            end else if (ras_push) begin
                entry_d[push_index] = head_slot.pc + 32'd4;
                ras_top_d = push_index;
                if (ras_count_q != (INDEX_BITS+1)'(RAS_DEPTH))
                    ras_count_d = ras_count_q + (INDEX_BITS+1)'(1);
            end else if (ras_pop) begin
                ras_top_d = ras_top_q - INDEX_BITS'(1);
                ras_count_d = ras_count_q - (INDEX_BITS+1)'(1);
            end
        end

        `N2A_DFF_RST(ras_top_q, ras_top_d, clk_i, rst_i)
        `N2A_DFF_RST(ras_count_q, ras_count_d, clk_i, rst_i)
        `N2A_DFF_ARRAY_EN(entry_q, entry_d, clk_i, ras_push)

        `N2A_ASSERT(if_ras_count_bounded, clk_i, rst_i,
            ras_count_q <= (INDEX_BITS+1)'(RAS_DEPTH))
    end else begin : g_no_ras
        assign ras_valid = 1'b0;
        assign ras_top_target = 32'b0;
        logic unused_ras;
        assign unused_ras = ^{ras_clear_i, ras_push, ras_pop};
    end
    endgenerate

    //----------------------------------------------------------
    // Branch target buffer: direct mapped by PC[INDEX+1:2], tagged by the
    // next BTB_TAG_BITS PC bits; an entry holds a word-aligned target.
    //----------------------------------------------------------
    generate
    if (BTB_ENTRIES > 0) begin : g_btb
        localparam int INDEX_BITS = $clog2(BTB_ENTRIES);
        localparam int TAG_LOW = INDEX_BITS + 2;

        // Separate tag and target[31:2] arrays, no typedef in generate scope
        // (see g_ras). Both are register arrays. Quartus Std 25.1 also copies
        // tag_q into one 16x14 M9K for the update-side read, whose address
        // (the Q102H PC) is a register, and adds read-during-write
        // pass-through logic (reviewed warning 276020); the lookup reads the
        // registers. This is kept on purpose: on the LAB-bound DE10-Lite,
        // forcing logic frees that M9K for 18 more LABs (fpga MAS).
        logic [BTB_ENTRIES-1:0] valid_q, valid_d;
        logic [BTB_TAG_BITS-1:0] tag_q [BTB_ENTRIES];
        logic [BTB_TAG_BITS-1:0] tag_d [BTB_ENTRIES];
        logic [29:0] target_q [BTB_ENTRIES];
        logic [29:0] target_d [BTB_ENTRIES];
        logic [INDEX_BITS-1:0] lookup_index;
        logic [INDEX_BITS-1:0] update_index;
        logic                  update_tag_match;
        logic                  write;

        always_comb begin
            lookup_index = head_slot.pc[TAG_LOW-1:2];
            btb_hit = valid_q[lookup_index] &&
                (tag_q[lookup_index] == head_slot.pc[TAG_LOW +: BTB_TAG_BITS]);
            btb_target = {target_q[lookup_index], 2'b00};
        end

        // Separate from the lookup: the update follows the Q102H advance,
        // which the lookup reaches through the prediction and the take.
        always_comb begin
            // Taken: (re)write the entry. Not taken: drop the entry only if
            // it is this instruction's, so an alias is not evicted.
            update_index = btb_update_pc_i[TAG_LOW-1:2];
            update_tag_match = tag_q[update_index] ==
                btb_update_pc_i[TAG_LOW +: BTB_TAG_BITS];
            write = btb_update_i && btb_update_taken_i;
            valid_d = valid_q;
            tag_d = tag_q;
            target_d = target_q;
            if (write) begin
                valid_d[update_index] = 1'b1;
                tag_d[update_index] = btb_update_pc_i[TAG_LOW +: BTB_TAG_BITS];
                target_d[update_index] = btb_update_target_i[31:2];
            end else if (btb_update_i && update_tag_match) begin
                valid_d[update_index] = 1'b0;
            end
        end

        `N2A_DFF_RST(valid_q, valid_d, clk_i, rst_i)
        `N2A_DFF_ARRAY_EN(tag_q, tag_d, clk_i, write)
        `N2A_DFF_ARRAY_EN(target_q, target_d, clk_i, write)

        // PC bits above the partial tag and the byte offsets are not stored
        // (the target offset is checked only by the assertion below).
        logic unused_update_bits;
        assign unused_update_bits = ^{btb_update_pc_i[31:TAG_LOW+BTB_TAG_BITS],
                                      btb_update_pc_i[1:0], btb_update_target_i[1:0]};

        // A misaligned target traps in Q102H and never trains the buffer.
        `N2A_ASSERT(if_btb_target_aligned, clk_i, rst_i,
            !write || (btb_update_target_i[1:0] == 2'b00))
    end else begin : g_no_btb
        assign btb_hit = 1'b0;
        assign btb_target = 32'b0;
        logic unused_btb;
        assign unused_btb = ^{btb_update_i, btb_update_pc_i, btb_update_taken_i,
                              btb_update_target_i};
    end
    endgenerate

    `N2A_ASSERT(if_queue_no_overflow, clk_i, rst_i,
        !(push && entry0_after_pop.valid && entry1_after_pop.valid && !flush_i))
    `N2A_ASSERT(if_take_needs_slot, clk_i, rst_i, !take_i || slot_Q101H_o.valid)
    `N2A_ASSERT(if_redirect_flushes, clk_i, rst_i, !redirect_valid_i || flush_i)
    `N2A_ASSERT(if_fetch_pc_aligned, clk_i, rst_i, if_q.pc[1:0] == 2'b00)
    `N2A_ASSERT(if_predicted_target_aligned, clk_i, rst_i,
        !slot_Q101H_o.predicted_taken || (predict_target_Q101H_o[1:0] == 2'b00))
    `N2A_ASSERT_PARAM(g_invalid_ras_depth, (RAS_DEPTH == 0) || ((RAS_DEPTH >= 2) &&
        ((RAS_DEPTH & (RAS_DEPTH - 1)) == 0)), "RAS_DEPTH must be 0 or a power of two >= 2")
    `N2A_ASSERT_PARAM(g_invalid_btb_entries, (BTB_ENTRIES == 0) || ((BTB_ENTRIES >= 2) &&
        ((BTB_ENTRIES & (BTB_ENTRIES - 1)) == 0)), "BTB_ENTRIES must be 0 or a power of two >= 2")
endmodule
