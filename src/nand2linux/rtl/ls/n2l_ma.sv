// Memory-access stage (Q103H to Q104H)
//----------------------------------------------------------
// 1. Build the data-memory request from the execute-stage payload.
// 2. Serve the RV32A lr/sc/amo slot rv_ctrl holds in Q102H through the
//    rv_atomic sequencer, which uses the Q103H request slot while it is a
//    bubble, and publish that slot's memory effect once it reaches Q103H.
// 3. Give the rv_mmu walker (in rv_cpu) the same bubbled request slot for its
//    PTE loads (issues #40, #41).
// 4. Select the pre-writeback value that does not depend on memory.
// 5. Carry the payload and the memory effect into the writeback boundary.
//----------------------------------------------------------
// The ALU computed rs1+imm in Q102H; rv_exe forwards the translated physical
// address as `dmem_paddr_Q103H` for the bus and the effective (virtual)
// address as `alu_out_Q103H` for the retire record. Control owns the command,
// width, and sign extension.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_ma
(
    input  logic                 clk,
    input  logic                 rst,
    input  n2l_pkg::t_ma_ctrl             ctrl,
    input  n2l_pkg::t_ma_ctrl_q102h       ctrl_Q102H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q103H,
    input  logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q103H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pc_plus4_Q103H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   alu_out_Q103H,
    // Physical address of the Q103H load/store (the effective address when
    // translation is bypassed)
    input  logic [n2l_pkg::RV_ADDR_W-1:0] dmem_paddr_Q103H,
    input  n2l_pkg::t_csr_trace          csr_trace_Q103H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   csr_rd_data_Q103H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   dmem_wr_data_Q103H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   muldiv_out_Q103H,
    // Execute-stage addresses and store value of the held slot: the physical
    // address (translated, or the effective one under Bare/M), the effective
    // address, and the forwarded rs2
    input  logic [n2l_pkg::RV_ADDR_W-1:0] dmem_addr_Q102H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] dmem_vaddr_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   dmem_wr_data_Q102H,
    // Bus response consumed by the atomic sequencer's MODIFY cycle
    input  logic [n2l_pkg::RV_XLEN-1:0]   dmem_rd_data_Q105H,
    // Page-table walker request for the Q103H slot (rv_mmu in rv_cpu)
    input  n2l_pkg::t_core2mem_req        mmu_mem_req_Q103H,
    input  logic                 mmu_mem_req_valid_Q103H,

    output n2l_pkg::t_core2mem_req        core2dmem_req_Q103H,
    output logic                 core2dmem_req_valid_Q103H,
    output logic [n2l_pkg::RV_XLEN-1:0]   wb_data_Q103H,
    output logic                 atomic_busy_Q102H,
    output logic                 atomic_result_valid_Q102H,

    output logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q104H,
    output logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q104H,
    output logic [n2l_pkg::RV_XLEN-1:0]   pre_wb_data_Q104H,
    output n2l_pkg::t_core2mem_req        core2dmem_req_Q104H,
    output n2l_pkg::t_csr_trace          csr_trace_Q104H,
    output logic                 core2dmem_req_valid_Q104H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    logic [1:0] dmem_addr_offset_Q103H;
    logic       dmem_addr_aligned_Q103H;

    // Ordinary load/store request of the Q103H slot
    n2l_pkg::t_core2mem_req        slot_req_Q103H;
    logic                         slot_req_valid_Q103H;

    // Atomic sequencer request and its retire-facing effect
    n2l_pkg::t_core2mem_req        atomic_mem_req_Q103H;
    logic                         atomic_mem_req_valid_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   atomic_result_Q102H;
    n2l_pkg::t_core2mem_req        atomic_effect_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   atomic_out_Q103H;

    // Memory effect the Q103H instruction publishes in its retire record
    n2l_pkg::t_core2mem_req        mem_effect_Q103H;
    logic                         mem_effect_valid_Q103H;

    //----------------------------------------------------------
    // Data-memory request
    //----------------------------------------------------------

    assign slot_req_valid_Q103H = ctrl.dmem_rd_en_Q103H || ctrl.dmem_wr_en_Q103H;

    assign slot_req_Q103H.cmd       = ctrl.dmem_wr_en_Q103H ? n2l_pkg::MEM_CMD_WRITE :
                                      ctrl.dmem_rd_en_Q103H ? n2l_pkg::MEM_CMD_READ :
                                                              n2l_pkg::MEM_CMD_NONE;
    // The bus sees the physical address
    assign slot_req_Q103H.address   = dmem_paddr_Q103H;
    assign slot_req_Q103H.wr_data   = dmem_wr_data_Q103H;
    assign slot_req_Q103H.byte_en   = ctrl.dmem_byte_en_Q103H;
    assign slot_req_Q103H.is_signed = ctrl.dmem_sign_ext_Q103H;

    // Mux for the bus request: the walker (for a held data slot, or for the
    // fetch while control keeps every data access off the bus) or the
    // sequencer owns the Q103H request slot while Q103H carries no access of
    // its own; the three never collide (asserted below)
    assign core2dmem_req_valid_Q103H = mmu_mem_req_valid_Q103H || atomic_mem_req_valid_Q103H ||
                                       slot_req_valid_Q103H;
    assign core2dmem_req_Q103H       = mmu_mem_req_valid_Q103H    ? mmu_mem_req_Q103H :
                                       atomic_mem_req_valid_Q103H ? atomic_mem_req_Q103H :
                                                                    slot_req_Q103H;

    //----------------------------------------------------------
    // Atomic unit
    //----------------------------------------------------------

    // Runs for the lr/sc/amo slot rv_ctrl holds in Q102H once its address is
    // translated (control waits for the walker); the reservation is dropped by
    // any issued store or any trap/mret redirect
    n2l_atomic u_rv_atomic (
        .clk                        (clk),
        .rst                        (rst),
        .atomic_req_valid_Q102H     (ctrl_Q102H.atomic_req_valid_Q102H),
        .ready_Q102H                (ctrl_Q102H.ready_Q102H),
        .atomic_op_Q102H            (ctrl_Q102H.atomic_op_Q102H),
        .address_Q102H              (dmem_addr_Q102H),
        .vaddr_Q102H                (dmem_vaddr_Q102H),
        .rs2_data_Q102H             (dmem_wr_data_Q102H),
        .mem_rd_data_Q105H          (dmem_rd_data_Q105H),
        .reservation_clear          (ctrl.dmem_wr_en_Q103H || ctrl_Q102H.trap_redirect_Q102H),
        .atomic_busy_Q102H          (atomic_busy_Q102H),
        .atomic_result_valid_Q102H  (atomic_result_valid_Q102H),
        .atomic_result_Q102H        (atomic_result_Q102H),
        .atomic_mem_req_Q103H       (atomic_mem_req_Q103H),
        .atomic_mem_req_valid_Q103H (atomic_mem_req_valid_Q103H),
        .atomic_effect_Q102H        (atomic_effect_Q102H)
    );

    //----------------------------------------------------------
    // Pre-writeback selection
    //----------------------------------------------------------

    // Mux for every writeback source except memory, which is not back yet. The
    // load-use stall covers a consumer that needs the load result from here.
    always_comb begin
        unique case (ctrl.sel_wb_Q103H)
            n2l_pkg::WB_SEL_ALU:      wb_data_Q103H = alu_out_Q103H;
            n2l_pkg::WB_SEL_PC_PLUS4: wb_data_Q103H = pc_plus4_Q103H;
            n2l_pkg::WB_SEL_CSR:      wb_data_Q103H = csr_rd_data_Q103H;
            n2l_pkg::WB_SEL_MULDIV:   wb_data_Q103H = muldiv_out_Q103H;
            n2l_pkg::WB_SEL_ATOMIC:   wb_data_Q103H = atomic_out_Q103H;
            default:         wb_data_Q103H = '0;  // WB_SEL_NONE and WB_SEL_MEM
        endcase
    end

    //----------------------------------------------------------
    // Retire-facing memory effect
    //----------------------------------------------------------

    // Mux for the published effect: an lr/sc/amo slot completed its accesses
    // while held in Q102H, so its record comes from the sequencer. The record
    // names the effective (virtual) address, which is what the golden model
    // logs; the bus request above carries the physical one
    assign mem_effect_valid_Q103H = ctrl.atomic_Q103H
                                    ? (atomic_effect_Q102H.cmd != n2l_pkg::MEM_CMD_NONE)
                                    : slot_req_valid_Q103H;
    always_comb begin
        mem_effect_Q103H = ctrl.atomic_Q103H ? atomic_effect_Q102H : slot_req_Q103H;
        if (!ctrl.atomic_Q103H)
            mem_effect_Q103H.address = alu_out_Q103H;
    end

    //----------------------------------------------------------
    // Address alignment
    //----------------------------------------------------------

    // Q102H detects and traps misalignment before this request stage; retain
    // the local alignment check as a structural assertion on issued accesses.
    assign dmem_addr_offset_Q103H = core2dmem_req_Q103H.address[1:0];

    assign dmem_addr_aligned_Q103H =
        (core2dmem_req_Q103H.byte_en == n2l_pkg::MEM_BYTE_EN_WORD) ? (dmem_addr_offset_Q103H == 2'b00) :
        (core2dmem_req_Q103H.byte_en == n2l_pkg::MEM_BYTE_EN_HALF) ? (dmem_addr_offset_Q103H[0] == 1'b0) :
                                                                    1'b1;

    //----------------------------------------------------------
    // Pipeline registers
    logic advance_Q103H;
    assign advance_Q103H = ctrl.ready_Q103H;
    `N2A_DFF_RST_EN(csr_trace_Q104H, csr_trace_Q103H, clk, advance_Q103H, rst, '0)
    //----------------------------------------------------------

    // The atomic rd value advances with its slot, like the multiply/divide result
    logic advance_Q102H;
    assign advance_Q102H = ctrl_Q102H.ready_Q102H;
    `N2A_DFF_RST_EN(atomic_out_Q103H, atomic_result_Q102H, clk, advance_Q102H, rst, '0)

    // Q103H -> Q104H stage boundary, held when control holds the stage
    `N2A_DFF_RST_EN(pc_Q104H, pc_Q103H, clk, advance_Q103H, rst, '0)
    `N2A_DFF_RST_EN(instruction_Q104H, instruction_Q103H, clk, advance_Q103H, rst, '0)
    `N2A_DFF_RST_EN(pre_wb_data_Q104H, wb_data_Q103H, clk, advance_Q103H, rst, '0)

    // The effect is staged so the retire record can publish it
    `N2A_DFF_RST_EN(core2dmem_req_Q104H, mem_effect_Q103H, clk, advance_Q103H, rst, '0)
    `N2A_DFF_RST_EN(core2dmem_req_valid_Q104H, mem_effect_valid_Q103H, clk, advance_Q103H, rst, 1'b0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(ma_req_valid_known, clk, rst, core2dmem_req_valid_Q103H)
    `N2A_ASSERT_ERROR_KNOWN(ma_wb_data_known, clk, rst, wb_data_Q103H)

    // Only a real access may name a command, and only a command may be an access.
    `N2A_ASSERT_ERROR(ma_req_cmd_matches_valid, clk, rst,
                 core2dmem_req_valid_Q103H ==
                     (core2dmem_req_Q103H.cmd != n2l_pkg::MEM_CMD_NONE))

    `N2A_ASSERT_ERROR(ma_req_known_when_valid, clk, rst,
                 core2dmem_req_valid_Q103H |-> !$isunknown(core2dmem_req_Q103H))

    // Alignment only has meaning for an access that is actually issued.
    `N2A_ASSERT_ERROR(ma_req_addr_aligned_for_width, clk, rst,
                 core2dmem_req_valid_Q103H |-> dmem_addr_aligned_Q103H)

    // Structural atomicity: the sequencer and the walker only ever find an idle
    // request slot and a bus that is advancing, so a load/store pair or a PTE
    // read (for a data slot or for the fetch) is never interleaved with
    // another core access or lost to a held response register.
    `N2A_ASSERT_ERROR_NEVER(ma_atomic_never_collides_with_slot, clk, rst,
                       atomic_mem_req_valid_Q103H && slot_req_valid_Q103H)
    `N2A_ASSERT_ERROR(ma_atomic_bus_advances, clk, rst,
                 atomic_mem_req_valid_Q103H |-> ctrl.ready_Q103H)
    `N2A_ASSERT_ERROR_NEVER(ma_mmu_never_collides_with_slot, clk, rst,
                       mmu_mem_req_valid_Q103H && (slot_req_valid_Q103H || atomic_mem_req_valid_Q103H))
    `N2A_ASSERT_ERROR(ma_mmu_bus_advances, clk, rst,
                 mmu_mem_req_valid_Q103H |-> ctrl.ready_Q103H)
    // An lr/sc/amo in Q103H never issues on its own; its effect was recorded
    `N2A_ASSERT_ERROR_NEVER(ma_atomic_slot_issues_nothing, clk, rst,
                       ctrl.atomic_Q103H && slot_req_valid_Q103H)

    `N2A_ASSERT_ERROR_STABLE_WHEN(ma_payload_stable_when_held, clk, rst,
                             !ctrl.ready_Q103H, pre_wb_data_Q104H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(ma_atomic_out_stable_when_held, clk, rst,
                             !ctrl_Q102H.ready_Q102H, atomic_out_Q103H)

endmodule
