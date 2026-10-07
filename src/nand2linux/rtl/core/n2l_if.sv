// Instruction fetch (Q100H stage)
//----------------------------------------------------------
// 1. Present the PC to the translation (rv_mmu) and the translated physical
//    word address to I_MEM (instruction memory); the PC stays virtual.
// 2. Calculate PC+4 and the next PC for sequential fetch or branch redirect;
//    hold the PC while the translation of this fetch is still being walked.
// 3. Present the fetched instruction, its (virtual) PC, and its fetch fault
//    (instruction page fault 12 or access fault 1) to decode (Q101H).
// 4. Predict control transfers (wiki/src/nand2linux/platform/MAS.md "Branch
//    prediction"; the RAS and BTB are adapted from nand2doom #264,
//    src/nand2doom/rtl/core/n2d_if.sv, at a different stage and policy):
//    - fetch stage: a direct-mapped BTB, indexed and partially tagged by the
//      virtual pc_Q100H, with a two-bit counter per entry. A hit predicted
//      taken makes the next PC the stored target (a return entry: the RAS
//      top), so a correct prediction costs no bubble;
//    - decode stage: a Q101H slot the BTB did not predict taken is predicted
//      when it is a jal (pc + imm) or the canonical return with a non-empty
//      RAS. The redirect fires on the edge the slot enters Q102H and drops
//      the word fetched meanwhile (one bubble). There is no static rule for
//      conditional branches.
//    Every prediction is a hint checked against the prediction carried with
//    its slot: a BTB-predicted word that is no branch, jal or jalr refetches
//    its successor as it enters Q102H (decode, below); Q102H (n2l_ctrl)
//    checks the direction and the target and redirects as before.
//    n2l_ctrl trains the BTB and the RAS from Q104H, after the replay point,
//    so a killed or replayed slot never trains; a trap clears the RAS.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_if #(
    // Platform reset vector: the package default `RV_RESET_PC`,
    // `N2L_RESET_PC` (the flat RAM base) on n2l_soc
    parameter logic [n2l_pkg::RV_ADDR_W-1:0] RESET_PC = n2l_pkg::RV_RESET_PC,
    // Branch target buffer entries: 0 (disabled) or a power of two >= 2
    parameter int BTB_ENTRIES = n2l_pkg::BP_BTB_ENTRIES,
    // Return-address stack entries: 0 (disabled) or a power of two >= 2
    parameter int RAS_DEPTH = n2l_pkg::BP_RAS_DEPTH
)
(
    input  logic                 clk,
    input  logic                 rst,
    input  logic                 debug_pc_rst,
    input  n2l_pkg::t_if_ctrl             ctrl,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] branch_target_Q102H,
    input  logic [n2l_pkg::RV_INSN_W-1:0] imem_instruction_Q101H,
    // The platform's fetch access check of the physical word (cause 1)
    input  logic                 imem_access_fault_Q101H,
    // The fetch word is present this cycle (the instruction cache):
    // low while its line refills, which holds the PC like a fetch walk
    input  logic                 imem_ready_Q101H,
    // Translation of pc_Q100H (rv_mmu): identity under Bare/M
    input  n2l_pkg::t_mmu_fetch           fetch_xlate_Q100H,

    output logic [n2l_pkg::RV_ADDR_W-1:0] imem_word_addr_Q100H,
    output logic                 imem_rd_en_Q100H,
    // A valid PC whose translation is known and does not fault, whether or
    // not control is ready: the instruction cache may refill for it
    output logic                 imem_lookup_Q100H,
    // The virtual PC for the translation, the cycle its fetch is consumed,
    // and the cycle the PC is redirected instead
    output logic [n2l_pkg::RV_ADDR_W-1:0] fetch_vaddr_Q100H,
    output logic                 fetch_advance_Q100H,
    output logic                 fetch_redirect_Q100H,
    output logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q101H,
    output logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q101H,
    output logic                 instruction_valid_Q101H,
    // Fetch faults of the Q101H word: the page fault of its translation, or
    // the access fault of a PTE or of the physical word (never both)
    output logic                 instruction_page_fault_Q101H,
    output logic                 instruction_access_fault_Q101H,
    // The prediction of the Q101H slot (n2l_ctrl registers it into Q102H)
    output n2l_pkg::t_bp_pred    bp_pred_Q101H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    localparam logic [n2l_pkg::RV_ADDR_W-1:0] PC_INCREMENT =
        {{(n2l_pkg::RV_ADDR_W-3){1'b0}}, 3'b100};

    logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q100H;
    logic [n2l_pkg::RV_ADDR_W-1:0] pc_plus4_Q100H;
    logic [n2l_pkg::RV_ADDR_W-1:0] redirect_target_Q100H;
    logic [n2l_pkg::RV_ADDR_W-1:0] next_pc_Q100H;
    logic                 valid_Q100H;
    logic                 next_valid_Q100H;
    logic                 redirect_Q100H;
    logic                 fetch_fault_Q100H;
    logic                 fetch_word_ready_Q100H;
    // Branch prediction
    localparam int WORD_W = n2l_pkg::RV_ADDR_W - 2;
    logic                 btb_taken_Q100H;     // the BTB predicts pc_Q100H taken
    logic [WORD_W-1:0]    btb_target_Q100H;
    logic                 ras_valid;           // the stack holds an entry
    logic [WORD_W-1:0]    ras_top;
    logic                 predict_redirect_Q100H;  // decode-stage prediction redirects fetch
    logic [WORD_W-1:0]    predict_target_Q101H;
    logic                 btb_taken_Q101H;     // the slot's BTB prediction (registered)
    logic [WORD_W-1:0]    btb_target_Q101H;

    //----------------------------------------------------------
    // Main combinational logic
    //----------------------------------------------------------

    // Compute pc_plus4 = current PC + 4 for instruction indexing.
    assign pc_plus4_Q100H = pc_Q100H + PC_INCREMENT;

    // A Q102H redirect (trap/mret/sret, taken branch, refetch) replaces the
    // PC whatever the state of this fetch's translation, and even when new
    // fetches are stopped for a debug drain (ready_Q100H low while an older
    // memory operation reaches Q104H): control emits redirects only for an
    // advancing execute slot, never during an acknowledged halt or a pipeline
    // hold (n2l_ctrl branch_taken/refetch/trap terms). Consuming that
    // slot must also consume its redirect, otherwise the taken branch retires
    // and its target PC is lost across the halt; fetch readiness controls new
    // instructions, not control flow. The not-yet-valid cycle after a (debug)
    // reset still applies no redirect (valid_Q100H).
    assign redirect_Q100H = (ctrl.trap_redirect_Q102H || ctrl.sel_next_pc_branch_target_Q102H) &&
                            valid_Q100H;
    // Mux for the redirect target
    assign redirect_target_Q100H = ctrl.trap_redirect_Q102H ? ctrl.redirect_pc_Q102H
                                                            : branch_target_Q102H;

    // The fetch leaves Q100H once it is valid, control is ready, its
    // translation is known (a hit, a fault, or no translation), and its word
    // is present (an instruction-cache hit, or a faulting fetch that reads
    // nothing); a walk or a refill in progress holds the PC and sends decode
    // a bubble. The PC is held until the first fetch is valid, otherwise the
    // instruction at RESET_PC is issued as invalid and never retires
    // A decode-stage prediction redirects the fetch like an older redirect
    // (the word fetched this cycle is dropped), but it does not flush Q101H
    // in n2l_ctrl: its own slot enters Q102H on this edge
    assign fetch_advance_Q100H = valid_Q100H && ctrl.ready_Q100H && fetch_xlate_Q100H.ready &&
                                 fetch_word_ready_Q100H && !redirect_Q100H && !predict_redirect_Q100H;
    assign fetch_redirect_Q100H = debug_pc_rst || redirect_Q100H || predict_redirect_Q100H;

    // Mux for the next PC: debug reset, redirect, decode prediction, advance
    // (to the BTB target when it predicts taken), or hold
    assign next_pc_Q100H = debug_pc_rst           ? RESET_PC :
                           redirect_Q100H         ? redirect_target_Q100H :
                           predict_redirect_Q100H ? {predict_target_Q101H, 2'b00} :
                           fetch_advance_Q100H    ? (btb_taken_Q100H ? {btb_target_Q100H, 2'b00}
                                                                     : pc_plus4_Q100H) :
                                                    pc_Q100H;

    // Fetch becomes valid one cycle after reset or debug reset
    assign next_valid_Q100H = debug_pc_rst     ? 1'b0 :
                              ctrl.ready_Q100H ? 1'b1 :
                                                 valid_Q100H;

    // The translation sees the virtual PC; I_MEM is word addressed by the
    // physical address (the PC itself under Bare/M). A faulting fetch reads
    // nothing meaningful, so the request is dropped: the page fault, the
    // access fault of a PTE, and the platform check of the translated word
    // (a frame outside RAM is never looked up in the instruction cache nor
    // refilled from the memory, MAS_cache.md; found by the SDRAM backend's
    // window assertion on vm-fetch-basic)
    assign fetch_vaddr_Q100H    = pc_Q100H;
    assign fetch_fault_Q100H    = fetch_xlate_Q100H.page_fault || fetch_xlate_Q100H.access_fault ||
                                  imem_access_fault_Q101H;
    assign imem_word_addr_Q100H = fetch_xlate_Q100H.paddr >> 2;
    assign imem_lookup_Q100H    = valid_Q100H && fetch_xlate_Q100H.ready && !fetch_fault_Q100H;
    assign imem_rd_en_Q100H     = ctrl.ready_Q100H && imem_lookup_Q100H && !fetch_redirect_Q100H;
    // A faulting fetch waits for no word
    assign fetch_word_ready_Q100H = imem_ready_Q101H || fetch_fault_Q100H;

    // Real Fetch->Decode register. Redirect/debug reset discard both the
    // buffered younger word and the incoming fetch. A stalled decode holds.
    logic advance_Q101H;
    assign advance_Q101H = ctrl.ready_Q101H;
    logic decode_reset;
    assign decode_reset = rst || fetch_redirect_Q100H;
    `N2A_DFF_RST_EN(instruction_Q101H, imem_instruction_Q101H, clk,
        advance_Q101H, decode_reset, '0)
    `N2A_DFF_RST_EN(pc_Q101H, pc_Q100H, clk,
        advance_Q101H, decode_reset, '0)
    `N2A_DFF_RST_EN(instruction_valid_Q101H, fetch_advance_Q100H, clk,
        advance_Q101H, decode_reset, 1'b0)
    logic next_instruction_page_fault_Q101H;
    assign next_instruction_page_fault_Q101H = fetch_xlate_Q100H.page_fault;
    `N2A_DFF_RST_EN(instruction_page_fault_Q101H, next_instruction_page_fault_Q101H, clk,
        advance_Q101H, decode_reset, 1'b0)
    logic next_instruction_access_fault_Q101H;
    assign next_instruction_access_fault_Q101H = !fetch_xlate_Q100H.page_fault && (fetch_xlate_Q100H.access_fault || imem_access_fault_Q101H);
    `N2A_DFF_RST_EN(instruction_access_fault_Q101H,
        next_instruction_access_fault_Q101H, clk,
        advance_Q101H, decode_reset, 1'b0)
    // The BTB prediction followed by fetch travels with its word
    logic next_btb_taken_Q101H;
    assign next_btb_taken_Q101H = fetch_advance_Q100H && btb_taken_Q100H;
    `N2A_DFF_RST_EN(btb_taken_Q101H, next_btb_taken_Q101H, clk, advance_Q101H, decode_reset, 1'b0)
    `N2A_DFF_RST_EN(btb_target_Q101H, btb_target_Q100H, clk, advance_Q101H, decode_reset, '0)

    //----------------------------------------------------------
    // Decode-stage prediction of the Q101H slot
    //----------------------------------------------------------

    logic                 slot_ok_Q101H;      // a valid word without a fetch fault
    logic                 is_branch_Q101H;
    logic                 is_jal_Q101H;
    logic                 is_jalr_Q101H;
    logic                 is_call_Q101H;
    logic                 is_ret_Q101H;
    logic [n2l_pkg::RV_ADDR_W-1:0] imm_j_Q101H;
    logic [n2l_pkg::RV_ADDR_W-1:0] jal_target_Q101H;
    logic [n2l_pkg::RV_ADDR_W-1:0] pc_plus4_Q101H;
    logic                 btb_stale_Q101H;    // the BTB predicted a word that is no transfer
    logic                 decode_predict_Q101H;
    assign slot_ok_Q101H = instruction_valid_Q101H && !instruction_page_fault_Q101H &&
                           !instruction_access_fault_Q101H;
    assign is_branch_Q101H = instruction_Q101H[6:0] == n2l_pkg::OPCODE_BRANCH;
    assign is_jal_Q101H    = instruction_Q101H[6:0] == n2l_pkg::OPCODE_JAL;
    assign is_jalr_Q101H   = instruction_Q101H[6:0] == n2l_pkg::OPCODE_JALR;
    // A call links through ra; only the canonical return pops
    assign is_call_Q101H = (is_jal_Q101H || is_jalr_Q101H) &&
                           (instruction_Q101H[11:7] == n2l_pkg::RV_REG_IDX_W'(1));
    assign is_ret_Q101H  = instruction_Q101H == n2l_pkg::BP_INSN_RET;
    assign imm_j_Q101H = {{12{instruction_Q101H[31]}}, instruction_Q101H[19:12],
                          instruction_Q101H[20], instruction_Q101H[30:21], 1'b0};
    assign jal_target_Q101H = pc_Q101H + imm_j_Q101H;
    assign pc_plus4_Q101H   = pc_Q101H + PC_INCREMENT;
    // Word-aligned PCs: the offsets of the sums are known
    logic [2:0] unused_decode_offsets;
    assign unused_decode_offsets = {jal_target_Q101H[0], pc_plus4_Q101H[1:0]};
    // The third check of a prediction (the Q102H check owns direction and
    // target): a BTB-predicted word that is no branch, jal or jalr (a stale
    // entry, e.g. code rewritten before a fence.i) refetches its successor
    // when it enters Q102H and carries no prediction there
    assign btb_stale_Q101H = btb_taken_Q101H && slot_ok_Q101H &&
                             !(is_branch_Q101H || is_jal_Q101H || is_jalr_Q101H);
    // A misaligned jal target is never predicted (Q102H replays it as a fault)
    assign decode_predict_Q101H = slot_ok_Q101H && !btb_taken_Q101H &&
        ((is_jal_Q101H && !jal_target_Q101H[1]) || (is_ret_Q101H && ras_valid));
    assign predict_target_Q101H = btb_stale_Q101H ? pc_plus4_Q101H[n2l_pkg::RV_ADDR_W-1:2] :
                                  is_jal_Q101H    ? jal_target_Q101H[n2l_pkg::RV_ADDR_W-1:2] : ras_top;
    // The slot enters Q102H on this edge (control takes it) and no older
    // redirect replaces the PC; the redirect drops the word fetched now
    assign predict_redirect_Q100H = (decode_predict_Q101H || btb_stale_Q101H) && ctrl.ready_Q101H &&
                                    valid_Q100H && !redirect_Q100H && !debug_pc_rst;

    always_comb begin
        bp_pred_Q101H = '0;
        bp_pred_Q101H.taken  = (btb_taken_Q101H && !btb_stale_Q101H && slot_ok_Q101H) ||
                               decode_predict_Q101H;
        bp_pred_Q101H.target = btb_taken_Q101H ? btb_target_Q101H : predict_target_Q101H;
        bp_pred_Q101H.call   = slot_ok_Q101H && is_call_Q101H;
        bp_pred_Q101H.ret    = slot_ok_Q101H && is_ret_Q101H;
    end

    //----------------------------------------------------------
    // Return-address stack: circular, a push when full overwrites the oldest
    // entry; trained from Q104H (calls push pc + 4, returns pop)
    //----------------------------------------------------------
    generate
    if (RAS_DEPTH > 0) begin : g_ras
        localparam int RAS_INDEX_BITS = $clog2(RAS_DEPTH);
        logic [RAS_INDEX_BITS-1:0] ras_top_q, ras_top_d;     // entry the next pop returns
        logic [RAS_INDEX_BITS:0]   ras_count_q, ras_count_d; // live entries, 0..RAS_DEPTH
        logic [WORD_W-1:0] ras_entry [RAS_DEPTH];
        logic [RAS_INDEX_BITS-1:0] ras_push_index;
        logic ras_push, ras_pop;

        assign ras_push = ctrl.bp_train.valid && ctrl.bp_train.call;
        assign ras_pop  = ctrl.bp_train.valid && ctrl.bp_train.ret && !ctrl.bp_train.call;
        assign ras_push_index = ras_top_q + RAS_INDEX_BITS'(1);
        assign ras_valid = ras_count_q != '0;
        assign ras_top = ras_entry[ras_top_q];
        always_comb begin
            ras_top_d = ras_top_q;
            ras_count_d = ras_count_q;
            if (ctrl.ras_clear) begin
                ras_count_d = '0;
            end else if (ras_push) begin
                ras_top_d = ras_push_index;
                if (ras_count_q != (RAS_INDEX_BITS+1)'(RAS_DEPTH))
                    ras_count_d = ras_count_q + (RAS_INDEX_BITS+1)'(1);
            end else if (ras_pop && ras_valid) begin
                ras_top_d = ras_top_q - RAS_INDEX_BITS'(1);
                ras_count_d = ras_count_q - (RAS_INDEX_BITS+1)'(1);
            end
        end
        logic [WORD_W-1:0] ras_push_value;
        logic ras_write;
        assign ras_push_value = ctrl.bp_train.pc + WORD_W'(1);
        assign ras_write = ras_push && !ctrl.ras_clear;
        `N2A_DFF_RST(ras_top_q, ras_top_d, clk, rst)
        `N2A_DFF_RST(ras_count_q, ras_count_d, clk, rst)
        `N2A_MEM_WRITE(ras_entry, clk, ras_write, ras_push_index, ras_push_value)

        `N2A_ASSERT_ERROR(fetch_ras_count_bounded, clk, rst,
            ras_count_q <= (RAS_INDEX_BITS+1)'(RAS_DEPTH))
    end else begin : g_no_ras
        assign ras_valid = 1'b0;
        assign ras_top = '0;
    end
    endgenerate

    //----------------------------------------------------------
    // Branch target buffer: direct mapped by the word address bits above
    // the byte offset, tagged by the next BP_BTB_TAG_BITS bits; an entry
    // holds a word target, a two-bit counter (taken when >= 2) and whether
    // it is a return (predicted from the RAS top). Trained from Q104H: a
    // taken transfer allocates or refreshes its entry (a new entry starts
    // weakly taken); a not-taken branch decrements its own entry; a
    // non-transfer that matches an entry (self-modified code) invalidates
    // it. No other event clears it (sfence.vma and satp keep it: a hint).
    //----------------------------------------------------------
    generate
    if (BTB_ENTRIES > 0) begin : g_btb
        localparam int BTB_INDEX_BITS = $clog2(BTB_ENTRIES);
        localparam int TAG_BITS = n2l_pkg::BP_BTB_TAG_BITS;
        logic [BTB_ENTRIES-1:0] btb_valid_q, btb_valid_d;
        logic [TAG_BITS-1:0] btb_tag [BTB_ENTRIES];
        logic [WORD_W-1:0]   btb_target [BTB_ENTRIES];
        logic [1:0]          btb_counter [BTB_ENTRIES];
        logic                btb_ret [BTB_ENTRIES];
        logic [WORD_W-1:0]   lookup_word;
        logic [BTB_INDEX_BITS-1:0] lookup_index, update_index;
        logic                lookup_hit, update_match;
        logic                alloc, counter_write;
        logic [1:0]          counter_value;

        // Lookup: the registered fetch PC (a parallel path to the I-TLB and
        // the retained-buffer compare; the result selects the next PC)
        assign lookup_word  = pc_Q100H[n2l_pkg::RV_ADDR_W-1:2];
        assign lookup_index = lookup_word[BTB_INDEX_BITS-1:0];
        assign lookup_hit = btb_valid_q[lookup_index] &&
            (btb_tag[lookup_index] == lookup_word[BTB_INDEX_BITS +: TAG_BITS]);
        assign btb_taken_Q100H = lookup_hit && btb_counter[lookup_index][1] &&
                                 (!btb_ret[lookup_index] || ras_valid);
        assign btb_target_Q100H = btb_ret[lookup_index] ? ras_top : btb_target[lookup_index];
        // The PC bits above the partial tag are not compared (an alias is a
        // mispredict, never a wrong retirement)
        if (BTB_INDEX_BITS + TAG_BITS < WORD_W) begin : g_untagged
            logic unused_untagged_pc;
            assign unused_untagged_pc = ^{lookup_word[WORD_W-1:BTB_INDEX_BITS+TAG_BITS],
                                          ctrl.bp_train.pc[WORD_W-1:BTB_INDEX_BITS+TAG_BITS]};
        end

        // Update from the Q104H training record
        assign update_index = ctrl.bp_train.pc[BTB_INDEX_BITS-1:0];
        assign update_match = btb_valid_q[update_index] &&
            (btb_tag[update_index] == ctrl.bp_train.pc[BTB_INDEX_BITS +: TAG_BITS]);
        assign alloc = ctrl.bp_train.valid && ctrl.bp_train.cti && ctrl.bp_train.taken;
        always_comb begin
            btb_valid_d = btb_valid_q;
            counter_write = 1'b0;
            counter_value = btb_counter[update_index];
            if (alloc) begin
                btb_valid_d[update_index] = 1'b1;
                counter_write = 1'b1;
                counter_value = !update_match ? 2'b10 :
                                (btb_counter[update_index] == 2'b11) ? 2'b11 : btb_counter[update_index] + 2'b01;
            end else if (ctrl.bp_train.valid && update_match) begin
                if (ctrl.bp_train.cti) begin
                    counter_write = 1'b1;
                    counter_value = (btb_counter[update_index] == 2'b00) ? 2'b00
                                                                          : btb_counter[update_index] - 2'b01;
                end else begin
                    btb_valid_d[update_index] = 1'b0;
                end
            end
        end
        logic [TAG_BITS-1:0] update_tag;
        assign update_tag = ctrl.bp_train.pc[BTB_INDEX_BITS +: TAG_BITS];
        `N2A_DFF_RST(btb_valid_q, btb_valid_d, clk, rst)
        `N2A_MEM_WRITE(btb_tag, clk, alloc, update_index, update_tag)
        `N2A_MEM_WRITE(btb_target, clk, alloc, update_index, ctrl.bp_train.target)
        `N2A_MEM_WRITE(btb_ret, clk, alloc, update_index, ctrl.bp_train.ret)
        `N2A_MEM_WRITE(btb_counter, clk, counter_write, update_index, counter_value)
    end else begin : g_no_btb
        assign btb_taken_Q100H = 1'b0;
        assign btb_target_Q100H = '0;
    end
    endgenerate

    //----------------------------------------------------------
    // Pipeline registers
    //----------------------------------------------------------

    `N2A_DFF_RST_VAL(pc_Q100H, next_pc_Q100H, clk, rst, RESET_PC)
    `N2A_DFF_RST(valid_Q100H, next_valid_Q100H, clk, rst)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR(fetch_pc_aligned, clk, rst, pc_Q100H[1:0] == 2'b00)
    // A decode-stage prediction never meets an older redirect, and only a
    // valid, unfaulted slot is predicted
    `N2A_ASSERT_ERROR_NEVER(fetch_predict_with_redirect, clk, rst,
                       predict_redirect_Q100H && (redirect_Q100H || debug_pc_rst))
    `N2A_ASSERT_ERROR(fetch_predict_slot_valid, clk, rst,
                 bp_pred_Q101H.taken |-> instruction_valid_Q101H)
    `N2A_ASSERT_PARAM(g_invalid_btb_entries, (BTB_ENTRIES == 0) || ((BTB_ENTRIES >= 2) &&
        ((BTB_ENTRIES & (BTB_ENTRIES - 1)) == 0)), "BTB_ENTRIES must be 0 or a power of two >= 2")
    `N2A_ASSERT_PARAM(g_invalid_ras_depth, (RAS_DEPTH == 0) || ((RAS_DEPTH >= 2) &&
        ((RAS_DEPTH & (RAS_DEPTH - 1)) == 0)), "RAS_DEPTH must be 0 or a power of two >= 2")
    `N2A_ASSERT_ERROR_KNOWN(fetch_instruction_valid_known, clk, rst, instruction_valid_Q101H)
    `N2A_ASSERT_ERROR_KNOWN(fetch_xlate_known, clk, rst, {fetch_xlate_Q100H.ready, fetch_xlate_Q100H.miss})
    // A fetch that control holds keeps its PC unless a redirect (or a debug
    // PC reset) moves it: the redirect of a draining execute slot is applied
    // while ready_Q100H is low
    `N2A_ASSERT_ERROR_STABLE_WHEN(fetch_pc_stable_when_held, clk, rst,
                             !ctrl.ready_Q100H && !fetch_redirect_Q100H, pc_Q100H)
    // A fetch whose translation is still being walked holds its PC and
    // gives decode a bubble; only a redirect may move the PC meanwhile
    `N2A_ASSERT_ERROR_STABLE_WHEN(fetch_pc_stable_while_walking, clk, rst,
                             !fetch_xlate_Q100H.ready && !fetch_redirect_Q100H, pc_Q100H)
    `N2A_ASSERT_ERROR_NEVER(fetch_valid_without_translation, clk, rst,
                       fetch_advance_Q100H && !fetch_xlate_Q100H.ready)
    // A fetch whose word is still being refilled holds its PC and gives
    // decode a bubble; only a redirect may move the PC meanwhile
    `N2A_ASSERT_ERROR_KNOWN(fetch_imem_ready_known, clk, rst, imem_ready_Q101H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(fetch_pc_stable_while_instruction_not_ready, clk, rst,
                             !fetch_word_ready_Q100H && !fetch_redirect_Q100H, pc_Q100H)
    `N2A_ASSERT_ERROR_NEVER(fetch_valid_without_instruction, clk, rst,
                       fetch_advance_Q100H && !fetch_word_ready_Q100H)
    // A faulting fetch never reaches I_MEM and reports exactly one cause
    `N2A_ASSERT_ERROR_NEVER(fetch_fault_reads_imem, clk, rst,
                       fetch_fault_Q100H && imem_rd_en_Q100H)
    `N2A_ASSERT_ERROR_NEVER(fetch_both_faults, clk, rst,
                       instruction_page_fault_Q101H && instruction_access_fault_Q101H)

endmodule
