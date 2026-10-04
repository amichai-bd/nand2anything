`include "src/common/rtl/macros.vh"

// Cold-boot UART ownership transition. The PHY runs at exact 2 Mbaud from
// reset. I requests the fixed eight-byte identification; B requests one b
// acknowledgment. The engine owns the link only after that acknowledgment
// drains and four 2-Mbaud characters of RX/TX quiet (10 x EXACT_2M_QUARTERS
// clocks: 250 at 12.5 MHz, 500 at 25 MHz). The host
// waits at least that guard before M. Any pre-handoff framing error or
// unexpected byte, including a byte at another rate, requires cold reset.
module n2l_boot_uart_handoff #(
    // Quarter-clocks per exact 2 Mbaud bit (n2l_uart_phy): 25 at 12.5 MHz,
    // 50 at 25 MHz; the PHY runs bit_clks = EXACT_2M_QUARTERS / 4
    parameter int EXACT_2M_QUARTERS = 25
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    input  logic [15:0] rx_errors,
    input  logic        rx_idle,
    input  logic        tx_ready,
    input  logic        tx_drained,
    input  logic        engine_tx_valid,
    input  logic [7:0]  engine_tx_byte,
    output logic        engine_tx_ready,
    output logic        engine_rx_valid,
    output logic [19:0] phy_bit_clks,
    output logic        phy_tx_valid,
    output logic [7:0]  phy_tx_byte,
    output logic        high_rate,
    output logic        fault
);
    typedef enum logic [2:0] {
        WAIT_I, SEND_ID, WAIT_B, SEND_ACK, WAIT_DRAIN, FAST, FAILED
    } t_state;
    t_state state_Q1H, state_next;
    logic [2:0] id_index_Q1H, id_index_next;
    localparam int QUIET_2M = 10 * EXACT_2M_QUARTERS;
    logic [11:0] quiet_Q1H, quiet_next;
    logic [7:0] id_byte;

    always_comb begin
        case (id_index_Q1H)
            3'd0: id_byte = "N";
            3'd1: id_byte = "2";
            3'd2: id_byte = "D";
            3'd3: id_byte = "M";
            3'd4: id_byte = "A";
            3'd5: id_byte = 8'd1;
            3'd6: id_byte = 8'd2; // two receive credits
            default: id_byte = 8'h0a;
        endcase
    end

    assign high_rate = state_Q1H == FAST;
    assign fault = state_Q1H == FAILED;
    assign phy_bit_clks = 20'(EXACT_2M_QUARTERS / 4);
    assign engine_rx_valid = high_rate && rx_valid;
    assign engine_tx_ready = high_rate && tx_ready;
    assign phy_tx_valid = (state_Q1H == SEND_ID || state_Q1H == SEND_ACK) ||
                          (high_rate && engine_tx_valid);
    assign phy_tx_byte = state_Q1H == SEND_ID ? id_byte :
                         state_Q1H == SEND_ACK ? 8'h62 : engine_tx_byte;

    always_comb begin
        state_next = state_Q1H;
        id_index_next = id_index_Q1H;
        quiet_next = quiet_Q1H;
        if (state_Q1H != FAST && rx_errors != 16'b0) state_next = FAILED;
        else begin
            case (state_Q1H)
                WAIT_I: if (rx_valid) begin
                    if (rx_byte == 8'h49) begin
                        id_index_next = '0;
                        state_next = SEND_ID;
                    end else state_next = FAILED;
                end
                SEND_ID: begin
                    if (rx_valid) state_next = FAILED;
                    else if (tx_ready) begin
                        id_index_next = id_index_Q1H + 3'd1;
                        if (id_index_Q1H == 3'd7) state_next = WAIT_B;
                    end
                end
                WAIT_B: if (rx_valid) begin
                    if (rx_byte == 8'h42 && tx_drained) state_next = SEND_ACK;
                    else if (rx_byte == 8'h49 && tx_drained) begin
                        id_index_next = '0;
                        state_next = SEND_ID;
                    end else state_next = FAILED;
                end
                SEND_ACK: begin
                    if (rx_valid) state_next = FAILED;
                    else if (tx_ready) begin
                        quiet_next = '0;
                        state_next = WAIT_DRAIN;
                    end
                end
                WAIT_DRAIN: begin
                    if (rx_valid) state_next = FAILED;
                    else if (!tx_drained || !rx_idle) quiet_next = '0;
                    else if (quiet_Q1H == 12'(QUIET_2M)) state_next = FAST;
                    else quiet_next = quiet_Q1H + 12'd1;
                end
                FAST: state_next = FAST;
                default: state_next = FAILED;
            endcase
        end
    end
    `N2A_DFF_RST_VAL(state_Q1H, state_next, clk, rst, WAIT_I)
    `N2A_DFF_RST(id_index_Q1H, id_index_next, clk, rst)
    `N2A_DFF_RST(quiet_Q1H, quiet_next, clk, rst)

    `N2A_ASSERT_PARAM(g_boot_handoff_quiet, (EXACT_2M_QUARTERS >= 8) && (QUIET_2M < 4096),
                      "n2l_boot_uart_handoff: the quiet guard must fit its 12-bit counter")
    `N2A_ASSERT_ERROR_NEVER(boot_handoff_no_engine_before_fast, clk, rst,
        !high_rate && (engine_rx_valid || engine_tx_ready))
    `N2A_ASSERT_ERROR_NEVER(boot_handoff_no_tx_after_fault, clk, rst,
        fault && phy_tx_valid)
endmodule
