// Multiply/divide unit (Q102H, multi-cycle)
//----------------------------------------------------------
// 1. Capture the forwarded execute operands as magnitudes plus result signs.
// 2. Capture an inferred 32x32 product, or iterate restoring division.
// 3. Apply the RV32M sign and division-by-zero rules to the raw result.
// 4. Hold the result valid until control accepts it into Q103H.
//----------------------------------------------------------
// Multiply captures its product then spends one RUN cycle; divide/remainder
// use a registered setup and only the possible quotient bits. A matching
// completed DIV/REM pair reuses both results. Control owns stall and acceptance.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_muldiv
(
    input  logic                         clk,
    input  logic                         rst,
    input  logic                         muldiv_req_valid_Q102H,
    // The slot that started the run was killed (an older instruction's
    // replay flushed it): the run is abandoned and the unit returns to idle
    input  logic                         kill_Q102H,
    input  logic                         ready_Q102H,  // stage advance permission from rv_ctrl
    input  n2l_pkg::t_muldiv_op           muldiv_op_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   rs1_data_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   rs2_data_Q102H,

    output logic                         muldiv_busy_Q102H,
    output logic                         muldiv_result_valid_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]   muldiv_result_Q102H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    localparam int PRODUCT_W = 2 * n2l_pkg::RV_XLEN;
    localparam logic [n2l_pkg::RV_MULDIV_COUNT_W-1:0] MAX_SHIFT =
        n2l_pkg::RV_MULDIV_COUNT_W'(n2l_pkg::RV_MULDIV_ITERATIONS - 1);
    localparam logic [n2l_pkg::RV_MULDIV_COUNT_W-1:0] ITERATION_INCREMENT =
        n2l_pkg::RV_MULDIV_COUNT_W'(1);

    n2l_pkg::t_muldiv_state                 muldiv_state_Q102H;
    n2l_pkg::t_muldiv_state                 next_muldiv_state_Q102H;
    logic [n2l_pkg::RV_MULDIV_COUNT_W-1:0]  iteration_Q102H;
    logic [n2l_pkg::RV_MULDIV_COUNT_W-1:0]  next_iteration_Q102H;
    logic                                  muldiv_start_Q102H;
    logic                                  muldiv_run_Q102H;
    logic                                  last_iteration_Q102H;
    logic                                  iterate_en_Q102H;
    logic                                  div_request_Q102H;
    logic                                  div_start_Q102H;
    logic                                  div_setup_Q102H;
    logic                                  div_reuse_Q102H;
    logic                                  div_reusable_Q102H;
    logic                                  next_div_reusable_Q102H;
    logic                                  div_signed_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            divisor_raw_Q102H;
    logic                                  quotient_negative_Q102H;
    logic [n2l_pkg::RV_MULDIV_COUNT_W-1:0] dividend_msb_Q102H;
    logic [n2l_pkg::RV_MULDIV_COUNT_W-1:0] divisor_msb_Q102H;
    logic [n2l_pkg::RV_MULDIV_COUNT_W-1:0] setup_count_Q102H;
    logic [PRODUCT_W-1:0]                  aligned_dividend_Q102H;
    logic                                  dividend_small_Q102H;

    // Request-side operand classification
    logic                                  rs1_signed_Q102H;
    logic                                  rs2_signed_Q102H;
    logic                                  rs1_negative_Q102H;
    logic                                  rs2_negative_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            rs1_magnitude_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            rs2_magnitude_Q102H;

    // Operation context captured when the request is accepted
    n2l_pkg::t_muldiv_op                    op_Q102H;
    logic                                  is_div_class_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            divisor_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            dividend_Q102H;
    logic                                  product_negative_Q102H;
    logic                                  dividend_negative_Q102H;
    logic                                  divide_by_zero_Q102H;

    // Iteration state
    logic [PRODUCT_W-1:0]                  product_Q102H;
    logic [PRODUCT_W-1:0]                  next_product_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            remainder_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            next_remainder_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            quotient_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            next_quotient_Q102H;
    logic [n2l_pkg::RV_XLEN:0]              trial_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            trial_difference_Q102H;
    logic                                  trial_fits_Q102H;

    // Result formation
    logic [PRODUCT_W-1:0]                  signed_product_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            signed_quotient_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]            signed_remainder_Q102H;

    //----------------------------------------------------------
    // Sequencing
    //----------------------------------------------------------

    assign div_request_Q102H = (muldiv_op_Q102H == n2l_pkg::MULDIV_DIV) ||
                              (muldiv_op_Q102H == n2l_pkg::MULDIV_DIVU) ||
                              (muldiv_op_Q102H == n2l_pkg::MULDIV_REM) ||
                              (muldiv_op_Q102H == n2l_pkg::MULDIV_REMU);
    assign muldiv_start_Q102H = (muldiv_state_Q102H == n2l_pkg::MULDIV_IDLE) && muldiv_req_valid_Q102H && !kill_Q102H;
    assign div_start_Q102H = muldiv_start_Q102H && div_request_Q102H;
    assign div_setup_Q102H = muldiv_state_Q102H == n2l_pkg::MULDIV_DIV_SETUP;
    assign div_reuse_Q102H = div_reusable_Q102H && (rs1_data_Q102H == dividend_Q102H) &&
                            (rs2_data_Q102H == divisor_raw_Q102H) && (rs1_signed_Q102H == div_signed_Q102H);
    assign muldiv_run_Q102H   = muldiv_state_Q102H == n2l_pkg::MULDIV_RUN;
    assign last_iteration_Q102H = muldiv_run_Q102H && (iteration_Q102H == 0);

    // Next state: DONE waits for control to take the result (debug hold may defer it)
    always_comb begin
        unique case (muldiv_state_Q102H)
            n2l_pkg::MULDIV_IDLE: begin
                next_muldiv_state_Q102H = n2l_pkg::MULDIV_IDLE;
                if (muldiv_start_Q102H) begin
                    if (!div_request_Q102H) next_muldiv_state_Q102H = n2l_pkg::MULDIV_RUN;
                    else if (div_reuse_Q102H || rs2_data_Q102H == '0) next_muldiv_state_Q102H = n2l_pkg::MULDIV_DONE;
                    else next_muldiv_state_Q102H = n2l_pkg::MULDIV_DIV_SETUP;
                end
            end
            n2l_pkg::MULDIV_DIV_SETUP: next_muldiv_state_Q102H = dividend_small_Q102H ? n2l_pkg::MULDIV_DONE : n2l_pkg::MULDIV_RUN;
            n2l_pkg::MULDIV_RUN:  next_muldiv_state_Q102H = last_iteration_Q102H ? n2l_pkg::MULDIV_DONE : n2l_pkg::MULDIV_RUN;
            n2l_pkg::MULDIV_DONE: next_muldiv_state_Q102H = ready_Q102H ? n2l_pkg::MULDIV_IDLE : n2l_pkg::MULDIV_DONE;
            default:             next_muldiv_state_Q102H = n2l_pkg::MULDIV_IDLE;
        endcase
        if (kill_Q102H) next_muldiv_state_Q102H = n2l_pkg::MULDIV_IDLE;
    end

    // The counter holds remaining iterations minus one: 0..31 represents
    // 1..32 restoring steps, without increasing the existing counter width.
    assign next_iteration_Q102H = div_setup_Q102H ? setup_count_Q102H :
                                 (muldiv_run_Q102H && is_div_class_Q102H) ? iteration_Q102H - ITERATION_INCREMENT : '0;

    // An unfinished or killed division is never a cache entry. Keep the last
    // completed pair across multiplication and idle/held-DONE cycles.
    always_comb begin
        next_div_reusable_Q102H = div_reusable_Q102H;
        if (div_start_Q102H) next_div_reusable_Q102H = div_reuse_Q102H || (rs2_data_Q102H == '0);
        if ((div_setup_Q102H && dividend_small_Q102H) ||
            (last_iteration_Q102H && is_div_class_Q102H)) next_div_reusable_Q102H = 1'b1;
        if (kill_Q102H) next_div_reusable_Q102H = 1'b0;
    end

    assign muldiv_busy_Q102H         = muldiv_state_Q102H != n2l_pkg::MULDIV_IDLE;
    assign muldiv_result_valid_Q102H = muldiv_state_Q102H == n2l_pkg::MULDIV_DONE;

    //----------------------------------------------------------
    // Operand capture
    //----------------------------------------------------------

    // Signedness of each source per operation (MULHSU: signed rs1, unsigned rs2)
    always_comb begin
        unique case (muldiv_op_Q102H)
            n2l_pkg::MULDIV_MULH:   {rs1_signed_Q102H, rs2_signed_Q102H} = 2'b11;
            n2l_pkg::MULDIV_MULHSU: {rs1_signed_Q102H, rs2_signed_Q102H} = 2'b10;
            n2l_pkg::MULDIV_DIV:    {rs1_signed_Q102H, rs2_signed_Q102H} = 2'b11;
            n2l_pkg::MULDIV_REM:    {rs1_signed_Q102H, rs2_signed_Q102H} = 2'b11;
            default:               {rs1_signed_Q102H, rs2_signed_Q102H} = 2'b00;  // MUL, MULHU, DIVU, REMU
        endcase
    end

    // Magnitudes make the iteration unsigned; INT_MIN keeps its bit pattern
    assign rs1_negative_Q102H  = rs1_signed_Q102H && rs1_data_Q102H[n2l_pkg::RV_XLEN-1];
    assign rs2_negative_Q102H  = rs2_signed_Q102H && rs2_data_Q102H[n2l_pkg::RV_XLEN-1];
    assign rs1_magnitude_Q102H = rs1_negative_Q102H ? -rs1_data_Q102H : rs1_data_Q102H;
    assign rs2_magnitude_Q102H = rs2_negative_Q102H ? -rs2_data_Q102H : rs2_data_Q102H;

    // Captured at acceptance so later forwarding changes cannot disturb the run
    `N2A_DFF_RST_EN(op_Q102H, muldiv_op_Q102H, clk, muldiv_start_Q102H, rst, n2l_pkg::MULDIV_NONE)
    `N2A_DFF_RST_EN(divisor_Q102H, rs2_magnitude_Q102H, clk, div_start_Q102H, rst, '0)
    `N2A_DFF_RST_EN(dividend_Q102H, rs1_data_Q102H, clk, div_start_Q102H, rst, '0)
    logic next_product_negative_Q102H;
    assign next_product_negative_Q102H = rs1_negative_Q102H ^ rs2_negative_Q102H;
    `N2A_DFF_RST_EN(product_negative_Q102H, next_product_negative_Q102H, clk, muldiv_start_Q102H, rst, 1'b0)
    `N2A_DFF_RST_EN(dividend_negative_Q102H, rs1_negative_Q102H, clk, div_start_Q102H, rst, 1'b0)
    logic next_divide_by_zero_Q102H;
    assign next_divide_by_zero_Q102H = rs2_data_Q102H == '0;
    `N2A_DFF_RST_EN(divide_by_zero_Q102H, next_divide_by_zero_Q102H, clk, div_start_Q102H, rst, 1'b0)

    `N2A_DFF_RST_EN(divisor_raw_Q102H, rs2_data_Q102H, clk, div_start_Q102H, rst, '0)
    `N2A_DFF_RST_EN(div_signed_Q102H, rs1_signed_Q102H, clk, div_start_Q102H, rst, 1'b0)
    `N2A_DFF_RST_EN(quotient_negative_Q102H, next_product_negative_Q102H, clk, div_start_Q102H, rst, 1'b0)
    `N2A_DFF_RST(div_reusable_Q102H, next_div_reusable_Q102H, clk, rst)

    assign is_div_class_Q102H = (op_Q102H == n2l_pkg::MULDIV_DIV)  || (op_Q102H == n2l_pkg::MULDIV_DIVU) ||
                                (op_Q102H == n2l_pkg::MULDIV_REM)  || (op_Q102H == n2l_pkg::MULDIV_REMU);

    //----------------------------------------------------------
    // Registered inferred multiplier
    //----------------------------------------------------------

    // Unsigned 32x32 operands and a full-width product infer FPGA multipliers.
    // Capture once at admission; sign correction supplies MULH/MULHSU while
    // MUL keeps the low product. One RUN cycle separates capture from DONE.
    assign next_product_Q102H = rs1_magnitude_Q102H * rs2_magnitude_Q102H;

    //----------------------------------------------------------
    // Restoring divider
    //----------------------------------------------------------

    // Normalize captured magnitudes, not live forwarding operands. The top
    // dividend bits already form a remainder below the divisor. Skipping
    // their zero quotient bits leaves msb(n)-msb(d)+1 useful iterations.
    // This SETUP register boundary keeps magnitude negation off this path.
    always_comb begin
        dividend_msb_Q102H = '0;
        divisor_msb_Q102H = '0;
        for (int bit_index = 0; bit_index < n2l_pkg::RV_XLEN; bit_index++) begin
            if (quotient_Q102H[bit_index]) dividend_msb_Q102H = n2l_pkg::RV_MULDIV_COUNT_W'(bit_index);
            if (divisor_Q102H[bit_index]) divisor_msb_Q102H = n2l_pkg::RV_MULDIV_COUNT_W'(bit_index);
        end
        dividend_small_Q102H = (quotient_Q102H == '0) || (dividend_msb_Q102H < divisor_msb_Q102H);
        setup_count_Q102H = dividend_msb_Q102H - divisor_msb_Q102H;
        aligned_dividend_Q102H = {{n2l_pkg::RV_XLEN{1'b0}}, quotient_Q102H} << (MAX_SHIFT - setup_count_Q102H);
    end

    // Each step shifts the next dividend bit into the partial remainder and
    // keeps the divisor subtracted only when it fits; the compare owns the
    // borrow, so the difference only needs the low XLEN bits
    assign trial_Q102H            = {remainder_Q102H, quotient_Q102H[n2l_pkg::RV_XLEN-1]};
    assign trial_fits_Q102H       = trial_Q102H >= {1'b0, divisor_Q102H};
    assign trial_difference_Q102H = trial_Q102H[n2l_pkg::RV_XLEN-1:0] - divisor_Q102H;

    // Multiplication and cache hits preserve both divider results. A fresh
    // divide first captures its magnitude; SETUP aligns it for the iteration.
    always_comb begin
        next_remainder_Q102H = remainder_Q102H;
        next_quotient_Q102H = quotient_Q102H;
        if (div_start_Q102H && !div_reuse_Q102H) begin
            next_remainder_Q102H = '0;
            next_quotient_Q102H = rs1_magnitude_Q102H;
        end else if (div_setup_Q102H) begin
            next_remainder_Q102H = dividend_small_Q102H ? quotient_Q102H : aligned_dividend_Q102H[PRODUCT_W-1:n2l_pkg::RV_XLEN];
            next_quotient_Q102H = dividend_small_Q102H ? '0 : aligned_dividend_Q102H[n2l_pkg::RV_XLEN-1:0];
        end else if (muldiv_run_Q102H && is_div_class_Q102H) begin
            next_remainder_Q102H = trial_fits_Q102H ? trial_difference_Q102H : trial_Q102H[n2l_pkg::RV_XLEN-1:0];
            next_quotient_Q102H = {quotient_Q102H[n2l_pkg::RV_XLEN-2:0], trial_fits_Q102H};
        end
    end

    //----------------------------------------------------------
    // Result formation
    //----------------------------------------------------------

    // Restore two's complement: the quotient follows the operand sign
    // difference, the remainder follows the dividend
    assign signed_product_Q102H   = product_negative_Q102H  ? -product_Q102H   : product_Q102H;
    assign signed_quotient_Q102H  = quotient_negative_Q102H  ? -quotient_Q102H  : quotient_Q102H;
    assign signed_remainder_Q102H = dividend_negative_Q102H ? -remainder_Q102H : remainder_Q102H;

    // Result select; division by zero returns the spec constants instead of
    // the raw iteration result. INT_MIN / -1 needs no special case: negating
    // the 0x8000_0000 quotient magnitude leaves it in place with remainder 0.
    always_comb begin
        unique case (op_Q102H)
            n2l_pkg::MULDIV_MUL:    muldiv_result_Q102H = signed_product_Q102H[n2l_pkg::RV_XLEN-1:0];
            n2l_pkg::MULDIV_MULH,
            n2l_pkg::MULDIV_MULHSU,
            n2l_pkg::MULDIV_MULHU:  muldiv_result_Q102H = signed_product_Q102H[PRODUCT_W-1:n2l_pkg::RV_XLEN];
            n2l_pkg::MULDIV_DIV,
            n2l_pkg::MULDIV_DIVU:   muldiv_result_Q102H = divide_by_zero_Q102H ? '1 : signed_quotient_Q102H;
            n2l_pkg::MULDIV_REM,
            n2l_pkg::MULDIV_REMU:   muldiv_result_Q102H = divide_by_zero_Q102H ? dividend_Q102H : signed_remainder_Q102H;
            default:               muldiv_result_Q102H = '0;
        endcase
    end

    //----------------------------------------------------------
    // Sequential state
    //----------------------------------------------------------

    `N2A_DFF_RST_VAL(muldiv_state_Q102H, next_muldiv_state_Q102H, clk, rst, n2l_pkg::MULDIV_IDLE)
    `N2A_DFF_RST(iteration_Q102H, next_iteration_Q102H, clk, rst)

    // Product captures only at admission; division registers also step in RUN
    assign iterate_en_Q102H = div_start_Q102H || div_setup_Q102H || (muldiv_run_Q102H && is_div_class_Q102H);
    `N2A_DFF_RST_EN(product_Q102H, next_product_Q102H, clk, muldiv_start_Q102H, rst, '0)
    `N2A_DFF_RST_EN(remainder_Q102H, next_remainder_Q102H, clk, iterate_en_Q102H, rst, '0)
    `N2A_DFF_RST_EN(quotient_Q102H, next_quotient_Q102H, clk, iterate_en_Q102H, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(muldiv_state_known, clk, rst, muldiv_state_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(muldiv_result_valid_known, clk, rst, muldiv_result_valid_Q102H)
    `N2A_ASSERT_ERROR(muldiv_result_known_when_valid, clk, rst,
                 muldiv_result_valid_Q102H |-> !$isunknown(muldiv_result_Q102H))

    // Protocol: a request must name an operation; a result belongs to one.
    `N2A_ASSERT_ERROR(muldiv_request_names_op, clk, rst,
                 muldiv_req_valid_Q102H |-> (muldiv_op_Q102H != n2l_pkg::MULDIV_NONE))
    `N2A_ASSERT_ERROR(muldiv_result_names_op, clk, rst,
                 muldiv_result_valid_Q102H |-> (op_Q102H != n2l_pkg::MULDIV_NONE))
    `N2A_ASSERT_ERROR(muldiv_start_enters_busy, clk, rst,
                 $past(!rst && muldiv_start_Q102H) |-> muldiv_busy_Q102H)
    `N2A_ASSERT_ERROR_STABLE_WHEN(muldiv_result_stable_until_ready, clk, rst,
                             muldiv_result_valid_Q102H && !ready_Q102H && !kill_Q102H,
                             muldiv_result_Q102H)
    `N2A_ASSERT_ERROR(muldiv_result_holds_until_ready, clk, rst,
                 $past(!rst && muldiv_result_valid_Q102H && !ready_Q102H && !kill_Q102H) |-> muldiv_result_valid_Q102H)

    // Restoring-division invariant: the partial remainder stays below the divisor.
    `N2A_ASSERT_ERROR(muldiv_remainder_below_divisor, clk, rst,
                 (muldiv_run_Q102H && is_div_class_Q102H && !divide_by_zero_Q102H) |->
                     (remainder_Q102H < divisor_Q102H))

endmodule
