// Sv32 page-table walker behind an I-TLB and a D-TLB
//----------------------------------------------------------
// 1. Data side, Q103H: an ordinary load/store is looked up in the D-TLB
//    (u_rv_tlb_data) on its registered Q103H virtual address; the match,
//    the permission verdict of the cached PTE bits under the current
//    privilege state, and the physical address go to rv_ma, which issues the
//    access only on a permitted hit (VIPT: the cache set index is VA[11:4]).
//    A miss or fault there is replayed by rv_ctrl.
// 1b. Data side, held Q102H slot (an lr/sc/amo): the slot's virtual address
//    is captured once its operands are final; the next cycle looks it up in
//    the D-TLB from that register, walks on a miss, and the answer
//    (physical address, page or access fault) is registered and held until
//    the slot leaves Q102H.
// 1c. Data side, replayed miss: the walk for a load/store whose Q103H
//    lookup missed starts from rv_ctrl's replay record (its virtual address
//    and write flag) while the pipeline refetches the instruction; its end
//    (D-TLB filled, or the fault) is reported to rv_ctrl.
// 2. Fetch side: the Q100H PC is looked up in the I-TLB (u_rv_tlb_fetch)
//    every cycle; a hit answers the fetch address (or page fault 12 when the
//    entry's X/A/U bits deny the current privilege), a miss asks rv_ctrl for
//    the walker.
// 3. PTE1_READ / PTE1_CHECK / PTE1_EVAL / PTE0_CHECK / PTE0_EVAL: one walk
//    for either side, PTE loads on the Q103H bus request slot. A CHECK cycle
//    registers the PTE word the bus returns (Q105H); the EVAL cycle after it
//    decodes that register and, for a pointer, issues the next level's load
//    from it, so no PTE word reaches the next request, a fill or the outcome
//    combinationally. The platform check of a PTE address is the walker's own
//    (pte_access_fault_Q102H of check_addr, from registered state only). The
//    data slot has priority; the fetch is served only while rv_ctrl
//    guarantees no data access can reach the bus. The side that requested the
//    walk is captured for its whole duration.
// 4. A data walk ends straight into IDLE: its outcome (the translated
//    address, after filling the D-TLB, or its fault) becomes the held
//    slot's registered answer. A fetch walk fills the I-TLB (the held PC
//    hits it in the next cycle), or records the fault for that PC until the
//    fetch is consumed or the PC is redirected.
// 5. sfence.vma and a satp write drop a walk in flight (its context
//    predates the fence; the held request walks again) and invalidate both
//    TLBs selectively (MAS.md "TLB invalidation"): the request is registered
//    at their Q102H edge (tlb_inval_Q103H, so the forwarded rs1 feeds only
//    flops) and lands at the next edge; in that cycle both TLBs answer a
//    miss and no walk starts, so the refetched successor never hits an
//    entry the request drops. A PC redirect drops a fetch walk in flight
//    (its translation was speculative).
//----------------------------------------------------------
// Volume II, "Virtual Address Translation Process", steps 1-10, with the
// Svade behaviour of step 9 (a page fault for pte.A = 0 or a store to
// pte.D = 0, no hardware update): the pinned Spike is built without
// RISCV_ENABLE_DIRTY and does the same (riscv/mmu.cc walk). A fetch needs X
// (MXR does not apply) and, unlike a data access, never gets SUM
// ("Irrespective of SUM, the supervisor may not execute code on pages with
// U=1."); MPRV never steers it ("Instruction address-translation and
// protection are unaffected by the setting of MPRV.", both "Memory Privilege
// in mstatus Register"). The TLBs cache leaf PTEs, not permission verdicts:
// rv_pkg::sv32_leaf_permitted decides a hit exactly as it decides a walk.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_mmu
(
    output n2l_pkg::t_pmon_events pmon_events,
    input  logic                         clk,
    input  logic                         rst,
    // rv_ctrl: data slot present / walk request (levels while the slot is
    // held), its write flag, the slot's advance, the fetch walk grant, and
    // the invalidation of both TLBs with its form
    input  n2l_pkg::t_mmu_ctrl            mmu_ctrl,
    // Page number of the Q102H slot's forwarded rs1 (rv_exe), the address
    // of an sfence.vma rs1 != x0
    input  logic [n2l_pkg::SV32_VPN_W-1:0] inval_vpn_Q102H,
    input  logic                         mmu_data_req_valid_Q102H,
    input  logic                         mmu_fetch_req_valid_Q100H,
    input  logic                         mmu_pte_retry_Q102H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] vaddr_Q102H,     // effective address of the held data slot
    // The Q103H load/store: its registered virtual address, whether it
    // writes, and the cycle it issues on a translated D-TLB hit (PMON/DV
    // lookup count only)
    input  logic [n2l_pkg::RV_ADDR_W-1:0] vaddr_Q103H,
    input  logic                         write_Q103H,
    input  logic                         lookup_event_Q103H,
    // Walk request of a replayed D-TLB miss (rv_ctrl's record, registers)
    input  logic                         replay_walk_req,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] replay_walk_vaddr,
    input  logic                         replay_walk_write,
    // satp.PPN, SUM, MXR, effective privilege (data), fetch enable/user
    input  n2l_pkg::t_csr_mmu             csr_mmu_Q102H,
    // The platform's access check of mmu_Q102H.check_addr, on its own port
    // (never the load/store check port): a PTE outside the mapped windows,
    // or in the PS/2 window, is an access fault of the original access type
    input  logic                         pte_access_fault_Q102H,
    // Bus response to the PTE load issued one cycle earlier
    input  logic [n2l_pkg::RV_XLEN-1:0]   mem_rd_data_Q105H,
    // Fetch side: the Q100H PC, the cycle its fetch leaves Q100H, and the
    // cycle the PC is redirected instead (branch, trap, refetch, debug reset)
    input  logic [n2l_pkg::RV_ADDR_W-1:0] fetch_vaddr_Q100H,
    input  logic                         fetch_advance_Q100H,
    input  logic                         fetch_redirect_Q100H,

    output n2l_pkg::t_mmu_fetch           fetch_Q100H,
    output n2l_pkg::t_mmu_status          mmu_Q102H,
    // The D-TLB's answer for the Q103H access (combinational on its flops)
    output logic                         dtlb_match_Q103H,
    output logic                         dtlb_permitted_Q103H,
    output logic [n2l_pkg::RV_ADDR_W-1:0] dtlb_paddr_Q103H,
    // The replayed miss's walk ended: the D-TLB holds the translation, or
    // the walk found a page or access fault
    output logic                         replay_walk_end,
    output logic                         replay_walk_page_fault,
    output logic                         replay_walk_access_fault,
    // The held slot's answer is formed this cycle, and the physical address
    // the platform checks with it (the answer being formed, else the held
    // one), so the check is registered together with the answer
    output logic                         xs_answer,
    output logic [n2l_pkg::RV_ADDR_W-1:0] xs_check_addr,
    // PTE load for the Q103H request slot (a bubble while a data slot is
    // held; free by construction during a fetch walk)
    output n2l_pkg::t_core2mem_req        mmu_mem_req_Q103H,
    output logic                         mmu_mem_req_valid_Q103H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    localparam int VPN0_W = n2l_pkg::SV32_VPN0_MSB - n2l_pkg::SV32_VPN0_LSB + 1;

    n2l_pkg::t_mmu_state                  mmu_state_Q102H;
    n2l_pkg::t_mmu_state                  next_mmu_state_Q102H;
    logic                                fetch_request_Q102H;
    logic                                mmu_start_Q102H;
    logic                                pte1_read_Q102H;
    logic                                pte1_check_Q102H;
    logic                                pte0_check_Q102H;
    logic                                pte1_eval_Q102H;
    logic                                pte0_eval_Q102H;
    logic                                walk_ends_Q102H;
    logic                                fetch_walk_Q102H;
    logic                                fetch_kill_Q102H;
    logic                                walk_drop_Q102H;
    logic                                data_walk_ends_Q102H;
    logic                                fetch_walk_ends_Q102H;

    // Context captured when the walk is accepted
    logic                                captured_fetch_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        captured_vaddr_Q102H;
    logic                                captured_write_Q102H;
    logic [n2l_pkg::SV32_PTE_PPN_W-1:0]   captured_root_ppn_Q102H;
    logic                                captured_sum_Q102H;
    logic                                captured_mxr_Q102H;
    logic                                captured_user_Q102H;

    // PTE under evaluation (the Q105H word registered in its CHECK cycle)
    // and its decoded fields
    logic [n2l_pkg::RV_XLEN-1:0]          pte_Q106H;
    logic [n2l_pkg::SV32_PTE_PPN_W-1:0]   pte_ppn_Q106H;
    logic                                pte_v_Q106H;
    logic                                pte_r_Q106H;
    logic                                pte_w_Q106H;
    logic                                pte_x_Q106H;
    logic                                pte_u_Q106H;
    logic                                pte_a_Q106H;
    logic                                pte_d_Q106H;
    logic                                pte_invalid_Q106H;
    logic                                pte_leaf_Q106H;
    logic                                pte_pointer_Q106H;
    logic                                pte_pointer_reserved_Q106H;
    logic                                pte_unreachable_Q106H;
    logic                                leaf_permission_fault_Q106H;
    logic                                superpage_misaligned_Q106H;

    // PTE addresses and the translated address
    logic                                root_unreachable_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        pte1_addr_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        pte0_addr_Q106H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        superpage_paddr_Q106H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        page_paddr_Q106H;

    // Outcome of the cycle that ends the walk
    logic                                next_page_fault_Q102H;
    logic                                next_access_fault_Q102H;
    logic                                next_fault_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        next_paddr_Q102H;
    // Held-slot translation (registered answer for the Q102H slot)
    localparam logic [1:0] XS_IDLE   = 2'd0;
    localparam logic [1:0] XS_LOOKUP = 2'd1;
    localparam logic [1:0] XS_WALK   = 2'd2;
    localparam logic [1:0] XS_RESULT = 2'd3;
    logic [1:0]                          xs_state_Q102H;
    logic [1:0]                          next_xs_state_Q102H;
    logic                                xs_capture_Q102H;
    logic                                xs_lookup_Q102H;
    logic                                xs_bare_Q102H;
    logic                                xs_tlb_hit_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        xs_vaddr_Q102H;
    logic                                xs_write_Q102H;
    logic                                xs_answer_Q102H;
    logic                                next_xs_page_fault_Q102H;
    logic                                next_xs_access_fault_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        next_xs_paddr_Q102H;
    logic                                xs_page_fault_Q102H;
    logic                                xs_access_fault_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        xs_paddr_Q102H;

    logic                                pte1_issue_Q102H;
    logic                                pte0_issue_Q102H;
    logic [1:0]                          pte_retry_count_Q102H;
    logic                                issue_withdraw_Q102H;
    logic [1:0]                          next_pte_retry_count_Q102H;

    // The two translation caches: the I-TLB looked up by the Q100H PC, the
    // D-TLB by the Q102H data slot, each filled by the walk it requested
    logic [n2l_pkg::SV32_VPN_W-1:0]       itlb_lookup_vpn_Q100H;
    logic [n2l_pkg::SV32_VPN_W-1:0]       dtlb_lookup_vpn_Q102H;
    logic                                dtlb_lookup_write_Q102H;
    n2l_pkg::t_tlb_result                 itlb_Q100H;
    n2l_pkg::t_tlb_result                 dtlb_Q102H;
    n2l_pkg::t_tlb_entry                  fill_entry_Q102H;
    // Registered invalidation request (both TLBs) and its next state
    logic                                tlb_inval_valid_Q103H;
    logic [1:0]                          tlb_inval_form_Q103H;
    logic [1:0]                          next_tlb_inval_form_Q103H;
    logic [n2l_pkg::SV32_VPN_W-1:0]       tlb_inval_vpn_Q103H;
    n2l_pkg::t_tlb_inval                  tlb_inval_Q103H;
    logic                                itlb_fill_Q100H;
    logic                                dtlb_fill_Q102H;
    logic                                itlb_lookup_event_Q100H;
    logic                                dtlb_lookup_event_Q102H;
    logic                                fetch_retry_pending_Q100H;
    logic                                next_fetch_retry_pending_Q100H;
    logic                                itlb_permitted_Q100H;
    logic                                dtlb_permitted_Q102H;
    logic                                fetch_hit_Q100H;
    logic                                data_walk_start_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        itlb_paddr_Q100H;

    // The pending fetch fault
    logic                                fetch_fault_valid_Q100H;
    logic                                next_fetch_fault_valid_Q100H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        fetch_fault_vaddr_Q100H;
    logic                                fetch_fault_page_Q100H;
    logic                                fetch_fault_set_Q100H;
    logic                                fetch_fault_pending_Q100H;

    //----------------------------------------------------------
    // Sequencing
    //----------------------------------------------------------

    // A fetch walk starts only when the PC is not being redirected this
    // cycle; the held data slot walks once its captured address missed the
    // D-TLB (looked up from the register, or known from its Q103H replay)
    assign fetch_request_Q102H = mmu_fetch_req_valid_Q100H && !fetch_redirect_Q100H;
    logic replay_walk_start_Q102H;
    logic captured_replay_Q102H;
    assign replay_walk_start_Q102H = replay_walk_req && (xs_state_Q102H != XS_WALK);
    assign data_walk_start_Q102H = (mmu_data_req_valid_Q102H && (xs_state_Q102H == XS_WALK)) ||
                                   replay_walk_start_Q102H;
    // A walk never starts in an invalidation cycle (satp may change at its
    // edge) nor in the next one, while the registered request lands
    assign mmu_start_Q102H = (mmu_state_Q102H == n2l_pkg::MMU_IDLE) && !mmu_ctrl.inval_Q102H &&
                             !tlb_inval_Q103H.valid &&
                             (data_walk_start_Q102H || fetch_request_Q102H);
    assign pte1_read_Q102H  = mmu_state_Q102H == n2l_pkg::MMU_PTE1_READ;
    assign pte1_check_Q102H = mmu_state_Q102H == n2l_pkg::MMU_PTE1_CHECK;
    assign pte0_check_Q102H = mmu_state_Q102H == n2l_pkg::MMU_PTE0_CHECK;
    assign pte1_eval_Q102H  = mmu_state_Q102H == n2l_pkg::MMU_PTE1_EVAL;
    assign pte0_eval_Q102H  = mmu_state_Q102H == n2l_pkg::MMU_PTE0_EVAL;
    assign fetch_walk_Q102H = (mmu_state_Q102H != n2l_pkg::MMU_IDLE) && captured_fetch_Q102H;
    // A redirected PC drops the fetch walk in flight, and an invalidation drops any
    // walk in flight (its root and PTEs predate the fence: no fill, no
    // result): the PTE loads have no side effect and their responses are
    // ignored
    assign fetch_kill_Q102H = fetch_walk_Q102H && fetch_redirect_Q100H;
    // A PTE the data cache cannot answer next cycle drops the walk the same
    // way (mmu_pte_retry_Q102H): the held request walks again once
    // rv_ctrl sees the cache idle, and its PTE reads then hit
    assign walk_drop_Q102H  = fetch_kill_Q102H ||
                              ((mmu_state_Q102H != n2l_pkg::MMU_IDLE) &&
                               (mmu_ctrl.inval_Q102H || mmu_pte_retry_Q102H));
    // The PTE issue withdraws for an invalidation or a refused check (the cache would
    // not accept the read) but not for a redirect kill: a killed fetch walk
    // may still issue its PTE read this cycle (harmless, its response is
    // ignored, the bus slot is the walker's own), so the bus request never
    // depends on the redirect and the request record stays out of the
    // interrupt loop (Verilator UNOPTFLAT)
    assign issue_withdraw_Q102H = (mmu_state_Q102H != n2l_pkg::MMU_IDLE) &&
                                  (mmu_ctrl.inval_Q102H || mmu_pte_retry_Q102H);
    // Next state: every fault and every leaf ends the walk; only a valid,
    // reachable pointer PTE goes one level down. Every walk ends straight
    // into IDLE (a fetch walk's result is consumed by the fill or the fault
    // record, a data walk's by the held-slot answer); a dropped walk returns
    // to IDLE at once
    always_comb begin
        unique case (mmu_state_Q102H)
            n2l_pkg::MMU_IDLE:       next_mmu_state_Q102H = mmu_start_Q102H ? n2l_pkg::MMU_PTE1_READ
                                                                           : n2l_pkg::MMU_IDLE;
            n2l_pkg::MMU_PTE1_READ:  next_mmu_state_Q102H = walk_drop_Q102H ? n2l_pkg::MMU_IDLE :
                                                           pte1_issue_Q102H ? n2l_pkg::MMU_PTE1_WAIT :
                                                                              n2l_pkg::MMU_IDLE;
            n2l_pkg::MMU_PTE1_WAIT: next_mmu_state_Q102H = walk_drop_Q102H ? n2l_pkg::MMU_IDLE : n2l_pkg::MMU_PTE1_CHECK;
            n2l_pkg::MMU_PTE0_WAIT: next_mmu_state_Q102H = walk_drop_Q102H ? n2l_pkg::MMU_IDLE : n2l_pkg::MMU_PTE0_CHECK;
            // CHECK registers the returned PTE (a PTE the data cache missed
            // drops the walk here); EVAL decodes the register
            n2l_pkg::MMU_PTE1_CHECK: next_mmu_state_Q102H = walk_drop_Q102H ? n2l_pkg::MMU_IDLE : n2l_pkg::MMU_PTE1_EVAL;
            n2l_pkg::MMU_PTE0_CHECK: next_mmu_state_Q102H = walk_drop_Q102H ? n2l_pkg::MMU_IDLE : n2l_pkg::MMU_PTE0_EVAL;
            n2l_pkg::MMU_PTE1_EVAL:  next_mmu_state_Q102H = walk_drop_Q102H ? n2l_pkg::MMU_IDLE :
                                                           pte0_issue_Q102H ? n2l_pkg::MMU_PTE0_WAIT :
                                                                              n2l_pkg::MMU_IDLE;
            n2l_pkg::MMU_PTE0_EVAL:  next_mmu_state_Q102H = n2l_pkg::MMU_IDLE;
            default:                next_mmu_state_Q102H = n2l_pkg::MMU_IDLE;
        endcase
    end

    // The cycle a walk reaches its outcome (a dropped walk has none)
    assign walk_ends_Q102H = !walk_drop_Q102H &&
                             ((pte1_read_Q102H && !pte1_issue_Q102H) ||
                              (pte1_eval_Q102H && !pte0_issue_Q102H) ||
                              pte0_eval_Q102H);
    assign data_walk_ends_Q102H  = walk_ends_Q102H && !captured_fetch_Q102H;
    assign fetch_walk_ends_Q102H = walk_ends_Q102H && captured_fetch_Q102H;

    //----------------------------------------------------------
    // Context capture
    //----------------------------------------------------------

    // Captured at acceptance: the data slot is held, so satp/mstatus cannot
    // change under its walk; the fetch context is the current privilege (MPRV
    // never applies to a fetch). The data slot wins when both request; its
    // address and write flag come from the held-slot capture registers
    logic next_captured_fetch_Q102H;
    assign next_captured_fetch_Q102H = !data_walk_start_Q102H;
    `N2A_DFF_RST_EN(captured_fetch_Q102H, next_captured_fetch_Q102H, clk, mmu_start_Q102H, rst, 1'b0)
    logic [n2l_pkg::RV_ADDR_W-1:0] next_captured_vaddr_Q102H;
    assign next_captured_vaddr_Q102H = replay_walk_start_Q102H ? replay_walk_vaddr :
                                       data_walk_start_Q102H   ? xs_vaddr_Q102H : fetch_vaddr_Q100H;
    `N2A_DFF_RST_EN(captured_replay_Q102H, replay_walk_start_Q102H, clk, mmu_start_Q102H, rst, 1'b0)
    `N2A_DFF_RST_EN(captured_vaddr_Q102H,
                next_captured_vaddr_Q102H,
                clk, mmu_start_Q102H, rst, '0)
    logic next_captured_write_Q102H;
    assign next_captured_write_Q102H = replay_walk_start_Q102H ? replay_walk_write :
                                       (data_walk_start_Q102H && xs_write_Q102H);
    `N2A_DFF_RST_EN(captured_write_Q102H, next_captured_write_Q102H,
                clk, mmu_start_Q102H, rst, 1'b0)
    logic [n2l_pkg::SV32_PTE_PPN_W-1:0] next_captured_root_ppn_Q102H;
    assign next_captured_root_ppn_Q102H = csr_mmu_Q102H.ppn;
    `N2A_DFF_RST_EN(captured_root_ppn_Q102H, next_captured_root_ppn_Q102H, clk, mmu_start_Q102H, rst, '0)
    logic next_captured_sum_Q102H;
    assign next_captured_sum_Q102H = csr_mmu_Q102H.sum;
    `N2A_DFF_RST_EN(captured_sum_Q102H, next_captured_sum_Q102H, clk, mmu_start_Q102H, rst, 1'b0)
    logic next_captured_mxr_Q102H;
    assign next_captured_mxr_Q102H = csr_mmu_Q102H.mxr;
    `N2A_DFF_RST_EN(captured_mxr_Q102H, next_captured_mxr_Q102H, clk, mmu_start_Q102H, rst, 1'b0)
    logic next_captured_user_Q102H;
    assign next_captured_user_Q102H = data_walk_start_Q102H ? (csr_mmu_Q102H.eff_priv == n2l_pkg::PRIV_USER)
                                      : csr_mmu_Q102H.fetch_user;
    `N2A_DFF_RST_EN(captured_user_Q102H,
                next_captured_user_Q102H,
                clk, mmu_start_Q102H, rst, 1'b0)

    //----------------------------------------------------------
    // PTE decode ("Sv32 page table entry")
    //----------------------------------------------------------

    // The returned PTE is registered in its CHECK cycle and decoded in the
    // EVAL cycle that follows (the register holds outside those cycles)
    `N2A_DFF_RST_EN(pte_Q106H, mem_rd_data_Q105H, clk, pte1_check_Q102H || pte0_check_Q102H, rst, '0)
    assign pte_ppn_Q106H = pte_Q106H[n2l_pkg::SV32_PTE_PPN_MSB:n2l_pkg::SV32_PTE_PPN_LSB];
    assign pte_v_Q106H   = pte_Q106H[n2l_pkg::SV32_PTE_V_BIT];
    assign pte_r_Q106H   = pte_Q106H[n2l_pkg::SV32_PTE_R_BIT];
    assign pte_w_Q106H   = pte_Q106H[n2l_pkg::SV32_PTE_W_BIT];
    assign pte_x_Q106H   = pte_Q106H[n2l_pkg::SV32_PTE_X_BIT];
    assign pte_u_Q106H   = pte_Q106H[n2l_pkg::SV32_PTE_U_BIT];
    assign pte_a_Q106H   = pte_Q106H[n2l_pkg::SV32_PTE_A_BIT];
    assign pte_d_Q106H   = pte_Q106H[n2l_pkg::SV32_PTE_D_BIT];

    // Step 3: V = 0, or the reserved W-without-R encoding
    assign pte_invalid_Q106H = !pte_v_Q106H || (!pte_r_Q106H && pte_w_Q106H);
    // Step 4: a leaf has R or X set, anything else points to the next level
    assign pte_leaf_Q106H    = pte_r_Q106H || pte_x_Q106H;
    assign pte_pointer_Q106H = !pte_invalid_Q106H && !pte_leaf_Q106H;
    // D, A, and U are reserved in a non-leaf PTE (step 3: "any bits or
    // encodings that are reserved for future standard use")
    assign pte_pointer_reserved_Q106H = pte_pointer_Q106H &&
                                        (pte_d_Q106H || pte_a_Q106H || pte_u_Q106H);
    // A PPN above the 32-bit bus can never be accessed (physical-memory
    // attribute violation, "access fault")
    assign pte_unreachable_Q106H =
        pte_ppn_Q106H[n2l_pkg::SV32_PTE_PPN_W-1:n2l_pkg::SV32_PPN_UNREACHABLE_LSB] != '0;

    // Steps 6, 8, and 9 (step 7, shadow stacks, does not exist without
    // Zicfiss): the shared leaf check of rv_pkg, so a TLB hit is permitted
    // exactly when this walk would permit it
    assign leaf_permission_fault_Q106H =
        !n2l_pkg::sv32_leaf_permitted(pte_Q106H[7:0], captured_fetch_Q102H, captured_write_Q102H,
                                     captured_user_Q102H, captured_sum_Q102H, captured_mxr_Q102H);
    // Step 5: a level-1 leaf (4 MiB megapage) must have PPN[0] = 0
    assign superpage_misaligned_Q106H = pte_ppn_Q106H[VPN0_W-1:0] != '0;

    //----------------------------------------------------------
    // Addresses
    //----------------------------------------------------------

    // Level-1 PTE: satp.PPN * 4096 + VPN[1] * 4; level-0 PTE: pte.PPN * 4096 +
    // VPN[0] * 4 (step 2 with PTESIZE = 4). The concatenations are those sums
    // because the page base is 4 KiB aligned
    assign root_unreachable_Q102H =
        captured_root_ppn_Q102H[n2l_pkg::SV32_PTE_PPN_W-1:n2l_pkg::SV32_PPN_UNREACHABLE_LSB] != '0;
    assign pte1_addr_Q102H = {captured_root_ppn_Q102H[n2l_pkg::SV32_PPN_UNREACHABLE_LSB-1:0],
                              captured_vaddr_Q102H[n2l_pkg::SV32_VPN1_MSB:n2l_pkg::SV32_VPN1_LSB],
                              2'b00};
    assign pte0_addr_Q106H = {pte_ppn_Q106H[n2l_pkg::SV32_PPN_UNREACHABLE_LSB-1:0],
                              captured_vaddr_Q102H[n2l_pkg::SV32_VPN0_MSB:n2l_pkg::SV32_VPN0_LSB],
                              2'b00};
    // Step 10: pa.pgoff = va.pgoff; a megapage also takes VPN[0] from the va
    assign superpage_paddr_Q106H =
        {pte_ppn_Q106H[n2l_pkg::SV32_PPN_UNREACHABLE_LSB-1:VPN0_W],
         captured_vaddr_Q102H[n2l_pkg::SV32_VPN0_MSB:0]};
    assign page_paddr_Q106H =
        {pte_ppn_Q106H[n2l_pkg::SV32_PPN_UNREACHABLE_LSB-1:0],
         captured_vaddr_Q102H[n2l_pkg::SV32_PAGE_SHIFT-1:0]};

    //----------------------------------------------------------
    // Walk outcome
    //----------------------------------------------------------

    // A PTE is loaded only when its address passed the platform check
    assign pte1_issue_Q102H = pte1_read_Q102H && !issue_withdraw_Q102H && !root_unreachable_Q102H &&
                              !pte_access_fault_Q102H;
    assign pte0_issue_Q102H = pte1_eval_Q102H && !issue_withdraw_Q102H && pte_pointer_Q106H &&
                              !pte_pointer_reserved_Q106H && !pte_unreachable_Q106H &&
                              !pte_access_fault_Q102H;

    // Mux for the outcome of the cycle the walk ends: page-fault conditions
    // (steps 3, 5, 6, 8, 9 and a pointer at level 0) outrank the physical
    // reachability of the frame, which is only checked once the PTE is legal
    always_comb begin
        next_page_fault_Q102H   = 1'b0;
        next_access_fault_Q102H = 1'b0;
        next_paddr_Q102H        = page_paddr_Q106H;
        unique case (mmu_state_Q102H)
            n2l_pkg::MMU_PTE1_READ: begin
                // The only exit here is a root PTE address that cannot be read
                next_access_fault_Q102H = 1'b1;
            end
            n2l_pkg::MMU_PTE1_EVAL: begin
                next_paddr_Q102H = superpage_paddr_Q106H;
                if (pte_invalid_Q106H || pte_pointer_reserved_Q106H)
                    next_page_fault_Q102H = 1'b1;
                else if (pte_leaf_Q106H)
                    if (superpage_misaligned_Q106H || leaf_permission_fault_Q106H)
                        next_page_fault_Q102H = 1'b1;
                    else
                        next_access_fault_Q102H = pte_unreachable_Q106H;
                else
                    // A pointer whose level-0 PTE cannot be read
                    next_access_fault_Q102H = 1'b1;
            end
            n2l_pkg::MMU_PTE0_EVAL: begin
                if (pte_invalid_Q106H || !pte_leaf_Q106H || leaf_permission_fault_Q106H)
                    next_page_fault_Q102H = 1'b1;
                else
                    next_access_fault_Q102H = pte_unreachable_Q106H;
            end
            default: begin end
        endcase
    end
    assign next_fault_Q102H = next_page_fault_Q102H || next_access_fault_Q102H;

    //----------------------------------------------------------
    // Held-slot translation (Q102H lr/sc/amo, or a replayed miss)
    //----------------------------------------------------------

    // Capture: the slot's operands are final (no hold, no replay) and no
    // answer is pending. Under Bare/M the captured address is the answer.
    // LOOKUP looks the captured address up in the D-TLB from the register;
    // a miss (or a replay that already knows it misses) walks; the walk's
    // end or the hit is the registered answer, held until the slot leaves
    // or is killed (the slot leaving drops every state; a data walk is
    // never in flight then, asserted below)
    assign xs_capture_Q102H = mmu_ctrl.data_slot_Q102H && (xs_state_Q102H == XS_IDLE) &&
                              !mmu_ctrl.hold_Q102H;
    assign xs_lookup_Q102H  = (xs_state_Q102H == XS_LOOKUP) && !mmu_ctrl.hold_Q102H;
    // LOOKUP answers from the captured address register only: under Bare/M
    // the identity, else the D-TLB hit. Capture never answers, so the
    // platform check of an atomic always reads a registered address, in a
    // cycle when Q103H holds no access (an older access in Q103H at capture
    // has moved on), and the shared check port belongs to the atomic
    assign xs_bare_Q102H    = xs_lookup_Q102H && !csr_mmu_Q102H.enable;
    assign xs_tlb_hit_Q102H = xs_lookup_Q102H && csr_mmu_Q102H.enable && dtlb_Q102H.match;
    always_comb begin
        next_xs_state_Q102H = xs_state_Q102H;
        if (!mmu_ctrl.data_slot_Q102H) begin
            next_xs_state_Q102H = XS_IDLE;
        end else begin
            unique case (xs_state_Q102H)
                XS_IDLE:   if (xs_capture_Q102H)
                               next_xs_state_Q102H = XS_LOOKUP;
                XS_LOOKUP: if (xs_lookup_Q102H)
                               next_xs_state_Q102H = (xs_bare_Q102H || xs_tlb_hit_Q102H) ? XS_RESULT : XS_WALK;
                XS_WALK:   if (data_walk_ends_Q102H && !captured_replay_Q102H)
                               next_xs_state_Q102H = XS_RESULT;
                XS_RESULT: if (mmu_ctrl.advance_Q102H)
                               next_xs_state_Q102H = XS_IDLE;
                default:   next_xs_state_Q102H = XS_IDLE;
            endcase
        end
    end
    `N2A_DFF_RST_VAL(xs_state_Q102H, next_xs_state_Q102H, clk, rst, XS_IDLE)
    `N2A_DFF_RST_EN(xs_vaddr_Q102H, vaddr_Q102H, clk, xs_capture_Q102H, rst, '0)
    `N2A_DFF_RST_EN(xs_write_Q102H, mmu_ctrl.data_write_Q102H, clk, xs_capture_Q102H, rst, 1'b0)

    // Mux for the registered answer: the untranslated captured address
    // (LOOKUP under Bare/M), the permitted or denied D-TLB hit (LOOKUP), or
    // the outcome of the data walk
    assign xs_answer_Q102H = xs_bare_Q102H || xs_tlb_hit_Q102H ||
                             (data_walk_ends_Q102H && !captured_replay_Q102H);
    always_comb begin
        next_xs_page_fault_Q102H   = 1'b0;
        next_xs_access_fault_Q102H = 1'b0;
        next_xs_paddr_Q102H        = xs_vaddr_Q102H;
        if (xs_tlb_hit_Q102H) begin
            next_xs_page_fault_Q102H = !dtlb_permitted_Q102H;
            next_xs_paddr_Q102H      = {dtlb_Q102H.ppn, xs_vaddr_Q102H[n2l_pkg::SV32_PAGE_SHIFT-1:0]};
        end else if (data_walk_ends_Q102H && !captured_replay_Q102H) begin
            next_xs_page_fault_Q102H   = next_page_fault_Q102H;
            next_xs_access_fault_Q102H = next_access_fault_Q102H;
            next_xs_paddr_Q102H        = next_paddr_Q102H;
        end
    end
    `N2A_DFF_RST_EN(xs_page_fault_Q102H, next_xs_page_fault_Q102H, clk, xs_answer_Q102H, rst, 1'b0)
    `N2A_DFF_RST_EN(xs_access_fault_Q102H, next_xs_access_fault_Q102H, clk, xs_answer_Q102H, rst, 1'b0)
    `N2A_DFF_RST_EN(xs_paddr_Q102H, next_xs_paddr_Q102H, clk, xs_answer_Q102H, rst, '0)

    //----------------------------------------------------------
    // Translation caches (I-TLB and D-TLB)
    //----------------------------------------------------------

    // Fill: the walk that found a leaf fills the TLB of the side it served
    // with the PTE's page numbers, level, and flag byte, so the permission
    // check is redone against the current state on every hit. A faulting
    // walk never fills, so a matching entry is always a translation a walk
    // would produce again ("Supervisor Memory-Management Fence Instruction":
    // the caches hold only translations software must fence before
    // changing); an invalidation in any walk cycle drops the walk, so no
    // fill lands from a walk that read a PTE before the fence
    assign fill_entry_Q102H.vpn       = captured_vaddr_Q102H[n2l_pkg::RV_ADDR_W-1:n2l_pkg::SV32_PAGE_SHIFT];
    assign fill_entry_Q102H.ppn       = pte_ppn_Q106H[n2l_pkg::SV32_PPN_UNREACHABLE_LSB-1:0];
    assign fill_entry_Q102H.megapage  = pte1_eval_Q102H;
    assign fill_entry_Q102H.pte_flags = pte_Q106H[7:0];
    assign itlb_fill_Q100H = fetch_walk_ends_Q102H && !next_fault_Q102H;
    assign dtlb_fill_Q102H = data_walk_ends_Q102H && !next_fault_Q102H;

    // Counted lookups (DV): every lookup attempt counts once. The
    // acceptance of a walk is the miss of its side; the access that leaves
    // answered by a TLB entry it did not just fill is a hit (a permitted or
    // a denied one). The retry of a miss is not a hit: for the data slot it
    // is the DONE cycle, for the fetch the first fetch consumed after its
    // fill (pending from the fill until that fetch advances or the PC is
    // redirected). Attempts, not retired accesses: a data slot that hit and
    // is then interrupted looks up again after mret and counts again
    assign next_fetch_retry_pending_Q100H =
        itlb_fill_Q100H ? 1'b1 :
        (fetch_advance_Q100H || fetch_redirect_Q100H) ? 1'b0 : fetch_retry_pending_Q100H;
    `N2A_DFF_RST(fetch_retry_pending_Q100H, next_fetch_retry_pending_Q100H, clk, rst)
    assign itlb_lookup_event_Q100H = (fetch_advance_Q100H && fetch_hit_Q100H && !fetch_retry_pending_Q100H) ||
                                     (mmu_start_Q102H && !data_walk_start_Q102H);
    assign dtlb_lookup_event_Q102H = xs_tlb_hit_Q102H || lookup_event_Q103H ||
                                     (mmu_start_Q102H && data_walk_start_Q102H);

    assign itlb_lookup_vpn_Q100H = fetch_vaddr_Q100H[n2l_pkg::RV_ADDR_W-1:n2l_pkg::SV32_PAGE_SHIFT];
    // One D-TLB lookup port: the held slot's captured address in its LOOKUP
    // cycle (Q103H is a bubble behind a held slot), else the Q103H access
    assign dtlb_lookup_vpn_Q102H = (xs_state_Q102H == XS_LOOKUP)
        ? xs_vaddr_Q102H[n2l_pkg::RV_ADDR_W-1:n2l_pkg::SV32_PAGE_SHIFT]
        : vaddr_Q103H[n2l_pkg::RV_ADDR_W-1:n2l_pkg::SV32_PAGE_SHIFT];
    assign dtlb_lookup_write_Q102H = (xs_state_Q102H == XS_LOOKUP) ? xs_write_Q102H : write_Q103H;

    // Invalidation request, registered at the sfence.vma / satp write edge
    // and applied by both TLBs at the next one (MAS.md "TLB invalidation"):
    // only `valid` resets; the form and the page number are plain flops, so
    // the forwarded rs1 feeds flops only
    assign next_tlb_inval_form_Q103H = {mmu_ctrl.inval_by_addr_Q102H, mmu_ctrl.inval_nonglobal_Q102H};
    `N2A_DFF_RST(tlb_inval_valid_Q103H, mmu_ctrl.inval_Q102H, clk, rst)
    `N2A_DFF(tlb_inval_form_Q103H, next_tlb_inval_form_Q103H, clk)
    `N2A_DFF(tlb_inval_vpn_Q103H, inval_vpn_Q102H, clk)
    assign tlb_inval_Q103H.valid          = tlb_inval_valid_Q103H;
    assign tlb_inval_Q103H.by_addr        = tlb_inval_form_Q103H[1];
    assign tlb_inval_Q103H.nonglobal_only = tlb_inval_form_Q103H[0];
    assign tlb_inval_Q103H.vpn            = tlb_inval_vpn_Q103H;

    n2l_tlb #(
        .ENTRIES (n2l_pkg::TLB_ENTRIES)
    ) u_rv_tlb_fetch (
        .clk          (clk),
        .rst          (rst),
        .inval        (tlb_inval_Q103H),
        .lookup_vpn   (itlb_lookup_vpn_Q100H),
        .lookup_event (itlb_lookup_event_Q100H),
        .fill_valid   (itlb_fill_Q100H),
        .fill_entry   (fill_entry_Q102H),
        .result       (itlb_Q100H)
    );

    n2l_tlb #(
        .ENTRIES (n2l_pkg::TLB_ENTRIES)
    ) u_rv_tlb_data (
        .clk          (clk),
        .rst          (rst),
        .inval        (tlb_inval_Q103H),
        .lookup_vpn   (dtlb_lookup_vpn_Q102H),
        .lookup_event (dtlb_lookup_event_Q102H),
        .fill_valid   (dtlb_fill_Q102H),
        .fill_entry   (fill_entry_Q102H),
        .result       (dtlb_Q102H)
    );

    // Fetch hit: a matching entry under translation; X, A, and the U bit
    // against the current privilege decide between the fetch address and
    // page fault 12 (SUM, MXR, MPRV never apply to a fetch)
    assign fetch_hit_Q100H      = csr_mmu_Q102H.fetch_enable && itlb_Q100H.match;
    assign itlb_permitted_Q100H = n2l_pkg::sv32_leaf_permitted(itlb_Q100H.pte_flags, 1'b1, 1'b0,
                                                              csr_mmu_Q102H.fetch_user, 1'b0, 1'b0);
    assign itlb_paddr_Q100H     = {itlb_Q100H.ppn, fetch_vaddr_Q100H[n2l_pkg::SV32_PAGE_SHIFT-1:0]};

    // Data permission: R/W/X with MXR, U with SUM against the effective
    // privilege, A, and D for a write decide between the physical address
    // and the page fault (13/15) of the looked-up access, without a walk.
    // The privilege state is current: no instruction younger than the
    // looked-up access has changed it (rv_ctrl holds CSR, xRET and fence
    // instructions while a Q103H access is unverified)
    assign dtlb_permitted_Q102H = n2l_pkg::sv32_leaf_permitted(dtlb_Q102H.pte_flags, 1'b0,
                                                              dtlb_lookup_write_Q102H,
                                                              csr_mmu_Q102H.eff_priv == n2l_pkg::PRIV_USER,
                                                              csr_mmu_Q102H.sum, csr_mmu_Q102H.mxr);
    assign dtlb_match_Q103H     = dtlb_Q102H.match;
    assign dtlb_permitted_Q103H = dtlb_permitted_Q102H;
    assign dtlb_paddr_Q103H     = {dtlb_Q102H.ppn, vaddr_Q103H[n2l_pkg::SV32_PAGE_SHIFT-1:0]};

    // Pending fetch fault: recorded with the PC the walk faulted for, presented
    // while that PC is still the fetch, cleared when the faulting fetch enters
    // the pipeline (it retires as the trap), when the PC is redirected, or by
    // an invalidation (the handler that repaired the PTE fenced)
    assign fetch_fault_set_Q100H = fetch_walk_ends_Q102H && next_fault_Q102H;
    assign next_fetch_fault_valid_Q100H =
        fetch_fault_set_Q100H ? 1'b1 :
        (fetch_advance_Q100H || fetch_redirect_Q100H || mmu_ctrl.inval_Q102H) ? 1'b0 :
                                                                                fetch_fault_valid_Q100H;
    `N2A_DFF_RST(fetch_fault_valid_Q100H, next_fetch_fault_valid_Q100H, clk, rst)
    `N2A_DFF_RST_EN(fetch_fault_vaddr_Q100H, captured_vaddr_Q102H, clk, fetch_fault_set_Q100H, rst, '0)
    `N2A_DFF_RST_EN(fetch_fault_page_Q100H, next_page_fault_Q102H, clk, fetch_fault_set_Q100H, rst, 1'b0)
    assign fetch_fault_pending_Q100H = fetch_fault_valid_Q100H &&
                                       (fetch_fault_vaddr_Q100H == fetch_vaddr_Q100H);

    // Fetch answer for rv_if: bypassed in M and Bare, the recorded fault, the
    // I-TLB entry (its translation or its denial), or a miss that needs the
    // walker
    assign fetch_Q100H.paddr = csr_mmu_Q102H.fetch_enable ? itlb_paddr_Q100H : fetch_vaddr_Q100H;
    assign fetch_Q100H.page_fault   = csr_mmu_Q102H.fetch_enable &&
                                      (fetch_fault_pending_Q100H ? fetch_fault_page_Q100H
                                                                 : (itlb_Q100H.match && !itlb_permitted_Q100H));
    assign fetch_Q100H.access_fault = csr_mmu_Q102H.fetch_enable && fetch_fault_pending_Q100H &&
                                      !fetch_fault_page_Q100H;
    assign fetch_Q100H.ready = !csr_mmu_Q102H.fetch_enable || fetch_hit_Q100H ||
                               fetch_fault_pending_Q100H;
    assign fetch_Q100H.miss  = csr_mmu_Q102H.fetch_enable && !fetch_hit_Q100H &&
                               !fetch_fault_pending_Q100H;

    //----------------------------------------------------------
    // Bus request and platform check
    //----------------------------------------------------------

    // The PTE address is checked in the cycle it would be issued, so an
    // unmapped PTE never reaches the bus (n2l_bus_core_request_is_mapped);
    // both addresses are registered state (captured root/VA, registered PTE)
    assign mmu_Q102H.check_valid = pte1_read_Q102H || (pte1_eval_Q102H && pte_pointer_Q106H);
    assign mmu_Q102H.check_addr  = pte1_read_Q102H ? pte1_addr_Q102H : pte0_addr_Q106H;

    // One word load per level
    assign mmu_mem_req_valid_Q103H     = pte1_issue_Q102H || pte0_issue_Q102H;
    assign mmu_mem_req_Q103H.cmd       = mmu_mem_req_valid_Q103H ? n2l_pkg::MEM_CMD_READ
                                                                 : n2l_pkg::MEM_CMD_NONE;
    assign mmu_mem_req_Q103H.address   = mmu_Q102H.check_addr;
    assign mmu_mem_req_Q103H.wr_data   = '0;
    assign mmu_mem_req_Q103H.byte_en   = n2l_pkg::MEM_BYTE_EN_WORD;
    assign mmu_mem_req_Q103H.is_signed = 1'b0;

    //----------------------------------------------------------
    // Status
    //----------------------------------------------------------

    // Platform check of the held slot's physical address, registered with
    // its answer by rv_ctrl: in the answering cycle for a D-TLB hit (or the
    // untranslated capture), one cycle after the walk's end otherwise (the
    // answer is not ready meanwhile); the checked address never depends on
    // the walker's own PTE check
    logic xs_check_pending_Q102H;
    logic next_xs_check_pending_Q102H;
    assign next_xs_check_pending_Q102H = mmu_ctrl.data_slot_Q102H &&
        ((data_walk_ends_Q102H && !captured_replay_Q102H && (xs_state_Q102H == XS_WALK)) ||
         (xs_check_pending_Q102H && mmu_ctrl.hold_Q102H));
    `N2A_DFF_RST(xs_check_pending_Q102H, next_xs_check_pending_Q102H, clk, rst)
    assign xs_answer     = xs_bare_Q102H || xs_tlb_hit_Q102H ||
                           (xs_check_pending_Q102H && !mmu_ctrl.hold_Q102H);
    // The atomic's platform check address: registered state only (the
    // captured address, its D-TLB translation, or the walked answer)
    assign xs_check_addr = xs_tlb_hit_Q102H ? {dtlb_Q102H.ppn, xs_vaddr_Q102H[n2l_pkg::SV32_PAGE_SHIFT-1:0]} :
                           xs_bare_Q102H    ? xs_vaddr_Q102H : xs_paddr_Q102H;

    // The replayed miss's walk outcome
    assign replay_walk_end          = data_walk_ends_Q102H && captured_replay_Q102H;
    assign replay_walk_page_fault   = next_page_fault_Q102H;
    assign replay_walk_access_fault = next_access_fault_Q102H;

    // The held slot's registered answer
    assign mmu_Q102H.busy         = mmu_state_Q102H != n2l_pkg::MMU_IDLE;
    assign mmu_Q102H.fetch_walk   = fetch_walk_Q102H;
    assign mmu_Q102H.result_valid = (xs_state_Q102H == XS_RESULT) && !xs_check_pending_Q102H;
    assign mmu_Q102H.page_fault   = xs_page_fault_Q102H;
    assign mmu_Q102H.access_fault = xs_access_fault_Q102H;
    assign mmu_Q102H.paddr        = xs_paddr_Q102H;

    //----------------------------------------------------------
    // Sequential state
    //----------------------------------------------------------

    `N2A_DFF_RST_VAL(mmu_state_Q102H, next_mmu_state_Q102H, clk, rst, n2l_pkg::MMU_IDLE)

    // PTE retries of the request being served (DV bookkeeping for the
    // bound assertions): counted per retry, cleared when a walk ends or is
    // dropped for any other reason
    assign next_pte_retry_count_Q102H =
        (walk_ends_Q102H || fetch_kill_Q102H || ((mmu_state_Q102H != n2l_pkg::MMU_IDLE) && mmu_ctrl.inval_Q102H))
            ? 2'd0 :
        (mmu_pte_retry_Q102H && mmu_Q102H.busy && (pte_retry_count_Q102H != 2'd3))
            ? pte_retry_count_Q102H + 2'd1 : pte_retry_count_Q102H;
    `N2A_DFF_RST(pte_retry_count_Q102H, next_pte_retry_count_Q102H, clk, rst)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(mmu_state_known, clk, rst, mmu_state_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(mmu_ctrl_known, clk, rst, mmu_ctrl)
    `N2A_ASSERT_ERROR_KNOWN(mmu_fetch_ready_known, clk, rst, {fetch_Q100H.ready, fetch_Q100H.miss})
    `N2A_ASSERT_ERROR(mmu_mem_req_known_when_valid, clk, rst,
                 mmu_mem_req_valid_Q103H |-> !$isunknown(mmu_mem_req_Q103H))
    `N2A_ASSERT_ERROR(mmu_result_known_when_valid, clk, rst,
                 mmu_Q102H.result_valid |->
                     !$isunknown({mmu_Q102H.page_fault, mmu_Q102H.access_fault, mmu_Q102H.paddr}))
    `N2A_ASSERT_ERROR(mmu_check_addr_known_when_valid, clk, rst,
                 mmu_Q102H.check_valid |-> !$isunknown(mmu_Q102H.check_addr))
    `N2A_ASSERT_ERROR(mmu_fetch_paddr_known_when_ready, clk, rst,
                 fetch_Q100H.ready |->
                     !$isunknown({fetch_Q100H.paddr, fetch_Q100H.page_fault, fetch_Q100H.access_fault}))

    // Protocol: a PTE is loaded only through the platform check, from the
    // checked address, and only while a walk runs.
    `N2A_ASSERT_ERROR(mmu_read_follows_check, clk, rst,
                 mmu_mem_req_valid_Q103H |->
                     (mmu_Q102H.check_valid && !pte_access_fault_Q102H &&
                      (mmu_mem_req_Q103H.address == mmu_Q102H.check_addr) &&
                      (mmu_mem_req_Q103H.cmd == n2l_pkg::MEM_CMD_READ)))
    `N2A_ASSERT_ERROR(mmu_read_only_while_walking, clk, rst,
                 mmu_mem_req_valid_Q103H |-> mmu_Q102H.busy)
    // An accepted request starts the walk at the root, and level 0 is only
    // reached through a loaded level-1 pointer.
    `N2A_ASSERT_ERROR(mmu_start_enters_walk, clk, rst,
                 $past(mmu_start_Q102H) |-> pte1_read_Q102H)
    `N2A_ASSERT_ERROR(mmu_level0_follows_pointer_read, clk, rst,
                 pte0_check_Q102H |-> $past(pte0_issue_Q102H, 2))
    `N2A_ASSERT_ERROR(mmu_level1_check_follows_root_read, clk, rst,
                 pte1_check_Q102H |-> $past(pte1_issue_Q102H, 2))
    // Each PTE is decoded from its register in the cycle after it returned
    `N2A_ASSERT_ERROR(mmu_eval_follows_check, clk, rst,
                 (pte1_eval_Q102H |-> $past(pte1_check_Q102H)) and (pte0_eval_Q102H |-> $past(pte0_check_Q102H)))
    `N2A_ASSERT_ERROR(mmu_eval_decodes_returned_pte, clk, rst,
                 (pte1_eval_Q102H || pte0_eval_Q102H) |-> (pte_Q106H == $past(mem_rd_data_Q105H)))
    // The data slot has priority: a fetch walk never starts while a data
    // request is pending, and a data walk is never dropped by a redirect.
    `N2A_ASSERT_ERROR(mmu_data_request_wins, clk, rst,
                 $past(mmu_start_Q102H && data_walk_start_Q102H) |-> !captured_fetch_Q102H)
    `N2A_ASSERT_ERROR(mmu_fetch_kill_returns_idle, clk, rst,
                 $past(fetch_kill_Q102H) |-> (mmu_state_Q102H == n2l_pkg::MMU_IDLE))
    // A PTE retry is raised only while a PTE is being checked, returns
    // the walker to idle, and is bounded: the restarted walk finds every PTE
    // it already retried for in the cache, so one held request retries at
    // most once per level (twice per Sv32 walk) and never for the same line
    `N2A_ASSERT_ERROR(mmu_pte_retry_only_while_walking, clk, rst,
                 mmu_pte_retry_Q102H |-> (pte1_read_Q102H || pte1_check_Q102H || pte0_check_Q102H ||
                                          pte1_eval_Q102H))
    `N2A_ASSERT_ERROR(mmu_pte_retry_returns_idle, clk, rst,
                 $past(mmu_pte_retry_Q102H && mmu_Q102H.busy) |->
                     (mmu_state_Q102H == n2l_pkg::MMU_IDLE))
    `N2A_ASSERT_ERROR(mmu_pte_retry_bounded, clk, rst,
                 mmu_pte_retry_Q102H |-> (pte_retry_count_Q102H < 2'd2))
    // An invalidation drops the walk in flight and starts none: the walker
    // is idle in the next cycle, and no fill lands in the request cycle or
    // in the cycle its registered form is applied, nor does a walk start
    // there (the walk race of MAS.md "TLB invalidation")
    `N2A_ASSERT_ERROR(mmu_inval_drops_walk, clk, rst,
                 $past(mmu_ctrl.inval_Q102H) |-> (mmu_state_Q102H == n2l_pkg::MMU_IDLE))
    `N2A_ASSERT_ERROR_NEVER(mmu_fill_in_inval_cycle, clk, rst,
                       (mmu_ctrl.inval_Q102H || tlb_inval_Q103H.valid) &&
                       (itlb_fill_Q100H || dtlb_fill_Q102H))
    `N2A_ASSERT_ERROR_NEVER(mmu_walk_start_while_inval_pending, clk, rst,
                       tlb_inval_Q103H.valid && mmu_start_Q102H)
    // The registered request is applied before any younger D-TLB lookup:
    // its cycle has no held-slot lookup and no Q103H access issue (Q103H
    // holds the fence itself), and no second request follows it (the fence
    // refetches its successor)
    `N2A_ASSERT_ERROR_NEVER(mmu_no_dtlb_lookup_while_inval_pending, clk, rst,
                       tlb_inval_Q103H.valid && ((xs_state_Q102H == XS_LOOKUP) || lookup_event_Q103H))
    `N2A_ASSERT_ERROR_NEVER(mmu_inval_back_to_back, clk, rst,
                       tlb_inval_Q103H.valid && mmu_ctrl.inval_Q102H)
    // The held-slot answer is the data side's only: never during a fetch
    // walk, at most one fault, held unchanged until the slot leaves, and a
    // translation keeps the page offset of the captured address.
    `N2A_ASSERT_ERROR(mmu_done_is_data_only, clk, rst,
                 mmu_Q102H.result_valid |-> !mmu_Q102H.fetch_walk)
    `N2A_ASSERT_ERROR_NEVER(mmu_both_faults, clk, rst,
                       mmu_Q102H.result_valid && mmu_Q102H.page_fault && mmu_Q102H.access_fault)
    `N2A_ASSERT_ERROR(mmu_result_stable_until_advance, clk, rst,
                 ($past(mmu_Q102H.result_valid && !mmu_ctrl.advance_Q102H) && mmu_Q102H.result_valid) |->
                     $stable({mmu_Q102H.page_fault, mmu_Q102H.access_fault, mmu_Q102H.paddr}))
    `N2A_ASSERT_ERROR(mmu_paddr_keeps_page_offset, clk, rst,
                 (mmu_Q102H.result_valid && !mmu_Q102H.page_fault && !mmu_Q102H.access_fault) |->
                     (mmu_Q102H.paddr[n2l_pkg::SV32_PAGE_SHIFT-1:0] ==
                      xs_vaddr_Q102H[n2l_pkg::SV32_PAGE_SHIFT-1:0]))
    // A held slot's data walk is only ever in flight for the held slot that
    // requested it: the slot cannot leave (or be killed) while its walk runs
    `N2A_ASSERT_ERROR_NEVER(mmu_data_walk_outlives_slot, clk, rst,
                       mmu_Q102H.busy && !captured_fetch_Q102H && !captured_replay_Q102H &&
                       !mmu_ctrl.data_slot_Q102H)
    // A data walk starts for a held slot that missed or for a replayed miss,
    // and a held slot's filled entry answers the walked address at once
    `N2A_ASSERT_ERROR(mmu_data_walk_needs_slot, clk, rst,
                 (mmu_start_Q102H && data_walk_start_Q102H) |->
                     ((xs_state_Q102H == XS_WALK) || replay_walk_req))
    `N2A_ASSERT_ERROR(mmu_dtlb_fill_answers_walk_address, clk, rst,
                 ($past(!rst && dtlb_fill_Q102H) && !$past(captured_replay_Q102H)) |->
                     ((xs_state_Q102H == XS_RESULT) &&
                      (xs_paddr_Q102H == $past(next_paddr_Q102H))))
    `N2A_ASSERT_ERROR(mmu_itlb_fill_answers_walk_address, clk, rst,
                 ($past(!rst && itlb_fill_Q100H) && (fetch_vaddr_Q100H == captured_vaddr_Q102H)) |->
                     (itlb_paddr_Q100H == $past(next_paddr_Q102H)))
    `N2A_ASSERT_ERROR(mmu_fetch_paddr_keeps_page_offset, clk, rst,
                 (fetch_Q100H.ready && !fetch_Q100H.page_fault && !fetch_Q100H.access_fault) |->
                     (fetch_Q100H.paddr[n2l_pkg::SV32_PAGE_SHIFT-1:0] ==
                      fetch_vaddr_Q100H[n2l_pkg::SV32_PAGE_SHIFT-1:0]))
    // The fetch is either answered or waiting, never both; a bypassed fetch
    // is always answered with its own address.
    `N2A_ASSERT_ERROR(mmu_fetch_ready_xor_miss, clk, rst,
                 fetch_Q100H.ready != fetch_Q100H.miss)
    `N2A_ASSERT_ERROR(mmu_fetch_bypass_is_identity, clk, rst,
                 !csr_mmu_Q102H.fetch_enable |->
                     (fetch_Q100H.ready && (fetch_Q100H.paddr == fetch_vaddr_Q100H) &&
                      !fetch_Q100H.page_fault && !fetch_Q100H.access_fault))
    `N2A_ASSERT_ERROR_NEVER(mmu_fetch_both_faults, clk, rst,
                       fetch_Q100H.page_fault && fetch_Q100H.access_fault)
    // A fetch walk that translated fills the I-TLB, so the PC it walked for
    // matches in the next cycle; a walk that faulted answers that PC with its
    // fault instead; the cycle an invalidation lands answers no lookup; a
    // walk fills only its side.
    `N2A_ASSERT_ERROR(mmu_fetch_fill_hits, clk, rst,
                 ($past(itlb_fill_Q100H) && (fetch_vaddr_Q100H == captured_vaddr_Q102H)) |->
                     itlb_Q100H.match)
    `N2A_ASSERT_ERROR_NEVER(mmu_fill_both_sides, clk, rst, itlb_fill_Q100H && dtlb_fill_Q102H)
    `N2A_ASSERT_ERROR(mmu_fill_names_requester, clk, rst,
                 (itlb_fill_Q100H |-> captured_fetch_Q102H) and (dtlb_fill_Q102H |-> !captured_fetch_Q102H))
    `N2A_ASSERT_ERROR(mmu_fetch_fault_answers_pc, clk, rst,
                 ($past(fetch_fault_set_Q100H && !fetch_redirect_Q100H && !mmu_ctrl.inval_Q102H) &&
                  (fetch_vaddr_Q100H == captured_vaddr_Q102H) && csr_mmu_Q102H.fetch_enable) |->
                     (fetch_Q100H.page_fault || fetch_Q100H.access_fault))
    `N2A_ASSERT_ERROR(mmu_inval_masks_tlbs, clk, rst,
                 tlb_inval_Q103H.valid |-> (!itlb_Q100H.match && !dtlb_Q102H.match))
    // A walk is only requested for a translated fetch that neither hits nor
    // has a recorded fault.
    `N2A_ASSERT_ERROR(mmu_fetch_request_needs_miss, clk, rst,
                 mmu_fetch_req_valid_Q100H |-> fetch_Q100H.miss)

    // Passive PMON observations; no event feeds functional control.
    // Keep a logical miss pending across PTE-cache retry/restarted walks.
    // Invalidation/redirect or consuming the access ends that observation.
    logic pmon_fetch_pending, pmon_data_pending;
    logic next_pmon_fetch_pending, next_pmon_data_pending;
    assign next_pmon_fetch_pending = (mmu_ctrl.inval_Q102H || fetch_redirect_Q100H || fetch_advance_Q100H)
        ? 1'b0 : (pmon_events.itlb_miss || pmon_fetch_pending);
    // A data miss stays pending until its access is answered: the replayed
    // access's own D-TLB issue in Q103H (or its walk's fault), or the held
    // lr/sc/amo leaving, so the walk-filled entry is not a second hit and a
    // restarted walk is not a second miss
    assign next_pmon_data_pending =
        (mmu_ctrl.inval_Q102H || lookup_event_Q103H ||
         (replay_walk_end && (next_page_fault_Q102H || next_access_fault_Q102H)) ||
         ((xs_state_Q102H != XS_IDLE) && (!mmu_ctrl.data_slot_Q102H ||
                                          ((xs_state_Q102H == XS_RESULT) && mmu_ctrl.advance_Q102H))))
        ? 1'b0 : (pmon_events.dtlb_miss || pmon_data_pending);
    `N2A_DFF_RST(pmon_fetch_pending, next_pmon_fetch_pending, clk, rst)
    `N2A_DFF_RST(pmon_data_pending, next_pmon_data_pending, clk, rst)
    always_comb begin
        pmon_events = '0;
        pmon_events.itlb_miss = mmu_start_Q102H && !data_walk_start_Q102H && !pmon_fetch_pending;
        pmon_events.dtlb_miss = mmu_start_Q102H && data_walk_start_Q102H && !pmon_data_pending;
        pmon_events.itlb_access = pmon_events.itlb_miss || (fetch_advance_Q100H && fetch_hit_Q100H &&
            !fetch_retry_pending_Q100H && !pmon_fetch_pending);
        pmon_events.dtlb_access = pmon_events.dtlb_miss ||
            ((xs_tlb_hit_Q102H || lookup_event_Q103H) && !pmon_data_pending);
        pmon_events.walk_attempt = mmu_start_Q102H;
        // PTE response alignment is part of the active walk, not DONE/idle.
        pmon_events.walk_active = pte1_read_Q102H || pte1_check_Q102H || pte0_check_Q102H ||
            pte1_eval_Q102H || pte0_eval_Q102H ||
            (mmu_state_Q102H == n2l_pkg::MMU_PTE1_WAIT) ||
            (mmu_state_Q102H == n2l_pkg::MMU_PTE0_WAIT);
        pmon_events.pte_retry = pmon_events.walk_active && mmu_pte_retry_Q102H;
    end

endmodule
