// Atomic unit (RV32A lr.w / sc.w / amo*.w, Q102H slot, multi-cycle)
//----------------------------------------------------------
// 1. Capture the word address (physical, after any Sv32 translation), the
//    virtual address for the retire record, rs2, and the operation of the
//    held Q102H slot.
// 2. READ: issue the word load on the otherwise idle Q103H bus request slot.
// 3. WAIT then MODIFY: take the Q105H response, apply the AMO operator or the sc.w
//    reservation check, and issue the (conditional) word store.
// 4. DONE: hold the rd value (loaded word, or 0/1 for sc.w) until control
//    accepts it into Q103H.
// 5. Own the single lr.w reservation (word address + valid).
//----------------------------------------------------------
// The core is the only bus master and rv_ctrl feeds Q103H bubbles while the
// slot is held, so the read and the write of one sequence are never separated
// by another access: atomicity is structural, not negotiated. Correctness
// over throughput: fixed 4-cycle (lr/amo) or 3-cycle (sc) occupancy.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_atomic
(
    input  logic                         clk,
    input  logic                         rst,
    // A valid lr/sc/amo occupies Q102H, its replay has cleared, it is not
    // debug-held, and it raised no exception. Level while rv_ctrl holds it.
    input  logic                         atomic_req_valid_Q102H,
    input  logic                         ready_Q102H,  // stage advance permission from rv_ctrl
    input  n2l_pkg::t_atomic_op           atomic_op_Q102H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] address_Q102H,   // physical word address (bus, reservation)
    input  logic [n2l_pkg::RV_ADDR_W-1:0] vaddr_Q102H,     // effective address rs1 (retire record)
    input  logic [n2l_pkg::RV_XLEN-1:0]   rs2_data_Q102H,  // forwarded store/operand value
    // Bus response to the READ request issued two edges earlier
    input  logic [n2l_pkg::RV_XLEN-1:0]   mem_rd_data_Q105H,
    // Any issued store (Q103H) or trap/mret redirect (Q102H) invalidates the
    // reservation; unstaged because it merges both stages
    input  logic                         reservation_clear,

    output logic                         atomic_busy_Q102H,
    output logic                         atomic_result_valid_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   atomic_result_Q102H,
    // Bus request for the Q103H request slot (a bubble while the slot is held)
    output n2l_pkg::t_core2mem_req        atomic_mem_req_Q103H,
    output logic                         atomic_mem_req_valid_Q103H,
    // Memory effect of the last completed sequence, for the retire record of
    // the slot once it reaches Q103H: READ (lr), WRITE (amo, successful sc),
    // NONE (failed sc); wr_data is the stored word, address the virtual one
    output n2l_pkg::t_core2mem_req        atomic_effect_Q102H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    n2l_pkg::t_atomic_state               atomic_state_Q102H;
    n2l_pkg::t_atomic_state               next_atomic_state_Q102H;
    logic                                atomic_start_Q102H;
    logic                                atomic_read_Q102H;
    logic                                atomic_modify_Q102H;

    // Operation context captured when the request is accepted
    n2l_pkg::t_atomic_op                  op_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        captured_address_Q102H;
    logic [n2l_pkg::RV_ADDR_W-1:0]        captured_vaddr_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]          captured_rs2_Q102H;
    logic                                op_is_lr_Q102H;
    logic                                op_is_sc_Q102H;
    logic                                op_is_amo_Q102H;

    // MODIFY-cycle values
    logic [n2l_pkg::RV_XLEN-1:0]          amo_value_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]          store_data_Q102H;
    logic                                sc_success_Q102H;
    logic                                store_issue_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]          next_result_Q102H;
    n2l_pkg::t_core2mem_req               next_effect_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]          result_Q102H;

    // Single reservation: word address of the last lr.w and its validity
    logic                                reservation_valid;
    logic                                next_reservation_valid;
    logic [n2l_pkg::RV_ADDR_W-3:0]        reservation_word;
    logic                                reservation_set;

    //----------------------------------------------------------
    // Sequencing
    //----------------------------------------------------------

    assign atomic_start_Q102H  = (atomic_state_Q102H == n2l_pkg::ATOMIC_IDLE) && atomic_req_valid_Q102H;
    assign atomic_read_Q102H   = atomic_state_Q102H == n2l_pkg::ATOMIC_READ;
    assign atomic_modify_Q102H = atomic_state_Q102H == n2l_pkg::ATOMIC_MODIFY;

    // Next state: sc.w needs no load, so it skips READ; DONE waits for control
    always_comb begin
        unique case (atomic_state_Q102H)
            n2l_pkg::ATOMIC_IDLE:   next_atomic_state_Q102H = !atomic_req_valid_Q102H ? n2l_pkg::ATOMIC_IDLE :
                                                             (atomic_op_Q102H == n2l_pkg::ATOMIC_SC)
                                                                 ? n2l_pkg::ATOMIC_MODIFY : n2l_pkg::ATOMIC_READ;
            n2l_pkg::ATOMIC_READ:   next_atomic_state_Q102H = n2l_pkg::ATOMIC_WAIT;
            n2l_pkg::ATOMIC_WAIT:   next_atomic_state_Q102H = n2l_pkg::ATOMIC_MODIFY;
            n2l_pkg::ATOMIC_MODIFY: next_atomic_state_Q102H = n2l_pkg::ATOMIC_DONE;
            n2l_pkg::ATOMIC_DONE:   next_atomic_state_Q102H = ready_Q102H ? n2l_pkg::ATOMIC_IDLE : n2l_pkg::ATOMIC_DONE;
            default:               next_atomic_state_Q102H = n2l_pkg::ATOMIC_IDLE;
        endcase
    end

    assign atomic_busy_Q102H         = atomic_state_Q102H != n2l_pkg::ATOMIC_IDLE;
    assign atomic_result_valid_Q102H = atomic_state_Q102H == n2l_pkg::ATOMIC_DONE;
    assign atomic_result_Q102H       = result_Q102H;

    //----------------------------------------------------------
    // Operand capture
    //----------------------------------------------------------

    // Captured at acceptance so the sequence never re-reads the pipeline
    `N2A_DFF_RST_EN(op_Q102H, atomic_op_Q102H, clk, atomic_start_Q102H, rst, n2l_pkg::ATOMIC_NONE)
    `N2A_DFF_RST_EN(captured_address_Q102H, address_Q102H, clk, atomic_start_Q102H, rst, '0)
    `N2A_DFF_RST_EN(captured_vaddr_Q102H, vaddr_Q102H, clk, atomic_start_Q102H, rst, '0)
    `N2A_DFF_RST_EN(captured_rs2_Q102H, rs2_data_Q102H, clk, atomic_start_Q102H, rst, '0)

    assign op_is_lr_Q102H  = op_Q102H == n2l_pkg::ATOMIC_LR;
    assign op_is_sc_Q102H  = op_Q102H == n2l_pkg::ATOMIC_SC;
    assign op_is_amo_Q102H = !op_is_lr_Q102H && !op_is_sc_Q102H && (op_Q102H != n2l_pkg::ATOMIC_NONE);

    //----------------------------------------------------------
    // Read-modify-write
    //----------------------------------------------------------

    // AMO operator on the loaded word and the captured rs2 (spec "Atomic
    // Memory Operations": swap, add, xor, and, or, signed/unsigned min/max)
    always_comb begin
        unique case (op_Q102H)
            n2l_pkg::ATOMIC_SWAP: amo_value_Q102H = captured_rs2_Q102H;
            n2l_pkg::ATOMIC_ADD:  amo_value_Q102H = mem_rd_data_Q105H + captured_rs2_Q102H;
            n2l_pkg::ATOMIC_XOR:  amo_value_Q102H = mem_rd_data_Q105H ^ captured_rs2_Q102H;
            n2l_pkg::ATOMIC_AND:  amo_value_Q102H = mem_rd_data_Q105H & captured_rs2_Q102H;
            n2l_pkg::ATOMIC_OR:   amo_value_Q102H = mem_rd_data_Q105H | captured_rs2_Q102H;
            n2l_pkg::ATOMIC_MIN:  amo_value_Q102H = ($signed(mem_rd_data_Q105H) < $signed(captured_rs2_Q102H))
                                                   ? mem_rd_data_Q105H : captured_rs2_Q102H;
            n2l_pkg::ATOMIC_MAX:  amo_value_Q102H = ($signed(mem_rd_data_Q105H) > $signed(captured_rs2_Q102H))
                                                   ? mem_rd_data_Q105H : captured_rs2_Q102H;
            n2l_pkg::ATOMIC_MINU: amo_value_Q102H = (mem_rd_data_Q105H < captured_rs2_Q102H)
                                                   ? mem_rd_data_Q105H : captured_rs2_Q102H;
            n2l_pkg::ATOMIC_MAXU: amo_value_Q102H = (mem_rd_data_Q105H > captured_rs2_Q102H)
                                                   ? mem_rd_data_Q105H : captured_rs2_Q102H;
            default:             amo_value_Q102H = captured_rs2_Q102H;  // sc.w stores rs2; lr.w never stores
        endcase
    end

    // sc.w succeeds only against the reservation of the most recent lr.w to
    // the same word ("SC.W succeeds only if the reservation is still valid and
    // the reservation set contains the bytes being written")
    assign sc_success_Q102H = op_is_sc_Q102H && reservation_valid &&
                              (reservation_word == captured_address_Q102H[n2l_pkg::RV_ADDR_W-1:2]);
    assign store_issue_Q102H = atomic_modify_Q102H && (op_is_amo_Q102H || sc_success_Q102H);
    assign store_data_Q102H  = amo_value_Q102H;

    // rd value: the loaded word for lr/amo, 0 on sc success, 1 on failure
    assign next_result_Q102H = op_is_sc_Q102H
                               ? (sc_success_Q102H ? '0 : n2l_pkg::RV_SC_FAILURE_CODE)
                               : mem_rd_data_Q105H;

    // Retire-facing effect of this sequence; the record names the virtual
    // address like every load/store (the golden model logs it that way)
    assign next_effect_Q102H.cmd       = store_issue_Q102H ? n2l_pkg::MEM_CMD_WRITE :
                                         op_is_lr_Q102H    ? n2l_pkg::MEM_CMD_READ :
                                                             n2l_pkg::MEM_CMD_NONE;
    assign next_effect_Q102H.address   = captured_vaddr_Q102H;
    assign next_effect_Q102H.wr_data   = store_issue_Q102H ? store_data_Q102H : '0;
    assign next_effect_Q102H.byte_en   = n2l_pkg::MEM_BYTE_EN_WORD;
    assign next_effect_Q102H.is_signed = 1'b0;

    `N2A_DFF_RST_EN(result_Q102H, next_result_Q102H, clk, atomic_modify_Q102H, rst, '0)
    `N2A_DFF_RST_EN(atomic_effect_Q102H, next_effect_Q102H, clk, atomic_modify_Q102H, rst, '0)

    //----------------------------------------------------------
    // Bus request
    //----------------------------------------------------------

    // One word load in READ, one word store in MODIFY when the operation writes
    assign atomic_mem_req_valid_Q103H  = atomic_read_Q102H || store_issue_Q102H;
    assign atomic_mem_req_Q103H.cmd    = atomic_read_Q102H  ? n2l_pkg::MEM_CMD_READ :
                                         store_issue_Q102H  ? n2l_pkg::MEM_CMD_WRITE :
                                                              n2l_pkg::MEM_CMD_NONE;
    assign atomic_mem_req_Q103H.address   = captured_address_Q102H;
    assign atomic_mem_req_Q103H.wr_data   = store_data_Q102H;
    assign atomic_mem_req_Q103H.byte_en   = n2l_pkg::MEM_BYTE_EN_WORD;
    assign atomic_mem_req_Q103H.is_signed = 1'b0;

    //----------------------------------------------------------
    // Reservation
    //----------------------------------------------------------

    // lr.w registers the physical word (Spike keeps its reservation on the
    // translated address too); sc.w (either outcome), an amo, any store, and
    // any trap or mret invalidate it. The lr.w set wins over a clear from an
    // older store landing in the same cycle
    assign reservation_set = atomic_modify_Q102H && op_is_lr_Q102H;
    assign next_reservation_valid = reservation_set ? 1'b1 :
                                    (reservation_clear || atomic_modify_Q102H) ? 1'b0 :
                                                                                 reservation_valid;

    `N2A_DFF_RST(reservation_valid, next_reservation_valid, clk, rst)
    logic [n2l_pkg::RV_ADDR_W-3:0] next_reservation_word;
    assign next_reservation_word = captured_address_Q102H[n2l_pkg::RV_ADDR_W-1:2];
    `N2A_DFF_RST_EN(reservation_word, next_reservation_word, clk,
                reservation_set, rst, '0)

    //----------------------------------------------------------
    // Sequential state
    //----------------------------------------------------------

    `N2A_DFF_RST_VAL(atomic_state_Q102H, next_atomic_state_Q102H, clk, rst, n2l_pkg::ATOMIC_IDLE)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(atomic_state_known, clk, rst, atomic_state_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(atomic_result_valid_known, clk, rst, atomic_result_valid_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(atomic_reservation_valid_known, clk, rst, reservation_valid)
    `N2A_ASSERT_ERROR(atomic_result_known_when_valid, clk, rst,
                 atomic_result_valid_Q102H |-> !$isunknown(atomic_result_Q102H))
    `N2A_ASSERT_ERROR(atomic_mem_req_known_when_valid, clk, rst,
                 atomic_mem_req_valid_Q103H |-> !$isunknown(atomic_mem_req_Q103H))

    // Protocol: a request names an operation and a running sequence owns one.
    `N2A_ASSERT_ERROR(atomic_request_names_op, clk, rst,
                 atomic_req_valid_Q102H |-> (atomic_op_Q102H != n2l_pkg::ATOMIC_NONE))
    `N2A_ASSERT_ERROR(atomic_busy_names_op, clk, rst,
                 atomic_busy_Q102H |-> (op_Q102H != n2l_pkg::ATOMIC_NONE))
    // sc.w enters MODIFY directly, everything else loads first.
    `N2A_ASSERT_ERROR(atomic_start_enters_sequence, clk, rst,
                 $past(atomic_start_Q102H) |->
                     (op_is_sc_Q102H ? atomic_modify_Q102H : atomic_read_Q102H))
    `N2A_ASSERT_ERROR(atomic_read_precedes_modify, clk, rst,
                 (atomic_modify_Q102H && !op_is_sc_Q102H) |->
                     $past(atomic_mem_req_valid_Q103H &&
                           (atomic_mem_req_Q103H.cmd == n2l_pkg::MEM_CMD_READ), 2))
    // Every issued access is word aligned: rv_exe trapped the rest in Q102H.
    `N2A_ASSERT_ERROR(atomic_word_access_aligned, clk, rst,
                 atomic_mem_req_valid_Q103H |-> (atomic_mem_req_Q103H.address[1:0] == 2'b00))
    // A result control has not taken stays valid and unchanged.
    `N2A_ASSERT_ERROR_STABLE_WHEN(atomic_result_stable_until_ready, clk, rst,
                             atomic_result_valid_Q102H && !ready_Q102H,
                             atomic_result_Q102H)
    `N2A_ASSERT_ERROR(atomic_result_holds_until_ready, clk, rst,
                 $past(atomic_result_valid_Q102H && !ready_Q102H) |-> atomic_result_valid_Q102H)

    // Reservation contract: lr.w registers its word, sc.w consumes the
    // reservation whatever its outcome, and a store or redirect drops it.
    `N2A_ASSERT_ERROR(atomic_lr_sets_reservation, clk, rst,
                 $past(reservation_set) |-> reservation_valid)
    `N2A_ASSERT_ERROR(atomic_sc_consumes_reservation, clk, rst,
                 $past(atomic_modify_Q102H && op_is_sc_Q102H) |-> !reservation_valid)
    `N2A_ASSERT_ERROR(atomic_clear_drops_reservation, clk, rst,
                 $past(reservation_clear && !reservation_set) |-> !reservation_valid)
    // A failed sc.w leaves memory alone and reports the failure code.
    `N2A_ASSERT_ERROR(atomic_failed_sc_reports_failure, clk, rst,
                 (atomic_result_valid_Q102H && op_is_sc_Q102H &&
                  (atomic_effect_Q102H.cmd == n2l_pkg::MEM_CMD_NONE)) |->
                     (atomic_result_Q102H == n2l_pkg::RV_SC_FAILURE_CODE))
    `N2A_ASSERT_ERROR(atomic_successful_sc_reports_zero, clk, rst,
                 (atomic_result_valid_Q102H && op_is_sc_Q102H &&
                  (atomic_effect_Q102H.cmd == n2l_pkg::MEM_CMD_WRITE)) |->
                     (atomic_result_Q102H == '0))

endmodule
