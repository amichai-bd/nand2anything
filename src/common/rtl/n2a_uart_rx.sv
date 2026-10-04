`include "src/common/rtl/macros.vh"

// The bit period is CLKS_PER_BIT + FRAC_NUM/FRAC_DEN clocks. A nonzero
// fraction stretches individual bits by one clock from a per-frame remainder
// accumulator, so an exact baud such as 3 Mbaud at 25 MHz (8 1/3 clocks) has
// no cumulative drift; the default zero fraction is the integer divisor.
module n2a_uart_rx #(
    parameter int unsigned CLKS_PER_BIT = 217,
    parameter int unsigned FRAC_NUM = 0,
    parameter int unsigned FRAC_DEN = 1
) (
    input  logic       clk_i,
    input  logic       reset_i,
    input  logic       rx_i,
    output logic [7:0] byte_o,
    output logic       byte_valid_o,
    output logic       busy_o,
    output logic       framing_error_o
);
    localparam int unsigned COUNTER_WIDTH = $clog2(CLKS_PER_BIT + 1);
    localparam int unsigned ACC_WIDTH = (FRAC_DEN < 2) ? 1 : $clog2(2 * FRAC_DEN);
    localparam int unsigned HALF_CLKS_PER_BIT =
        ((CLKS_PER_BIT * FRAC_DEN) + FRAC_NUM) / (2 * FRAC_DEN);
    localparam logic [COUNTER_WIDTH-1:0] BIT_CLOCK_LAST =
        COUNTER_WIDTH'(CLKS_PER_BIT - 1);
    localparam logic [COUNTER_WIDTH-1:0] HALF_BIT_CLOCK_LAST =
        COUNTER_WIDTH'(HALF_CLKS_PER_BIT - 1);

    typedef enum logic [1:0] {
        IDLE,
        START,
        DATA,
        STOP
    } state_t;

    // Protocol state: one struct register, one owner.
    typedef struct packed {
        state_t                   state;
        logic [COUNTER_WIDTH-1:0] bit_clock;
        logic [2:0]               bit_index;
        logic [7:0]               shift;
        logic [ACC_WIDTH-1:0]     frac_acc;
        logic                     extra;
    } protocol_t;

    localparam protocol_t PROTOCOL_RESET = '{
        state: IDLE,
        bit_clock: '0,
        bit_index: '0,
        shift: '0,
        frac_acc: '0,
        extra: 1'b0
    };

    protocol_t  protocol_q;
    protocol_t  protocol_d;
    logic       rx_sync;
    logic [7:0] byte_d;
    logic       byte_valid_d;
    logic       framing_error_d;
    logic       bit_done;
    logic [ACC_WIDTH:0] frac_sum;

    `N2A_ASSERT_PARAM(g_invalid_clks_per_bit, CLKS_PER_BIT >= 2,
        "n2a_uart_rx CLKS_PER_BIT must be at least 2")
    `N2A_ASSERT_PARAM(g_invalid_fraction, (FRAC_DEN >= 1) && (FRAC_NUM < FRAC_DEN),
        "n2a_uart_rx FRAC_NUM must be below FRAC_DEN")

    // End of the current full bit, including its optional stretch clock, and
    // the remainder that decides whether the next bit is stretched.
    assign bit_done = (protocol_q.bit_clock ==
                       (BIT_CLOCK_LAST + COUNTER_WIDTH'(protocol_q.extra)));
    assign frac_sum = (ACC_WIDTH+1)'(protocol_q.frac_acc) + (ACC_WIDTH+1)'(FRAC_NUM);

    n2a_cdc_bit_sync #(
        .STAGES(2),
        .RESET_VALUE(1'b1)
    ) rx_synchronizer (
        .clk_i(clk_i),
        .reset_i(reset_i),
        .async_i(rx_i),
        .sync_o(rx_sync)
    );

    assign busy_o = (protocol_q.state != IDLE);

    // Sample the start bit at mid-bit, then each data and stop bit one bit
    // period later. Valid and error are one-cycle pulses at the stop sample.
    always_comb begin
        protocol_d = protocol_q;
        byte_d = byte_o;
        byte_valid_d = 1'b0;
        framing_error_d = 1'b0;

        unique case (protocol_q.state)
            IDLE: begin
                protocol_d.bit_clock = '0;
                protocol_d.bit_index = '0;
                protocol_d.frac_acc = '0;
                protocol_d.extra = 1'b0;
                if (!rx_sync) begin
                    protocol_d.state = START;
                end
            end
            START: begin
                if (protocol_q.bit_clock == HALF_BIT_CLOCK_LAST) begin
                    protocol_d.bit_clock = '0;
                    protocol_d.extra = (frac_sum >= (ACC_WIDTH+1)'(FRAC_DEN));
                    protocol_d.frac_acc = protocol_d.extra ?
                        ACC_WIDTH'(frac_sum - (ACC_WIDTH+1)'(FRAC_DEN)) : ACC_WIDTH'(frac_sum);
                    if (!rx_sync) begin
                        protocol_d.state = DATA;
                    end else begin
                        protocol_d.state = IDLE;
                    end
                end else begin
                    protocol_d.bit_clock = protocol_q.bit_clock + 1'b1;
                end
            end
            DATA: begin
                if (bit_done) begin
                    protocol_d.bit_clock = '0;
                    protocol_d.extra = (frac_sum >= (ACC_WIDTH+1)'(FRAC_DEN));
                    protocol_d.frac_acc = protocol_d.extra ?
                        ACC_WIDTH'(frac_sum - (ACC_WIDTH+1)'(FRAC_DEN)) : ACC_WIDTH'(frac_sum);
                    protocol_d.shift[protocol_q.bit_index] = rx_sync;
                    if (protocol_q.bit_index == 3'd7) begin
                        protocol_d.state = STOP;
                    end else begin
                        protocol_d.bit_index = protocol_q.bit_index + 1'b1;
                    end
                end else begin
                    protocol_d.bit_clock = protocol_q.bit_clock + 1'b1;
                end
            end
            STOP: begin
                if (bit_done) begin
                    protocol_d.bit_clock = '0;
                    protocol_d.state = IDLE;
                    if (rx_sync) begin
                        byte_d = protocol_q.shift;
                        byte_valid_d = 1'b1;
                    end else begin
                        framing_error_d = 1'b1;
                    end
                end else begin
                    protocol_d.bit_clock = protocol_q.bit_clock + 1'b1;
                end
            end
            default: begin
                protocol_d.state = IDLE;
                protocol_d.bit_clock = '0;
                protocol_d.bit_index = '0;
                protocol_d.frac_acc = '0;
                protocol_d.extra = 1'b0;
            end
        endcase
    end

    // Asynchronous reset per the UART HAS; every register shares it.
    `N2A_DFF_ARST_VAL(protocol_q, protocol_d, clk_i, reset_i, PROTOCOL_RESET)
    `N2A_DFF_ARST_VAL(byte_o, byte_d, clk_i, reset_i, 8'h00)
    `N2A_DFF_ARST_VAL(byte_valid_o, byte_valid_d, clk_i, reset_i, 1'b0)
    `N2A_DFF_ARST_VAL(framing_error_o, framing_error_d, clk_i, reset_i, 1'b0)

    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk_i, reset_i, !$isunknown(rx_sync),
        "n2a_uart_rx synchronized input is unknown")
    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk_i, reset_i,
        !(byte_valid_o && framing_error_o),
        "n2a_uart_rx valid and error overlap")
endmodule
