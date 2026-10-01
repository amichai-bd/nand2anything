// Instruction fetch (Q100H stage)
//----------------------------------------------------------
// 1. Present the PC to the translation (rv_mmu) and the translated physical
//    word address to I_MEM (instruction memory); the PC stays virtual.
// 2. Calculate PC+4 and the next PC for sequential fetch or branch redirect;
//    hold the PC while the translation of this fetch is still being walked.
// 3. Present the fetched instruction, its (virtual) PC, and its fetch fault
//    (instruction page fault 12 or access fault 1) to decode (Q101H).
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_if #(
    // Platform reset vector: `RV_RESET_PC` on the legacy platform,
    // `N2L_RESET_PC` (the flat RAM base) on n2l_soc
    parameter logic [n2l_pkg::RV_ADDR_W-1:0] RESET_PC = n2l_pkg::RV_RESET_PC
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
    // The fetch word is present this cycle (the instruction cache, #50):
    // low while its line refills, which holds the PC like a fetch walk
    input  logic                 imem_ready_Q101H,
    // Translation of pc_Q100H (rv_mmu, #41): identity under Bare/M
    input  n2l_pkg::t_mmu_fetch           fetch_xlate_Q100H,

    output logic [n2l_pkg::RV_ADDR_W-1:0] imem_word_addr_Q100H,
    output logic                 imem_rd_en_Q100H,
    // A valid PC whose translation is known and does not fault, whether or
    // not control is ready: the instruction cache may refill for it (#50)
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
    output logic                 instruction_access_fault_Q101H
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
    assign fetch_advance_Q100H = valid_Q100H && ctrl.ready_Q100H && fetch_xlate_Q100H.ready &&
                                 fetch_word_ready_Q100H && !redirect_Q100H;
    assign fetch_redirect_Q100H = debug_pc_rst || redirect_Q100H;

    // Mux for the next PC: debug reset, redirect, advance, or hold
    assign next_pc_Q100H = debug_pc_rst        ? RESET_PC :
                           redirect_Q100H      ? redirect_target_Q100H :
                           fetch_advance_Q100H ? pc_plus4_Q100H :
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
    // window assertion on vm-fetch-basic, issue #51)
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

    //----------------------------------------------------------
    // Pipeline registers
    //----------------------------------------------------------

    `N2A_DFF_RST_VAL(pc_Q100H, next_pc_Q100H, clk, rst, RESET_PC)
    `N2A_DFF_RST(valid_Q100H, next_valid_Q100H, clk, rst)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR(fetch_pc_aligned, clk, rst, pc_Q100H[1:0] == 2'b00)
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
    // decode a bubble; only a redirect may move the PC meanwhile (#50)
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
