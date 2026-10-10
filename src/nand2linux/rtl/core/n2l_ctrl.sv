// Control (Q101H decode and Q100H-Q105H pipeline steering)
//----------------------------------------------------------
// 1. Split the instruction into opcode, register, and funct fields.
// 2. Classify the RV32I ALU/LUI/AUIPC/branch/jump/load/store, RV32M, RV32A
//    (lr.w/sc.w/amo*.w), CSR, fence, sfence.vma, and PRIV
//    (ecall/ebreak/mret/sret/wfi) instructions.
// 3. Pipeline the control record from Q101H to Q105H.
// 4. Own branch/trap/refetch (fence.i, sfence.vma, satp access) redirect,
//    flush, stall (load-use, multi-cycle multiply/divide, Sv32 page-table
//    walk, atomic read-modify-write, wfi wait), debug hold, and commit
//    qualification.
// 5. Accept the interrupt rv_csr publishes for the current privilege level
//    (a non-delegated one for M or a delegated one for S) on an un-retired
//    Q102H slot (between instructions, never on an lr/sc/amo) and steer it
//    down the trap path; rv_csr picks mtvec or stvec. The acceptance reads
//    flops only (registered lines, CSR state, slot class, unit states),
//    never the Q102H access's operands, translation, address or fault.
// 6. Arbitrate the single Sv32 walker (rv_mmu): the held Q102H data slot
//    first; the Q100H fetch only while no data access can reach the bus.
// 7. Replay (VIPT late verdict): a Q103H load/store whose D-TLB lookup
//    missed or faulted, or that carries a misaligned address or jump target,
//    becomes a bubble; the next cycle (from flops) kills every younger slot
//    and refetches its PC. A record keeps what the re-execution needs: a
//    known miss (the slot is then translated as a held slot and walks) or
//    the fault (the slot then traps with the recorded cause and mtval).
//    While a Q103H access is still unverified, Q102H instructions with an
//    irrevocable effect (CSR, xRET, wfi, fences, environment calls, illegal
//    or fetch-faulted words) wait and no interrupt is taken.
//----------------------------------------------------------
// Control owns whether a value is valid, stalled, flushed, or committed.
// Datapath modules own the values themselves.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_ctrl
(
    output n2l_pkg::t_pmon_events pmon_events,
    input  logic                 clk,
    input  logic                 rst,
    input  logic                 debug_halt_req,
    input  logic                 instruction_valid_Q101H,
    input  logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q101H,
    // Fetch faults of the word in Q101H (rv_if): the access fault of its PTE
    // or physical word (cause 1) or the page fault of its translation (12)
    input  logic                 imem_access_fault_Q101H,
    input  logic                 imem_page_fault_Q101H,
    input  logic                 branch_cond_met_Q102H,
    input  n2l_pkg::t_csr_resp            csr_resp_Q102H,
    // Deliverable pending interrupt (for M or S) and wfi wake-up term from rv_csr
    input  n2l_pkg::t_csr_irq             csr_irq_Q102H,
    input  logic                 muldiv_busy_Q102H,
    input  logic                 muldiv_result_valid_Q102H,
    input  logic                 atomic_busy_Q102H,
    input  logic                 atomic_result_valid_Q102H,
    // The walker's progress (rv_mmu): any walk, a walk serving the fetch,
    // the held slot's registered answer; and the fetch that needs a walk
    // (rv_mmu fetch_Q100H.miss)
    input  logic                 mmu_busy_Q102H,
    input  logic                 mmu_fetch_walk_Q102H,
    input  logic                 mmu_result_valid_Q102H,
    input  logic                 fetch_miss_Q100H,
    // The walker checks (and will read) a PTE this cycle (t_mmu_status.check_valid)
    input  logic                 mmu_check_valid_Q102H,
    // The data cache: the access at dmem_addr_Q102H issued next cycle
    // is answered the cycle after, and a refill is in flight
    input  logic                 dmem_ready_Q102H,
    input  logic                 dmem_busy_Q102H,
    // The data cache holds the Q105H answer of a read (a miss being filled):
    // the pipeline freezes like a debug hold; the walker's PTE read of last
    // cycle missed: the walk is dropped (MAS_cache.md)
    input  logic                 mem_hold_Q105H,
    input  logic                 dmem_pte_retry_Q105H,
    // The Q103H physical address is in the window of a device whose
    // registered line feeds the PLIC (UART, PS/2, mailbox): only registered
    // into Q104H here, see irq_settle_hazard_Q102H
    input  logic                 dmem_irq_source_window_Q103H,
    // A taken jump/branch of the Q102H slot whose target is misaligned (no
    // redirect: the slot carries the cause to Q103H)
    input  logic                 branch_target_misaligned_Q102H,
    // The Q103H slot carries a data-dependent exception (rv_exe register)
    input  logic                 exc_pending_Q103H,
    // rv_ma's late verdict on the Q103H slot: replay it (a D-TLB miss or a
    // fault), whether it was a miss, and the fault's cause and mtval
    input  logic                 q103_replay,
    // A device (MMIO) access in Q103H behind an unresolved older RAM access
    // (back-to-back admission, #304): it is not issued and is replayed with
    // a retry hint (no fault, no walk) once the older access has completed
    input  logic                 q103_retry,
    input  logic                 q103_replay_miss,
    input  logic [n2l_pkg::RV_XLEN-1:0] q103_replay_cause,
    input  logic [n2l_pkg::RV_XLEN-1:0] q103_replay_value,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q102H,
    // Branch prediction: the Q101H slot's prediction (n2l_if) and the
    // resolved transfer target of the Q102H slot (n2l_exe)
    input  n2l_pkg::t_bp_pred             bp_pred_Q101H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] control_target_Q102H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q103H,
    // The platform data check (registered here for a held lr/sc/amo)
    input  logic                 dmem_access_fault_Q102H,
    // The replayed miss's walk (rv_mmu): request from the record, and its end
    output logic                 mmu_replay_walk_req,
    output logic [n2l_pkg::RV_ADDR_W-1:0] mmu_replay_walk_vaddr,
    output logic                 mmu_replay_walk_write,
    input  logic                 mmu_replay_walk_end,
    input  logic                 mmu_replay_walk_page_fault,
    input  logic                 mmu_replay_walk_access_fault,
    // rv_mmu forms the held slot's answer this cycle (its platform check)
    input  logic                 mmu_xs_answer,

    output n2l_pkg::t_dec_ctrl            dec_ctrl_Q101H,
    output logic                 ctrl_valid_Q101H,
    output logic                 ready_Q101H,
    output n2l_pkg::t_if_ctrl             if_ctrl,
    output n2l_pkg::t_exe_ctrl            exe_ctrl_Q102H,
    output n2l_pkg::t_ma_ctrl             ma_ctrl_Q103H,
    output n2l_pkg::t_ma_ctrl_q102h       ma_ctrl_Q102H,
    output n2l_pkg::t_wb_ctrl             wb_ctrl_Q105H,
    output n2l_pkg::t_mmu_ctrl            mmu_ctrl,
    // Walker controls that depend on the data cache's handshake: kept
    // out of the record so Verilator sees no struct-level cycle
    output logic                 mmu_data_req_valid_Q102H,
    output logic                 mmu_fetch_req_valid_Q100H,
    output logic                 mmu_pte_retry_Q102H,
    // The Q102H slot takes the interrupt trap this cycle (to rv_csr)
    output logic                 irq_take_Q102H,
    // The data-cache lookup: the core accesses dmem_addr_Q102H next
    // cycle unless the cache holds it, and that access is a plain store
    output logic                 dmem_lookup_Q102H,
    output logic                 dmem_lookup_write_Q102H,
    output logic                 dmem_lookup_pte_Q102H,
    output logic                 dmem_lookup_atomic_Q102H,
    // An executing fence.i: the instruction cache drops every line
    output logic                 fence_i_Q102H,
    output logic                 debug_halt_ack
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    logic [6:0] opcode_bits_Q101H;
    logic [2:0] funct3_Q101H;
    logic [6:0] funct7_Q101H;
    logic [4:0] funct5_Q101H;

    n2l_pkg::t_opcode           opcode_Q101H;
    n2l_pkg::t_alu_op           r_type_alu_op_Q101H;
    n2l_pkg::t_alu_op           i_type_alu_op_Q101H;
    n2l_pkg::t_muldiv_op        muldiv_op_Q101H;
    n2l_pkg::t_atomic_op        atomic_op_Q101H;
    n2l_pkg::t_branch_kind      branch_kind_Q101H;
    n2l_pkg::t_mem_access_width mem_width_Q101H;

    logic is_r_type_Q101H;
    logic is_muldiv_Q101H;
    logic is_amo_opcode_Q101H;
    logic is_atomic_Q101H;
    logic is_i_type_Q101H;
    logic is_lui_Q101H;
    logic is_auipc_Q101H;
    logic is_branch_Q101H;
    logic is_load_Q101H;
    logic is_store_Q101H;
    logic is_jal_Q101H;
    logic is_jalr_Q101H;
    logic is_jump_Q101H;
    logic is_misc_mem_Q101H;
    logic is_fence_Q101H;
    logic is_fence_i_Q101H;
    logic is_system_Q101H;
    logic is_csr_Q101H;
    logic is_mret_Q101H;
    logic is_sret_Q101H;
    logic is_ecall_Q101H;
    logic is_ebreak_Q101H;
    logic is_wfi_Q101H;
    logic is_sfence_vma_Q101H;
    logic fetch_fault_Q101H;
    logic fetch_access_fault_Q101H;
    logic fetch_page_fault_Q101H;
    logic decode_legal_Q101H;
    logic is_alu_class_Q101H;
    logic is_writeback_op_Q101H;
    logic is_pc_relative_op_Q101H;
    logic uses_imm_operand_Q101H;
    logic alu_funct3_supported_Q101H;
    logic r_funct7_supported_Q101H;
    logic i_encoding_supported_Q101H;
    logic branch_funct3_supported_Q101H;
    logic load_funct3_supported_Q101H;
    logic store_funct3_supported_Q101H;
    logic jalr_funct3_supported_Q101H;
    logic csr_funct3_supported_Q101H;
    logic baseline_decode_legal_Q101H;
    logic misc_mem_encoding_supported_Q101H;

    logic [3:0] dmem_byte_en_Q103H;
    logic       dmem_sign_ext_Q103H;

    // The decode record staged down the pipe alongside the datapath payload
    n2l_pkg::t_dec_ctrl next_dec_ctrl_Q102H;
    n2l_pkg::t_dec_ctrl dec_ctrl_Q102H;
    n2l_pkg::t_dec_ctrl dec_ctrl_Q103H;
    n2l_pkg::t_dec_ctrl dec_ctrl_Q104H;
    n2l_pkg::t_dec_ctrl dec_ctrl_Q105H;

    logic next_ctrl_valid_Q102H;
    logic next_ctrl_valid_Q103H;
    // Registered slot valids; the effective ones exclude slots an older
    // replay is killing this cycle
    logic ctrl_valid_q_Q102H;
    logic ctrl_valid_q_Q103H;
    logic ctrl_valid_Q102H;
    logic ctrl_valid_Q103H;
    logic replay_Q104H;
    logic replay_flush;
    logic hint_valid;
    logic hint_miss;
    logic hint_write;
    logic walk_hold_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] hint_cause;
    logic [n2l_pkg::RV_XLEN-1:0] hint_value;
    logic [n2l_pkg::RV_ADDR_W-1:0] hint_pc;
    logic hint_slot_Q102H;
    logic q103_exc_Q103H;
    logic q103_unverified;
    logic guard_hazard_Q102H;
    logic xs_pma_fault;
    logic xs_ready_Q102H;
    logic ctrl_valid_Q104H;
    logic ctrl_valid_Q105H;

    logic is_branch_Q102H;
    logic is_jump_Q102H;
    logic is_muldiv_Q102H;
    logic is_atomic_Q102H;
    logic data_access_Q102H;
    logic data_access_writes_Q102H;
    logic muldiv_stall_Q102H;
    logic atomic_stall_Q102H;
    logic atomic_slot_Q102H;
    logic mmu_slot_Q102H;
    logic mmu_data_walk_Q102H;
    logic mmu_wait_Q102H;
    logic mmu_stall_Q102H;
    logic dmem_slot_Q102H;
    logic dmem_wait_Q102H;
    logic dmem_stall_Q102H;
    logic satp_access_Q102H;
    logic satp_write_Q102H;
    logic refetch_slot_Q102H;
    logic wfi_stall_Q102H;
    logic branch_taken_Q102H;
    logic transfer_taken_Q102H;
    logic predict_hit_Q102H;
    logic predict_not_taken_redirect_Q102H;
    n2l_pkg::t_bp_pred bp_pred_Q102H, next_bp_pred_Q102H;
    logic refetch_redirect_Q102H;
    logic pipe_data_access_Q102H;
    logic pipe_data_access_Q103H;
    logic trap_redirect_Q102H;
    logic trap_Q102H;
    logic trap_Q103H;
    logic trap_Q104H;
    logic trap_Q105H;
    logic [n2l_pkg::RV_XLEN-1:0] trap_cause_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0] trap_cause_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0] trap_cause_Q105H;
    logic flush_Q101H;
    logic load_use_hazard_Q102H;
    logic csr_counter_hazard_Q102H;
    logic irq_source_access_Q103H;
    logic irq_source_access_Q104H;
    logic irq_settle_hazard_Q102H;
    logic replay_stall_Q102H;
    logic stall_Q101H;
    logic pipe_hold;
    logic host_memory_inflight;
    logic advance_Q102H;
    logic retire_valid_Q105H;

    //----------------------------------------------------------
    // Instruction fields
    //----------------------------------------------------------

    assign opcode_bits_Q101H = instruction_Q101H[6:0];
    assign funct3_Q101H      = instruction_Q101H[14:12];
    assign funct7_Q101H      = instruction_Q101H[31:25];
    assign funct5_Q101H      = instruction_Q101H[31:27];
    assign opcode_Q101H      = n2l_pkg::t_opcode'(opcode_bits_Q101H);

    //----------------------------------------------------------
    // Funct3 classification and operation decode
    //----------------------------------------------------------

    // Legal funct3 encodings for R/I-type ALU ops
    always_comb begin
        unique case (funct3_Q101H)
            n2l_pkg::RV_FUNCT3_ADD_SUB,
            n2l_pkg::RV_FUNCT3_SLL,
            n2l_pkg::RV_FUNCT3_SLT,
            n2l_pkg::RV_FUNCT3_SLTU,
            n2l_pkg::RV_FUNCT3_XOR,
            n2l_pkg::RV_FUNCT3_SRL_SRA,
            n2l_pkg::RV_FUNCT3_OR,
            n2l_pkg::RV_FUNCT3_AND:     alu_funct3_supported_Q101H = 1'b1;
            default:           alu_funct3_supported_Q101H = 1'b0;
        endcase
    end

    // Legal funct3 encodings for branches (010 and 011 are reserved)
    always_comb begin
        unique case (funct3_Q101H)
            n2l_pkg::RV_FUNCT3_BEQ,
            n2l_pkg::RV_FUNCT3_BNE,
            n2l_pkg::RV_FUNCT3_BLT,
            n2l_pkg::RV_FUNCT3_BGE,
            n2l_pkg::RV_FUNCT3_BLTU,
            n2l_pkg::RV_FUNCT3_BGEU: branch_funct3_supported_Q101H = 1'b1;
            default:        branch_funct3_supported_Q101H = 1'b0;
        endcase
    end

    // R-type ALU operation (funct7[5] picks SUB over ADD and SRA over SRL)
    always_comb begin
        unique case (funct3_Q101H)
            n2l_pkg::RV_FUNCT3_ADD_SUB: r_type_alu_op_Q101H = funct7_Q101H[5] ? n2l_pkg::ALU_SUB : n2l_pkg::ALU_ADD;
            n2l_pkg::RV_FUNCT3_SLL:     r_type_alu_op_Q101H = n2l_pkg::ALU_SLL;
            n2l_pkg::RV_FUNCT3_SLT:     r_type_alu_op_Q101H = n2l_pkg::ALU_SLT;
            n2l_pkg::RV_FUNCT3_SLTU:    r_type_alu_op_Q101H = n2l_pkg::ALU_SLTU;
            n2l_pkg::RV_FUNCT3_XOR:     r_type_alu_op_Q101H = n2l_pkg::ALU_XOR;
            n2l_pkg::RV_FUNCT3_SRL_SRA: r_type_alu_op_Q101H = funct7_Q101H[5] ? n2l_pkg::ALU_SRA : n2l_pkg::ALU_SRL;
            n2l_pkg::RV_FUNCT3_OR:      r_type_alu_op_Q101H = n2l_pkg::ALU_OR;
            n2l_pkg::RV_FUNCT3_AND:     r_type_alu_op_Q101H = n2l_pkg::ALU_AND;
            default:           r_type_alu_op_Q101H = n2l_pkg::ALU_ADD;
        endcase
    end

    // I-type ALU operation (no SUB, but SRAI still uses funct7[5])
    always_comb begin
        unique case (funct3_Q101H)
            n2l_pkg::RV_FUNCT3_ADD_SUB: i_type_alu_op_Q101H = n2l_pkg::ALU_ADD;
            n2l_pkg::RV_FUNCT3_SLL:     i_type_alu_op_Q101H = n2l_pkg::ALU_SLL;
            n2l_pkg::RV_FUNCT3_SLT:     i_type_alu_op_Q101H = n2l_pkg::ALU_SLT;
            n2l_pkg::RV_FUNCT3_SLTU:    i_type_alu_op_Q101H = n2l_pkg::ALU_SLTU;
            n2l_pkg::RV_FUNCT3_XOR:     i_type_alu_op_Q101H = n2l_pkg::ALU_XOR;
            n2l_pkg::RV_FUNCT3_SRL_SRA: i_type_alu_op_Q101H = funct7_Q101H[5] ? n2l_pkg::ALU_SRA : n2l_pkg::ALU_SRL;
            n2l_pkg::RV_FUNCT3_OR:      i_type_alu_op_Q101H = n2l_pkg::ALU_OR;
            n2l_pkg::RV_FUNCT3_AND:     i_type_alu_op_Q101H = n2l_pkg::ALU_AND;
            default:           i_type_alu_op_Q101H = n2l_pkg::ALU_ADD;
        endcase
    end

    // RV32M operation (funct7 already selected the unit; funct3 names the op)
    always_comb begin
        unique case (funct3_Q101H)
            n2l_pkg::RV_FUNCT3_MUL:    muldiv_op_Q101H = n2l_pkg::MULDIV_MUL;
            n2l_pkg::RV_FUNCT3_MULH:   muldiv_op_Q101H = n2l_pkg::MULDIV_MULH;
            n2l_pkg::RV_FUNCT3_MULHSU: muldiv_op_Q101H = n2l_pkg::MULDIV_MULHSU;
            n2l_pkg::RV_FUNCT3_MULHU:  muldiv_op_Q101H = n2l_pkg::MULDIV_MULHU;
            n2l_pkg::RV_FUNCT3_DIV:    muldiv_op_Q101H = n2l_pkg::MULDIV_DIV;
            n2l_pkg::RV_FUNCT3_DIVU:   muldiv_op_Q101H = n2l_pkg::MULDIV_DIVU;
            n2l_pkg::RV_FUNCT3_REM:    muldiv_op_Q101H = n2l_pkg::MULDIV_REM;
            n2l_pkg::RV_FUNCT3_REMU:   muldiv_op_Q101H = n2l_pkg::MULDIV_REMU;
            default:          muldiv_op_Q101H = n2l_pkg::MULDIV_NONE;
        endcase
    end

    // RV32A operation (funct5 names it; bits [26:25] are the aq/rl ordering
    // hints, which are no-ops on this in-order single-master core)
    always_comb begin
        unique case (funct5_Q101H)
            n2l_pkg::RV_FUNCT5_LR:      atomic_op_Q101H = n2l_pkg::ATOMIC_LR;
            n2l_pkg::RV_FUNCT5_SC:      atomic_op_Q101H = n2l_pkg::ATOMIC_SC;
            n2l_pkg::RV_FUNCT5_AMOSWAP: atomic_op_Q101H = n2l_pkg::ATOMIC_SWAP;
            n2l_pkg::RV_FUNCT5_AMOADD:  atomic_op_Q101H = n2l_pkg::ATOMIC_ADD;
            n2l_pkg::RV_FUNCT5_AMOXOR:  atomic_op_Q101H = n2l_pkg::ATOMIC_XOR;
            n2l_pkg::RV_FUNCT5_AMOAND:  atomic_op_Q101H = n2l_pkg::ATOMIC_AND;
            n2l_pkg::RV_FUNCT5_AMOOR:   atomic_op_Q101H = n2l_pkg::ATOMIC_OR;
            n2l_pkg::RV_FUNCT5_AMOMIN:  atomic_op_Q101H = n2l_pkg::ATOMIC_MIN;
            n2l_pkg::RV_FUNCT5_AMOMAX:  atomic_op_Q101H = n2l_pkg::ATOMIC_MAX;
            n2l_pkg::RV_FUNCT5_AMOMINU: atomic_op_Q101H = n2l_pkg::ATOMIC_MINU;
            n2l_pkg::RV_FUNCT5_AMOMAXU: atomic_op_Q101H = n2l_pkg::ATOMIC_MAXU;
            default:                   atomic_op_Q101H = n2l_pkg::ATOMIC_NONE;
        endcase
    end

    // Load/store access width (the unsigned variants are load-only)
    always_comb begin
        unique case (funct3_Q101H)
            n2l_pkg::RV_FUNCT3_MEM_BYTE:   mem_width_Q101H = n2l_pkg::MEM_ACCESS_BYTE;
            n2l_pkg::RV_FUNCT3_MEM_HALF:   mem_width_Q101H = n2l_pkg::MEM_ACCESS_HALF;
            n2l_pkg::RV_FUNCT3_MEM_WORD:   mem_width_Q101H = n2l_pkg::MEM_ACCESS_WORD;
            n2l_pkg::RV_FUNCT3_MEM_BYTE_U: mem_width_Q101H = n2l_pkg::MEM_ACCESS_BYTE_U;
            n2l_pkg::RV_FUNCT3_MEM_HALF_U: mem_width_Q101H = n2l_pkg::MEM_ACCESS_HALF_U;
            default:              mem_width_Q101H = n2l_pkg::MEM_ACCESS_NONE;
        endcase
    end

    // Branch kind for rv_exe to evaluate in Q102H (branch funct3, not ALU funct3)
    always_comb begin
        unique case (funct3_Q101H)
            n2l_pkg::RV_FUNCT3_BEQ:  branch_kind_Q101H = n2l_pkg::BRANCH_BEQ;
            n2l_pkg::RV_FUNCT3_BNE:  branch_kind_Q101H = n2l_pkg::BRANCH_BNE;
            n2l_pkg::RV_FUNCT3_BLT:  branch_kind_Q101H = n2l_pkg::BRANCH_BLT;
            n2l_pkg::RV_FUNCT3_BGE:  branch_kind_Q101H = n2l_pkg::BRANCH_BGE;
            n2l_pkg::RV_FUNCT3_BLTU: branch_kind_Q101H = n2l_pkg::BRANCH_BLTU;
            n2l_pkg::RV_FUNCT3_BGEU: branch_kind_Q101H = n2l_pkg::BRANCH_BGEU;
            default:        branch_kind_Q101H = n2l_pkg::BRANCH_NONE;
        endcase
    end

    //----------------------------------------------------------
    // Main combinational logic
    //----------------------------------------------------------

    // RV32I decode plus RV32M, RV32A, and the bounded machine CSR and mret subset.
    assign is_r_type_Q101H = opcode_Q101H == n2l_pkg::OPCODE_R_OP;
    // RV32M shares the R-type opcode; every funct3 is defined under this funct7
    assign is_muldiv_Q101H = is_r_type_Q101H && (funct7_Q101H == n2l_pkg::RV_FUNCT7_MULDIV);
    // RV32A: only the word width exists on RV32, funct5 must name an
    // operation, and lr.w encodes rs2 = 0 (its src field is reserved zero)
    assign is_amo_opcode_Q101H = opcode_Q101H == n2l_pkg::OPCODE_AMO;
    assign is_atomic_Q101H =
        is_amo_opcode_Q101H && (funct3_Q101H == n2l_pkg::RV_FUNCT3_AMO_WORD) &&
        (atomic_op_Q101H != n2l_pkg::ATOMIC_NONE) &&
        ((atomic_op_Q101H != n2l_pkg::ATOMIC_LR) ||
         (instruction_Q101H[24:20] == n2l_pkg::RV_REG_ZERO));
    assign is_i_type_Q101H = opcode_Q101H == n2l_pkg::OPCODE_I_OP;
    assign is_lui_Q101H    = opcode_Q101H == n2l_pkg::OPCODE_LUI;
    assign is_auipc_Q101H  = opcode_Q101H == n2l_pkg::OPCODE_AUIPC;
    assign is_branch_Q101H = opcode_Q101H == n2l_pkg::OPCODE_BRANCH;
    assign is_load_Q101H   = opcode_Q101H == n2l_pkg::OPCODE_LOAD;
    assign is_store_Q101H  = opcode_Q101H == n2l_pkg::OPCODE_STORE;
    assign is_jal_Q101H    = opcode_Q101H == n2l_pkg::OPCODE_JAL;
    assign is_jalr_Q101H   = opcode_Q101H == n2l_pkg::OPCODE_JALR;
    assign is_jump_Q101H   = is_jal_Q101H || is_jalr_Q101H;
    assign is_misc_mem_Q101H = opcode_Q101H == n2l_pkg::OPCODE_MISC_MEM;
    assign is_fence_Q101H =
        is_misc_mem_Q101H && (funct3_Q101H == n2l_pkg::RV_FUNCT3_FENCE);
    assign is_fence_i_Q101H =
        is_misc_mem_Q101H && (funct3_Q101H == n2l_pkg::RV_FUNCT3_FENCE_I);
    assign misc_mem_encoding_supported_Q101H =
        is_fence_Q101H || is_fence_i_Q101H;
    assign is_system_Q101H = opcode_Q101H == n2l_pkg::OPCODE_SYSTEM;
    assign csr_funct3_supported_Q101H =
        (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRW)  ||
        (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRS)  ||
        (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRC)  ||
        (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRWI) ||
        (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRSI) ||
        (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRCI);
    assign is_csr_Q101H = is_system_Q101H && csr_funct3_supported_Q101H;
    // PRIV minor opcode: only the five exact encodings are legal; whether
    // mret/sret/wfi may execute in the current privilege is rv_csr's decision
    assign is_mret_Q101H   = instruction_Q101H == n2l_pkg::RV_INSN_MRET;
    assign is_sret_Q101H   = instruction_Q101H == n2l_pkg::RV_INSN_SRET;
    assign is_ecall_Q101H  = instruction_Q101H == n2l_pkg::RV_INSN_ECALL;
    assign is_ebreak_Q101H = instruction_Q101H == n2l_pkg::RV_INSN_EBREAK;
    // wfi waits in Q102H until an interrupt is pending and enabled in mie
    // (or none could ever be), then retires as a NOP
    assign is_wfi_Q101H    = instruction_Q101H == n2l_pkg::RV_INSN_WFI;
    // sfence.vma (rs1/rs2 are operands, rd must be zero) invalidates the
    // cached translations and refetches its successor; rv_csr checks TVM
    // and the privilege
    assign is_sfence_vma_Q101H =
        (instruction_Q101H & n2l_pkg::RV_INSN_SFENCE_VMA_MASK) == n2l_pkg::RV_INSN_SFENCE_VMA_MATCH;

    // A faulting fetch returns unspecified bits: decode nothing from them.
    // The page fault of the translation (12) outranks the access fault (1);
    // rv_if never reports both
    assign fetch_page_fault_Q101H   = instruction_valid_Q101H && imem_page_fault_Q101H;
    assign fetch_access_fault_Q101H = instruction_valid_Q101H && imem_access_fault_Q101H &&
                                      !imem_page_fault_Q101H;
    assign fetch_fault_Q101H = fetch_page_fault_Q101H || fetch_access_fault_Q101H;
    assign decode_legal_Q101H = baseline_decode_legal_Q101H && !fetch_fault_Q101H;


    assign is_alu_class_Q101H =
        is_r_type_Q101H || is_i_type_Q101H || is_lui_Q101H || is_auipc_Q101H;
    assign is_writeback_op_Q101H =
        decode_legal_Q101H &&
        (is_alu_class_Q101H || is_load_Q101H || is_jump_Q101H || is_csr_Q101H ||
         is_atomic_Q101H);
    assign is_pc_relative_op_Q101H =
        is_auipc_Q101H || is_branch_Q101H || is_jal_Q101H;
    // An lr/sc/amo address is rs1 + 0: the zero immediate rides the load path
    assign uses_imm_operand_Q101H =
        is_i_type_Q101H || is_lui_Q101H || is_auipc_Q101H || is_branch_Q101H ||
        is_load_Q101H || is_store_Q101H || is_jump_Q101H || is_atomic_Q101H;


    assign r_funct7_supported_Q101H =
        ((funct3_Q101H == n2l_pkg::RV_FUNCT3_ADD_SUB) ||
         (funct3_Q101H == n2l_pkg::RV_FUNCT3_SRL_SRA))
            ? ((funct7_Q101H == 7'b0000000) ||
               (funct7_Q101H == 7'b0100000))
            : (funct7_Q101H == 7'b0000000);
    assign i_encoding_supported_Q101H =
        (funct3_Q101H == n2l_pkg::RV_FUNCT3_SLL)
            ? (funct7_Q101H == 7'b0000000)
            : (funct3_Q101H == n2l_pkg::RV_FUNCT3_SRL_SRA)
                ? ((funct7_Q101H == 7'b0000000) ||
                   (funct7_Q101H == 7'b0100000)) : 1'b1;
    // Reserved load widths are 011/110/111; stores also reject the unsigned ones
    assign load_funct3_supported_Q101H  = mem_width_Q101H != n2l_pkg::MEM_ACCESS_NONE;
    assign store_funct3_supported_Q101H = (mem_width_Q101H == n2l_pkg::MEM_ACCESS_BYTE) ||
                                          (mem_width_Q101H == n2l_pkg::MEM_ACCESS_HALF) ||
                                          (mem_width_Q101H == n2l_pkg::MEM_ACCESS_WORD);
    assign jalr_funct3_supported_Q101H  = funct3_Q101H == 3'b000;

    assign baseline_decode_legal_Q101H =
        (is_r_type_Q101H && alu_funct3_supported_Q101H && r_funct7_supported_Q101H) ||
        is_muldiv_Q101H ||
        (is_i_type_Q101H && alu_funct3_supported_Q101H && i_encoding_supported_Q101H) ||
        is_lui_Q101H ||
        is_auipc_Q101H ||
        (is_branch_Q101H && branch_funct3_supported_Q101H) ||
        is_jal_Q101H ||
        (is_jalr_Q101H && jalr_funct3_supported_Q101H) ||
        (is_load_Q101H && load_funct3_supported_Q101H) ||
        (is_store_Q101H && store_funct3_supported_Q101H) ||
        is_atomic_Q101H ||
        is_csr_Q101H ||
        is_mret_Q101H ||
        is_sret_Q101H ||
        is_ecall_Q101H ||
        is_ebreak_Q101H ||
        is_wfi_Q101H ||
        is_sfence_vma_Q101H ||
        misc_mem_encoding_supported_Q101H;

    //----------------------------------------------------------
    // Control record construction
    //----------------------------------------------------------

    assign ctrl_valid_Q101H = instruction_valid_Q101H;

    assign dec_ctrl_Q101H.rd     = instruction_Q101H[11:7];
    assign dec_ctrl_Q101H.rs1    = instruction_Q101H[19:15];
    assign dec_ctrl_Q101H.rs2    = instruction_Q101H[24:20];
    assign dec_ctrl_Q101H.opcode = opcode_Q101H;

    // JALR and loads/stores/ALU/branch/atomics read rs1, and sfence.vma
    // its address (the rs2 ASID value is ignored: ASIDLEN = 0); only
    // R-type/branch/store/atomics need rs2
    assign dec_ctrl_Q101H.uses_rs1 =
        is_r_type_Q101H || is_i_type_Q101H || is_branch_Q101H ||
        is_load_Q101H || is_store_Q101H || is_jalr_Q101H || is_atomic_Q101H ||
        (is_csr_Q101H && !funct3_Q101H[2]) || is_sfence_vma_Q101H;
    assign dec_ctrl_Q101H.uses_rs2 =
        is_r_type_Q101H || is_branch_Q101H || is_store_Q101H || is_atomic_Q101H;

    assign dec_ctrl_Q101H.imm_sel =
        (is_i_type_Q101H || is_load_Q101H || is_jalr_Q101H) ? n2l_pkg::IMM_I_TYPE :
        (is_lui_Q101H || is_auipc_Q101H)                   ? n2l_pkg::IMM_U_TYPE :
        is_branch_Q101H                                    ? n2l_pkg::IMM_B_TYPE :
        is_store_Q101H                                     ? n2l_pkg::IMM_S_TYPE :
        is_jal_Q101H                                       ? n2l_pkg::IMM_J_TYPE :
                                                             n2l_pkg::IMM_ZERO;

    assign dec_ctrl_Q101H.decode_class = !decode_legal_Q101H ? n2l_pkg::CTRL_CLASS_ILLEGAL :
                                         is_muldiv_Q101H    ? n2l_pkg::CTRL_CLASS_MULDIV :
                                         is_atomic_Q101H    ? n2l_pkg::CTRL_CLASS_ATOMIC :
                                         is_alu_class_Q101H ? n2l_pkg::CTRL_CLASS_ALU :
                                         is_branch_Q101H    ? n2l_pkg::CTRL_CLASS_BRANCH :
                                         is_jump_Q101H      ? n2l_pkg::CTRL_CLASS_JUMP :
                                         is_load_Q101H      ? n2l_pkg::CTRL_CLASS_LOAD :
                                         is_store_Q101H     ? n2l_pkg::CTRL_CLASS_STORE :
                                         (is_system_Q101H || is_misc_mem_Q101H)
                                                             ? n2l_pkg::CTRL_CLASS_SYSTEM :
                                                              n2l_pkg::CTRL_CLASS_ILLEGAL;

    // LUI uses zero+imm, AUIPC/branch/JAL use PC+imm, JALR/ALU use rs1
    assign dec_ctrl_Q101H.sel_alu_in1 = is_lui_Q101H            ? n2l_pkg::ALU_SEL_ZERO :
                                        is_pc_relative_op_Q101H ? n2l_pkg::ALU_SEL_PC :
                                                                  n2l_pkg::ALU_SEL_RS1;
    assign dec_ctrl_Q101H.sel_alu_in2 = uses_imm_operand_Q101H ? n2l_pkg::ALU_SEL_IMM : n2l_pkg::ALU_SEL_RS2;

    assign dec_ctrl_Q101H.alu_op = is_r_type_Q101H ? r_type_alu_op_Q101H :
                                   is_i_type_Q101H ? i_type_alu_op_Q101H :
                                   is_lui_Q101H    ? n2l_pkg::ALU_PASS_B :
                                                     n2l_pkg::ALU_ADD;

    // The multiply/divide unit replaces the ALU result through WB_SEL_MULDIV
    assign dec_ctrl_Q101H.muldiv_op = is_muldiv_Q101H ? muldiv_op_Q101H : n2l_pkg::MULDIV_NONE;
    // The atomic unit does the same through WB_SEL_ATOMIC; it owns the bus
    // accesses, so the slot carries no mem_cmd of its own
    assign dec_ctrl_Q101H.atomic_op = (decode_legal_Q101H && is_atomic_Q101H)
                                      ? atomic_op_Q101H : n2l_pkg::ATOMIC_NONE;

    assign dec_ctrl_Q101H.branch_kind = (decode_legal_Q101H && is_branch_Q101H)
                                        ? branch_kind_Q101H :
                                        (decode_legal_Q101H && is_jump_Q101H)
                                        ? n2l_pkg::BRANCH_ALWAYS :
                                                          n2l_pkg::BRANCH_NONE;

    // The ALU computes rs1+imm as the access address for both directions
    assign dec_ctrl_Q101H.mem_cmd   = (decode_legal_Q101H && is_load_Q101H)
                                      ? n2l_pkg::MEM_CMD_READ :
                                      (decode_legal_Q101H && is_store_Q101H)
                                      ? n2l_pkg::MEM_CMD_WRITE :
                                                       n2l_pkg::MEM_CMD_NONE;
    // Atomics share funct3 010 with lw/sw, so their width decodes to WORD and
    // rv_exe applies the same alignment check
    assign dec_ctrl_Q101H.mem_width = (decode_legal_Q101H &&
                                      (is_load_Q101H || is_store_Q101H || is_atomic_Q101H))
                                          ? mem_width_Q101H : n2l_pkg::MEM_ACCESS_NONE;

    assign dec_ctrl_Q101H.wb_sel = !decode_legal_Q101H ? n2l_pkg::WB_SEL_NONE :
                                   is_load_Q101H      ? n2l_pkg::WB_SEL_MEM :
                                   is_jump_Q101H      ? n2l_pkg::WB_SEL_PC_PLUS4 :
                                   is_csr_Q101H       ? n2l_pkg::WB_SEL_CSR :
                                   is_muldiv_Q101H    ? n2l_pkg::WB_SEL_MULDIV :
                                   is_atomic_Q101H    ? n2l_pkg::WB_SEL_ATOMIC :
                                   is_alu_class_Q101H ? n2l_pkg::WB_SEL_ALU :
                                                        n2l_pkg::WB_SEL_NONE;
    assign dec_ctrl_Q101H.pc_sel = !decode_legal_Q101H ? n2l_pkg::PC_SEL_PLUS4 :
                                   is_branch_Q101H ? n2l_pkg::PC_SEL_BRANCH :
                                   is_jump_Q101H   ? n2l_pkg::PC_SEL_JUMP :
                                   is_mret_Q101H   ? n2l_pkg::PC_SEL_MRET :
                                   is_sret_Q101H   ? n2l_pkg::PC_SEL_SRET :
                                                     n2l_pkg::PC_SEL_PLUS4;

    assign dec_ctrl_Q101H.reg_write_en = is_writeback_op_Q101H;
    assign dec_ctrl_Q101H.csr_en       = is_csr_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.csr_op =
        ((funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRW) ||
         (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRWI)) ? n2l_pkg::CSR_OP_WRITE :
        ((funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRS) ||
         (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRSI)) ? n2l_pkg::CSR_OP_SET :
        ((funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRC) ||
         (funct3_Q101H == n2l_pkg::RV_FUNCT3_CSRRCI)) ? n2l_pkg::CSR_OP_CLEAR : n2l_pkg::CSR_OP_NONE;
    assign dec_ctrl_Q101H.csr_addr     = instruction_Q101H[31:20];
    assign dec_ctrl_Q101H.csr_imm_en   = is_csr_Q101H && funct3_Q101H[2];
    assign dec_ctrl_Q101H.csr_imm      = instruction_Q101H[19:15];
    assign dec_ctrl_Q101H.is_mret      = is_mret_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.is_sret      = is_sret_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.is_ecall     = is_ecall_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.is_ebreak    = is_ebreak_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.is_fence_i   = is_fence_i_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.is_wfi       = is_wfi_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.is_sfence_vma = is_sfence_vma_Q101H && !fetch_fault_Q101H;

    // Invalid opcodes are only flagged once a real instruction is present; a
    // fetch fault is reported on its own field so rv_exe can rank it first.
    assign dec_ctrl_Q101H.illegal_instruction =
        instruction_valid_Q101H && !baseline_decode_legal_Q101H && !fetch_fault_Q101H;
    assign dec_ctrl_Q101H.instruction_access_fault = fetch_access_fault_Q101H;
    assign dec_ctrl_Q101H.instruction_page_fault   = fetch_page_fault_Q101H;

    //----------------------------------------------------------
    // Hazard, redirect, and hold decisions
    //----------------------------------------------------------

    // Stop fetch immediately, but let an older memory operation retire in Q105H
    // before acknowledging the halt. Once acknowledged, every stage freezes.
    // An lr/sc/amo counts from Q102H on, so its read-modify-write sequence and
    // its effect record are never split by a hold; a page-table walk (for a
    // data slot or the fetch) counts the same way, so its PTE loads and the
    // bus response they consume are never split either
    assign pipe_data_access_Q102H =
        ctrl_valid_Q102H && ((dec_ctrl_Q102H.mem_cmd != n2l_pkg::MEM_CMD_NONE) ||
                             (dec_ctrl_Q102H.decode_class == n2l_pkg::CTRL_CLASS_ATOMIC));
    assign pipe_data_access_Q103H =
        ctrl_valid_Q103H && ((dec_ctrl_Q103H.mem_cmd != n2l_pkg::MEM_CMD_NONE) ||
                             (dec_ctrl_Q103H.decode_class == n2l_pkg::CTRL_CLASS_ATOMIC));
    assign host_memory_inflight =
        pipe_data_access_Q102H || pipe_data_access_Q103H || mmu_busy_Q102H ||
        (ctrl_valid_Q104H && ((dec_ctrl_Q104H.mem_cmd != n2l_pkg::MEM_CMD_NONE) ||
                              (dec_ctrl_Q104H.decode_class == n2l_pkg::CTRL_CLASS_ATOMIC))) ||
        (ctrl_valid_Q105H && ((dec_ctrl_Q105H.mem_cmd != n2l_pkg::MEM_CMD_NONE) ||
                              (dec_ctrl_Q105H.decode_class == n2l_pkg::CTRL_CLASS_ATOMIC)));
    assign debug_halt_ack = debug_halt_req && !host_memory_inflight;
    // Every stage freezes for a debug hold and while the data cache still owes
    // the Q105H word of a read (a cache miss being filled): no retire, no
    // writeback, no interrupt, no new access meanwhile
    assign pipe_hold = debug_halt_ack || mem_hold_Q105H;

    // Replay kill: the cycle after a Q103H slot was replayed, the younger
    // slots then in Q102H and Q103H are no longer valid (no side effect, no
    // retirement); the flush itself (redirect, bubbles) lands when the
    // pipeline advances
    assign ctrl_valid_Q102H = ctrl_valid_q_Q102H && !replay_Q104H;
    assign ctrl_valid_Q103H = ctrl_valid_q_Q103H && !replay_Q104H;
    assign replay_flush     = replay_Q104H && !pipe_hold;

    assign is_branch_Q102H = dec_ctrl_Q102H.decode_class == n2l_pkg::CTRL_CLASS_BRANCH;
    assign is_jump_Q102H   = dec_ctrl_Q102H.decode_class == n2l_pkg::CTRL_CLASS_JUMP;
    assign is_muldiv_Q102H = dec_ctrl_Q102H.decode_class == n2l_pkg::CTRL_CLASS_MULDIV;
    assign is_atomic_Q102H = dec_ctrl_Q102H.decode_class == n2l_pkg::CTRL_CLASS_ATOMIC;
    assign atomic_slot_Q102H = ctrl_valid_Q102H && is_atomic_Q102H;
    // Every data access of the slot (load, store, lr/sc/amo) and whether it
    // writes memory (sc.w and the amos need write permission like a store)
    assign data_access_Q102H = (dec_ctrl_Q102H.mem_cmd != n2l_pkg::MEM_CMD_NONE) || is_atomic_Q102H;
    assign data_access_writes_Q102H =
        (dec_ctrl_Q102H.mem_cmd == n2l_pkg::MEM_CMD_WRITE) ||
        (is_atomic_Q102H && (dec_ctrl_Q102H.atomic_op != n2l_pkg::ATOMIC_LR));
    // The re-execution of a replayed instruction is the first valid slot
    // after the replay's refetch
    assign hint_slot_Q102H = hint_valid && ctrl_valid_Q102H;
    // Held-slot translation (rv_mmu's registered answer): every lr/sc/amo
    // (the sequence needs its physical address before its first access,
    // under Bare/M too for the platform check of a registered address). An
    // ordinary load/store is translated in Q103H instead; a replayed miss
    // walks from the replay record while its instruction is refetched
    assign mmu_slot_Q102H = ctrl_valid_Q102H && is_atomic_Q102H;
    // A data walk owns the Q103H request slot for its PTE reads: every
    // Q102H slot waits while one is in flight (the replayed miss's own
    // re-execution included, which then finds its D-TLB entry)
    assign walk_hold_Q102H = ctrl_valid_Q102H && !mmu_slot_Q102H &&
                             (mmu_data_walk_Q102H || (hint_slot_Q102H && hint_miss));
    assign mmu_data_walk_Q102H = mmu_busy_Q102H && !mmu_fetch_walk_Q102H;
    // A satp read or write (legal or not: an illegal one traps instead) and
    // sfence.vma refetch their successor
    assign satp_access_Q102H = dec_ctrl_Q102H.csr_en &&
                               (dec_ctrl_Q102H.csr_addr == n2l_pkg::CSR_SATP);
    assign refetch_slot_Q102H = dec_ctrl_Q102H.is_fence_i || dec_ctrl_Q102H.is_sfence_vma ||
                                satp_access_Q102H;

    // A load in either memory stage has no result to forward. Its Execute
    // consumer repeats until the load reaches Q105 with a valid response.
    assign load_use_hazard_Q102H =
        (ctrl_valid_Q103H && (dec_ctrl_Q103H.mem_cmd == n2l_pkg::MEM_CMD_READ) &&
        (dec_ctrl_Q103H.rd != n2l_pkg::RV_REG_ZERO) &&
        ((dec_ctrl_Q102H.uses_rs1 && (dec_ctrl_Q102H.rs1 == dec_ctrl_Q103H.rd)) ||
         (dec_ctrl_Q102H.uses_rs2 && (dec_ctrl_Q102H.rs2 == dec_ctrl_Q103H.rd)))) ||
        (ctrl_valid_Q104H && (dec_ctrl_Q104H.mem_cmd == n2l_pkg::MEM_CMD_READ) &&
        (dec_ctrl_Q104H.rd != n2l_pkg::RV_REG_ZERO) &&
        ((dec_ctrl_Q102H.uses_rs1 && (dec_ctrl_Q102H.rs1 == dec_ctrl_Q104H.rd)) ||
         (dec_ctrl_Q102H.uses_rs2 && (dec_ctrl_Q102H.rs2 == dec_ctrl_Q104H.rd))));

    // Counter-file CSR state is architectural at retirement (minstret counts
    // Q105H commits and counter-file writes land when the writer retires), so
    // a counter-file access replays until every older instruction has retired
    // and reads/writes exactly the value the program order implies
    assign csr_counter_hazard_Q102H =
        ctrl_valid_Q102H && dec_ctrl_Q102H.csr_en &&
        n2l_pkg::csr_addr_counter_file(dec_ctrl_Q102H.csr_addr) &&
        (ctrl_valid_Q103H || ctrl_valid_Q104H || ctrl_valid_Q105H);

    // Unverified Q103H slot: a load/store whose late verdict (translation,
    // permission, platform window) is decided this cycle, or a slot carrying
    // a data-dependent exception. Until it leaves Q103H the Q102H slot may
    // not take an irrevocable effect, because the next cycle may kill it:
    // CSR access (its write lands at this edge; a read of mip/sip waits for
    // the line sample of a CLINT/PLIC access too), mret/sret/wfi, fence.i,
    // sfence.vma, ecall/ebreak, and a word that traps as illegal or
    // fetch-faulted. All of these are decode flops; ordinary instructions
    // proceed (a younger branch, multiply/divide or memory admission is
    // undone by the replay flush)
    assign q103_exc_Q103H = ctrl_valid_Q103H && !trap_Q103H && exc_pending_Q103H;
    assign q103_unverified = (ma_ctrl_Q103H.dmem_rd_en_Q103H || ma_ctrl_Q103H.dmem_wr_en_Q103H) ||
                             q103_exc_Q103H;
    assign guard_hazard_Q102H = ctrl_valid_Q102H && q103_unverified &&
        (dec_ctrl_Q102H.csr_en || dec_ctrl_Q102H.is_mret || dec_ctrl_Q102H.is_sret ||
         dec_ctrl_Q102H.is_wfi || dec_ctrl_Q102H.is_fence_i || dec_ctrl_Q102H.is_sfence_vma ||
         dec_ctrl_Q102H.is_ecall || dec_ctrl_Q102H.is_ebreak || dec_ctrl_Q102H.illegal_instruction ||
         dec_ctrl_Q102H.instruction_access_fault || dec_ctrl_Q102H.instruction_page_fault);

    // Interrupt-line settle: rv_csr samples the (write-through) interrupt
    // lines into mip at every edge instead of reading them live. A CLINT/PLIC
    // access in Q103H reaches mip at the next edge, while it is in Q104H: a
    // CSR read of mip waits for it (guard above), and no interrupt is taken
    // while it is unverified. A UART/PS2/mailbox access reaches mip one edge
    // later (the device registers its own line at the Q103H edge): the
    // Q102H slot replays while that access is in Q104H. The window is a
    // decode of the Q103H physical address registered into Q104H here
    assign irq_source_access_Q103H =
        (ma_ctrl_Q103H.dmem_rd_en_Q103H || ma_ctrl_Q103H.dmem_wr_en_Q103H) && !q103_replay && !q103_retry &&
        dmem_irq_source_window_Q103H;
    assign irq_settle_hazard_Q102H = ctrl_valid_Q102H && irq_source_access_Q104H;

    // Any replay reason holds Q101H/Q102H and suppresses Q102H side effects
    assign replay_stall_Q102H = load_use_hazard_Q102H || csr_counter_hazard_Q102H ||
                                irq_settle_hazard_Q102H || guard_hazard_Q102H;

    // Multi-cycle multiply/divide: the Q102H slot is held until the unit reports
    // its result, so the younger stages see bubbles meanwhile
    assign muldiv_stall_Q102H =
        ctrl_valid_Q102H && is_muldiv_Q102H && !muldiv_result_valid_Q102H;

    // Multi-cycle atomic: the lr/sc/amo slot is held the same way while
    // rv_atomic performs its read-modify-write on the bubbled Q103H request
    // slot. A slot that traps (misaligned or faulting address) never starts
    // the sequence and advances as the trap event at once
    assign atomic_stall_Q102H =
        atomic_slot_Q102H && !atomic_result_valid_Q102H && !csr_resp_Q102H.redirect;

    // Held-slot translation: an lr/sc/amo slot (or a replayed miss) is held
    // while rv_mmu captures its address, looks it up from that register, and
    // walks on a miss, reading its PTEs on the bubbled Q103H request slot;
    // the registered answer is the physical address (the slot then issues,
    // or starts its atomic sequence) or a page/access fault that rv_exe
    // ranks. mmu_wait_Q102H is the raw "translation not answered" term (free
    // of csr_resp_Q102H): the stall escapes on any redirect of the slot (a
    // synchronous trap or an accepted interrupt), which then never starts
    // its walk (mmu_data_req_valid_Q102H is withdrawn by the redirect)
    // A held lr/sc/amo registers the platform check of its physical address
    // together with its translation (rv_mmu presents the address being
    // answered to the check), so its access fault reaches the trap decision
    // from a flop
    `N2A_DFF_RST_EN(xs_pma_fault, dmem_access_fault_Q102H, clk, mmu_xs_answer, rst, 1'b0)
    assign xs_ready_Q102H  = mmu_result_valid_Q102H;
    assign mmu_wait_Q102H  = mmu_slot_Q102H && !xs_ready_Q102H;
    assign mmu_stall_Q102H = mmu_wait_Q102H && !csr_resp_Q102H.redirect;

    // Data-cache hold: a data-access slot whose address is final (its
    // operands settled, its translation answered) is held in Q102H while the
    // cache cannot answer next cycle's access (a line refill), exactly like
    // the walk hold above: dmem_wait_Q102H is the raw term, the stall escapes
    // on a redirect of the slot (a synchronous trap or an accepted interrupt:
    // its address is never accessed). The lookup that may start the refill is withdrawn
    // for a trapping, interrupted, or debug-held slot, so a faulting access
    // never touches the cache; the walker's PTE check looks up the same way
    // (an lr/sc/amo whose sequence has started is past its lookup: its
    // accesses were guaranteed at acceptance, and its DONE cycle must advance)
    assign dmem_slot_Q102H  = ctrl_valid_Q102H && data_access_Q102H && !replay_stall_Q102H &&
                              !walk_hold_Q102H &&
                              (!mmu_slot_Q102H || xs_ready_Q102H) &&
                              !(is_atomic_Q102H && atomic_busy_Q102H);
    assign dmem_wait_Q102H  = dmem_slot_Q102H && !dmem_ready_Q102H;
    assign dmem_stall_Q102H = dmem_wait_Q102H && !csr_resp_Q102H.redirect;
    assign dmem_lookup_Q102H = (dmem_slot_Q102H && !pipe_hold && !csr_resp_Q102H.redirect) ||
                               mmu_check_valid_Q102H;
    assign dmem_lookup_write_Q102H = !mmu_check_valid_Q102H &&
                                     (dec_ctrl_Q102H.mem_cmd == n2l_pkg::MEM_CMD_WRITE);
    assign dmem_lookup_pte_Q102H   = mmu_check_valid_Q102H;
    // An lr/sc/amo whose sequence has not started: the cache warms its line
    // up before rv_atomic's READ (which cannot be frozen). Not while the
    // walker's check owns the lookup (its PTE line is not the atomic's)
    assign dmem_lookup_atomic_Q102H = atomic_slot_Q102H && !atomic_busy_Q102H && !mmu_check_valid_Q102H &&
                                      xs_ready_Q102H;

    // wfi holds Q102H while some interrupt is enabled in mie but none is
    // pending; mstatus.MIE does not matter (a masked pending interrupt still
    // completes the wait), and a zero mie completes it at once because
    // nothing could ever end the wait. A wfi that is illegal in the current
    // privilege (U, or S under mstatus.TW) traps in its first Q102H cycle and
    // advances as the trap at once
    assign wfi_stall_Q102H =
        ctrl_valid_Q102H && dec_ctrl_Q102H.is_wfi && !csr_irq_Q102H.wfi_wakeup &&
        !csr_resp_Q102H.redirect;

    // Interrupt acceptance: the published pending interrupt (for M, or a
    // delegated one for S) is taken on a valid Q102H slot, which then
    // retires as the trap event with mepc/sepc = its PC (the first
    // un-retired instruction). Interrupts are asynchronous, so the decision
    // reads registered state only: the pending summary of rv_csr (CSR flops
    // and the registered lines), the slot's valid and decoded class, the
    // replay terms (flops), and the multiply/divide and walker state flops.
    // It never reads the slot's operands, address, translation, cache
    // readiness or access fault: the interrupt is taken before the
    // instruction executes, so it outranks every synchronous exception of
    // that instruction (which re-executes after xret and raises it then).
    // A replayed slot waits for its replay; a multiply/divide waits for its
    // result (the result is then dropped and the instruction re-executes
    // after mret); a wfi is never the interrupted instruction: it completes
    // and its successor takes the trap, so xepc = wfi + 4 as the spec
    // describes. An lr/sc/amo is likewise never interrupted: its memory
    // write cannot be dropped once the sequence has run, so the slot
    // completes and its successor takes the trap. A data walk in flight
    // (walker state, not the D-TLB answer) owns the Q103H request slot and
    // is never dropped by a redirect, so its slot completes the walk first.
    // The re-execution of a replayed miss waits for its walk from the record
    // (walk_hold, from the record and walker flops, also before that walk
    // has started): it is not interrupted until the walk has ended, so the
    // record is never consumed while its walk can still start. A slot
    // waiting for the data cache to admit it has had no side effect and is
    // interrupted at once, the redirect withdrawing its lookup. rv_csr
    // merges this request into csr_resp_Q102H.redirect/trap
    assign irq_take_Q102H =
        csr_irq_Q102H.pending && ctrl_valid_Q102H && !replay_stall_Q102H &&
        !muldiv_stall_Q102H && !mmu_data_walk_Q102H && !walk_hold_Q102H && !pipe_hold && !q103_unverified &&
        !dec_ctrl_Q102H.is_wfi && !is_atomic_Q102H;

    // Branch/jump taken detection - a stalled branch reads a pending load, so
    // its condition is not trustworthy until the replayed Q102H cycle. A held
    // slot (acknowledged debug halt, data-cache miss hold) does not redirect:
    // the fetch applies a redirect even while new fetches are stopped, so a
    // frozen slot redirects exactly once, when it advances after the hold
    assign transfer_taken_Q102H =
        ctrl_valid_Q102H && !replay_stall_Q102H && !pipe_hold && !csr_resp_Q102H.redirect &&
        !branch_target_misaligned_Q102H &&
        ((is_branch_Q102H && branch_cond_met_Q102H) || is_jump_Q102H);
    // Branch prediction check (n2l_if "Branch prediction"), against the
    // prediction carried with the slot: fetch already follows a taken
    // transfer whose predicted target is its resolved target, so it needs no
    // redirect; a taken transfer predicted otherwise redirects to its
    // target, and a branch predicted taken that resolves not taken redirects
    // to its successor (n2l_exe steers pc + 4 onto branch_target). A
    // predicted-taken word that is no transfer never reaches Q102H (decode
    // refetches its successor). branch_taken_Q102H is the branch redirect.
    assign predict_hit_Q102H = bp_pred_Q102H.taken &&
        (bp_pred_Q102H.target == control_target_Q102H[n2l_pkg::RV_ADDR_W-1:2]);
    assign predict_not_taken_redirect_Q102H =
        ctrl_valid_Q102H && !replay_stall_Q102H && !pipe_hold && !csr_resp_Q102H.redirect &&
        bp_pred_Q102H.taken && is_branch_Q102H && !branch_cond_met_Q102H;
    assign branch_taken_Q102H = (transfer_taken_Q102H && !predict_hit_Q102H) ||
                                predict_not_taken_redirect_Q102H;
    // Targets are word aligned (a misaligned one replays as a fault)
    logic [1:0] unused_control_target_offset;
    assign unused_control_target_offset = control_target_Q102H[1:0];

    // fence.i, sfence.vma, and a satp access refetch their successor: the
    // Q101H word was read before an older store in Q103H landed, or was
    // translated through the I-TLB before this slot invalidated it
    // or changed satp, so it is killed and fetched again from pc+4 (rv_exe
    // steers pc_plus4 onto branch_target for this slot). A slot that traps
    // (TVM, U-mode) redirects to the handler instead
    assign refetch_redirect_Q102H =
        ctrl_valid_Q102H && !replay_stall_Q102H && !csr_resp_Q102H.redirect && !pipe_hold &&
        refetch_slot_Q102H;

    // The CSR response already folds the accepted interrupt into redirect/trap
    assign trap_redirect_Q102H = csr_resp_Q102H.redirect && ctrl_valid_Q102H &&
                                 !replay_stall_Q102H && !pipe_hold;
    // An mret slot redirects without trapping unless an interrupt took it
    assign trap_Q102H = trap_redirect_Q102H && csr_resp_Q102H.trap;

    // A redirect kills the registered Decode word and the incoming Fetch word;
    // neither may advance into Execute or repopulate Decode on this edge.
    assign flush_Q101H = branch_taken_Q102H || refetch_redirect_Q102H ||
                         trap_redirect_Q102H || replay_flush;

    assign stall_Q101H   = replay_stall_Q102H || muldiv_stall_Q102H || mmu_stall_Q102H ||
                           dmem_stall_Q102H || atomic_stall_Q102H || wfi_stall_Q102H ||
                           walk_hold_Q102H;
    assign advance_Q102H = replay_flush ||
                           (!pipe_hold && !replay_stall_Q102H && !muldiv_stall_Q102H &&
                            !mmu_stall_Q102H && !dmem_stall_Q102H && !atomic_stall_Q102H &&
                            !wfi_stall_Q102H && !walk_hold_Q102H);

    // The prediction travels with its slot into Q102H
    assign next_bp_pred_Q102H = (flush_Q101H || !ctrl_valid_Q101H) ? '0 : bp_pred_Q101H;
    `N2A_DFF_RST_EN(bp_pred_Q102H, next_bp_pred_Q102H, clk, advance_Q102H, rst, '0)

    // Insert a bubble on flush (Q102H) and on stall (Q103H)
    assign next_dec_ctrl_Q102H   = flush_Q101H ? '0 : dec_ctrl_Q101H;
    assign next_ctrl_valid_Q102H = ctrl_valid_Q101H && !flush_Q101H;
    assign next_ctrl_valid_Q103H = ctrl_valid_Q102H && !replay_stall_Q102H &&
                                   !muldiv_stall_Q102H && !mmu_stall_Q102H &&
                                   !dmem_stall_Q102H && !atomic_stall_Q102H &&
                                   !wfi_stall_Q102H && !walk_hold_Q102H;

    // fence.i executes (its successor is refetched): the instruction cache
    // drops every line at this edge
    assign fence_i_Q102H = refetch_redirect_Q102H && dec_ctrl_Q102H.is_fence_i;

    //----------------------------------------------------------
    // Control pipeline
    //----------------------------------------------------------

    // Q101H -> Q102H: a replay (load-use, counter-file CSR), multiply/divide,
    // page-table walk, atomic, or wfi stall holds this stage, everything else
    // advances
    `N2A_DFF_RST_EN(dec_ctrl_Q102H, next_dec_ctrl_Q102H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(ctrl_valid_q_Q102H, next_ctrl_valid_Q102H, clk, advance_Q102H, rst, 1'b0)

    // Q102H -> Q103H
    logic pipe_advance;
    assign pipe_advance = !pipe_hold;
    // A UART/PS2/mailbox access moves on to Q104H with its slot
    `N2A_DFF_RST_EN(irq_source_access_Q104H, irq_source_access_Q103H, clk, pipe_advance, rst, 1'b0)
    `N2A_DFF_RST_EN(dec_ctrl_Q103H, dec_ctrl_Q102H, clk, pipe_advance, rst, '0)
    `N2A_DFF_RST_EN(ctrl_valid_q_Q103H, next_ctrl_valid_Q103H, clk, pipe_advance, rst, 1'b0)

    `N2A_DFF_RST_EN(trap_Q103H, trap_Q102H, clk, pipe_advance, rst, 1'b0)
    logic [n2l_pkg::RV_XLEN-1:0] next_trap_cause_Q103H;
    assign next_trap_cause_Q103H = csr_resp_Q102H.trap_cause;
    `N2A_DFF_RST_EN(trap_cause_Q103H, next_trap_cause_Q103H, clk, pipe_advance, rst, '0)
    // Q103H -> Q104H
    `N2A_DFF_RST_EN(dec_ctrl_Q104H, dec_ctrl_Q103H, clk, pipe_advance, rst, '0)
    `N2A_DFF_RST_EN(dec_ctrl_Q105H, dec_ctrl_Q104H, clk, pipe_advance, rst, '0)
    // A replayed Q103H slot leaves as a bubble
    logic next_ctrl_valid_Q104H;
    assign next_ctrl_valid_Q104H = ctrl_valid_Q103H && !q103_replay && !q103_retry;
    `N2A_DFF_RST_EN(ctrl_valid_Q104H, next_ctrl_valid_Q104H, clk, pipe_advance, rst, 1'b0)

    // Predictor training record: formed as the slot leaves Q102H (a slot
    // that traps there trains nothing), dropped with a replayed or killed
    // Q103H slot, and presented to n2l_if on the edge the slot leaves Q104H
    n2l_pkg::t_bp_train bp_train_Q103H, bp_train_Q104H, next_bp_train_Q103H, next_bp_train_Q104H;
    always_comb begin
        next_bp_train_Q103H = '0;
        next_bp_train_Q103H.valid  = next_ctrl_valid_Q103H && !trap_redirect_Q102H;
        next_bp_train_Q103H.pc     = pc_Q102H[n2l_pkg::RV_ADDR_W-1:2];
        next_bp_train_Q103H.target = control_target_Q102H[n2l_pkg::RV_ADDR_W-1:2];
        next_bp_train_Q103H.cti    = is_branch_Q102H || is_jump_Q102H;
        next_bp_train_Q103H.taken  = (is_branch_Q102H && branch_cond_met_Q102H) || is_jump_Q102H;
        next_bp_train_Q103H.call   = bp_pred_Q102H.call;
        next_bp_train_Q103H.ret    = bp_pred_Q102H.ret;
        next_bp_train_Q104H = bp_train_Q103H;
        next_bp_train_Q104H.valid = bp_train_Q103H.valid && next_ctrl_valid_Q104H;
    end
    `N2A_DFF_RST_EN(bp_train_Q103H, next_bp_train_Q103H, clk, pipe_advance, rst, '0)
    `N2A_DFF_RST_EN(bp_train_Q104H, next_bp_train_Q104H, clk, pipe_advance, rst, '0)


    // Replay marker and record. The marker kills the younger slots and
    // refetches the replayed PC in the next cycle; the record serves the
    // re-execution (the first valid Q102H slot after the refetch) and is
    // consumed when that slot leaves Q102H or traps
    logic next_replay_Q104H;
    assign next_replay_Q104H = ctrl_valid_Q103H && (q103_replay || q103_retry);
    `N2A_DFF_RST_EN(replay_Q104H, next_replay_Q104H, clk, pipe_advance, rst, 1'b0)
    logic hint_set;
    logic hint_consume;
    logic next_hint_valid;
    assign hint_set     = next_replay_Q104H && pipe_advance;
    assign hint_consume = hint_slot_Q102H && !pipe_hold &&
                          (next_ctrl_valid_Q103H || trap_redirect_Q102H);
    // A replayed miss walks from the record at once (overlapping the
    // refetch): a translation fills the D-TLB and ends the record (the
    // re-execution then hits in Q103H); a fault turns the record into that
    // fault for the re-execution
    logic hint_walk_fault;
    assign hint_walk_fault = mmu_replay_walk_end &&
                             (mmu_replay_walk_page_fault || mmu_replay_walk_access_fault);
    assign next_hint_valid = hint_set ? 1'b1 :
                             (hint_consume || (mmu_replay_walk_end && !hint_walk_fault)) ? 1'b0 : hint_valid;
    `N2A_DFF_RST(hint_valid, next_hint_valid, clk, rst)
    logic next_hint_miss;
    assign next_hint_miss = hint_set ? (q103_replay_miss && !q103_retry) : (mmu_replay_walk_end ? 1'b0 : hint_miss);
    `N2A_DFF_RST(hint_miss, next_hint_miss, clk, rst)
    // A retry hint (#304): the re-execution simply runs again
    logic hint_retry, next_hint_retry;
    assign next_hint_retry = hint_set ? (q103_retry && !q103_replay) : hint_retry;
    `N2A_DFF_RST(hint_retry, next_hint_retry, clk, rst)
    `N2A_DFF_RST_EN(hint_write, ma_ctrl_Q103H.dmem_wr_en_Q103H, clk, hint_set, rst, 1'b0)
    logic [n2l_pkg::RV_XLEN-1:0] next_hint_cause;
    assign next_hint_cause = hint_set ? q103_replay_cause :
        mmu_replay_walk_page_fault ? (hint_write ? n2l_pkg::CSR_MCAUSE_STORE_PAGE_FAULT
                                                 : n2l_pkg::CSR_MCAUSE_LOAD_PAGE_FAULT) :
                                     (hint_write ? n2l_pkg::CSR_MCAUSE_STORE_ACCESS_FAULT
                                                 : n2l_pkg::CSR_MCAUSE_LOAD_ACCESS_FAULT);
    `N2A_DFF_RST_EN(hint_cause, next_hint_cause, clk, hint_set || hint_walk_fault, rst, '0)
    `N2A_DFF_RST_EN(hint_value, q103_replay_value, clk, hint_set, rst, '0)
    `N2A_DFF_RST_EN(hint_pc, pc_Q103H, clk, hint_set, rst, '0)
    `N2A_DFF_RST_EN(ctrl_valid_Q105H, ctrl_valid_Q104H, clk, pipe_advance, rst, 1'b0)

    `N2A_DFF_RST_EN(trap_Q104H, trap_Q103H, clk, pipe_advance, rst, 1'b0)
    `N2A_DFF_RST_EN(trap_Q105H, trap_Q104H, clk, pipe_advance, rst, 1'b0)
    `N2A_DFF_RST_EN(trap_cause_Q104H, trap_cause_Q103H, clk, pipe_advance, rst, '0)
    `N2A_DFF_RST_EN(trap_cause_Q105H, trap_cause_Q104H, clk, pipe_advance, rst, '0)
    //----------------------------------------------------------
    // Commit qualification
    //----------------------------------------------------------

    // Only a real, non-speculative, non-held payload may retire (flushed and
    // stalled slots already cleared their valid bit upstream)
    assign retire_valid_Q105H = ctrl_valid_Q105H && !pipe_hold;

    //----------------------------------------------------------
    // Fetch-stage control
    //----------------------------------------------------------

    assign ready_Q101H = !pipe_hold && !stall_Q101H;

    assign if_ctrl.ready_Q100H                     = ready_Q101H && !debug_halt_req;
    assign if_ctrl.ready_Q101H                     = ready_Q101H;
    assign if_ctrl.sel_next_pc_branch_target_Q102H = branch_taken_Q102H ||
                                                     refetch_redirect_Q102H;

    // The replay refetch is older than anything in Q102H and wins
    assign if_ctrl.trap_redirect_Q102H             = trap_redirect_Q102H || replay_flush;
    assign if_ctrl.redirect_pc_Q102H               = replay_flush ? hint_pc : csr_resp_Q102H.redirect_pc;
    // Train on the edge the Q104H slot retires into Q105H; a trap empties
    // the return-address stack (the trapping slot or a discarded one may
    // have been predicted from it)
    always_comb begin
        if_ctrl.bp_train = bp_train_Q104H;
        if_ctrl.bp_train.valid = bp_train_Q104H.valid && ctrl_valid_Q104H && pipe_advance;
    end
    assign if_ctrl.ras_clear = trap_Q102H;
    //----------------------------------------------------------
    // Execute-stage control
    //----------------------------------------------------------

    assign exe_ctrl_Q102H.ready_Q102H = !pipe_hold;
    assign exe_ctrl_Q102H.replay_stall_Q102H = replay_stall_Q102H;

    assign exe_ctrl_Q102H.valid_Q102H = ctrl_valid_Q102H;
    // Source/destination indexes the forwarding unit in rv_exe compares
    assign exe_ctrl_Q102H.rs1_Q102H = dec_ctrl_Q102H.rs1;
    assign exe_ctrl_Q102H.rs2_Q102H = dec_ctrl_Q102H.rs2;
    assign exe_ctrl_Q102H.rd_Q103H  = dec_ctrl_Q103H.rd;
    assign exe_ctrl_Q102H.rd_Q104H  = dec_ctrl_Q104H.rd;
    assign exe_ctrl_Q102H.rd_Q105H  = dec_ctrl_Q105H.rd;

    // A Q103H load has no result yet, so it must never forward (the load-use
    // stall covers that case instead)
    assign exe_ctrl_Q102H.reg_write_en_Q103H =
        ctrl_valid_Q103H && !trap_Q103H && dec_ctrl_Q103H.reg_write_en &&
        (dec_ctrl_Q103H.mem_cmd != n2l_pkg::MEM_CMD_READ);
    assign exe_ctrl_Q102H.reg_write_en_Q104H =
        ctrl_valid_Q104H && !trap_Q104H && dec_ctrl_Q104H.reg_write_en &&
        (dec_ctrl_Q104H.mem_cmd != n2l_pkg::MEM_CMD_READ);
    assign exe_ctrl_Q102H.reg_write_en_Q105H =
        ctrl_valid_Q105H && !trap_Q105H && dec_ctrl_Q105H.reg_write_en;

    assign exe_ctrl_Q102H.sel_alu_in1_Q102H         = dec_ctrl_Q102H.sel_alu_in1;
    assign exe_ctrl_Q102H.sel_alu_in2_Q102H         = dec_ctrl_Q102H.sel_alu_in2;
    assign exe_ctrl_Q102H.alu_op_Q102H              = dec_ctrl_Q102H.alu_op;
    assign exe_ctrl_Q102H.muldiv_op_Q102H           = dec_ctrl_Q102H.muldiv_op;
    // The unit captures its operands on acceptance, so a pending load result
    // must land first; a debug-held slot does not start
    assign exe_ctrl_Q102H.muldiv_req_valid_Q102H    =
        ctrl_valid_Q102H && is_muldiv_Q102H && !replay_stall_Q102H && !pipe_hold;
    assign exe_ctrl_Q102H.atomic_op_Q102H           = dec_ctrl_Q102H.atomic_op;
    assign exe_ctrl_Q102H.branch_kind_Q102H         = dec_ctrl_Q102H.branch_kind;
    assign exe_ctrl_Q102H.mem_cmd_Q102H             = dec_ctrl_Q102H.mem_cmd;
    assign exe_ctrl_Q102H.mem_width_Q102H           = dec_ctrl_Q102H.mem_width;
    // JAL and JALR share PC_SEL_JUMP; only JALR forms the target from rs1+imm
    assign exe_ctrl_Q102H.is_jalr_Q102H = dec_ctrl_Q102H.opcode == n2l_pkg::OPCODE_JALR;
    assign exe_ctrl_Q102H.csr_en_Q102H              = dec_ctrl_Q102H.csr_en;
    assign exe_ctrl_Q102H.csr_op_Q102H              = dec_ctrl_Q102H.csr_op;
    assign exe_ctrl_Q102H.csr_addr_Q102H            = dec_ctrl_Q102H.csr_addr;
    assign exe_ctrl_Q102H.csr_imm_en_Q102H          = dec_ctrl_Q102H.csr_imm_en;
    assign exe_ctrl_Q102H.csr_imm_Q102H             = dec_ctrl_Q102H.csr_imm;
    assign exe_ctrl_Q102H.illegal_instruction_Q102H = dec_ctrl_Q102H.illegal_instruction;
    assign exe_ctrl_Q102H.instruction_access_fault_Q102H =
        dec_ctrl_Q102H.instruction_access_fault;
    assign exe_ctrl_Q102H.instruction_page_fault_Q102H = dec_ctrl_Q102H.instruction_page_fault;
    assign exe_ctrl_Q102H.is_mret_Q102H             = dec_ctrl_Q102H.is_mret;
    assign exe_ctrl_Q102H.is_sret_Q102H             = dec_ctrl_Q102H.is_sret;
    assign exe_ctrl_Q102H.is_ecall_Q102H            = dec_ctrl_Q102H.is_ecall;
    assign exe_ctrl_Q102H.is_ebreak_Q102H           = dec_ctrl_Q102H.is_ebreak;
    assign exe_ctrl_Q102H.refetch_Q102H             = refetch_slot_Q102H;
    assign exe_ctrl_Q102H.is_wfi_Q102H              = dec_ctrl_Q102H.is_wfi;
    assign exe_ctrl_Q102H.is_sfence_vma_Q102H       = dec_ctrl_Q102H.is_sfence_vma;
    assign exe_ctrl_Q102H.irq_take_Q102H            = irq_take_Q102H;
    assign exe_ctrl_Q102H.xs_slot_Q102H             = mmu_slot_Q102H;
    assign exe_ctrl_Q102H.xs_ready_Q102H            = xs_ready_Q102H;
    assign exe_ctrl_Q102H.xs_pma_fault_Q102H        = xs_pma_fault;
    assign exe_ctrl_Q102H.hint_fault_Q102H          = hint_slot_Q102H && !hint_miss && !hint_retry;
    assign exe_ctrl_Q102H.hint_cause_Q102H          = hint_cause;
    assign exe_ctrl_Q102H.hint_value_Q102H          = hint_value;
    assign exe_ctrl_Q102H.kill_Q102H                = replay_flush;
    assign exe_ctrl_Q102H.predicted_taken_Q102H     = bp_pred_Q102H.taken;

    //----------------------------------------------------------
    // Memory-stage control
    //----------------------------------------------------------

    assign ma_ctrl_Q103H.ready_Q103H      = !pipe_hold;
    assign ma_ctrl_Q103H.sel_wb_Q103H     = dec_ctrl_Q103H.wb_sel;
    assign ma_ctrl_Q103H.dmem_rd_en_Q103H =
        ctrl_valid_Q103H && !trap_Q103H &&
        (dec_ctrl_Q103H.mem_cmd == n2l_pkg::MEM_CMD_READ);
    assign ma_ctrl_Q103H.dmem_wr_en_Q103H =
        ctrl_valid_Q103H && !trap_Q103H &&
        (dec_ctrl_Q103H.mem_cmd == n2l_pkg::MEM_CMD_WRITE);

    // Byte enables are width-relative; the memory side shifts them by the access
    // offset, so this stays a pure decode of `mem_width`
    always_comb begin
        unique case (dec_ctrl_Q103H.mem_width)
            n2l_pkg::MEM_ACCESS_BYTE,
            n2l_pkg::MEM_ACCESS_BYTE_U: dmem_byte_en_Q103H = n2l_pkg::MEM_BYTE_EN_BYTE;
            n2l_pkg::MEM_ACCESS_HALF,
            n2l_pkg::MEM_ACCESS_HALF_U: dmem_byte_en_Q103H = n2l_pkg::MEM_BYTE_EN_HALF;
            n2l_pkg::MEM_ACCESS_WORD:   dmem_byte_en_Q103H = n2l_pkg::MEM_BYTE_EN_WORD;
            default:           dmem_byte_en_Q103H = n2l_pkg::MEM_BYTE_EN_NONE;
        endcase
    end

    // Only the signed narrow widths sign extend the returned load data
    assign dmem_sign_ext_Q103H = (dec_ctrl_Q103H.mem_width == n2l_pkg::MEM_ACCESS_BYTE) ||
                                 (dec_ctrl_Q103H.mem_width == n2l_pkg::MEM_ACCESS_HALF);

    assign ma_ctrl_Q103H.dmem_byte_en_Q103H  = dmem_byte_en_Q103H;
    assign ma_ctrl_Q103H.dmem_sign_ext_Q103H = dmem_sign_ext_Q103H;

    // A committed lr/sc/amo in Q103H publishes the effect rv_atomic recorded
    assign ma_ctrl_Q103H.atomic_Q103H =
        ctrl_valid_Q103H && !trap_Q103H &&
        (dec_ctrl_Q103H.decode_class == n2l_pkg::CTRL_CLASS_ATOMIC);
    assign ma_ctrl_Q103H.exc_Q103H = q103_exc_Q103H;
    // The atomic unit serves the Q102H slot: it starts once the slot's
    // operands are settled, its address is translated (the walker is not
    // holding it), the pipeline is not held, and the slot raised no
    // exception (a trapping lr/sc/amo never touches the bus)
    assign ma_ctrl_Q102H.ready_Q102H = !pipe_hold;
    assign ma_ctrl_Q102H.atomic_req_valid_Q102H =
        atomic_slot_Q102H && !replay_stall_Q102H && !mmu_stall_Q102H && !dmem_stall_Q102H &&
        !pipe_hold && !csr_resp_Q102H.redirect;
    assign ma_ctrl_Q102H.atomic_op_Q102H     = dec_ctrl_Q102H.atomic_op;
    assign ma_ctrl_Q102H.trap_redirect_Q102H = trap_redirect_Q102H;

    //----------------------------------------------------------
    // Translation control
    //----------------------------------------------------------

    // The D-TLB may answer the translated data slot once its operands are
    // final (no redirect term: the answer feeds the trap decision that
    // produces the redirect). While a read is held in Q105H
    // (mem_hold_Q105H) the value it forwards is not there yet, so the slot's
    // address is not final either: no answer, no walk, until the hold ends
    // (the whole pipeline is frozen meanwhile). The walker serves the slot
    // under the same acceptance terms as the atomic unit and returns to idle
    // when the slot leaves Q102H
    assign mmu_ctrl.data_slot_Q102H = mmu_slot_Q102H;
    // The replayed miss's walk: requested from the record while the walker
    // is free and the data cache is not refilling (a PTE read could not be
    // answered); a dropped walk is requested again
    assign mmu_replay_walk_req   = hint_valid && hint_miss && !pipe_hold && !dmem_busy_Q102H &&
                                   !mmu_busy_Q102H;
    assign mmu_replay_walk_vaddr = hint_value;
    assign mmu_replay_walk_write = hint_write;
    assign mmu_ctrl.hold_Q102H = pipe_hold || replay_stall_Q102H;
    // Neither walk starts while the data cache refills (a PTE read could not
    // be answered and the walk would only be dropped again)
    assign mmu_data_req_valid_Q102H =
        mmu_slot_Q102H && !replay_stall_Q102H && !pipe_hold && !csr_resp_Q102H.redirect &&
        !dmem_busy_Q102H;
    assign mmu_ctrl.data_write_Q102H = data_access_writes_Q102H;
    assign mmu_ctrl.advance_Q102H    = advance_Q102H;
    // The fetch may use the walker only while no data access can reach the
    // Q103H bus slot during the walk: none in Q102H (a data slot there wins
    // the walker anyway) and none in Q103H, no atomic sequence, and nothing
    // younger can arrive because the missing fetch is Q101H's bubble; a
    // redirect meanwhile drops the walk (rv_mmu). Not while debug halt is
    // requested, so the halt is acknowledged with the bus idle
    assign mmu_fetch_req_valid_Q100H =
        fetch_miss_Q100H && !ctrl_valid_Q101H && !pipe_data_access_Q102H && !pipe_data_access_Q103H &&
        !ctrl_valid_Q104H && !ctrl_valid_Q105H &&
        !atomic_busy_Q102H && !debug_halt_req && !flush_Q101H && !dmem_busy_Q102H;
    // The PTE the walker is about to read is not in the data cache: the walk
    // is dropped, the cache refills the line, and the still-held request
    // walks again once the refill landed (MAS_cache.md "Walker PTE reads")
    // (the late miss of a PTE read counts only while the walker still walks:
    // a redirect-killed fetch walk issues its PTE read and returns to idle,
    // so that read's miss must not raise a retry, MAS_mmu.md; mmu_busy is a
    // walker state flop)
    assign mmu_pte_retry_Q102H = (mmu_check_valid_Q102H && !dmem_ready_Q102H) ||
                                 (dmem_pte_retry_Q105H && mmu_busy_Q102H);
    // sfence.vma and a satp write invalidate both TLBs the cycle they reach
    // Q102H with final operands (MAS.md "TLB invalidation"); a satp read
    // invalidates nothing. The form is decoded from the register indices:
    // rs1 != x0 limits the drop to entries covering rs1, rs2 != x0 to
    // non-global entries (ASIDLEN = 0, so the rs2 value is ignored), and a
    // satp write drops the non-global entries. The trapping case (TVM, U
    // mode) invalidates too: an invalidation is architecturally invisible,
    // and the term must not depend on csr_resp_Q102H.redirect, which the
    // D-TLB answer of rv_mmu feeds through the page-fault trap (the
    // invalidation gates that answer in DONE)
    assign satp_write_Q102H = satp_access_Q102H &&
                              ((dec_ctrl_Q102H.csr_op == n2l_pkg::CSR_OP_WRITE) ||
                               (dec_ctrl_Q102H.rs1 != n2l_pkg::RV_REG_ZERO));
    assign mmu_ctrl.inval_Q102H =
        ctrl_valid_Q102H && !replay_stall_Q102H && !pipe_hold &&
        (dec_ctrl_Q102H.is_sfence_vma || satp_write_Q102H);
    assign mmu_ctrl.inval_by_addr_Q102H   = dec_ctrl_Q102H.is_sfence_vma &&
                                            (dec_ctrl_Q102H.rs1 != n2l_pkg::RV_REG_ZERO);
    assign mmu_ctrl.inval_nonglobal_Q102H = !dec_ctrl_Q102H.is_sfence_vma ||
                                            (dec_ctrl_Q102H.rs2 != n2l_pkg::RV_REG_ZERO);

    //----------------------------------------------------------
    // Writeback-stage control
    //----------------------------------------------------------

    // A register write is only allowed on a payload that actually retires
    assign wb_ctrl_Q105H.ready_Q105H        = !pipe_hold;
    assign wb_ctrl_Q105H.sel_wb_Q105H       = dec_ctrl_Q105H.wb_sel;
    assign wb_ctrl_Q105H.rd_Q105H           = dec_ctrl_Q105H.rd;
    assign wb_ctrl_Q105H.reg_write_en_Q105H = retire_valid_Q105H &&
                                               !trap_Q105H && dec_ctrl_Q105H.reg_write_en;
    assign wb_ctrl_Q105H.trap_Q105H = trap_Q105H;
    assign wb_ctrl_Q105H.trap_cause_Q105H = trap_Q105H ? trap_cause_Q105H : '0;
    assign wb_ctrl_Q105H.retire_valid_Q105H = retire_valid_Q105H;

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(n2l_ctrl_branch_taken_known, clk, rst, branch_taken_Q102H)
    // A predicted-taken slot is a transfer, or an illegal branch/jalr encoding that traps
    `N2A_ASSERT_ERROR(n2l_ctrl_predicted_slot_is_transfer, clk, rst, (ctrl_valid_Q102H && bp_pred_Q102H.taken) |->
                 (is_branch_Q102H || is_jump_Q102H || dec_ctrl_Q102H.illegal_instruction))
    `N2A_ASSERT_ERROR_KNOWN(n2l_ctrl_retire_valid_known, clk, rst, retire_valid_Q105H)

    // A branch redirect and a replay stall must not fight over the same slot.
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_no_redirect_during_stall, clk, rst,
                       (branch_taken_Q102H || trap_redirect_Q102H) &&
                       (replay_stall_Q102H || muldiv_stall_Q102H || mmu_stall_Q102H ||
                        dmem_stall_Q102H || atomic_stall_Q102H || wfi_stall_Q102H))
    // A counter-file access only leaves Q102H once the retire path is drained
    `N2A_ASSERT_ERROR(n2l_ctrl_csr_counter_access_drained, clk, rst,
                 (ctrl_valid_Q102H && dec_ctrl_Q102H.csr_en &&
                  n2l_pkg::csr_addr_counter_file(dec_ctrl_Q102H.csr_addr) &&
                  !csr_counter_hazard_Q102H) |->
                     (!ctrl_valid_Q103H && !ctrl_valid_Q104H && !ctrl_valid_Q105H))
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_no_competing_redirects, clk, rst,
                       branch_taken_Q102H && trap_redirect_Q102H)
    // A refetch slot is neither a branch nor a trap, so its redirect never
    // competes; a TLB invalidation always kills the Q101H word (the refetch
    // of an executing sfence.vma/satp write, or the trap redirect of one that
    // traps)
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_refetch_redirect_alone, clk, rst,
                       refetch_redirect_Q102H &&
                       (branch_taken_Q102H || trap_redirect_Q102H))
    `N2A_ASSERT_ERROR(n2l_ctrl_inval_is_refetch, clk, rst,
                 mmu_ctrl.inval_Q102H |-> ((refetch_redirect_Q102H || trap_redirect_Q102H) && flush_Q101H))
    // sfence.vma and a satp access that execute always refetch their
    // successor, so no word translated before them survives in Q101H; the
    // fence and a satp write also invalidate
    `N2A_ASSERT_ERROR(n2l_ctrl_sfence_refetches, clk, rst,
                 (ctrl_valid_Q102H && (dec_ctrl_Q102H.is_sfence_vma || satp_access_Q102H) &&
                  !replay_stall_Q102H && !csr_resp_Q102H.redirect && !pipe_hold) |->
                     (refetch_redirect_Q102H &&
                      (mmu_ctrl.inval_Q102H == (dec_ctrl_Q102H.is_sfence_vma || satp_write_Q102H))))
    // The word younger than a trap/mret redirect never becomes a valid Q102H
    // slot: the flushed Q101H bubble is what arrives in Q102H next cycle
    `N2A_ASSERT_ERROR(n2l_ctrl_trap_kills_younger, clk, rst,
                 trap_redirect_Q102H |=> !ctrl_valid_Q102H)
    // A faulting fetch decodes to an inert control record with one cause
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_fetch_fault_one_cause, clk, rst,
                       dec_ctrl_Q101H.instruction_access_fault &&
                       dec_ctrl_Q101H.instruction_page_fault)
    `N2A_ASSERT_ERROR(n2l_ctrl_fetch_fault_decodes_inert, clk, rst,
                 (dec_ctrl_Q101H.instruction_access_fault ||
                  dec_ctrl_Q101H.instruction_page_fault) |->
                     ((dec_ctrl_Q101H.decode_class == n2l_pkg::CTRL_CLASS_ILLEGAL) &&
                      !dec_ctrl_Q101H.csr_en && !dec_ctrl_Q101H.reg_write_en &&
                      (dec_ctrl_Q101H.mem_cmd == n2l_pkg::MEM_CMD_NONE) &&
                      (dec_ctrl_Q101H.branch_kind == n2l_pkg::BRANCH_NONE)))
    `N2A_ASSERT_ERROR_KNOWN(n2l_ctrl_csr_irq_known, clk, rst, csr_irq_Q102H)
    // An accepted interrupt is a trap redirect of that slot and kills the
    // younger Q101H word like every other trap
    `N2A_ASSERT_ERROR(n2l_ctrl_irq_take_is_trap_redirect, clk, rst,
                 irq_take_Q102H |-> (trap_redirect_Q102H && trap_Q102H))
    `N2A_ASSERT_ERROR(n2l_ctrl_irq_take_kills_younger, clk, rst,
                 irq_take_Q102H |=> !ctrl_valid_Q102H)
    // A pending enabled interrupt also ends any wfi wait
    `N2A_ASSERT_ERROR(n2l_ctrl_wfi_wakes_on_pending, clk, rst,
                 (ctrl_valid_Q102H && dec_ctrl_Q102H.is_wfi && csr_irq_Q102H.pending) |->
                     !wfi_stall_Q102H)
    // A waiting wfi holds its slot and never redirects
    `N2A_ASSERT_ERROR_STABLE_WHEN(n2l_ctrl_ctrl_stable_while_wfi_stalled, clk, rst,
                             wfi_stall_Q102H, dec_ctrl_Q102H)

    // Every redirect the fetch may apply belongs to a valid execute slot that
    // advances this cycle: none during a hold, a stall or a bubble, so the
    // redirect is consumed together with its slot (the fetch applies it even
    // while ready_Q100H is low for a debug drain)
    `N2A_ASSERT_ERROR(n2l_ctrl_redirect_consumes_slot, clk, rst,
                 (branch_taken_Q102H || refetch_redirect_Q102H || trap_redirect_Q102H) |->
                     (ctrl_valid_Q102H && advance_Q102H && !pipe_hold))

    // Debug hold must neither retire nor write architectural state.
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_no_retire_while_held, clk, rst,
                       pipe_hold && retire_valid_Q105H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(n2l_ctrl_ctrl_stable_while_held, clk, rst,
                             pipe_hold, dec_ctrl_Q105H)

    // A stalled Q102H slot must hold its control payload, not mutate it.
    `N2A_ASSERT_ERROR_STABLE_WHEN(n2l_ctrl_ctrl_stable_while_stalled, clk, rst,
                             replay_stall_Q102H, dec_ctrl_Q102H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(n2l_ctrl_ctrl_stable_while_muldiv_stalled, clk, rst,
                             muldiv_stall_Q102H, dec_ctrl_Q102H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(n2l_ctrl_ctrl_stable_while_atomic_stalled, clk, rst,
                             atomic_stall_Q102H, dec_ctrl_Q102H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(n2l_ctrl_ctrl_stable_while_mmu_stalled, clk, rst,
                             mmu_stall_Q102H, dec_ctrl_Q102H)
    // The data-cache hold behaves like the walk hold: the slot keeps
    // its control, Q103H is a bubble from the next cycle, no interrupt is
    // taken while the slot waits, a lookup that may refill is never that of
    // a trapping or interrupted slot, and no walk starts into a refill
    `N2A_ASSERT_ERROR_STABLE_WHEN(n2l_ctrl_ctrl_stable_while_dmem_stalled, clk, rst,
                             dmem_stall_Q102H, dec_ctrl_Q102H)
    `N2A_ASSERT_ERROR(n2l_ctrl_dmem_stall_holds_bubble, clk, rst,
                 $past(dmem_stall_Q102H && !pipe_hold) |-> !ctrl_valid_Q103H)
    // The interrupt decision never runs ahead of a device access whose
    // effect on the interrupt lines has not reached mip yet, nor ahead of an
    // older access whose late verdict is still open
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_irq_before_lines_settle, clk, rst,
                       irq_take_Q102H && (q103_unverified || irq_source_access_Q104H))
    // Nothing irrevocable happens in Q102H while an older Q103H access is
    // unverified: no CSR write, xRET, trap, TLB invalidation or fence.i
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_no_irrevocable_behind_unverified, clk, rst,
                       q103_unverified &&
                       (trap_redirect_Q102H || mmu_ctrl.inval_Q102H || fence_i_Q102H ||
                        (ctrl_valid_Q102H && dec_ctrl_Q102H.csr_en && !replay_stall_Q102H)))
    // A replay kills its younger slots and refetches the replayed PC; the
    // re-execution is exactly that PC
    `N2A_ASSERT_ERROR(n2l_ctrl_replay_refetches, clk, rst,
                 replay_flush |-> (flush_Q101H && advance_Q102H))
    `N2A_ASSERT_ERROR(n2l_ctrl_replay_reexecutes_pc, clk, rst,
                 hint_slot_Q102H |-> (pc_Q102H == hint_pc))
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_replayed_slot_retires, clk, rst,
                       next_replay_Q104H && next_ctrl_valid_Q104H)
    // A slot waiting for its translation to start is released by an
    // accepted interrupt and starts no walk
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_irq_starts_data_walk, clk, rst,
                       irq_take_Q102H && mmu_data_req_valid_Q102H)
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_dmem_lookup_redirected, clk, rst,
                       dmem_lookup_Q102H && !mmu_check_valid_Q102H && csr_resp_Q102H.redirect)
    `N2A_ASSERT_ERROR(n2l_ctrl_dmem_redirect_releases_waiting_slot, clk, rst,
                 (dmem_wait_Q102H && csr_resp_Q102H.redirect) |-> (advance_Q102H || pipe_hold))
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_walk_started_while_dcache_busy, clk, rst,
                       (mmu_data_req_valid_Q102H || mmu_fetch_req_valid_Q100H) &&
                       dmem_busy_Q102H)
    `N2A_ASSERT_ERROR(n2l_ctrl_fence_i_is_refetch, clk, rst,
                 fence_i_Q102H |-> (refetch_redirect_Q102H && flush_Q101H))

    // The multiply/divide unit only works for the held Q102H slot, and that
    // slot waits for the whole run.
    `N2A_ASSERT_ERROR(n2l_ctrl_muldiv_busy_stalls, clk, rst,
                 (muldiv_busy_Q102H && !muldiv_result_valid_Q102H && !replay_Q104H) |-> muldiv_stall_Q102H)
    `N2A_ASSERT_ERROR(n2l_ctrl_muldiv_result_matches_slot, clk, rst,
                 (muldiv_result_valid_Q102H && !replay_Q104H) |-> (ctrl_valid_Q102H && is_muldiv_Q102H))
    // A taken result leaves Q102H in the same cycle the unit returns to idle.
    `N2A_ASSERT_ERROR(n2l_ctrl_muldiv_result_advances, clk, rst,
                 (muldiv_result_valid_Q102H && !pipe_hold) |-> advance_Q102H)

    // The atomic unit only works for the held lr/sc/amo slot, that slot waits
    // for the whole sequence, and a taken result advances it at once.
    `N2A_ASSERT_ERROR(n2l_ctrl_atomic_busy_stalls, clk, rst,
                 (atomic_busy_Q102H && !atomic_result_valid_Q102H) |-> atomic_stall_Q102H)
    `N2A_ASSERT_ERROR(n2l_ctrl_atomic_result_matches_slot, clk, rst,
                 atomic_result_valid_Q102H |-> atomic_slot_Q102H)
    `N2A_ASSERT_ERROR(n2l_ctrl_atomic_result_advances, clk, rst,
                 (atomic_result_valid_Q102H && !pipe_hold) |-> advance_Q102H)
    // Structural atomicity: while the unit runs, Q103H is a bubble (no other
    // core access can reach the bus) and the slot is never redirected or
    // interrupted (its memory write could not be undone).
    `N2A_ASSERT_ERROR(n2l_ctrl_atomic_busy_holds_bubble, clk, rst,
                 atomic_busy_Q102H |-> !ctrl_valid_Q103H)
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_atomic_busy_redirects, clk, rst,
                       atomic_busy_Q102H &&
                       (trap_redirect_Q102H || branch_taken_Q102H || irq_take_Q102H))

    // The data walk only works for the held translated slot; while it reads
    // PTEs Q103H is a bubble (its reads own the request slot) and the slot is
    // neither redirected nor interrupted; the atomic sequence of the same
    // slot starts only after its registered translation, which lets the
    // slot leave Q102H (or start its atomic sequence) unless debug holds the
    // pipe.
    `N2A_ASSERT_ERROR(n2l_ctrl_mmu_busy_stalls, clk, rst,
                 (mmu_data_walk_Q102H && !mmu_result_valid_Q102H && ctrl_valid_Q102H) |->
                     (mmu_stall_Q102H || walk_hold_Q102H))
    // (a held slot killed by an older replay leaves its answer for one cycle)
    `N2A_ASSERT_ERROR(n2l_ctrl_mmu_result_matches_slot, clk, rst,
                 (mmu_result_valid_Q102H && !replay_Q104H) |-> mmu_slot_Q102H)
    // An interrupt is never taken while the walker serves the data slot (the
    // gate reads the walker state flop, not the D-TLB answer): the slot
    // completes its walk first. A synchronous trap redirect on a slot still waiting
    // for its translation releases the slot (it leaves as the trap) instead
    // of holding it, and so does an interrupt accepted before the walk
    // starts (the loop-free gates keep both)
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_irq_during_data_walk, clk, rst,
                       irq_take_Q102H && mmu_data_walk_Q102H)
    `N2A_ASSERT_ERROR(n2l_ctrl_redirect_releases_waiting_slot, clk, rst,
                 (mmu_wait_Q102H && csr_resp_Q102H.redirect) |-> (advance_Q102H || pipe_hold))
    `N2A_ASSERT_ERROR(n2l_ctrl_mmu_walk_holds_bubble, clk, rst,
                 (mmu_data_walk_Q102H && !mmu_result_valid_Q102H) |-> !ctrl_valid_Q103H)
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_mmu_walk_redirects, clk, rst,
                       mmu_data_walk_Q102H && !mmu_result_valid_Q102H &&
                       (trap_redirect_Q102H || branch_taken_Q102H || irq_take_Q102H))
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_atomic_starts_before_translation, clk, rst,
                       ma_ctrl_Q102H.atomic_req_valid_Q102H && mmu_stall_Q102H)
    `N2A_ASSERT_ERROR(n2l_ctrl_mmu_result_advances, clk, rst,
                 (mmu_slot_Q102H && xs_ready_Q102H && !pipe_hold && !replay_stall_Q102H) |->
                     (advance_Q102H || ma_ctrl_Q102H.atomic_req_valid_Q102H || atomic_busy_Q102H ||
                      dmem_stall_Q102H))
    // A fetch walk never runs while a data access occupies Q102H or Q103H
    // (the bus slot its PTE loads need): none is there when it is granted,
    // the missing fetch is Q101H's bubble, and a redirect that could bring
    // one drops the walk. A fetch walk is never granted into a redirect.
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_fetch_walk_with_data_in_pipe, clk, rst,
                       mmu_fetch_walk_Q102H &&
                       (pipe_data_access_Q102H || pipe_data_access_Q103H))
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_fetch_walk_granted_into_redirect, clk, rst,
                       mmu_fetch_req_valid_Q100H && flush_Q101H)

    // The memory command is one direction at a time.
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_no_dual_dmem_command, clk, rst,
                       ma_ctrl_Q103H.dmem_rd_en_Q103H &&
                       ma_ctrl_Q103H.dmem_wr_en_Q103H)
    `N2A_ASSERT_ERROR(n2l_ctrl_trap_suppresses_dmem, clk, rst,
                 trap_Q103H |->
                    (!ma_ctrl_Q103H.dmem_rd_en_Q103H &&
                     !ma_ctrl_Q103H.dmem_wr_en_Q103H))
    `N2A_ASSERT_ERROR(n2l_ctrl_trap_suppresses_writeback, clk, rst,
                 trap_Q105H |-> !wb_ctrl_Q105H.reg_write_en_Q105H)



    // Every issued access must name a width, so the memory side has byte lanes.
    `N2A_ASSERT_ERROR(n2l_ctrl_dmem_byte_en_legal, clk, rst,
                 (ma_ctrl_Q103H.dmem_rd_en_Q103H ||
                  ma_ctrl_Q103H.dmem_wr_en_Q103H) |->
                     (dmem_byte_en_Q103H != n2l_pkg::MEM_BYTE_EN_NONE))

    // A store has no destination register.
    `N2A_ASSERT_ERROR_NEVER(n2l_ctrl_no_store_writeback, clk, rst,
                       (dec_ctrl_Q105H.decode_class == n2l_pkg::CTRL_CLASS_STORE) &&
                       wb_ctrl_Q105H.reg_write_en_Q105H)

    // Passive PMON observations; no event feeds functional control.
    always_comb begin
        pmon_events = '0;
        pmon_events.load_use_hold = ctrl_valid_Q102H && load_use_hazard_Q102H && !pipe_hold;
        pmon_events.muldiv_hold = muldiv_stall_Q102H && !pipe_hold;
        pmon_events.atomic_hold = atomic_stall_Q102H && !pipe_hold;
        pmon_events.data_admission_hold = dmem_stall_Q102H && !pipe_hold;
        pmon_events.branch_redirect = branch_taken_Q102H;
        pmon_events.trap_entry = trap_Q102H;
        pmon_events.interrupt_entry = irq_take_Q102H;
    end

endmodule
