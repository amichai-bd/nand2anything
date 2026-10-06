`include "src/common/rtl/macros.vh"
// nand2linux UART bit-serial PHY (MAS_uart16550.md "Board PHY")
//----------------------------------------------------------
// 1. Serialise the bytes the 16550 transmits (tx_valid/tx_byte, one per
//    character time in baud mode) as 8N1 frames at bit_clks clocks per bit
//    through a small FIFO, with no idle cycle between queued frames.
// 2. Deserialise 8N1 frames from the rx pin (two-flop synchroniser, start
//    bit qualified at mid-bit, data sampled at mid-bit, stop bit checked)
//    into rx_valid/rx_byte for the 16550's receive FIFO.
// 3. bit_clks is the 16550's divisor times its prescale (n2l_soc
//    console_bit_clks): the loader stub and Linux program the rate, the
//    PHY follows. A frame in flight keeps the rate it started with.
//----------------------------------------------------------
// 8N1 only: the console is 8N1 (chosen/stdout-path and the loader), LCR
// frame variations are not shifted (MAS_uart16550.md "Known Deferrals").
//----------------------------------------------------------


module n2l_uart_phy #(
    parameter int TX_FIFO_DEPTH = 16,
    // Board-only exact-average 2 Mbaud: a bit_clks of EXACT_2M_QUARTERS / 4
    // (6 at 12.5 MHz, 12 at 25 MHz) runs EXACT_2M_QUARTERS quarter-clocks per
    // bit (6.25 = 6,6,6,7; 12.5 = 12,13,12,13). Other divisors and the
    // default configuration retain their integer timing.
    parameter bit EXACT_2M_DIVISOR6 = 1'b0,
    parameter int EXACT_2M_QUARTERS = 25
)
(
    input  logic        clk,
    input  logic        rst,

    // Clocks per bit (a value of 0 or 1 runs one clock per bit)
    input  logic [19:0] bit_clks,

    // The 16550's byte sides
    input  logic        tx_valid,
    input  logic [7:0]  tx_byte,
    output logic        tx_ready,
    output logic        tx_drained,
    output logic        rx_valid,
    output logic [7:0]  rx_byte,

    // The pins
    input  logic        rx,
    output logic        tx,

    // Activity (board LEDs)
    output logic        tx_busy,
    output logic        rx_busy,
    // Frames dropped: a start bit that did not hold, a stop bit that was low
    output logic [15:0] rx_frame_errors
);

    localparam int PTR_W = $clog2(TX_FIFO_DEPTH);
    localparam int CNT_W = PTR_W + 1;

    // Exact 2 Mbaud: the nominal bit_clks, and the extra clock of each bit in
    // the four-bit quarter cycle. Transmit bit k (k = quarter + 1, the first
    // bit after a burst start being k = 0) ends at floor((k + 1) Q / 4); a
    // receive sample k sits at floor((2k + 1) Q / 8), the middle of bit k
    localparam int Q_2M        = EXACT_2M_QUARTERS;
    localparam int N_2M        = Q_2M / 4;
    localparam int RX_HALF_2M  = Q_2M / 8;
    localparam logic [3:0] TX_EXTRA_2M = {1'(((5 * Q_2M) / 4) - ((4 * Q_2M) / 4) - N_2M),
                                          1'(((4 * Q_2M) / 4) - ((3 * Q_2M) / 4) - N_2M),
                                          1'(((3 * Q_2M) / 4) - ((2 * Q_2M) / 4) - N_2M),
                                          1'(((2 * Q_2M) / 4) - ((1 * Q_2M) / 4) - N_2M)};
    localparam logic [3:0] RX_EXTRA_2M = {1'(((9 * Q_2M) / 8) - ((7 * Q_2M) / 8) - N_2M),
                                          1'(((7 * Q_2M) / 8) - ((5 * Q_2M) / 8) - N_2M),
                                          1'(((5 * Q_2M) / 8) - ((3 * Q_2M) / 8) - N_2M),
                                          1'(((3 * Q_2M) / 8) - ((1 * Q_2M) / 8) - N_2M)};

    // Effective bit period (at least one clock)
    logic [19:0] period;
    logic [19:0] half_period;
    logic        exact_2m;

    // TX FIFO and shifter
    logic [7:0]       tx_mem_Q1H [0:TX_FIFO_DEPTH-1];
    logic [7:0]       next_tx_mem [0:TX_FIFO_DEPTH-1];
    logic [PTR_W-1:0] tx_wr_ptr_Q1H;
    logic [PTR_W-1:0] tx_rd_ptr_Q1H;
    logic [CNT_W-1:0] tx_count_Q1H;
    logic             tx_push;
    logic             tx_pop;
    logic [9:0]       tx_shift_Q1H;
    logic [3:0]       tx_bits_left_Q1H;
    logic [19:0]      tx_clks_Q1H;
    logic [19:0]      tx_period_Q1H;
    logic [1:0]       tx_quarter_Q1H;
    logic             tx_exact_Q1H;
    logic [19:0]      tx_next_period;
    logic             tx_active_Q1H;
    logic             tx_bit_done;

    // RX synchroniser and sampler
    (* ASYNC_REG = "TRUE" *) logic rx_meta_Q1H;
    (* ASYNC_REG = "TRUE" *) logic rx_sync_Q2H;
    logic        rx_prev_Q3H;
    logic [1:0]  rx_state_Q1H;
    logic [19:0] rx_clks_Q1H;
    logic [19:0] rx_period_Q1H;
    logic [1:0]  rx_quarter_Q1H;
    logic        rx_exact_Q1H;
    logic [19:0] rx_next_period;
    logic [3:0]  rx_bits_Q1H;
    logic [7:0]  rx_shift_Q1H;
    logic        rx_tick;
    logic        next_rx_valid;
    logic [7:0]  next_rx_byte;
    logic        rx_error;

    localparam logic [1:0] RX_IDLE  = 2'd0;
    localparam logic [1:0] RX_START = 2'd1;
    localparam logic [1:0] RX_DATA  = 2'd2;
    localparam logic [1:0] RX_STOP  = 2'd3;

    assign period      = (bit_clks == '0) ? 20'd1 : bit_clks;
    assign half_period = {1'b0, period[19:1]};
    assign exact_2m    = EXACT_2M_DIVISOR6 && (bit_clks == 20'(N_2M));

    //----------------------------------------------------------
    // Transmitter
    //----------------------------------------------------------

    // A push into a full FIFO is dropped, even with a simultaneous pop.
    // Producers must pace at no more than one byte per character time.
    assign tx_ready = tx_count_Q1H != CNT_W'(TX_FIFO_DEPTH);
    assign tx_push = tx_valid && tx_ready;
    // Reload at the end of the complete stop bit, without an extra idle
    // cycle: the mux can supply one byte every ten bit periods.
    assign tx_pop  = (!tx_active_Q1H || (tx_bit_done && (tx_bits_left_Q1H == 4'd0)))
                     && (tx_count_Q1H != '0);
    assign tx_bit_done = tx_active_Q1H && (tx_clks_Q1H == tx_period_Q1H - 20'd1);

    always_comb begin
        for (int i = 0; i < TX_FIFO_DEPTH; i++) next_tx_mem[i] = tx_mem_Q1H[i];
        if (tx_push) next_tx_mem[tx_wr_ptr_Q1H] = tx_byte;
    end
    `N2A_DFF_ARRAY_RST_EN(tx_mem_Q1H, next_tx_mem, clk, 1'b1, rst)
    logic [PTR_W-1:0] tx_wr_ptr_Q1H_next;
    assign tx_wr_ptr_Q1H_next = tx_wr_ptr_Q1H + PTR_W'(tx_push);
    `N2A_DFF_RST(tx_wr_ptr_Q1H, tx_wr_ptr_Q1H_next, clk, rst)
    logic [PTR_W-1:0] tx_rd_ptr_Q1H_next;
    assign tx_rd_ptr_Q1H_next = tx_rd_ptr_Q1H + PTR_W'(tx_pop);
    `N2A_DFF_RST(tx_rd_ptr_Q1H, tx_rd_ptr_Q1H_next, clk, rst)
    logic [CNT_W-1:0] tx_count_Q1H_next;
    assign tx_count_Q1H_next = tx_count_Q1H + CNT_W'(tx_push) - CNT_W'(tx_pop);
    `N2A_DFF_RST(tx_count_Q1H, tx_count_Q1H_next, clk, rst)

    // Frame: start (0), eight data bits LSB first, stop (1); shifted out of bit 0
    logic tx_active_Q1H_next;
    assign tx_active_Q1H_next = tx_pop ? 1'b1 :
        (tx_bit_done && tx_bits_left_Q1H == 4'd0) ? 1'b0 : tx_active_Q1H;
    `N2A_DFF_RST_VAL(tx_active_Q1H, tx_active_Q1H_next, clk, rst, 1'b0)
    logic [9:0] tx_shift_Q1H_next;
    assign tx_shift_Q1H_next = tx_pop ?
        {1'b1, tx_mem_Q1H[tx_rd_ptr_Q1H], 1'b0} : {1'b1, tx_shift_Q1H[9:1]};
    logic tx_shift_Q1H_update_enable;
    assign tx_shift_Q1H_update_enable = tx_pop || tx_bit_done;
    `N2A_DFF_RST_EN(tx_shift_Q1H, tx_shift_Q1H_next, clk,
                    tx_shift_Q1H_update_enable, rst, '1)
    logic [3:0] tx_bits_left_Q1H_next;
    assign tx_bits_left_Q1H_next = tx_pop ? 4'd9 : tx_bits_left_Q1H - 4'd1;
    logic tx_bits_left_Q1H_update_enable;
    assign tx_bits_left_Q1H_update_enable = tx_pop || tx_bit_done;
    `N2A_DFF_RST_EN(tx_bits_left_Q1H, tx_bits_left_Q1H_next, clk,
                    tx_bits_left_Q1H_update_enable, rst, '0)
    // A quarter-clock residue gives 6,6,6,7 (12,13,12,13) clocks per bit.
    // Keep it across contiguous frames; resetting at each start would make
    // every 10-bit frame short and run fast. A drained new burst starts at
    // phase zero.
    assign tx_next_period = tx_pop && !(tx_active_Q1H && tx_exact_Q1H && exact_2m) ?
                            (exact_2m ? 20'(N_2M) : period) :
                            (tx_exact_Q1H ? (20'(N_2M) + 20'(TX_EXTRA_2M[tx_quarter_Q1H])) : tx_period_Q1H);
    logic tx_period_Q1H_update_enable;
    assign tx_period_Q1H_update_enable = tx_pop || (tx_bit_done && tx_exact_Q1H);
    `N2A_DFF_RST_EN(tx_period_Q1H, tx_next_period, clk,
                    tx_period_Q1H_update_enable, rst, 20'd1)
    `N2A_DFF_RST_EN(tx_exact_Q1H, exact_2m, clk, tx_pop, rst, 1'b0)
    logic [1:0] tx_quarter_Q1H_next;
    assign tx_quarter_Q1H_next = (tx_pop && !tx_active_Q1H) ||
                                 (tx_pop && !exact_2m) ? 2'd0 :
                                 tx_quarter_Q1H + 2'd1;
    logic tx_quarter_Q1H_update_enable;
    assign tx_quarter_Q1H_update_enable = tx_pop ||
                                          (tx_bit_done && tx_exact_Q1H);
    `N2A_DFF_RST_EN(tx_quarter_Q1H, tx_quarter_Q1H_next, clk,
                    tx_quarter_Q1H_update_enable, rst, 2'd0)
    logic [19:0] tx_clks_Q1H_next;
    assign tx_clks_Q1H_next = (tx_pop || tx_bit_done || !tx_active_Q1H) ?
                              20'd0 : tx_clks_Q1H + 20'd1;
    `N2A_DFF_RST(tx_clks_Q1H, tx_clks_Q1H_next, clk, rst)

    // The idle line is high
    assign tx      = tx_active_Q1H ? tx_shift_Q1H[0] : 1'b1;
    assign tx_busy = tx_active_Q1H || (tx_count_Q1H != '0);
    assign tx_drained = !tx_busy;

    //----------------------------------------------------------
    // Receiver
    //----------------------------------------------------------

    // CDC: two-flop synchroniser of the asynchronous rx pin (no reset, like the pin)
    `N2A_DFF(rx_meta_Q1H, rx, clk)
    `N2A_DFF(rx_sync_Q2H, rx_meta_Q1H, clk)
    `N2A_DFF_RST_VAL(rx_prev_Q3H, rx_sync_Q2H, clk, rst, 1'b1)

    // A bit period elapsed in the current state
    assign rx_tick = rx_clks_Q1H == rx_period_Q1H - 20'd1;

    always_comb begin
        next_rx_valid = 1'b0;
        next_rx_byte  = rx_shift_Q1H;
        rx_error      = 1'b0;
        case (rx_state_Q1H)
            // Falling edge on an idle line: the start bit begins
            RX_IDLE: ;
            // Mid-start-bit: the line must still be low
            RX_START: if (rx_tick && rx_sync_Q2H) rx_error = 1'b1;
            RX_DATA: ;
            // Mid-stop-bit: high completes the frame, low is a framing error
            RX_STOP: if (rx_tick) begin
                if (rx_sync_Q2H) next_rx_valid = 1'b1;
                else             rx_error = 1'b1;
            end
            default: ;
        endcase
    end

    // State: idle -> start on a falling edge -> eight data bits -> stop -> idle
    logic [1:0] rx_state_Q1H_next;
    assign rx_state_Q1H_next = (rx_state_Q1H == RX_IDLE)  ? ((rx_prev_Q3H && !rx_sync_Q2H) ? RX_START : RX_IDLE) :
             (rx_state_Q1H == RX_START) ? (rx_tick ? (rx_sync_Q2H ? RX_IDLE : RX_DATA) : RX_START) :
             (rx_state_Q1H == RX_DATA)  ? ((rx_tick && (rx_bits_Q1H == 4'd7)) ? RX_STOP : RX_DATA) :
                                          (rx_tick ? RX_IDLE : RX_STOP);
    `N2A_DFF_RST(rx_state_Q1H, rx_state_Q1H_next, clk, rst)
    // Half a period to the middle of the start bit, then whole periods
    assign rx_next_period = (rx_state_Q1H == RX_IDLE) ? (exact_2m ? 20'(RX_HALF_2M) : half_period) :
                            (rx_exact_Q1H ? (20'(N_2M) + 20'(RX_EXTRA_2M[rx_quarter_Q1H])) : period);
    logic rx_period_Q1H_update_enable;
    assign rx_period_Q1H_update_enable = rx_state_Q1H == RX_IDLE || rx_tick;
    `N2A_DFF_RST_EN(rx_period_Q1H, rx_next_period, clk,
                    rx_period_Q1H_update_enable, rst, 20'd1)
    logic rx_exact_Q1H_update_enable;
    assign rx_exact_Q1H_update_enable = rx_state_Q1H == RX_IDLE;
    `N2A_DFF_RST_EN(rx_exact_Q1H, exact_2m, clk,
                    rx_exact_Q1H_update_enable, rst, 1'b0)
    logic [1:0] rx_quarter_Q1H_next;
    assign rx_quarter_Q1H_next = rx_state_Q1H == RX_IDLE ?
                                 2'd0 : rx_quarter_Q1H + 2'd1;
    logic rx_quarter_Q1H_update_enable;
    assign rx_quarter_Q1H_update_enable = rx_state_Q1H == RX_IDLE || rx_tick;
    `N2A_DFF_RST_EN(rx_quarter_Q1H, rx_quarter_Q1H_next, clk,
                    rx_quarter_Q1H_update_enable, rst, 2'd0)
    logic [19:0] rx_clks_Q1H_next;
    assign rx_clks_Q1H_next = (rx_state_Q1H == RX_IDLE || rx_tick) ?
                              20'd0 : rx_clks_Q1H + 20'd1;
    `N2A_DFF_RST(rx_clks_Q1H, rx_clks_Q1H_next, clk, rst)
    logic [3:0] rx_bits_Q1H_next;
    assign rx_bits_Q1H_next = rx_state_Q1H != RX_DATA ?
                              4'd0 : rx_bits_Q1H + 4'(rx_tick);
    `N2A_DFF_RST(rx_bits_Q1H, rx_bits_Q1H_next, clk, rst)
    // Data bits land LSB first
    logic [7:0] rx_shift_Q1H_next;
    assign rx_shift_Q1H_next = {rx_sync_Q2H, rx_shift_Q1H[7:1]};
    logic rx_shift_Q1H_update_enable;
    assign rx_shift_Q1H_update_enable = (rx_state_Q1H == RX_DATA) && rx_tick;
    `N2A_DFF_RST_EN(rx_shift_Q1H, rx_shift_Q1H_next, clk, rx_shift_Q1H_update_enable, rst, '0)

    `N2A_DFF_RST(rx_valid, next_rx_valid, clk, rst)
    `N2A_DFF_RST(rx_byte, next_rx_byte, clk, rst)
    logic [15:0] rx_frame_errors_next;
    assign rx_frame_errors_next = rx_frame_errors + 16'(rx_error);
    `N2A_DFF_RST(rx_frame_errors, rx_frame_errors_next, clk, rst)
    assign rx_busy = rx_state_Q1H != RX_IDLE;

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    // Exact 2 Mbaud: at least 2 clocks per bit, each bit N or N + 1 clocks
    `N2A_ASSERT_PARAM(g_uart_phy_exact_2m_quarters, (EXACT_2M_QUARTERS >= 8) && (EXACT_2M_QUARTERS <= 4096),
                      "n2l_uart_phy: EXACT_2M_QUARTERS must be 8..4096 quarter-clocks per bit")
    `N2A_ASSERT_ERROR(uart_phy_tx_count_in_range, clk, rst, tx_count_Q1H <= CNT_W'(TX_FIFO_DEPTH))
    `N2A_ASSERT_ERROR(uart_phy_tx_bits_in_range, clk, rst, !tx_active_Q1H || (tx_bits_left_Q1H <= 4'd9))
    `N2A_ASSERT_ERROR_KNOWN(uart_phy_rx_valid_known, clk, rst, rx_valid)
    `N2A_ASSERT_ERROR_KNOWN(uart_phy_tx_known, clk, rst, tx)

endmodule
