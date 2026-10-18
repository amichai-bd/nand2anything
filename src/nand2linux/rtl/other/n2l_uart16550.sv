// 16550-compatible console UART: RBR/THR, IER, IIR/FCR, LCR, MCR, LSR, MSR,
// SCR, divisor latch, 16-byte RX and TX FIFOs, level interrupt
//----------------------------------------------------------
// 1. Hold the eight byte registers of the 16550/8250 model behind the
//    n2l_bus device window at N2L_UART16550_BASE_ADDR (reg-shift 0: byte
//    offsets +0..+7 are the low two words of the window).
// 2. Queue received bytes (rx_valid/rx_byte from the simulation console) in
//    the RX FIFO with the programmed trigger level, the overrun bit, and the
//    four-character receive timeout; drain the TX FIFO to tx_valid/tx_byte.
// 3. Serve the core (Q103H word request, Q104H word) and the host port; a
//    read of RBR pops, of IIR acknowledges THRE, of LSR clears OE.
// 4. Drive the level-sensitive uart_irq (PLIC source 1) from the IIR
//    priority encoder: line status > received data / timeout > THR empty.
//----------------------------------------------------------
// Register bytes (window-local, cfg/memory_map.yaml registers.uart16550):
// +0 RBR (read) / THR (write), DLL when LCR.DLAB; +1 IER (bits 3:0), DLM when
// DLAB; +2 IIR (read) / FCR (write); +3 LCR; +4 MCR (bits 4:0); +5 LSR (read
// only); +6 MSR (read only, loopback mirror of MCR); +7 SCR. The bus is
// word-wide with byte lanes: the module answers the whole word ({LCR, IIR,
// IER, RBR} for word 0, {SCR, MSR, LSR, MCR} for word 1, diagnostics in words
// 2 and 3, zero thereafter) and
// the bus extracts the addressed lanes, so a 32-bit load of the base returns
// RBR in its low byte. +8 is a read-only diagnostic word with PHY frame
// errors in bits 15:0 and RX FIFO drops in bits 31:16; +12 exposes mux RX
// drops in bits 15:0. These 16-bit counters wrap and reset with rst.
// Read side effects follow the lanes of the read (the
// request carries them in lane_wr_en for this device), so a byte load of +0
// pops one RX byte and a word load of +0 pops and acknowledges THRE too. The
// core access lands once, under ready_Q103H, because a pop or a THR push is
// not idempotent (as rv_plic); the host access lands every cycle, core first.
// TX: with SIM_FAST_TX a THR byte leaves on tx_valid in the cycle it is
// written and the TX FIFO is never occupied (THRE/TEMT read 1); without it
// the FIFO drains one byte per character time (DIVISOR_PRESCALE * divisor
// clocks per bit, a divisor of 0 drains one byte per clock). The divisor is
// stored and read back in both modes and times the RX character timeout.
// uart_irq is registered from the state accepted at the edge, cutting the
// console/MMIO-to-PLIC-to-fetch path. The bit-serial line is outside this
// module: the board top pairs it with n2l_uart_phy, which shifts at
// DIVISOR_PRESCALE x `divisor` clocks per bit (the board prescale is the SoC
// clock over 12.5 MHz: 2 on the 25 MHz DE2-115, so the
// device tree announces 16 x 12.5 MHz as the UART clock and the standard
// divisor formula yields the same baud on both); the simulation harness
// keeps the byte-level console.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_uart16550 #(
    // Simulation-only: 1 = a THR byte leaves in the cycle it is written (no
    // baud emulation, programs are not slowed by the console); 0 = the TX
    // FIFO drains at the programmed divisor (DIVISOR_PRESCALE * divisor
    // clocks per bit)
    parameter bit SIM_FAST_TX = 1'b1,
    // Clocks per bit per divisor unit: 16 is the 16550's reference-clock
    // convention (simulation, clock_hz = the SoC clock); the board uses the
    // SoC clock over the 12.5 MHz timebase unit (2 on the 25 MHz DE2-115),
    // so every divisor keeps its baud
    parameter int DIVISOR_PRESCALE = 16,
    parameter bit EXACT_2M_DIVISOR6 = 1'b0,
    // Quarter-clocks per exact 2 Mbaud bit (n2l_uart_phy): 25 at 12.5 MHz
    // (divisor 6 x prescale 1), 50 at 25 MHz (divisor 6 x prescale 2)
    parameter int EXACT_2M_QUARTERS = 25
)
(
    input  logic                         clk,
    input  logic                         rst,
    input  logic                         ready_Q103H,  // data response advance enable

    // Core byte-lane access (window-local word index and the lanes of the
    // access, for reads too, from n2l_bus)
    input  n2l_pkg::t_mem_word_req        req_Q103H,
    // Host/image-load access, served every cycle
    input  n2l_pkg::t_mem_word_req        host_req,

    output logic [n2l_pkg::RV_XLEN-1:0]   rd_word_Q104H,
    output logic [n2l_pkg::RV_XLEN-1:0]   host_rd_word,

    // Byte-level serial side (the simulation console): a byte leaving the
    // transmitter, a byte arriving at the receiver (dropped with LSR.OE when
    // the RX FIFO is full)
    output logic                         tx_valid,
    input  logic                         tx_ready,
    output logic [7:0]                   tx_byte,
    input  logic                         rx_valid,
    input  logic [7:0]                   rx_byte,
    input  logic [15:0]                  phy_rx_frame_errors,
    input  logic [15:0]                  mux_rx_dropped,

    // Level interrupt: some IIR condition is pending and enabled in IER
    output logic                         uart_irq,

    // The programmed divisor {DLM, DLL}: the bit-serial PHY of the board top
    // shifts at divisor * DIVISOR_PRESCALE clocks per bit
    output logic [15:0]                  divisor
);

    //----------------------------------------------------------
    // Geometry and register lanes inside the window
    //----------------------------------------------------------

    localparam int DEPTH = n2l_pkg::UART16550_FIFO_DEPTH;
    localparam int PTR_W = $clog2(DEPTH);
    localparam int CNT_W = PTR_W + 1;

    // Byte registers live in the first two words: +0..+3 and +4..+7
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] WORD0 = n2l_pkg::UART16550_RBR_THR_DLL_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] WORD1 = n2l_pkg::UART16550_MCR_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] WORD2_DIAG = n2l_pkg::UART16550_RX_DIAG_OFFSET >> 2; // +8..+11
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] WORD3_DIAG = n2l_pkg::UART16550_MUX_RX_DROPPED_OFFSET >> 2; // +12..+15
    localparam int LANE_RBR = int'(n2l_pkg::UART16550_RBR_THR_DLL_OFFSET[1:0]);
    localparam int LANE_IER = int'(n2l_pkg::UART16550_IER_DLM_OFFSET[1:0]);
    localparam int LANE_IIR = int'(n2l_pkg::UART16550_IIR_FCR_OFFSET[1:0]);
    localparam int LANE_LCR = int'(n2l_pkg::UART16550_LCR_OFFSET[1:0]);
    localparam int LANE_MCR = int'(n2l_pkg::UART16550_MCR_OFFSET[1:0]);
    localparam int LANE_LSR = int'(n2l_pkg::UART16550_LSR_OFFSET[1:0]);
    localparam int LANE_SCR = int'(n2l_pkg::UART16550_SCR_OFFSET[1:0]);

    // IIR interrupt identification codes (bits 3:0) and the FIFO-enabled bits

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    // Register file
    logic [3:0]  ier_q, next_ier;
    logic [7:0]  lcr_q, next_lcr;
    logic [4:0]  mcr_q, next_mcr;
    logic [7:0]  scr_q, next_scr;
    logic [7:0]  dll_q, next_dll;
    logic [7:0]  dlm_q, next_dlm;
    logic        fifo_en_q, next_fifo_en;
    logic [1:0]  rx_trigger_q, next_rx_trigger;
    // Sticky status: overrun until LSR is read, THR-empty event until IIR
    // reports it or THR is written
    logic        oe_q, next_oe;
    logic [15:0] rx_drop_count_q;
    logic [15:0] next_rx_drop_count;
    logic        thre_int_q, next_thre_int;
    logic        next_thre_int_tx;

    // RX FIFO
    logic [7:0]       rx_mem_q [0:DEPTH-1];
    logic [7:0]       next_rx_mem [0:DEPTH-1];
    logic [PTR_W-1:0] rx_wr_ptr_q, next_rx_wr_ptr;
    logic [PTR_W-1:0] rx_rd_ptr_q, next_rx_rd_ptr;
    logic [CNT_W-1:0] rx_count_q, next_rx_count;
    logic [31:0]      rx_idle_q, next_rx_idle;
    logic             rx_push;
    logic             rx_pop;
    logic             rx_reset;
    logic             rx_full;

    // TX FIFO and the byte on the wire (baud mode only)
    logic [7:0]       tx_mem_q [0:DEPTH-1];
    logic [7:0]       next_tx_mem [0:DEPTH-1];
    logic [PTR_W-1:0] tx_wr_ptr_q, next_tx_wr_ptr;
    logic [PTR_W-1:0] tx_rd_ptr_q, next_tx_rd_ptr;
    logic [CNT_W-1:0] tx_count_q, next_tx_count;
    logic [31:0]      tx_busy_q, next_tx_busy;
    logic             tx_active_q, next_tx_active;
    logic             tx_push;
    logic [7:0]       tx_push_byte;
    logic             tx_pop;
    logic             tx_reset;
    logic             next_tx_valid;
    logic [7:0]       next_tx_byte;

    // Timing derived from the divisor and LCR
    logic [31:0] char_clks;
    logic [31:0] timeout_clks;
    logic [31:0] next_timeout_clks;
    logic        fast_tx;
    logic        exact_2m;
    localparam int N_2M       = EXACT_2M_QUARTERS / 4;
    localparam int CHAR_LO_2M = (10 * EXACT_2M_QUARTERS) / 4;
    localparam int CHAR_HI_2M = ((20 * EXACT_2M_QUARTERS) / 4) - CHAR_LO_2M;
    localparam int TIMEOUT_2M = 10 * EXACT_2M_QUARTERS;
    logic        tx_half_Q1H;

    // Status views of the current state
    logic        dr;
    logic        thre;
    logic        temt;
    logic        rda;
    logic        rx_timeout;
    logic [7:0]  lsr;
    logic [7:0]  msr;
    logic [3:0]  iir_id;
    logic        iir_reports_thre;
    logic        irq_now;
    logic        next_uart_irq;

    // Core first, host second: a same-cycle collision lands in the documented
    // order (host after core), as in rv_clint/rv_plic
    n2l_pkg::t_mem_word_req access_reqs [0:1];
    logic                  access_apply [0:1];

    assign access_reqs[0]  = req_Q103H;
    assign access_reqs[1]  = host_req;
    // A held core slot re-presents its request; it lands once, on the advance
    assign access_apply[0] = ready_Q103H;
    assign access_apply[1] = 1'b1;

    //----------------------------------------------------------
    // Timing: bit and character times from the divisor and the frame
    //----------------------------------------------------------

    // Character and timeout clocks: n2l_pkg::uart16550_*_of (DIVISOR_PRESCALE clocks
    // per bit per divisor unit; a divisor of 0 disables the baud generator)
    assign divisor           = {dlm_q, dll_q};
    // Exact 2 Mbaud (8N1 at divisor x prescale = Q / 4 clocks): characters
    // alternate floor/ceil of 2.5 Q clocks, the timeout is four characters
    assign exact_2m          = EXACT_2M_DIVISOR6 && (32'(divisor) * 32'(DIVISOR_PRESCALE) == 32'(N_2M)) &&
                               (lcr_q[3:0] == 4'h3);
    assign char_clks         = exact_2m ? (tx_half_Q1H ? 32'(CHAR_HI_2M) : 32'(CHAR_LO_2M)) :
                               n2l_pkg::uart16550_char_clks_of(divisor, lcr_q[3:0], DIVISOR_PRESCALE);
    assign timeout_clks      = exact_2m ? 32'(TIMEOUT_2M) :
                               n2l_pkg::uart16550_timeout_clks_of(divisor, lcr_q[3:0], DIVISOR_PRESCALE);
    assign next_timeout_clks = EXACT_2M_DIVISOR6 && (32'({next_dlm, next_dll}) * 32'(DIVISOR_PRESCALE) == 32'(N_2M)) &&
                                (next_lcr[3:0] == 4'h3) ? 32'(TIMEOUT_2M) :
                                n2l_pkg::uart16550_timeout_clks_of({next_dlm, next_dll}, next_lcr[3:0], DIVISOR_PRESCALE);
    assign fast_tx           = SIM_FAST_TX || (divisor == '0);

    //----------------------------------------------------------
    // Status views (pre-access state, what a read in this cycle returns)
    //----------------------------------------------------------

    assign next_rx_drop_count = rx_drop_count_q + 16'(rx_valid && rx_full);
    `N2A_DFF_RST(rx_drop_count_q, next_rx_drop_count, clk, rst)

    assign rx_full = fifo_en_q ? (rx_count_q == CNT_W'(DEPTH)) : (rx_count_q != '0);
    assign dr      = rx_count_q != '0;
    assign thre    = tx_count_q == '0;
    assign temt    = thre && !tx_active_q;

    // Receive trigger: 1/4/8/14 bytes with the FIFO, any byte without it
    assign rda        = n2l_pkg::uart16550_rda_of(fifo_en_q, rx_trigger_q, rx_count_q);
    assign rx_timeout = fifo_en_q && dr && (rx_idle_q >= timeout_clks);

    // IIR priority: line status, then received data or timeout, then THRE;
    // the modem-status interrupt (IER[3]) has no source (MSR deltas are zero)
    assign iir_id           = n2l_pkg::uart16550_iir_id_of(ier_q[2:0], oe_q, rda, rx_timeout, thre_int_q);
    assign iir_reports_thre = iir_id == n2l_pkg::UART16550_IIR_THRE;
    assign irq_now          = iir_id != n2l_pkg::UART16550_IIR_NONE;

    // LSR: {FIFO error, TEMT, THRE, BI, FE, PE, OE, DR}; BI/FE/PE are never set
    assign lsr = {1'b0, temt, thre, 3'b000, oe_q, dr};
    // MSR: no modem lines; in loopback the outputs mirror onto the inputs
    // (DCD = OUT2, RI = OUT1, DSR = DTR, CTS = RTS), delta bits stay zero
    assign msr = mcr_q[4] ? {mcr_q[3], mcr_q[2], mcr_q[0], mcr_q[1], 4'b0000} : 8'h00;

    //----------------------------------------------------------
    // Next-state: RX push, lane-decoded accesses, TX engine, timeout
    //----------------------------------------------------------

    always_comb begin
        logic [7:0] lane_byte;
        next_ier        = ier_q;
        next_lcr        = lcr_q;
        next_mcr        = mcr_q;
        next_scr        = scr_q;
        next_dll        = dll_q;
        next_dlm        = dlm_q;
        next_fifo_en    = fifo_en_q;
        next_rx_trigger = rx_trigger_q;
        next_oe         = oe_q;
        next_thre_int   = thre_int_q;
        rx_pop          = 1'b0;
        rx_reset        = 1'b0;
        tx_push         = 1'b0;
        tx_push_byte    = '0;
        tx_reset        = 1'b0;
        lane_byte       = '0;

        // A byte arriving with the FIFO full is lost and sets OE
        rx_push = rx_valid && !rx_full;

        for (int i = 0; i < 2; i++) begin
            if (access_reqs[i].rd_en && access_apply[i]) begin
                // Read side effects by lane: RBR pops (not the divisor latch),
                // IIR acknowledges a reported THRE, LSR clears OE
                if (access_reqs[i].word_idx == WORD0) begin
                    if (access_reqs[i].lane_wr_en[LANE_RBR] && !lcr_q[7]) rx_pop = 1'b1;
                    if (access_reqs[i].lane_wr_en[LANE_IIR] && iir_reports_thre) next_thre_int = 1'b0;
                end
                if (access_reqs[i].word_idx == WORD1) begin
                    if (access_reqs[i].lane_wr_en[LANE_LSR]) next_oe = 1'b0;
                end
            end
            if (access_reqs[i].wr_en && access_apply[i]) begin
                if (access_reqs[i].word_idx == WORD0) begin
                    // +0: THR push (core wins a same-cycle host push) or DLL
                    if (access_reqs[i].lane_wr_en[LANE_RBR]) begin
                        lane_byte = access_reqs[i].wr_word[8*LANE_RBR +: 8];
                        if (lcr_q[7]) begin
                            next_dll = lane_byte;
                        end else if (!tx_push) begin
                            tx_push       = 1'b1;
                            tx_push_byte  = lane_byte;
                            next_thre_int = 1'b0;
                        end
                    end
                    // +1: IER (bits 3:0) or DLM; enabling ETBEI with the
                    // transmitter empty raises the THRE condition at once
                    if (access_reqs[i].lane_wr_en[LANE_IER]) begin
                        lane_byte = access_reqs[i].wr_word[8*LANE_IER +: 8];
                        if (lcr_q[7]) begin
                            next_dlm = lane_byte;
                        end else begin
                            next_ier = lane_byte[3:0];
                            if (lane_byte[1] && thre) next_thre_int = 1'b1;
                        end
                    end
                    // +2: FCR; a change of the enable bit clears both FIFOs
                    if (access_reqs[i].lane_wr_en[LANE_IIR]) begin
                        lane_byte = access_reqs[i].wr_word[8*LANE_IIR +: 8];
                        if (lane_byte[0] != fifo_en_q) begin
                            rx_reset = 1'b1;
                            tx_reset = 1'b1;
                        end
                        next_fifo_en    = lane_byte[0];
                        next_rx_trigger = lane_byte[7:6];
                        if (lane_byte[1]) rx_reset = 1'b1;
                        if (lane_byte[2]) tx_reset = 1'b1;
                    end
                    // +3: LCR, DLAB included
                    if (access_reqs[i].lane_wr_en[LANE_LCR])
                        next_lcr = access_reqs[i].wr_word[8*LANE_LCR +: 8];
                end
                if (access_reqs[i].word_idx == WORD1) begin
                    // +4: MCR bits 4:0; +5 LSR and +6 MSR ignore writes; +7 SCR
                    if (access_reqs[i].lane_wr_en[LANE_MCR])
                        next_mcr = access_reqs[i].wr_word[8*LANE_MCR +: 5];
                    if (access_reqs[i].lane_wr_en[LANE_SCR])
                        next_scr = access_reqs[i].wr_word[8*LANE_SCR +: 8];
                end
            end
        end
        // New overflow wins over either arm's simultaneous LSR clear. LSR
        // returns the old status; preserve this new loss for the next read.
        // The register reset below still has priority over this next state.
        if (rx_valid && rx_full) next_oe = 1'b1;
    end

    // RX FIFO: a reset drops the same-cycle push, otherwise push and pop
    // may land together
    always_comb begin
        for (int i = 0; i < DEPTH; i++) next_rx_mem[i] = rx_mem_q[i];
        next_rx_wr_ptr = rx_wr_ptr_q;
        next_rx_rd_ptr = rx_rd_ptr_q;
        next_rx_count  = rx_count_q;
        next_rx_idle   = rx_idle_q;
        if (rx_reset) begin
            next_rx_wr_ptr = '0;
            next_rx_rd_ptr = '0;
            next_rx_count  = '0;
            next_rx_idle   = '0;
        end else begin
            if (rx_push) begin
                next_rx_mem[rx_wr_ptr_q] = rx_byte;
                next_rx_wr_ptr = rx_wr_ptr_q + PTR_W'(1);
            end
            if (rx_pop && dr) next_rx_rd_ptr = rx_rd_ptr_q + PTR_W'(1);
            next_rx_count = rx_count_q + CNT_W'(rx_push) - CNT_W'(rx_pop && dr);
            // Idle time since the last push or pop while bytes are waiting
            if (rx_push || (rx_pop && dr) || (next_rx_count == '0))
                next_rx_idle = '0;
            else if (rx_idle_q < timeout_clks)
                next_rx_idle = rx_idle_q + 32'd1;
        end
    end

    // TX: fast mode emits the written byte at once; baud mode queues it and
    // pops one byte per character time
    always_comb begin
        for (int i = 0; i < DEPTH; i++) next_tx_mem[i] = tx_mem_q[i];
        next_tx_wr_ptr = tx_wr_ptr_q;
        next_tx_rd_ptr = tx_rd_ptr_q;
        next_tx_count  = tx_count_q;
        next_tx_busy   = tx_busy_q;
        next_tx_active = tx_active_q;
        tx_pop         = 1'b0;
        next_tx_valid     = 1'b0;
        next_tx_byte      = '0;

        // The byte on the wire completes after char_clks cycles
        if (tx_active_q) begin
            if (tx_busy_q == '0) next_tx_active = 1'b0;
            else                 next_tx_busy   = tx_busy_q - 32'd1;
        end

        if (fast_tx) begin
            if (tx_push) begin
                next_tx_valid = 1'b1;
                next_tx_byte  = tx_push_byte;
            end
        end else begin
            // Pop when a byte is waiting and the wire is free (or frees now)
            if (tx_ready && (tx_count_q != '0) && (!tx_active_q || (tx_busy_q == '0))) begin
                tx_pop         = 1'b1;
                next_tx_valid     = 1'b1;
                next_tx_byte      = tx_mem_q[tx_rd_ptr_q];
                next_tx_rd_ptr = tx_rd_ptr_q + PTR_W'(1);
                next_tx_active = 1'b1;
                next_tx_busy   = exact_2m ? (char_clks - 32'd1) : char_clks;
            end
            // A push into a full FIFO is dropped (the 16550 loses it too)
            if (tx_push && (tx_count_q != CNT_W'(DEPTH))) begin
                next_tx_mem[tx_wr_ptr_q] = tx_push_byte;
                next_tx_wr_ptr = tx_wr_ptr_q + PTR_W'(1);
            end
            next_tx_count = tx_count_q + CNT_W'(tx_push && (tx_count_q != CNT_W'(DEPTH))) - CNT_W'(tx_pop);
        end

        if (tx_reset) begin
            next_tx_wr_ptr = '0;
            next_tx_rd_ptr = '0;
            next_tx_count  = '0;
        end
    end

    // THRE event: the transmitter holding register becomes empty (fast mode:
    // in the cycle of the write; baud mode: when the last byte pops)
    assign next_thre_int_tx = (tx_push && fast_tx) || (tx_pop && (next_tx_count == '0)) ||
                              next_thre_int;
    `N2A_DFF_RST(tx_half_Q1H, exact_2m ? (tx_pop ? !tx_half_Q1H : tx_half_Q1H) : 1'b0, clk, rst)

    //----------------------------------------------------------
    // Interrupt line: register the state that lands at the edge. The IIR and
    // external IRQ then describe the same committed state during the cycle.
    //----------------------------------------------------------

    assign next_uart_irq = n2l_pkg::uart16550_iir_id_of(next_ier[2:0], next_oe, n2l_pkg::uart16550_rda_of(next_fifo_en, next_rx_trigger, next_rx_count), next_fifo_en && (next_rx_count != '0) &&
                                    (next_rx_idle >= next_timeout_clks), next_thre_int_tx) != n2l_pkg::UART16550_IIR_NONE;
    `N2A_DFF_RST(uart_irq, next_uart_irq, clk, rst)

    //----------------------------------------------------------
    // Registers
    //----------------------------------------------------------

    `N2A_DFF_RST(ier_q, next_ier, clk, rst)
    `N2A_DFF_RST(lcr_q, next_lcr, clk, rst)
    `N2A_DFF_RST(mcr_q, next_mcr, clk, rst)
    `N2A_DFF_RST(scr_q, next_scr, clk, rst)
    `N2A_DFF_RST(dll_q, next_dll, clk, rst)
    `N2A_DFF_RST(dlm_q, next_dlm, clk, rst)
    `N2A_DFF_RST(fifo_en_q, next_fifo_en, clk, rst)
    `N2A_DFF_RST(rx_trigger_q, next_rx_trigger, clk, rst)
    `N2A_DFF_RST(oe_q, next_oe, clk, rst)
    `N2A_DFF_RST(thre_int_q, next_thre_int_tx, clk, rst)

    `N2A_DFF_ARRAY_RST_EN(rx_mem_q, next_rx_mem, clk, 1'b1, rst)
    `N2A_DFF_RST(rx_wr_ptr_q, next_rx_wr_ptr, clk, rst)
    `N2A_DFF_RST(rx_rd_ptr_q, next_rx_rd_ptr, clk, rst)
    `N2A_DFF_RST(rx_count_q, next_rx_count, clk, rst)
    `N2A_DFF_RST(rx_idle_q, next_rx_idle, clk, rst)

    `N2A_DFF_ARRAY_RST_EN(tx_mem_q, next_tx_mem, clk, 1'b1, rst)
    `N2A_DFF_RST(tx_wr_ptr_q, next_tx_wr_ptr, clk, rst)
    `N2A_DFF_RST(tx_rd_ptr_q, next_tx_rd_ptr, clk, rst)
    `N2A_DFF_RST(tx_count_q, next_tx_count, clk, rst)
    `N2A_DFF_RST(tx_busy_q, next_tx_busy, clk, rst)
    `N2A_DFF_RST(tx_active_q, next_tx_active, clk, rst)

    // The console sees the byte one cycle after it leaves
    `N2A_DFF_RST(tx_valid, next_tx_valid, clk, rst)
    `N2A_DFF_RST(tx_byte, next_tx_byte, clk, rst)

    // Q103H -> Q104H: the word answers next cycle, like the flat RAM; RBR
    // carries the byte popped by this read
    logic [n2l_pkg::RV_XLEN-1:0] rd_word_Q104H_next;
    assign rd_word_Q104H_next = (req_Q103H.word_idx == WORD2_DIAG) ?
        {rx_drop_count_q, phy_rx_frame_errors} :
        (req_Q103H.word_idx == WORD3_DIAG) ? {16'd0, mux_rx_dropped} : n2l_pkg::uart16550_read_word(req_Q103H.word_idx, lcr_q, dll_q, dlm_q, ier_q, fifo_en_q, iir_id, scr_q, msr, lsr, mcr_q, dr, rx_mem_q[rx_rd_ptr_q]);
    `N2A_DFF_RST_EN(rd_word_Q104H, rd_word_Q104H_next, clk, ready_Q103H, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] host_rd_word_next;
    assign host_rd_word_next = (host_req.word_idx == WORD2_DIAG) ?
        {rx_drop_count_q, phy_rx_frame_errors} :
        (host_req.word_idx == WORD3_DIAG) ? {16'd0, mux_rx_dropped} : n2l_pkg::uart16550_read_word(host_req.word_idx, lcr_q, dll_q, dlm_q, ier_q, fifo_en_q, iir_id, scr_q, msr, lsr, mcr_q, dr, rx_mem_q[rx_rd_ptr_q]);
    logic host_rd_word_update_enable;
    assign host_rd_word_update_enable = host_req.rd_en;
    `N2A_DFF_RST_EN(host_rd_word, host_rd_word_next, clk, host_rd_word_update_enable, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(uart16550_req_known, clk, rst, req_Q103H)
    `N2A_ASSERT_ERROR_KNOWN(uart16550_rx_known, clk, rst, rx_valid)
    `N2A_ASSERT_ERROR_KNOWN(uart16550_irq_known, clk, rst, uart_irq)
    `N2A_ASSERT_ERROR_KNOWN(uart16550_tx_known, clk, rst, tx_valid)

    `N2A_ASSERT_ERROR_NEVER(uart16550_write_without_lanes, clk, rst,
                       req_Q103H.wr_en && (req_Q103H.lane_wr_en == n2l_pkg::MEM_BYTE_EN_NONE))
    `N2A_ASSERT_ERROR_NEVER(uart16550_host_write_without_lanes, clk, rst,
                       host_req.wr_en && (host_req.lane_wr_en == n2l_pkg::MEM_BYTE_EN_NONE))

    // FIFO occupancy stays within the depth; a disabled RX FIFO holds one byte
    `N2A_ASSERT_ERROR(uart16550_rx_count_in_range, clk, rst, rx_count_q <= CNT_W'(DEPTH))
    `N2A_ASSERT_ERROR(uart16550_tx_count_in_range, clk, rst, tx_count_q <= CNT_W'(DEPTH))
    `N2A_ASSERT_ERROR(uart16550_rx_holding_when_no_fifo, clk, rst,
                 fifo_en_q || (rx_count_q <= CNT_W'(1)))
    // Fast mode never occupies the TX FIFO
    `N2A_ASSERT_ERROR(uart16550_fast_tx_fifo_empty, clk, rst,
                 !SIM_FAST_TX || ((tx_count_q == '0) && !tx_active_q))

    // The registered line and IIR both reflect the committed UART state.
    `N2A_ASSERT_ERROR(uart16550_irq_matches_iir, clk, rst, uart_irq == irq_now)

endmodule
