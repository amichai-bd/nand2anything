`include "src/common/rtl/macros.vh"

module n2a_uart_tx #(
    parameter int unsigned CLKS_PER_BIT = 217
) (
    input  logic       clk_i,
    input  logic       reset_i,
    input  logic       byte_valid_i,
    output logic       byte_ready_o,
    input  logic [7:0] byte_i,
    output logic       busy_o,
    output logic       tx_o
);
    localparam int unsigned COUNTER_WIDTH =
        (CLKS_PER_BIT <= 2) ? 1 : $clog2(CLKS_PER_BIT);
    localparam logic [COUNTER_WIDTH-1:0] BIT_CLOCK_LAST =
        COUNTER_WIDTH'(CLKS_PER_BIT - 1);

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
    } protocol_t;

    localparam protocol_t PROTOCOL_RESET = '{
        state: IDLE,
        bit_clock: '0,
        bit_index: '0,
        shift: '0
    };

    protocol_t protocol_q;
    protocol_t protocol_d;

    `N2A_ASSERT_PARAM(g_invalid_clks_per_bit, CLKS_PER_BIT >= 2,
        "n2a_uart_tx CLKS_PER_BIT must be at least 2")

    always_comb begin
        byte_ready_o = (protocol_q.state == IDLE);
        busy_o = (protocol_q.state != IDLE);

        unique case (protocol_q.state)
            START:   tx_o = 1'b0;
            DATA:    tx_o = protocol_q.shift[protocol_q.bit_index];
            default: tx_o = 1'b1;
        endcase
    end

    // Accept a byte while idle, then hold each of start, eight data, and stop
    // for CLKS_PER_BIT cycles.
    always_comb begin
        protocol_d = protocol_q;

        unique case (protocol_q.state)
            IDLE: begin
                protocol_d.bit_clock = '0;
                protocol_d.bit_index = '0;
                if (byte_valid_i) begin
                    protocol_d.shift = byte_i;
                    protocol_d.state = START;
                end
            end
            START: begin
                if (protocol_q.bit_clock == BIT_CLOCK_LAST) begin
                    protocol_d.bit_clock = '0;
                    protocol_d.state = DATA;
                end else begin
                    protocol_d.bit_clock = protocol_q.bit_clock + 1'b1;
                end
            end
            DATA: begin
                if (protocol_q.bit_clock == BIT_CLOCK_LAST) begin
                    protocol_d.bit_clock = '0;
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
                if (protocol_q.bit_clock == BIT_CLOCK_LAST) begin
                    protocol_d.bit_clock = '0;
                    protocol_d.state = IDLE;
                end else begin
                    protocol_d.bit_clock = protocol_q.bit_clock + 1'b1;
                end
            end
            default: begin
                protocol_d.state = IDLE;
                protocol_d.bit_clock = '0;
                protocol_d.bit_index = '0;
            end
        endcase
    end

    // Asynchronous reset per the UART HAS.
    `N2A_DFF_ARST_VAL(protocol_q, protocol_d, clk_i, reset_i, PROTOCOL_RESET)

    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk_i, reset_i, !$isunknown(byte_valid_i),
        "n2a_uart_tx byte_valid_i is unknown")
    `N2A_ASSERT_CLOCKED_ARST_FATAL_WHEN(clk_i, reset_i,
        (byte_valid_i && byte_ready_o), !$isunknown(byte_i),
        "n2a_uart_tx accepted unknown byte_i")
endmodule
