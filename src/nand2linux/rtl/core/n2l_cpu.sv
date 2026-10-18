// RV CPU integration shell
//----------------------------------------------------------
// 1. Connect fetch, control, decode/register-read, execute, memory, writeback.
// 2. Instantiate the Sv32 walker (rv_mmu) shared by the fetch and the data
//    slot, and hand its PTE loads to the memory stage's bus request slot.
// 3. Publish the IMEM and data-memory requests to the memory subsystem.
// 4. Publish the committed Q105H retire record for DV observation.
//----------------------------------------------------------
// `rv_ctrl` owns every valid/stall/flush/redirect/commit decision and `rv_ma`
// owns Q103H-to-Q104H. This shell registers the MA2 payload into WB105.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_cpu #(
    // Platform reset vector handed to rv_if (n2l_soc: the flat RAM base)
    parameter logic [n2l_pkg::RV_ADDR_W-1:0] RESET_PC = n2l_pkg::RV_RESET_PC
)
(
    input  logic                 clk,
    input  logic                 rst,
    input  n2l_pkg::t_pmon_events platform_pmon_events,

    input  logic                 debug_halt_req,
    input  logic                 debug_pc_rst,
    // A coherent external writer may invalidate LR while the hart is held.
    input  logic                 external_reservation_clear,
    output logic                 debug_halt_ack,

    // Level-sensitive machine interrupt lines: mip.MEIP/MTIP/MSIP. The CLINT
    // drives timer and software on n2l_soc; the PLIC will drive external.
    input  n2l_pkg::t_irq_lines           irq_lines,
    // Platform real-time counter, the CLINT mtime register on n2l_soc: the
    // value the unprivileged time/timeh CSRs read. A platform without a
    // timer ties it to zero.
    input  logic [63:0]                  mtime,

    input  logic [n2l_pkg::RV_INSN_W-1:0] imem_instruction_Q101H,
    // Platform PMA checks, combinational in the requesting stage: the fetch
    // word in Q101H (cause 1, on the translated address) and the data check
    // of dmem_check_addr_Q102H (5/7): the translated address of the Q103H
    // load/store while one is present, else the held lr/sc/amo's registered
    // physical address; and the walker's own check of the page-table entry
    // address dmem_pte_check_addr_Q102H (a word read), on a separate port so
    // the walker's PTE request never depends on the load/store check. A
    // faulting access is never issued (a Q103H one is replayed, a held one
    // traps, a PTE read ends the walk with an access fault); a platform
    // without faulting windows ties all three to zero.
    input  logic                 imem_access_fault_Q101H,
    input  logic                 dmem_access_fault_Q102H,
    input  logic                 dmem_pte_access_fault_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   dmem_rd_data_Q105H,
    // Cache handshakes of the platform (MAS_cache.md): the fetch word
    // at imem_word_addr_Q100H is present this cycle; the data access at
    // dmem_addr_Q102H issued next cycle is answered the cycle after; a data
    // refill is in flight. A platform without caches ties them to 1, 1, 0.
    input  logic                 imem_ready_Q101H,
    input  logic                 dmem_ready_Q102H,
    input  logic                 dmem_busy_Q102H,
    input  logic                 mem_hold_Q105H,
    input  logic                 dmem_pte_retry_Q105H,
    // Back-to-back admission (#304): the Q103H access is a device access
    // behind an unresolved older RAM access; it is not issued and replays
    input  logic                 dmem_retry_Q103H,

    output logic [n2l_pkg::RV_ADDR_W-1:0] imem_word_addr_Q100H,
    output logic                 imem_rd_en_Q100H,
    // The fetch may be refilled for (valid PC, translation known and legal,
    // control ready or not); the core accesses dmem_addr_Q102H next cycle
    // unless held, and that access is a plain store; fence.i executes
    output logic                 imem_lookup_Q100H,
    output logic                 dmem_lookup_Q102H,
    output logic                 dmem_lookup_write_Q102H,
    output logic                 dmem_lookup_pte_Q102H,
    output logic                 dmem_lookup_atomic_Q102H,
    // Shape of the checked access for the platform's PS/2 window check
    // (n2l_pkg::ps2_access_is_legal): it writes, it is a full word, its
    // store word, and it is an lr/sc/amo of any phase (the atomic lookup
    // hint above covers only its first cycle)
    output logic [n2l_pkg::RV_ADDR_W-1:0] dmem_check_addr_Q102H,
    // The PTE address the walker checks (registered state only)
    output logic [n2l_pkg::RV_ADDR_W-1:0] dmem_pte_check_addr_Q102H,
    output logic                 dmem_check_write_Q102H,
    output logic                 dmem_word_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   dmem_wr_data_check_Q102H,
    output logic                 dmem_atomic_Q102H,
    output logic                 fence_i_Q102H,
    output logic [n2l_pkg::RV_ADDR_W-1:0] dmem_addr_Q102H,
    output n2l_pkg::t_core2mem_req        core2dmem_req_Q103H,
    output logic                 core2dmem_req_valid_Q103H,
    output logic                 core2dmem_ready_Q103H,
    output n2l_pkg::t_retire              retire_Q105H,
    output logic                 retire_valid_Q105H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    n2l_pkg::t_pmon_events ctrl_pmon_events, mmu_pmon_events, pmon_events;
    always_comb begin
        pmon_events = platform_pmon_events | ctrl_pmon_events | mmu_pmon_events;
        pmon_events.cycles = 1'b1;
        pmon_events.instret = retire_valid_Q105H && !retire_Q105H.trap;
    end

    n2l_pkg::t_if_ctrl      if_ctrl;
    n2l_pkg::t_dec_ctrl     dec_ctrl_Q101H;
    n2l_pkg::t_exe_ctrl     exe_ctrl_Q102H;
    n2l_pkg::t_ma_ctrl      ma_ctrl_Q103H;
    n2l_pkg::t_ma_ctrl_q102h ma_ctrl_Q102H;
    n2l_pkg::t_wb_ctrl      wb_ctrl_Q105H;
    n2l_pkg::t_wb2rf_req    wb2rf_req_Q105H;
    n2l_pkg::t_csr_req      csr_req_Q102H;
    n2l_pkg::t_csr_trap_req csr_trap_req_Q102H;
    n2l_pkg::t_csr_resp     csr_resp_Q102H;
    n2l_pkg::t_csr_irq      csr_irq_Q102H;
    n2l_pkg::t_csr_mmu      csr_mmu_Q102H;
    n2l_pkg::t_mmu_status   mmu_Q102H;
    n2l_pkg::t_mmu_ctrl     mmu_ctrl;
    logic                  mmu_data_req_valid_Q102H;
    logic                  mmu_fetch_req_valid_Q100H;
    logic                  mmu_pte_retry_Q102H;
    n2l_pkg::t_mmu_fetch    fetch_xlate_Q100H;
    n2l_pkg::t_core2mem_req mmu_mem_req_Q103H;
    logic                  mmu_mem_req_valid_Q103H;
    logic [n2l_pkg::RV_ADDR_W-1:0] fetch_vaddr_Q100H;
    logic                  fetch_advance_Q100H;
    logic                  fetch_redirect_Q100H;
    logic                  instruction_page_fault_Q101H;
    logic                  instruction_access_fault_Q101H;
    n2l_pkg::t_csr_trace    csr_trace_Q103H;
    n2l_pkg::t_csr_trace    csr_trace_Q104H;
    n2l_pkg::t_csr_trace    csr_trace_Q105H;

    logic ctrl_valid_Q101H;
    logic ready_Q101H;
    logic irq_take_Q102H;

    logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q101H;
    logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q103H;
    logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q104H;
    logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q105H;

    logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q101H;
    logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q102H;
    logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q103H;
    logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q104H;
    logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q105H;
    logic                 instruction_valid_Q101H;

    logic [n2l_pkg::RV_XLEN-1:0] rs1_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] rs2_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] imm_Q102H;

    logic                 branch_cond_met_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0] branch_target_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0] control_target_Q102H;
    n2l_pkg::t_bp_pred             bp_pred_Q101H;

    logic [n2l_pkg::RV_ADDR_W-1:0] pc_plus4_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   alu_out_Q103H;
    logic [n2l_pkg::RV_ADDR_W-1:0] dmem_vaddr_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0] dmem_paddr_Q103H;
    // VIPT: the D-TLB's answer for the Q103H access, the late verdict, and
    // the data-dependent exception the slot carries
    logic                          dtlb_match_Q103H;
    logic                          dtlb_permitted_Q103H;
    logic [n2l_pkg::RV_ADDR_W-1:0] dtlb_paddr_Q103H;
    logic                          replay_Q103H;
    logic                          replay_miss_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   replay_cause_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   replay_value_Q103H;
    logic                          dtlb_issue_Q103H;
    logic                          replay_walk_req;
    logic [n2l_pkg::RV_ADDR_W-1:0] replay_walk_vaddr;
    logic                          replay_walk_write;
    logic                          replay_walk_end;
    logic                          replay_walk_page_fault;
    logic                          replay_walk_access_fault;
    logic                          xs_answer;
    logic [n2l_pkg::RV_ADDR_W-1:0] xs_check_addr;
    logic                          branch_target_misaligned_Q102H;
    logic                          exc_pending_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   exc_cause_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   exc_value_Q103H;
    logic                         muldiv_busy_Q102H;
    logic                         muldiv_result_valid_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   muldiv_out_Q103H;
    logic                         atomic_busy_Q102H;
    logic                         atomic_result_valid_Q102H;

    logic [n2l_pkg::RV_XLEN-1:0] csr_wr_data_Q102H;
    logic [n2l_pkg::SV32_VPN_W-1:0] inval_vpn_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] csr_rd_data_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0] dmem_wr_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] dmem_wr_data_Q103H;

    logic [n2l_pkg::RV_XLEN-1:0] wb_data_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0] pre_wb_data_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0] pre_wb_data_Q105H;
    n2l_pkg::t_core2mem_req      core2dmem_req_Q104H;
    n2l_pkg::t_core2mem_req      core2dmem_req_Q105H;
    logic               core2dmem_req_valid_Q104H;
    logic               core2dmem_req_valid_Q105H;

    //----------------------------------------------------------
    // Memory-stage handshake
    //----------------------------------------------------------

    // A load consumes its response in Q105H, so a held memory stage must hold
    // the memory subsystem's response with it.
    assign core2dmem_ready_Q103H = ma_ctrl_Q103H.ready_Q103H;

    // Mux for the platform data check (one checker, never two users in one
    // cycle): the Q103H load/store while one is present (selected by its
    // command flops; its translated address is the late verdict's input),
    // else the held lr/sc/amo's address in the cycle its translation is
    // answered (registered with it by rv_ctrl). The shape is the same
    // access's: write, full word, store word, atomic class. The walker's PTE
    // check has its own port (dmem_pte_check_addr_Q102H)
    logic q103_check;
    assign q103_check = ma_ctrl_Q103H.dmem_rd_en_Q103H || ma_ctrl_Q103H.dmem_wr_en_Q103H;
    assign dmem_check_addr_Q102H    = q103_check ? dmem_paddr_Q103H : xs_check_addr;
    assign dmem_pte_check_addr_Q102H = mmu_Q102H.check_addr;
    assign dmem_check_write_Q102H   = q103_check ? ma_ctrl_Q103H.dmem_wr_en_Q103H : dmem_lookup_write_Q102H;
    assign dmem_word_Q102H          = q103_check ? (ma_ctrl_Q103H.dmem_byte_en_Q103H == n2l_pkg::MEM_BYTE_EN_WORD)
                                                 : (exe_ctrl_Q102H.mem_width_Q102H == n2l_pkg::MEM_ACCESS_WORD);
    assign dmem_wr_data_check_Q102H = q103_check ? dmem_wr_data_Q103H : dmem_wr_data_Q102H;
    assign dmem_atomic_Q102H        = !q103_check && (exe_ctrl_Q102H.atomic_op_Q102H != n2l_pkg::ATOMIC_NONE);

    // Interrupt-line settle window of the Q103H physical address (rv_ctrl
    // registers it into Q104H for irq_settle_hazard_Q102H): the devices
    // whose own registered line shows an access one cycle after it
    logic dmem_irq_source_window_Q103H;
    assign dmem_irq_source_window_Q103H = n2l_pkg::bus_addr_is_uart(dmem_paddr_Q103H) ||
                                          n2l_pkg::bus_addr_is_ps2(dmem_paddr_Q103H) ||
                                          n2l_pkg::bus_addr_is_mailbox(dmem_paddr_Q103H);

    //----------------------------------------------------------
    // Fetch, control, and decode stages
    //----------------------------------------------------------

    // The PC stays virtual; the fetch word address is the translation of
    // the PC (the PC itself under Bare/M) and the platform checks that
    n2l_if #(.RESET_PC (RESET_PC)) u_rv_if (
        .clk                            (clk),
        .rst                            (rst),
        .debug_pc_rst                   (debug_pc_rst),
        .ctrl                           (if_ctrl),
        .branch_target_Q102H            (branch_target_Q102H),
        .imem_instruction_Q101H         (imem_instruction_Q101H),
        .imem_access_fault_Q101H        (imem_access_fault_Q101H),
        .imem_ready_Q101H               (imem_ready_Q101H),
        .fetch_xlate_Q100H              (fetch_xlate_Q100H),
        .imem_word_addr_Q100H           (imem_word_addr_Q100H),
        .imem_rd_en_Q100H               (imem_rd_en_Q100H),
        .imem_lookup_Q100H              (imem_lookup_Q100H),
        .fetch_vaddr_Q100H              (fetch_vaddr_Q100H),
        .fetch_advance_Q100H            (fetch_advance_Q100H),
        .fetch_redirect_Q100H           (fetch_redirect_Q100H),
        .instruction_Q101H              (instruction_Q101H),
        .pc_Q101H                       (pc_Q101H),
        .instruction_valid_Q101H        (instruction_valid_Q101H),
        .instruction_page_fault_Q101H   (instruction_page_fault_Q101H),
        .instruction_access_fault_Q101H (instruction_access_fault_Q101H),
        .bp_pred_Q101H                  (bp_pred_Q101H)
    );

    n2l_ctrl u_rv_ctrl (
        .pmon_events (ctrl_pmon_events),
        .clk                       (clk),
        .rst                       (rst),
        .debug_halt_req            (debug_halt_req),
        .instruction_valid_Q101H   (instruction_valid_Q101H),
        .instruction_Q101H         (instruction_Q101H),
        .imem_access_fault_Q101H   (instruction_access_fault_Q101H),
        .imem_page_fault_Q101H     (instruction_page_fault_Q101H),
        .branch_cond_met_Q102H     (branch_cond_met_Q102H),
        .csr_resp_Q102H            (csr_resp_Q102H),
        .csr_irq_Q102H             (csr_irq_Q102H),
        .muldiv_busy_Q102H         (muldiv_busy_Q102H),
        .muldiv_result_valid_Q102H (muldiv_result_valid_Q102H),
        .atomic_busy_Q102H         (atomic_busy_Q102H),
        .atomic_result_valid_Q102H (atomic_result_valid_Q102H),
        .mmu_busy_Q102H            (mmu_Q102H.busy),
        .mmu_fetch_walk_Q102H      (mmu_Q102H.fetch_walk),
        .mmu_result_valid_Q102H    (mmu_Q102H.result_valid),
        .fetch_miss_Q100H          (fetch_xlate_Q100H.miss),
        .mmu_check_valid_Q102H     (mmu_Q102H.check_valid),
        .dmem_ready_Q102H          (dmem_ready_Q102H),
        .dmem_busy_Q102H           (dmem_busy_Q102H),
        .mem_hold_Q105H            (mem_hold_Q105H),
        .dmem_pte_retry_Q105H      (dmem_pte_retry_Q105H),
        .dmem_irq_source_window_Q103H (dmem_irq_source_window_Q103H),
        .branch_target_misaligned_Q102H (branch_target_misaligned_Q102H),
        .exc_pending_Q103H         (exc_pending_Q103H),
        .q103_replay               (replay_Q103H),
        .q103_replay_miss          (replay_miss_Q103H),
        .q103_replay_cause         (replay_cause_Q103H),
        .q103_replay_value         (replay_value_Q103H),
        .q103_retry                (dmem_retry_Q103H),
        .pc_Q102H                  (pc_Q102H),
        .bp_pred_Q101H             (bp_pred_Q101H),
        .control_target_Q102H      (control_target_Q102H),
        .pc_Q103H                  (pc_Q103H),
        .dmem_access_fault_Q102H   (dmem_access_fault_Q102H),
        .mmu_replay_walk_req       (replay_walk_req),
        .mmu_replay_walk_vaddr     (replay_walk_vaddr),
        .mmu_replay_walk_write     (replay_walk_write),
        .mmu_replay_walk_end       (replay_walk_end),
        .mmu_replay_walk_page_fault (replay_walk_page_fault),
        .mmu_replay_walk_access_fault (replay_walk_access_fault),
        .mmu_xs_answer             (xs_answer),
        .dec_ctrl_Q101H            (dec_ctrl_Q101H),
        .ctrl_valid_Q101H          (ctrl_valid_Q101H),
        .ready_Q101H               (ready_Q101H),
        .if_ctrl                   (if_ctrl),
        .exe_ctrl_Q102H            (exe_ctrl_Q102H),
        .ma_ctrl_Q103H             (ma_ctrl_Q103H),
        .ma_ctrl_Q102H             (ma_ctrl_Q102H),
        .wb_ctrl_Q105H             (wb_ctrl_Q105H),
        .mmu_ctrl                  (mmu_ctrl),
        .mmu_data_req_valid_Q102H  (mmu_data_req_valid_Q102H),
        .mmu_fetch_req_valid_Q100H (mmu_fetch_req_valid_Q100H),
        .mmu_pte_retry_Q102H       (mmu_pte_retry_Q102H),
        .irq_take_Q102H            (irq_take_Q102H),
        .dmem_lookup_Q102H         (dmem_lookup_Q102H),
        .dmem_lookup_write_Q102H   (dmem_lookup_write_Q102H),
        .dmem_lookup_pte_Q102H     (dmem_lookup_pte_Q102H),
        .dmem_lookup_atomic_Q102H  (dmem_lookup_atomic_Q102H),
        .fence_i_Q102H             (fence_i_Q102H),
        .debug_halt_ack            (debug_halt_ack)
    );

    n2l_dec u_rv_dec (
        .clk                (clk),
        .rst                (rst),
        .ctrl               (dec_ctrl_Q101H),
        .ready_Q101H        (ready_Q101H),
        .pc_Q101H           (pc_Q101H),
        .instruction_Q101H  (instruction_Q101H),
        .wb2rf_req_Q105H    (wb2rf_req_Q105H),
        .pc_Q102H           (pc_Q102H),
        .instruction_Q102H  (instruction_Q102H),
        .rs1_data_Q102H     (rs1_data_Q102H),
        .rs2_data_Q102H     (rs2_data_Q102H),
        .imm_Q102H          (imm_Q102H)
    );

    //----------------------------------------------------------
    // Execute and CSR stages
    //----------------------------------------------------------

    // Q103/Q104 forward selected nonload results; Q105 forwards the final
    // writeback value, including loads. Control interlocks earlier loads.
    n2l_exe u_rv_exe (
        .clk                       (clk),
        .rst                       (rst),
        .ctrl                      (exe_ctrl_Q102H),
        .pc_Q102H                  (pc_Q102H),
        .rs1_data_Q102H            (rs1_data_Q102H),
        .rs2_data_Q102H            (rs2_data_Q102H),
        .imm_Q102H                 (imm_Q102H),
        .instruction_Q102H         (instruction_Q102H),
        .wb_data_Q103H             (wb_data_Q103H),
        .wb_data_Q104H             (pre_wb_data_Q104H),
        .wb_data_Q105H             (wb2rf_req_Q105H.wb_data_Q105H),
        .csr_resp_Q102H            (csr_resp_Q102H),
        .mmu_Q102H                 (mmu_Q102H),
        .branch_cond_met_Q102H     (branch_cond_met_Q102H),
        .branch_target_misaligned_Q102H (branch_target_misaligned_Q102H),
        .branch_target_Q102H       (branch_target_Q102H),
        .control_target_Q102H      (control_target_Q102H),
        .dmem_addr_Q102H           (dmem_addr_Q102H),
        .dmem_vaddr_Q102H          (dmem_vaddr_Q102H),
        .exc_pending_Q103H         (exc_pending_Q103H),
        .exc_cause_Q103H           (exc_cause_Q103H),
        .exc_value_Q103H           (exc_value_Q103H),
        .pc_Q103H                  (pc_Q103H),
        .instruction_Q103H         (instruction_Q103H),
        .pc_plus4_Q103H            (pc_plus4_Q103H),
        .alu_out_Q103H             (alu_out_Q103H),
        .csr_req_Q102H             (csr_req_Q102H),
        .csr_trap_req_Q102H        (csr_trap_req_Q102H),
        .csr_wr_data_Q102H         (csr_wr_data_Q102H),
        .inval_vpn_Q102H           (inval_vpn_Q102H),
        .csr_trace_Q103H           (csr_trace_Q103H),
        .csr_rd_data_Q103H         (csr_rd_data_Q103H),
        .dmem_wr_data_Q102H        (dmem_wr_data_Q102H),
        .dmem_wr_data_Q103H        (dmem_wr_data_Q103H),
        .muldiv_busy_Q102H         (muldiv_busy_Q102H),
        .muldiv_result_valid_Q102H (muldiv_result_valid_Q102H),
        .muldiv_out_Q103H          (muldiv_out_Q103H)
    );

    n2l_csr u_rv_csr (
        .pmon_events (pmon_events),
        .clk                    (clk),
        .rst                    (rst),
        .csr_req_Q102H          (csr_req_Q102H),
        .csr_req_valid_Q102H    (exe_ctrl_Q102H.valid_Q102H &&
                                 exe_ctrl_Q102H.csr_en_Q102H &&
                                 !exe_ctrl_Q102H.replay_stall_Q102H &&
                                 exe_ctrl_Q102H.ready_Q102H),
        .csr_trap_req_Q102H     (csr_trap_req_Q102H),
        .retire_Q105H           (retire_Q105H),
        .retire_valid_Q105H     (retire_valid_Q105H),
        .irq_lines              (irq_lines),
        .mtime                  (mtime),
        .irq_take_Q102H         (irq_take_Q102H),
        .csr_resp_Q102H         (csr_resp_Q102H),
        .csr_irq_Q102H          (csr_irq_Q102H),
        .csr_mmu_Q102H          (csr_mmu_Q102H)
    );

    //----------------------------------------------------------
    // Translation
    //----------------------------------------------------------

    // One Sv32 walker behind an I-TLB and a D-TLB (rv_mmu) for the held
    // Q102H data slot and the Q100H fetch: the data answer (physical address
    // or fault) is consumed by rv_exe, the fetch translation by rv_if; its
    // PTE address goes through the platform's Q102H check (dmem_addr_Q102H)
    // and its loads through rv_ma's request mux
    n2l_mmu u_rv_mmu (
        .pmon_events (mmu_pmon_events),
        .clk                     (clk),
        .rst                     (rst),
        .mmu_ctrl                (mmu_ctrl),
        .inval_vpn_Q102H         (inval_vpn_Q102H),
        .mmu_data_req_valid_Q102H (mmu_data_req_valid_Q102H),
        .mmu_fetch_req_valid_Q100H (mmu_fetch_req_valid_Q100H),
        .mmu_pte_retry_Q102H     (mmu_pte_retry_Q102H),
        .vaddr_Q102H             (dmem_vaddr_Q102H),
        .vaddr_Q103H             (alu_out_Q103H),
        .write_Q103H             (ma_ctrl_Q103H.dmem_wr_en_Q103H),
        .lookup_event_Q103H      (dtlb_issue_Q103H),
        .replay_walk_req         (replay_walk_req),
        .replay_walk_vaddr       (replay_walk_vaddr),
        .replay_walk_write       (replay_walk_write),
        .csr_mmu_Q102H           (csr_mmu_Q102H),
        .pte_access_fault_Q102H  (dmem_pte_access_fault_Q102H),
        .mem_rd_data_Q105H       (dmem_rd_data_Q105H),
        .fetch_vaddr_Q100H       (fetch_vaddr_Q100H),
        .fetch_advance_Q100H     (fetch_advance_Q100H),
        .fetch_redirect_Q100H    (fetch_redirect_Q100H),
        .fetch_Q100H             (fetch_xlate_Q100H),
        .mmu_Q102H               (mmu_Q102H),
        .dtlb_match_Q103H        (dtlb_match_Q103H),
        .dtlb_permitted_Q103H    (dtlb_permitted_Q103H),
        .dtlb_paddr_Q103H        (dtlb_paddr_Q103H),
        .replay_walk_end         (replay_walk_end),
        .replay_walk_page_fault  (replay_walk_page_fault),
        .replay_walk_access_fault (replay_walk_access_fault),
        .xs_answer               (xs_answer),
        .xs_check_addr           (xs_check_addr),
        .mmu_mem_req_Q103H       (mmu_mem_req_Q103H),
        .mmu_mem_req_valid_Q103H (mmu_mem_req_valid_Q103H)
    );

    //----------------------------------------------------------
    // Memory-access stage
    //----------------------------------------------------------

    // The lr/sc/amo sequencer inside rv_ma reads the Q102H addresses and rs2
    // and consumes the Q105H bus response while rv_ctrl holds the slot
    n2l_ma u_rv_ma (
        .external_reservation_clear (external_reservation_clear),
        .clk                        (clk),
        .rst                        (rst),
        .ctrl                       (ma_ctrl_Q103H),
        .ctrl_Q102H                 (ma_ctrl_Q102H),
        .pc_Q103H                   (pc_Q103H),
        .instruction_Q103H          (instruction_Q103H),
        .pc_plus4_Q103H             (pc_plus4_Q103H),
        .alu_out_Q103H              (alu_out_Q103H),
        .translate_Q103H            (csr_mmu_Q102H.enable),
        .dtlb_match_Q103H           (dtlb_match_Q103H),
        .dtlb_permitted_Q103H       (dtlb_permitted_Q103H),
        .dtlb_paddr_Q103H           (dtlb_paddr_Q103H),
        .platform_fault_Q103H       (dmem_access_fault_Q102H),
        .exc_cause_Q103H            (exc_cause_Q103H),
        .exc_value_Q103H            (exc_value_Q103H),
        .csr_trace_Q103H            (csr_trace_Q103H),
        .csr_rd_data_Q103H          (csr_rd_data_Q103H),
        .dmem_wr_data_Q103H         (dmem_wr_data_Q103H),
        .muldiv_out_Q103H           (muldiv_out_Q103H),
        .dmem_addr_Q102H            (dmem_addr_Q102H),
        .dmem_vaddr_Q102H           (dmem_vaddr_Q102H),
        .dmem_wr_data_Q102H         (dmem_wr_data_Q102H),
        .dmem_rd_data_Q105H         (dmem_rd_data_Q105H),
        .mmu_mem_req_Q103H          (mmu_mem_req_Q103H),
        .mmu_mem_req_valid_Q103H    (mmu_mem_req_valid_Q103H),
        .core2dmem_req_Q103H        (core2dmem_req_Q103H),
        .core2dmem_req_valid_Q103H  (core2dmem_req_valid_Q103H),
        .dmem_paddr_Q103H           (dmem_paddr_Q103H),
        .replay_Q103H               (replay_Q103H),
        .replay_miss_Q103H          (replay_miss_Q103H),
        .replay_cause_Q103H         (replay_cause_Q103H),
        .replay_value_Q103H         (replay_value_Q103H),
        .dtlb_issue_Q103H           (dtlb_issue_Q103H),
        .wb_data_Q103H              (wb_data_Q103H),
        .atomic_busy_Q102H          (atomic_busy_Q102H),
        .atomic_result_valid_Q102H  (atomic_result_valid_Q102H),
        .pc_Q104H                   (pc_Q104H),
        .instruction_Q104H          (instruction_Q104H),
        .pre_wb_data_Q104H          (pre_wb_data_Q104H),
        .csr_trace_Q104H            (csr_trace_Q104H),
        .core2dmem_req_Q104H        (core2dmem_req_Q104H),
        .core2dmem_req_valid_Q104H  (core2dmem_req_valid_Q104H)
    );

    //----------------------------------------------------------
    // Writeback stage
    //----------------------------------------------------------

    logic advance_Q104H;
    assign advance_Q104H = ma_ctrl_Q103H.ready_Q103H;
    `N2A_DFF_RST_EN(pc_Q105H, pc_Q104H, clk, advance_Q104H, rst, '0)
    `N2A_DFF_RST_EN(instruction_Q105H, instruction_Q104H, clk, advance_Q104H, rst, '0)
    `N2A_DFF_RST_EN(pre_wb_data_Q105H, pre_wb_data_Q104H, clk, advance_Q104H, rst, '0)
    `N2A_DFF_RST_EN(csr_trace_Q105H, csr_trace_Q104H, clk, advance_Q104H, rst, '0)
    `N2A_DFF_RST_EN(core2dmem_req_Q105H, core2dmem_req_Q104H, clk, advance_Q104H, rst, '0)
    `N2A_DFF_RST_EN(core2dmem_req_valid_Q105H, core2dmem_req_valid_Q104H, clk, advance_Q104H, rst, '0)

    n2l_wb u_rv_wb (
        .clk                        (clk),
        .rst                        (rst),
        .ctrl                       (wb_ctrl_Q105H),
        .pc_Q105H                   (pc_Q105H),
        .instruction_Q105H          (instruction_Q105H),
        .pre_wb_data_Q105H          (pre_wb_data_Q105H),
        .dmem_rd_data_Q105H         (dmem_rd_data_Q105H),
        .csr_trace_Q105H            (csr_trace_Q105H),
        .core2dmem_req_Q105H        (core2dmem_req_Q105H),
        .core2dmem_req_valid_Q105H  (core2dmem_req_valid_Q105H),
        .wb2rf_req_Q105H            (wb2rf_req_Q105H),
        .retire_Q105H               (retire_Q105H),
        .retire_valid_Q105H         (retire_valid_Q105H)
    );

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(cpu_retire_valid_known, clk, rst, retire_valid_Q105H)
    `N2A_ASSERT_ERROR_KNOWN(cpu_access_faults_known, clk, rst,
                       {imem_access_fault_Q101H, dmem_access_fault_Q102H})
    `N2A_ASSERT_ERROR_KNOWN(cpu_cache_handshake_known, clk, rst,
                       {imem_ready_Q101H, dmem_ready_Q102H, dmem_busy_Q102H, mem_hold_Q105H, dmem_pte_retry_Q105H})
    `N2A_ASSERT_ERROR_NEVER(cpu_no_retire_while_debug_halted, clk, rst,
                       debug_halt_ack && retire_valid_Q105H)
    // The walker's PTE loads and the memory stage's own accesses share one
    // request slot: while the walker serves the fetch, no data access is in
    // the memory stage, so the PTE address check and the bus slot are its own
    `N2A_ASSERT_ERROR_NEVER(cpu_fetch_walk_shares_bus_with_data, clk, rst,
                       mmu_Q102H.fetch_walk &&
                       (ma_ctrl_Q103H.dmem_rd_en_Q103H || ma_ctrl_Q103H.dmem_wr_en_Q103H ||
                        ma_ctrl_Q102H.atomic_req_valid_Q102H || atomic_busy_Q102H))
    // The platform check port has one owner per cycle: the atomic's
    // registered answer (rv_ctrl samples the port's fault with it) is never
    // taken while a Q103H load/store owns the port
    `N2A_ASSERT_ERROR_NEVER(cpu_xs_answer_owns_check_port, clk, rst,
                       xs_answer && q103_check)

endmodule
