// Execute stage (Q102H to Q103H)
//----------------------------------------------------------
// 1. Forward newer Q103H/Q104H results over the staged register operands.
// 2. Select ALU operands from register, immediate, PC, or zero sources.
// 3. Compute the ALU result and branch condition.
// 4. Rank and qualify the synchronous exception of the Q102H instruction
//    for rv_csr from registered state only: fetch page/access fault, ecall
//    by privilege, ebreak, the fault a replay recorded for this instruction
//    (rv_ctrl), and for a held lr/sc/amo slot the misalignment, page fault,
//    and access fault of its registered translation. mret/sret/wfi/
//    sfence.vma are forwarded for rv_csr's privilege check.
// 4b. The data-dependent causes of an ordinary slot (load/store address
//    misaligned, jump/branch target misaligned) do not trap in Q102H: the
//    slot carries them to Q103H, where rv_ctrl replays it and the recorded
//    fault traps the re-executed instruction precisely (VIPT, platform MAS
//    "Data-side VIPT and late faults").
// 5. Steer the data address the platform checks and the data cache warms:
//    the rv_mmu walker's PTE address while it walks, otherwise the held
//    slot's registered translation.
// 6. Sequence the multi-cycle multiply/divide unit on the forwarded operands.
// 7. Register execute payloads for the memory/writeback side.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_exe
(
    input  logic                 clk,
    input  logic                 rst,
    input  n2l_pkg::t_exe_ctrl            ctrl,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   rs1_data_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   rs2_data_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   imm_Q102H,
    input  logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   wb_data_Q103H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   wb_data_Q104H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   wb_data_Q105H,
    input  n2l_pkg::t_csr_resp            csr_resp_Q102H,
    // The walker's status and the held slot's registered translation
    input  n2l_pkg::t_mmu_status          mmu_Q102H,

    output logic                 branch_cond_met_Q102H,
    // A taken jump/branch whose target is not word aligned: it does not
    // redirect; the slot carries cause 0 to Q103H (rv_ctrl replays it)
    output logic                 branch_target_misaligned_Q102H,
    output logic [n2l_pkg::RV_ADDR_W-1:0] branch_target_Q102H,
    output logic [n2l_pkg::RV_ADDR_W-1:0] control_target_Q102H,
    // Address the platform checks and the data cache warms in Q102H: the
    // walker's PTE address during a walk, otherwise the held slot's
    // registered translation (the atomic unit uses it too)
    output logic [n2l_pkg::RV_ADDR_W-1:0] dmem_addr_Q102H,
    // Effective (virtual) address of the Q102H data access
    output logic [n2l_pkg::RV_ADDR_W-1:0] dmem_vaddr_Q102H,
    // Data-dependent exception the Q103H slot carries (cause, mtval)
    output logic                 exc_pending_Q103H,
    output logic [n2l_pkg::RV_XLEN-1:0]   exc_cause_Q103H,
    output logic [n2l_pkg::RV_XLEN-1:0]   exc_value_Q103H,
    output logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q103H,
    output logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q103H,
    output logic [n2l_pkg::RV_ADDR_W-1:0] pc_plus4_Q103H,
    output logic [n2l_pkg::RV_XLEN-1:0]   alu_out_Q103H,
    output n2l_pkg::t_csr_req            csr_req_Q102H,
    output n2l_pkg::t_csr_trap_req       csr_trap_req_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   csr_wr_data_Q102H,
    // Page number of the Q102H slot's forwarded rs1 (the CSR write data: an
    // sfence.vma has no immediate), the address of a TLB invalidation
    output logic [n2l_pkg::SV32_VPN_W-1:0] inval_vpn_Q102H,
    output n2l_pkg::t_csr_trace          csr_trace_Q103H,
    output logic [n2l_pkg::RV_XLEN-1:0]   csr_rd_data_Q103H,
    // Forwarded rs2 of the Q102H slot: the rv_atomic sequencer captures it
    output logic [n2l_pkg::RV_XLEN-1:0]   dmem_wr_data_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   dmem_wr_data_Q103H,
    output logic                 muldiv_busy_Q102H,
    output logic                 muldiv_result_valid_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   muldiv_out_Q103H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    localparam logic [n2l_pkg::RV_ADDR_W-1:0] PC_INCREMENT =
        {{(n2l_pkg::RV_ADDR_W-3){1'b0}}, 3'b100};
    localparam logic [n2l_pkg::RV_XLEN-1:0] ALU_TRUE_VALUE =
        {{(n2l_pkg::RV_XLEN-1){1'b0}}, 1'b1};

    logic [n2l_pkg::RV_XLEN-1:0]   alu_in1_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   alu_in2_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   alu_out_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0] pc_plus4_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   csr_imm_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   muldiv_result_Q102H;

    logic                         exception_slot_Q102H;
    logic                         fetch_fault_Q102H;
    logic                         data_access_Q102H;
    logic                         data_access_writes_Q102H;
    logic                         xs_result_Q102H;
    logic                         branch_exception_Q102H;
    logic                         data_misaligned_Q102H;
    logic                         memory_address_misaligned_Q102H;
    logic                         memory_page_fault_Q102H;
    logic                         memory_access_fault_Q102H;
    logic                         environment_trap_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   memory_misaligned_cause_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   memory_page_fault_cause_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   memory_access_fault_cause_Q102H;
    logic               fwd_rs1_from_Q103H;
    n2l_pkg::t_csr_trace              csr_trace_Q102H;
    logic               fwd_rs1_from_Q104H;
    logic               fwd_rs1_from_Q105H;
    logic               fwd_rs2_from_Q103H;
    logic               fwd_rs2_from_Q104H;
    logic               fwd_rs2_from_Q105H;
    logic [n2l_pkg::RV_XLEN-1:0] fwd_rs1_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] fwd_rs2_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] held_rs1_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] held_rs2_data_Q102H;
    logic               held_operand_valid_Q102H;
    logic               next_held_operand_valid_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] base_rs1_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] base_rs2_data_Q102H;

    //----------------------------------------------------------
    // Forwarding unit
    //----------------------------------------------------------
    // Operand addresses are captured at the Q101H/Q102H boundary. A producer
    // still in Q103H/Q104H has not reached the register file yet.

    // Data hazard detection for the forwarding unit (exclude x0 - hardwired to zero)
    assign fwd_rs1_from_Q103H = ctrl.reg_write_en_Q103H && (ctrl.rd_Q103H == ctrl.rs1_Q102H) && (ctrl.rs1_Q102H != n2l_pkg::RV_REG_ZERO);
    assign fwd_rs1_from_Q104H = ctrl.reg_write_en_Q104H && (ctrl.rd_Q104H == ctrl.rs1_Q102H) && (ctrl.rs1_Q102H != n2l_pkg::RV_REG_ZERO);
    assign fwd_rs1_from_Q105H = ctrl.reg_write_en_Q105H && (ctrl.rd_Q105H == ctrl.rs1_Q102H) && (ctrl.rs1_Q102H != n2l_pkg::RV_REG_ZERO);
    assign fwd_rs2_from_Q103H = ctrl.reg_write_en_Q103H && (ctrl.rd_Q103H == ctrl.rs2_Q102H) && (ctrl.rs2_Q102H != n2l_pkg::RV_REG_ZERO);
    assign fwd_rs2_from_Q104H = ctrl.reg_write_en_Q104H && (ctrl.rd_Q104H == ctrl.rs2_Q102H) && (ctrl.rs2_Q102H != n2l_pkg::RV_REG_ZERO);
    assign fwd_rs2_from_Q105H = ctrl.reg_write_en_Q105H && (ctrl.rd_Q105H == ctrl.rs2_Q102H) && (ctrl.rs2_Q102H != n2l_pkg::RV_REG_ZERO);

    // Mux for the forwarding unit in-case of DATA HAZARD (Q103H is the newer producer, so it wins)
    assign base_rs1_data_Q102H = held_operand_valid_Q102H
                               ? held_rs1_data_Q102H : rs1_data_Q102H;
    assign base_rs2_data_Q102H = held_operand_valid_Q102H
                               ? held_rs2_data_Q102H : rs2_data_Q102H;

    assign fwd_rs1_data_Q102H = fwd_rs1_from_Q103H ? wb_data_Q103H :
                                fwd_rs1_from_Q104H ? wb_data_Q104H :
                                fwd_rs1_from_Q105H ? wb_data_Q105H :
                                                     base_rs1_data_Q102H;

    assign fwd_rs2_data_Q102H = fwd_rs2_from_Q103H ? wb_data_Q103H :
                                fwd_rs2_from_Q104H ? wb_data_Q104H :
                                fwd_rs2_from_Q105H ? wb_data_Q105H :
                                                     base_rs2_data_Q102H;

    // A replay stall (load-use or counter-file CSR hazard) holds the Q102H
    // consumer while older producers may retire and leave the forwarding window. Preserve the currently
    // resolved operands as its fallback; the completing Q104H load still has
    // priority on the following cycle for the dependent source.
    assign next_held_operand_valid_Q102H = ctrl.replay_stall_Q102H ? 1'b1 :
                                           ctrl.ready_Q102H ? 1'b0 :
                                                              held_operand_valid_Q102H;
    logic replay_stall_Q102H;
    assign replay_stall_Q102H = ctrl.replay_stall_Q102H;
    `N2A_DFF_RST_EN(held_rs1_data_Q102H, fwd_rs1_data_Q102H, clk,
                replay_stall_Q102H, rst, '0)
    `N2A_DFF_RST_EN(held_rs2_data_Q102H, fwd_rs2_data_Q102H, clk,
                replay_stall_Q102H, rst, '0)
    `N2A_DFF_RST(held_operand_valid_Q102H, next_held_operand_valid_Q102H, clk, rst)

    //----------------------------------------------------------
    // ALU logic
    //----------------------------------------------------------

    // Mux for the ALU inputs
    assign alu_in1_Q102H = (ctrl.sel_alu_in1_Q102H == n2l_pkg::ALU_SEL_PC)   ? pc_Q102H :
                           (ctrl.sel_alu_in1_Q102H == n2l_pkg::ALU_SEL_ZERO) ? '0 :
                                                                      fwd_rs1_data_Q102H;

    assign alu_in2_Q102H = (ctrl.sel_alu_in2_Q102H == n2l_pkg::ALU_SEL_IMM)  ? imm_Q102H :
                           (ctrl.sel_alu_in2_Q102H == n2l_pkg::ALU_SEL_ZERO) ? '0 :
                                                                      fwd_rs2_data_Q102H;

    // ALU operation
    always_comb begin
        unique case (ctrl.alu_op_Q102H)
            n2l_pkg::ALU_ADD:    alu_out_Q102H = alu_in1_Q102H + alu_in2_Q102H;
            n2l_pkg::ALU_SUB:    alu_out_Q102H = alu_in1_Q102H - alu_in2_Q102H;
            n2l_pkg::ALU_SLL:    alu_out_Q102H = alu_in1_Q102H << alu_in2_Q102H[4:0];
            n2l_pkg::ALU_SLT:    alu_out_Q102H = ($signed(alu_in1_Q102H) < $signed(alu_in2_Q102H)) ? ALU_TRUE_VALUE : '0;
            n2l_pkg::ALU_SLTU:   alu_out_Q102H = (alu_in1_Q102H < alu_in2_Q102H) ? ALU_TRUE_VALUE : '0;
            n2l_pkg::ALU_XOR:    alu_out_Q102H = alu_in1_Q102H ^ alu_in2_Q102H;
            n2l_pkg::ALU_SRL:    alu_out_Q102H = alu_in1_Q102H >> alu_in2_Q102H[4:0];
            n2l_pkg::ALU_SRA:    alu_out_Q102H = $signed(alu_in1_Q102H) >>> alu_in2_Q102H[4:0];
            n2l_pkg::ALU_OR:     alu_out_Q102H = alu_in1_Q102H | alu_in2_Q102H;
            n2l_pkg::ALU_AND:    alu_out_Q102H = alu_in1_Q102H & alu_in2_Q102H;
            n2l_pkg::ALU_PASS_A: alu_out_Q102H = alu_in1_Q102H;
            n2l_pkg::ALU_PASS_B: alu_out_Q102H = alu_in2_Q102H;
            default:    alu_out_Q102H = alu_in1_Q102H + alu_in2_Q102H;
        endcase
    end

    //----------------------------------------------------------
    // Branch and CSR logic
    //----------------------------------------------------------

    // Branch condition
    always_comb begin
        unique case (ctrl.branch_kind_Q102H)
            n2l_pkg::BRANCH_BEQ:    branch_cond_met_Q102H = (fwd_rs1_data_Q102H == fwd_rs2_data_Q102H);
            n2l_pkg::BRANCH_BNE:    branch_cond_met_Q102H = (fwd_rs1_data_Q102H != fwd_rs2_data_Q102H);
            n2l_pkg::BRANCH_BLT:    branch_cond_met_Q102H = ($signed(fwd_rs1_data_Q102H) < $signed(fwd_rs2_data_Q102H));
            n2l_pkg::BRANCH_BGE:    branch_cond_met_Q102H = ($signed(fwd_rs1_data_Q102H) >= $signed(fwd_rs2_data_Q102H));
            n2l_pkg::BRANCH_BLTU:   branch_cond_met_Q102H = (fwd_rs1_data_Q102H < fwd_rs2_data_Q102H);
            n2l_pkg::BRANCH_BGEU:   branch_cond_met_Q102H = (fwd_rs1_data_Q102H >= fwd_rs2_data_Q102H);
            n2l_pkg::BRANCH_ALWAYS: branch_cond_met_Q102H = 1'b1;  // JAL/JALR - always taken
            default:       branch_cond_met_Q102H = 1'b0;  // no branch
        endcase
    end

    // Branch/JAL use PC+imm; JALR uses (rs1+imm) with bit0 cleared per the
    // ISA (control_target_Q102H: rv_ctrl checks a predicted target against
    // it and trains the predictor with it). The redirect target is the
    // successor instead for a refetch slot (fence.i, sfence.vma, satp
    // access), so control can kill the already fetched Q101H word, and for
    // a branch fetch predicted taken that resolves not taken
    assign control_target_Q102H = ctrl.is_jalr_Q102H
        ? ((fwd_rs1_data_Q102H + imm_Q102H) & {{(n2l_pkg::RV_ADDR_W-1){1'b1}}, 1'b0})
        : (pc_Q102H + imm_Q102H);
    assign branch_target_Q102H = (ctrl.refetch_Q102H ||
                                  (ctrl.predicted_taken_Q102H && !branch_cond_met_Q102H))
        ? pc_plus4_Q102H : control_target_Q102H;
    assign pc_plus4_Q102H      = pc_Q102H + PC_INCREMENT;
    assign dmem_vaddr_Q102H    = alu_out_Q102H;
    assign dmem_wr_data_Q102H  = fwd_rs2_data_Q102H;

    // Every data access of the slot: a load, a store, or an lr/sc/amo. sc.w
    // and the amos count as stores for cause selection (Volume II "Machine
    // Cause Register": store/AMO address misaligned 6, store/AMO access
    // fault 7); lr.w is a load (4/5)
    assign data_access_Q102H = (ctrl.mem_cmd_Q102H != n2l_pkg::MEM_CMD_NONE) ||
                               (ctrl.atomic_op_Q102H != n2l_pkg::ATOMIC_NONE);
    assign data_access_writes_Q102H =
        (ctrl.mem_cmd_Q102H == n2l_pkg::MEM_CMD_WRITE) ||
        ((ctrl.atomic_op_Q102H != n2l_pkg::ATOMIC_NONE) &&
         (ctrl.atomic_op_Q102H != n2l_pkg::ATOMIC_LR));

    // A held lr/sc/amo (or a load/store replayed after a D-TLB miss) is
    // answered by rv_mmu's registered translation: the physical address
    // (the captured effective address under Bare/M) or its fault
    assign xs_result_Q102H = ctrl.xs_slot_Q102H && ctrl.xs_ready_Q102H && mmu_Q102H.result_valid;
    // Mux for the platform check address: the walker's PTE while it walks
    // (a PTE outside every window is the access fault of this access), then
    // the held slot's physical address; both are registers. An ordinary
    // load/store is checked in Q103H on its translated address instead
    assign dmem_addr_Q102H  = mmu_Q102H.check_valid ? mmu_Q102H.check_addr : mmu_Q102H.paddr;

    // Only an accepted, non-replayed slot may raise an exception
    assign exception_slot_Q102H = ctrl.valid_Q102H && ctrl.ready_Q102H &&
                                  !ctrl.replay_stall_Q102H;
    // The fetch of this slot faulted: its word carries no instruction
    assign fetch_fault_Q102H = ctrl.instruction_page_fault_Q102H ||
                               ctrl.instruction_access_fault_Q102H;
    // RV32I without the compressed extension requires four-byte instruction
    // alignment. Data alignment follows the decoded access width. Both are
    // functions of the forwarded operands, so neither traps here: the slot
    // carries the cause to Q103H (exc_pending_Q103H), never redirects, never
    // accesses memory, and is replayed there (rv_ctrl)
    assign branch_target_misaligned_Q102H =
        (ctrl.branch_kind_Q102H != n2l_pkg::BRANCH_NONE) &&
        branch_cond_met_Q102H && (branch_target_Q102H[1:0] != 2'b00);
    assign branch_exception_Q102H = exception_slot_Q102H && branch_target_misaligned_Q102H;
    assign data_misaligned_Q102H = exception_slot_Q102H &&
        data_access_Q102H && !ctrl.xs_slot_Q102H &&
        (((ctrl.mem_width_Q102H == n2l_pkg::MEM_ACCESS_HALF) ||
          (ctrl.mem_width_Q102H == n2l_pkg::MEM_ACCESS_HALF_U))
             ? alu_out_Q102H[0]
             : ((ctrl.mem_width_Q102H == n2l_pkg::MEM_ACCESS_WORD) &&
                (alu_out_Q102H[1:0] != 2'b00)));
    // A held lr/sc/amo checks the word alignment of its registered address
    // (the page offset of the captured effective address)
    assign memory_address_misaligned_Q102H = exception_slot_Q102H && xs_result_Q102H &&
        (ctrl.atomic_op_Q102H != n2l_pkg::ATOMIC_NONE) && (mmu_Q102H.paddr[1:0] != 2'b00);
    assign memory_misaligned_cause_Q102H =
        data_access_writes_Q102H
            ? n2l_pkg::CSR_MCAUSE_STORE_ADDR_MISALIGNED
            : n2l_pkg::CSR_MCAUSE_LOAD_ADDR_MISALIGNED;
    // Misalignment is reported before the page fault and the access fault of
    // the same access (the spec allows the misaligned-first order). The held
    // slot's registered translation raises its page fault (13/15, "Machine
    // Cause Register"); an aligned access whose physical address (or whose
    // PTE) the platform flags is a load/store access fault (5/7). Both name
    // the effective address in mtval ("the faulting virtual address")
    assign memory_page_fault_Q102H = exception_slot_Q102H && xs_result_Q102H &&
        !memory_address_misaligned_Q102H && mmu_Q102H.page_fault;
    assign memory_page_fault_cause_Q102H =
        data_access_writes_Q102H
            ? n2l_pkg::CSR_MCAUSE_STORE_PAGE_FAULT
            : n2l_pkg::CSR_MCAUSE_LOAD_PAGE_FAULT;
    // (the platform check of an lr/sc/amo's address is registered by
    // rv_ctrl; a replayed load/store is checked again in Q103H instead)
    assign memory_access_fault_Q102H = exception_slot_Q102H && xs_result_Q102H &&
        !memory_address_misaligned_Q102H && !mmu_Q102H.page_fault &&
        (mmu_Q102H.access_fault ||
         ((ctrl.atomic_op_Q102H != n2l_pkg::ATOMIC_NONE) && ctrl.xs_pma_fault_Q102H));
    assign memory_access_fault_cause_Q102H =
        data_access_writes_Q102H
            ? n2l_pkg::CSR_MCAUSE_STORE_ACCESS_FAULT
            : n2l_pkg::CSR_MCAUSE_LOAD_ACCESS_FAULT;
    // ecall and ebreak trap by definition and perform no other operation
    assign environment_trap_Q102H = exception_slot_Q102H &&
        (ctrl.is_ecall_Q102H || ctrl.is_ebreak_Q102H);


    // CSR request data uses the forwarded register value or zero-extended
    // immediate. SET/CLEAR with a zero source is a read with no write effect.
    assign csr_imm_data_Q102H = {{(n2l_pkg::RV_XLEN-5){1'b0}}, ctrl.csr_imm_Q102H};
    assign csr_wr_data_Q102H  = ctrl.csr_imm_en_Q102H ? csr_imm_data_Q102H : fwd_rs1_data_Q102H;
    // rv_mmu registers it at the fence's edge: only flops load this net
    assign inval_vpn_Q102H    = csr_wr_data_Q102H[n2l_pkg::RV_ADDR_W-1:n2l_pkg::SV32_PAGE_SHIFT];
    assign csr_req_Q102H.op = ctrl.csr_op_Q102H;
    assign csr_req_Q102H.addr = ctrl.csr_addr_Q102H;
    assign csr_req_Q102H.wr_data = csr_wr_data_Q102H;
    assign csr_req_Q102H.write_en = ctrl.csr_en_Q102H &&
        ((ctrl.csr_op_Q102H == n2l_pkg::CSR_OP_WRITE) ||
         (ctrl.csr_imm_en_Q102H ? (ctrl.csr_imm_Q102H != '0) :
                                  (ctrl.rs1_Q102H != n2l_pkg::RV_REG_ZERO)));

    // Illegal instruction (cause 2, mtval = instruction bits) is the only
    // cause rv_csr completes itself, because it also detects CSR illegality
    assign csr_trap_req_Q102H.illegal_instruction =
        exception_slot_Q102H && ctrl.illegal_instruction_Q102H;
    // Every other cause is ranked here. A fetch fault outranks the (unusable)
    // instruction bits; the remaining causes are mutually exclusive because
    // one instruction is one class, and none coexists with an illegal decode
    assign csr_trap_req_Q102H.exception = exception_slot_Q102H &&
        (fetch_fault_Q102H ||
         (!ctrl.illegal_instruction_Q102H &&
          (environment_trap_Q102H || ctrl.hint_fault_Q102H ||
           memory_address_misaligned_Q102H || memory_page_fault_Q102H ||
           memory_access_fault_Q102H)));
    // Cause priority (spec "Synchronous exception priority"): instruction
    // page fault, then instruction access fault, then instruction address
    // misaligned / ecall / ebreak, then load/store misaligned, then
    // load/store page fault, then load/store access fault. ecall names the
    // privilege it executes in (8 from U, 9 from S, 11 from M)
    // A replayed instruction re-executes with the fault its first execution
    // found in Q103H (rv_ctrl's record, a register), ranked like the
    // data/branch causes it stands for
    assign csr_trap_req_Q102H.exception_cause =
        ctrl.instruction_page_fault_Q102H   ? n2l_pkg::CSR_MCAUSE_INSTRUCTION_PAGE_FAULT :
        ctrl.instruction_access_fault_Q102H ? n2l_pkg::CSR_MCAUSE_INSTRUCTION_ACCESS_FAULT :
        ctrl.hint_fault_Q102H               ? ctrl.hint_cause_Q102H :
        ctrl.is_ecall_Q102H                 ? n2l_pkg::csr_ecall_cause(csr_resp_Q102H.priv) :
        ctrl.is_ebreak_Q102H                ? n2l_pkg::CSR_MCAUSE_BREAKPOINT :
        memory_address_misaligned_Q102H     ? memory_misaligned_cause_Q102H :
        memory_page_fault_Q102H             ? memory_page_fault_cause_Q102H :
                                              memory_access_fault_cause_Q102H;
    // mtval: faulting fetch address (= the virtual pc, "the faulting virtual
    // address" for a page fault), bad branch target, zero for ecall, the
    // ebreak address itself (spec permits zero or the address; Spike records
    // the address), or the data effective (virtual) address
    assign csr_trap_req_Q102H.exception_value =
        fetch_fault_Q102H                   ? pc_Q102H :
        ctrl.hint_fault_Q102H               ? ctrl.hint_value_Q102H :
        ctrl.is_ecall_Q102H                 ? '0 :
        ctrl.is_ebreak_Q102H                ? pc_Q102H :
                                              alu_out_Q102H;
    assign csr_trap_req_Q102H.mret = exception_slot_Q102H && ctrl.is_mret_Q102H;
    assign csr_trap_req_Q102H.sret = exception_slot_Q102H && ctrl.is_sret_Q102H;
    assign csr_trap_req_Q102H.wfi  = exception_slot_Q102H && ctrl.is_wfi_Q102H;
    assign csr_trap_req_Q102H.sfence_vma = exception_slot_Q102H && ctrl.is_sfence_vma_Q102H;
    // An interrupted CSR instruction has no CSR effect to trace: it retires
    // as the interrupt trap and re-executes after mret
    assign csr_trace_Q102H.valid = ctrl.valid_Q102H && ctrl.ready_Q102H &&
        !ctrl.replay_stall_Q102H && ctrl.csr_en_Q102H && !ctrl.irq_take_Q102H;
    assign csr_trace_Q102H.write = csr_trace_Q102H.valid &&
                                   csr_req_Q102H.write_en && !csr_resp_Q102H.illegal;
    assign csr_trace_Q102H.addr = ctrl.csr_addr_Q102H;
    assign csr_trace_Q102H.rd_data = csr_resp_Q102H.rd_data;
    assign csr_trace_Q102H.wr_data = csr_resp_Q102H.wr_data;
    // Every instruction carries the privilege it executed in to retirement
    assign csr_trace_Q102H.priv = csr_resp_Q102H.priv;
    assign csr_trap_req_Q102H.pc = pc_Q102H;
    assign csr_trap_req_Q102H.instruction = instruction_Q102H;

    //----------------------------------------------------------
    // Multiply/divide unit
    //----------------------------------------------------------

    // Runs on the forwarded operands; control holds Q102H until the result is valid
    n2l_muldiv u_rv_muldiv (
        .clk                        (clk),
        .rst                        (rst),
        .muldiv_req_valid_Q102H     (ctrl.muldiv_req_valid_Q102H),
        .kill_Q102H                 (ctrl.kill_Q102H),
        .ready_Q102H                (ctrl.ready_Q102H),
        .muldiv_op_Q102H            (ctrl.muldiv_op_Q102H),
        .rs1_data_Q102H             (fwd_rs1_data_Q102H),
        .rs2_data_Q102H             (fwd_rs2_data_Q102H),
        .muldiv_busy_Q102H          (muldiv_busy_Q102H),
        .muldiv_result_valid_Q102H  (muldiv_result_valid_Q102H),
        .muldiv_result_Q102H        (muldiv_result_Q102H)
    );

    //----------------------------------------------------------
    // Pipeline registers
    //----------------------------------------------------------

    logic advance_Q102H;
    assign advance_Q102H = ctrl.ready_Q102H;
    `N2A_DFF_RST_EN(pc_Q103H, pc_Q102H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(instruction_Q103H, instruction_Q102H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(pc_plus4_Q103H, pc_plus4_Q102H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(alu_out_Q103H, alu_out_Q102H, clk, advance_Q102H, rst, '0)
    // The data-dependent exception the slot carries to Q103H (rv_ctrl
    // qualifies it with the Q103H valid): load/store/AMO address misaligned
    // (4/6, mtval = effective address) or jump/branch target misaligned
    // (0, mtval = target)
    logic                         next_exc_pending_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   next_exc_cause_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   next_exc_value_Q103H;
    assign next_exc_pending_Q103H = branch_exception_Q102H || data_misaligned_Q102H;
    assign next_exc_cause_Q103H   = branch_exception_Q102H ? n2l_pkg::CSR_MCAUSE_INSTRUCTION_ADDR_MISALIGNED
                                                           : memory_misaligned_cause_Q102H;
    assign next_exc_value_Q103H   = branch_exception_Q102H ? branch_target_Q102H : alu_out_Q102H;
    `N2A_DFF_RST_EN(exc_pending_Q103H, next_exc_pending_Q103H, clk, advance_Q102H, rst, 1'b0)
    `N2A_DFF_RST_EN(exc_cause_Q103H, next_exc_cause_Q103H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(exc_value_Q103H, next_exc_value_Q103H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(csr_trace_Q103H, csr_trace_Q102H, clk, advance_Q102H, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_csr_rd_data_Q103H;
    assign next_csr_rd_data_Q103H = csr_resp_Q102H.rd_data;
    `N2A_DFF_RST_EN(csr_rd_data_Q103H, next_csr_rd_data_Q103H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(dmem_wr_data_Q103H, fwd_rs2_data_Q102H, clk, advance_Q102H, rst, '0)
    `N2A_DFF_RST_EN(muldiv_out_Q103H, muldiv_result_Q102H, clk, advance_Q102H, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(exe_alu_op_known, clk, rst, ctrl.alu_op_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(exe_alu_out_known, clk, rst, alu_out_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(exe_fwd_rs1_data_known, clk, rst, fwd_rs1_data_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(exe_fwd_rs2_data_known, clk, rst, fwd_rs2_data_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(exe_held_operand_valid_known, clk, rst,
                       held_operand_valid_Q102H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(exe_alu_out_stable_when_held, clk, rst,
                             !ctrl.ready_Q102H, alu_out_Q103H)
    `N2A_ASSERT_ERROR_KNOWN(exe_muldiv_result_valid_known, clk, rst, muldiv_result_valid_Q102H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(exe_muldiv_out_stable_when_held, clk, rst,
                             !ctrl.ready_Q102H, muldiv_out_Q103H)
    // A data-dependent cause never traps in Q102H: it travels to Q103H
    `N2A_ASSERT_ERROR_NEVER(exe_data_dependent_cause_never_traps_here, clk, rst,
                       (branch_exception_Q102H || data_misaligned_Q102H) &&
                       csr_trap_req_Q102H.exception && !fetch_fault_Q102H &&
                       !ctrl.hint_fault_Q102H)
    `N2A_ASSERT_ERROR(exe_misaligned_memory_traps, clk, rst,
                 memory_address_misaligned_Q102H |->
                    (csr_trap_req_Q102H.exception &&
                     (csr_trap_req_Q102H.exception_cause == memory_misaligned_cause_Q102H) &&
                     (csr_trap_req_Q102H.exception_value == alu_out_Q102H)))
    `N2A_ASSERT_ERROR(exe_access_fault_memory_traps, clk, rst,
                 memory_access_fault_Q102H |->
                    (csr_trap_req_Q102H.exception &&
                     (csr_trap_req_Q102H.exception_cause == memory_access_fault_cause_Q102H) &&
                     (csr_trap_req_Q102H.exception_value == alu_out_Q102H)))
    // A page fault names the effective address with cause 13 or 15 and is
    // never raised together with an access fault of the same access
    `N2A_ASSERT_ERROR(exe_page_fault_memory_traps, clk, rst,
                 memory_page_fault_Q102H |->
                    (csr_trap_req_Q102H.exception &&
                     (csr_trap_req_Q102H.exception_cause == memory_page_fault_cause_Q102H) &&
                     (csr_trap_req_Q102H.exception_value == alu_out_Q102H)))
    `N2A_ASSERT_ERROR_NEVER(exe_page_and_access_fault_collide, clk, rst,
                       memory_page_fault_Q102H && memory_access_fault_Q102H)
    // A held slot's registered translation keeps the page offset of its
    // effective address (the slot's operands are unchanged while held)
    `N2A_ASSERT_ERROR(exe_translation_keeps_offset, clk, rst,
                 (xs_result_Q102H && !mmu_Q102H.page_fault && !mmu_Q102H.access_fault &&
                  !ctrl.replay_stall_Q102H) |->
                     (mmu_Q102H.paddr[n2l_pkg::SV32_PAGE_SHIFT-1:0] ==
                      alu_out_Q102H[n2l_pkg::SV32_PAGE_SHIFT-1:0]))
    `N2A_ASSERT_ERROR(exe_fetch_fault_outranks_causes, clk, rst,
                 (exception_slot_Q102H && fetch_fault_Q102H) |->
                    (csr_trap_req_Q102H.exception &&
                     !csr_trap_req_Q102H.illegal_instruction &&
                     (csr_trap_req_Q102H.exception_cause ==
                      (ctrl.instruction_page_fault_Q102H
                           ? n2l_pkg::CSR_MCAUSE_INSTRUCTION_PAGE_FAULT
                           : n2l_pkg::CSR_MCAUSE_INSTRUCTION_ACCESS_FAULT)) &&
                     (csr_trap_req_Q102H.exception_value == pc_Q102H)))
    `N2A_ASSERT_ERROR(exe_environment_traps, clk, rst,
                 environment_trap_Q102H |->
                    (csr_trap_req_Q102H.exception &&
                     (csr_trap_req_Q102H.exception_cause ==
                      (ctrl.is_ecall_Q102H ? n2l_pkg::csr_ecall_cause(csr_resp_Q102H.priv)
                                           : n2l_pkg::CSR_MCAUSE_BREAKPOINT))))
    // An ecall from below M never reports the machine cause
    `N2A_ASSERT_ERROR(exe_ecall_cause_names_privilege, clk, rst,
                 (environment_trap_Q102H && ctrl.is_ecall_Q102H &&
                  (csr_resp_Q102H.priv != n2l_pkg::PRIV_MACHINE)) |->
                    (csr_trap_req_Q102H.exception_cause != n2l_pkg::CSR_MCAUSE_MACHINE_ECALL))
    // The illegal and ranked-exception requests never coexist
    `N2A_ASSERT_ERROR_NEVER(exe_illegal_and_exception_collide, clk, rst,
                       csr_trap_req_Q102H.illegal_instruction &&
                       csr_trap_req_Q102H.exception)

endmodule
