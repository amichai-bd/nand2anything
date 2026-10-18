`include "src/common/rtl/macros.vh"
// nand2linux UART host-bridge multiplexer (hostbridge/HAS.md "Wire")
//----------------------------------------------------------
// Sits between the 16550's byte side (con_*) and the bit-serial PHY's byte
// side (phy_*). One wire carries two streams:
//
// RX (host -> board): every wire byte enters the console queue in order. A
//    0xA5 byte opens a 16-byte candidate: the queue keeps the candidate bytes
//    back (gate) while a copy is collected with a running CRC16. When all 16
//    bytes arrive with a valid CRC the packet goes to the bridge in one pulse
//    and the 16 bytes leave the queue unseen by the console; when the CRC
//    fails, or the candidate does not complete within RX_TIMEOUT_CHARS
//    character times, the gate opens and the bytes reach the 16550 in order.
//    A plain host stream (relay frames included) is therefore only
//    delayed by at most 16 bytes; a corrupt packet gets no answer. The queue
//    drains at the wire's own pace (one byte per character time; FAST=1 one
//    per clock), so the 16550 receiver never sees a burst faster than the
//    wire. Nothing is dropped while the 64-entry queue has room; a full queue
//    (never expected) drops and counts.
// TX (board -> host): bridge responses (pkt_tx_*) leave as one contiguous
//    block while pkt_tx_busy is high; console bytes wait in a 128-entry FIFO
//    meanwhile (worst backlog: an 82-byte block plus escapes). While a host
//    owns the bridge (escape_i) a console 0xA5 or 0x5A leaves as 0xA5 <byte>,
//    so the host can tell text from packet framing; a plain host that never
//    claims the bridge sees the plain 16550 stream.
// Pacing: at most one PHY byte per character time (10 bits at bit_clks clocks
//    per bit) so the PHY's 16-entry FIFO cannot overflow; FAST=1 emits one
//    byte per clock for the simulation console.
//----------------------------------------------------------
module n2l_uart_mux #(
    parameter bit FAST = 1'b0,              // 1: no character pacing (16550 SIM_FAST_TX)
    parameter int TX_FIFO_DEPTH = 1024,      // console bytes waiting behind a response block
    parameter int RX_QUEUE_DEPTH = 64,      // console-bound bytes held back by a candidate
    parameter int RX_TIMEOUT_CHARS = 64,
    parameter int BULK_TIMEOUT_CYCLES = 25_000_000,
    parameter bit EXACT_2M_DIVISOR6 = 1'b0,
    // Quarter-clocks per exact 2 Mbaud bit (n2l_uart_phy): 25 at 12.5 MHz,
    // 50 at 25 MHz; a character is 10 bits, 2.5 x EXACT_2M_QUARTERS clocks
    parameter int EXACT_2M_QUARTERS = 25
)
(
    input  logic        clk,
    input  logic        rst,
    input  logic [19:0] bit_clks,
    input  logic        escape_i,           // escape console 0xA5/0x5A on TX (a host owns the bridge)

    // 16550 byte side
    input  logic        con_tx_valid,
    output logic        con_tx_ready,
    input  logic [7:0]  con_tx_byte,
    output logic        con_rx_valid,
    output logic [7:0]  con_rx_byte,

    // PHY byte side
    output logic        phy_tx_valid,
    output logic [7:0]  phy_tx_byte,
    input  logic        phy_tx_ready,
    output logic        project_idle,
    input  logic        phy_rx_valid,
    input  logic [7:0]  phy_rx_byte,

    // Bridge side
    output logic        pkt_rx_valid,       // one pulse: a complete packet with a valid CRC
    output logic [7:0]  pkt_rx_bytes [0:15],// the packet (byte 0 is the SOF)
    output logic        pkt_rx_flush,       // pulses when a held candidate is released to the console
    output logic        bulk_rx_valid,
    output logic [7:0]  bulk_rx_byte,
    output logic        bulk_rx_abort,
    input logic bulk_rx_fault, bulk_rx_admit, bulk_rx_cancel,
    input  logic        pkt_tx_busy,        // a response block is in flight: console bytes wait
    input  logic        pkt_tx_valid,
    input  logic [7:0]  pkt_tx_byte,
    output logic        pkt_tx_ready,       // this cycle's PHY slot goes to the bridge byte

    output logic [15:0] con_tx_dropped,     // console TX bytes lost to a full FIFO (never expected)
    output logic [15:0] con_rx_dropped,     // wire bytes lost to a full queue (never expected)
    output logic [23:0] char_clks           // clocks per character at the current rate (DV pacing)
);
    import n2l_hostbridge_pkg::*;

    //------------------------------------------------------------------
    // Character pacing, shared by both directions
    //------------------------------------------------------------------
    logic [23:0] tx_pace_Q1H, rx_pace_Q1H;
    logic        tx_slot, rx_slot;
    logic        exact_2m;
    logic        tx_half_Q1H;
    // Exact 2 Mbaud character: alternating floor/ceil of 2.5 Q (62/63 at
    // 12.5 MHz, 125/125 at 25 MHz)
    localparam int CHAR_LO_2M = (10 * EXACT_2M_QUARTERS) / 4;
    localparam int CHAR_HI_2M = ((20 * EXACT_2M_QUARTERS) / 4) - CHAR_LO_2M;
    assign exact_2m = EXACT_2M_DIVISOR6 && (bit_clks == 20'(EXACT_2M_QUARTERS / 4));
    assign char_clks = FAST ? 24'd1 : exact_2m ? (tx_half_Q1H ? 24'(CHAR_HI_2M) : 24'(CHAR_LO_2M)) :
                        ((bit_clks < 20'd2) ? 24'd10 : 24'(bit_clks) * 24'd10);
    assign tx_slot   = tx_pace_Q1H == 24'd0;
    assign rx_slot   = rx_pace_Q1H == 24'd0;
    logic [23:0] tx_pace_Q1H_next;
    assign tx_pace_Q1H_next = phy_tx_valid ? (char_clks - 24'd1) :
                              (tx_slot ? 24'd0 : tx_pace_Q1H - 24'd1);
    `N2A_DFF_RST(tx_pace_Q1H, tx_pace_Q1H_next, clk, rst)
    logic tx_half_Q1H_next;
    assign tx_half_Q1H_next = exact_2m ?
                              (phy_tx_valid ? !tx_half_Q1H : tx_half_Q1H) : 1'b0;
    `N2A_DFF_RST(tx_half_Q1H, tx_half_Q1H_next, clk, rst)
    // The console queue drains 1/8 faster than the wire so a host whose clock runs up to 12.5 % fast
    // (16550 divisor rounding is under 0.5 %) can never grow a backlog; a 16550 in polled non-FIFO
    // mode still sees at least 7/8 of a character time per byte
    logic [23:0] rx_char_clks;
    assign rx_char_clks = char_clks - (char_clks >> 3);
    logic [23:0] rx_pace_Q1H_next;
    assign rx_pace_Q1H_next = con_rx_valid ? (rx_char_clks - 24'd1) : (rx_slot ? 24'd0 : rx_pace_Q1H - 24'd1);
    `N2A_DFF_RST(rx_pace_Q1H, rx_pace_Q1H_next, clk, rst)

    //------------------------------------------------------------------
    // RX: console queue with a candidate gate
    //------------------------------------------------------------------
    localparam int RX_PTR_W = $clog2(RX_QUEUE_DEPTH);
    localparam int RX_CNT_W = RX_PTR_W + 1;
    t_hb_mux_rx_state    rx_state_Q1H, rx_state_next;
    logic [7:0]          rx_queue_Q1H [0:RX_QUEUE_DEPTH-1];
    logic [RX_PTR_W-1:0] rx_wr_Q1H, rx_wr_next, rx_rd_Q1H, rx_rd_next;
    logic [RX_PTR_W-1:0] cand_start_Q1H, cand_start_next;
    logic [RX_CNT_W-1:0] rx_count_Q1H, rx_count_next;          // bytes stored (gated or not)
    logic [RX_CNT_W-1:0] rx_held, rx_drainable;                 // candidate bytes behind the gate; the rest
    logic [127:0]        hold_Q1H, hold_next;                   // candidate copy, byte i at [8*i +: 8]
    logic [4:0]          hold_count_Q1H, hold_count_next;       // candidate bytes collected (SOF included)
    logic [15:0]         hold_crc_Q1H, hold_crc_next;
    logic [31:0]         rx_idle_Q1H, rx_idle_next;
    logic [23:0]         rx_timeout_clks;
    logic                rx_full, rx_push, rx_pop, candidate_complete, candidate_valid, gate_open;
    logic [15:0]         wire_crc;
    logic [10:0] bulk_left_Q1H, bulk_left_next;
    logic burst_candidate;
    assign burst_candidate = hold_Q1H[8*HB_B_OPCODE +: 8] == HB_CMD_WRITE_BURST && hold_Q1H[8*HB_B_VERSION +: 8] == HB_BULK_VERSION;
    assign bulk_rx_valid = rx_state_Q1H == RX_BULK && phy_rx_valid;
    assign bulk_rx_byte = phy_rx_byte;
    assign bulk_rx_abort = rx_state_Q1H == RX_BULK && !phy_rx_valid && rx_idle_Q1H >= 32'(BULK_TIMEOUT_CYCLES);

    // 24-bit product: exact for bit_clks <= 26214 (>= 954 baud at 25 MHz); the console never runs slower
    assign rx_timeout_clks    = char_clks * 24'(RX_TIMEOUT_CHARS);
    assign rx_full            = rx_count_Q1H == RX_CNT_W'(RX_QUEUE_DEPTH);
    assign rx_push            = phy_rx_valid && !rx_full && (rx_state_Q1H == RX_IDLE || rx_state_Q1H == RX_HOLD);
    assign candidate_complete = (rx_state_Q1H == RX_HOLD) && rx_push && (hold_count_Q1H == 5'(HB_PACKET_BYTES - 1));
    assign wire_crc           = {hold_Q1H[8*HB_B_CRC +: 8], phy_rx_byte};   // CRC MSB held, LSB arriving
    assign pkt_rx_valid = candidate_valid;
    assign candidate_valid    = candidate_complete && (hold_crc_Q1H == wire_crc);
    // The gate is a count, not a pointer: a full queue of drainable bytes still drains
    assign rx_held            = (rx_state_Q1H == RX_HOLD) ? RX_CNT_W'(hold_count_Q1H) : '0;
    assign rx_drainable       = rx_count_Q1H - rx_held;
    assign gate_open          = rx_drainable != '0;
    assign rx_pop             = rx_slot && gate_open;
    assign con_rx_valid       = rx_pop;
    assign con_rx_byte        = rx_queue_Q1H[rx_rd_Q1H];

    always_comb begin
        rx_state_next   = rx_state_Q1H;
        rx_wr_next      = rx_wr_Q1H + RX_PTR_W'(rx_push);
        rx_rd_next      = rx_rd_Q1H + RX_PTR_W'(rx_pop);
        cand_start_next = cand_start_Q1H;
        rx_count_next   = rx_count_Q1H + RX_CNT_W'(rx_push) - RX_CNT_W'(rx_pop);
        hold_next       = hold_Q1H;
        hold_count_next = hold_count_Q1H;
        hold_crc_next   = hold_crc_Q1H;
        rx_idle_next    = (rx_state_Q1H == RX_HOLD || rx_state_Q1H == RX_BULK || rx_state_Q1H == RX_ADMIT) ? rx_idle_Q1H + 32'd1 : 32'd0;
        bulk_left_next = bulk_left_Q1H;
        pkt_rx_flush    = 1'b0;
        case (rx_state_Q1H)
            RX_IDLE: if (rx_push) begin
                if (phy_rx_byte == HB_REQ_SOF) begin      // open a candidate: this byte stays gated
                    rx_state_next   = RX_HOLD;
                    cand_start_next = rx_wr_Q1H;
                    hold_next[7:0]  = phy_rx_byte;
                    hold_count_next = 5'd1;
                    hold_crc_next   = hb_crc16_byte(HB_CRC16_INIT, HB_REQ_SOF);
                end
            end
            RX_HOLD: begin
                if (rx_push) begin
                    rx_idle_next = 32'd0;
                    hold_next[8*hold_count_Q1H[3:0] +: 8] = phy_rx_byte;
                    if (hold_count_Q1H < 5'(HB_CRC_BYTES)) hold_crc_next = hb_crc16_byte(hold_crc_Q1H, phy_rx_byte);
                    if (candidate_complete) begin
                        rx_state_next   = RX_IDLE;
                        hold_count_next = 5'd0;
                        if (candidate_valid) begin // never release an owned burst header
                            // Overflow rejection is combinational at CRC completion: the next
                            // valid header stays a header, never an unsolicited bulk payload.
                            if (burst_candidate && !bulk_rx_cancel) begin
                                rx_state_next = RX_ADMIT;
                                bulk_left_next = 11'(hold_Q1H[8*HB_B_BURST +: 8]) * 11'd4 + 11'd2;
                            end
                            rx_wr_next    = cand_start_Q1H;
                            rx_count_next = rx_count_Q1H - RX_CNT_W'(HB_PACKET_BYTES - 1) - RX_CNT_W'(rx_pop);
                        end else pkt_rx_flush = 1'b1;     // console text after all: nothing held any more
                    end else hold_count_next = hold_count_Q1H + 5'd1;
                end else if (rx_idle_Q1H >= rx_timeout_clks) begin
                    rx_state_next   = RX_IDLE;            // incomplete: console text after all
                    hold_count_next = 5'd0;
                    pkt_rx_flush    = 1'b1;

                end
            end
            RX_ADMIT: begin
                if (phy_rx_valid || rx_idle_Q1H >= 32'(BULK_TIMEOUT_CYCLES)) rx_state_next = RX_QUARANTINE;
                else if (bulk_rx_cancel) rx_state_next = RX_IDLE;
                else if (bulk_rx_admit) begin rx_state_next = RX_BULK; rx_idle_next = 32'd0; end
            end
            RX_BULK: begin
                if (phy_rx_valid) begin
                    rx_idle_next = 32'd0;
                    bulk_left_next = bulk_left_Q1H - 11'd1;
                    if (bulk_left_Q1H == 11'd1) rx_state_next = bulk_rx_fault ? RX_QUARANTINE : RX_IDLE;
                end else if (bulk_rx_abort) rx_state_next = RX_QUARANTINE;
            end
            RX_QUARANTINE: rx_state_next = RX_QUARANTINE; // reset required; late payload cannot become shell input
            default: rx_state_next = RX_IDLE;
        endcase
    end
    always_comb begin
        for (int i = 0; i < 15; i++) pkt_rx_bytes[i] = hold_Q1H[8*i +: 8];
        pkt_rx_bytes[15] = phy_rx_byte;                   // the completing byte
    end
    `N2A_MEM_WRITE(rx_queue_Q1H, clk, rx_push, rx_wr_Q1H, phy_rx_byte)
    `N2A_DFF_RST_VAL(rx_state_Q1H, rx_state_next, clk, rst, RX_IDLE)
    `N2A_DFF_RST(rx_wr_Q1H, rx_wr_next, clk, rst)
    `N2A_DFF_RST(rx_rd_Q1H, rx_rd_next, clk, rst)
    `N2A_DFF_RST(cand_start_Q1H, cand_start_next, clk, rst)
    `N2A_DFF_RST(rx_count_Q1H, rx_count_next, clk, rst)
    `N2A_DFF_RST(hold_Q1H, hold_next, clk, rst)
    `N2A_DFF_RST(hold_count_Q1H, hold_count_next, clk, rst)
    `N2A_DFF_RST(hold_crc_Q1H, hold_crc_next, clk, rst)
    `N2A_DFF_RST(bulk_left_Q1H, bulk_left_next, clk, rst)
    `N2A_DFF_RST(rx_idle_Q1H, rx_idle_next, clk, rst)
    logic [15:0] con_rx_dropped_next;
    assign con_rx_dropped_next = con_rx_dropped + 16'(phy_rx_valid && rx_full);
    `N2A_DFF_RST(con_rx_dropped, con_rx_dropped_next, clk, rst)

    //------------------------------------------------------------------
    // TX: console FIFO with escape, bridge block priority, paced output
    //------------------------------------------------------------------
    localparam int PTR_W = $clog2(TX_FIFO_DEPTH);
    localparam int CNT_W = PTR_W + 1;
    logic [7:0]       fifo_Q1H [0:TX_FIFO_DEPTH-1];
    logic [PTR_W-1:0] wr_ptr_Q1H, rd_ptr_Q1H;
    logic [CNT_W-1:0] count_Q1H;
    logic             push, pop, full, empty;
    logic             owed_Q1H, owed_next;       // the literal after an escape prefix is owed
    logic [7:0]       head;
    logic             needs_escape, bridge_turn, console_turn;

    assign full  = count_Q1H == CNT_W'(TX_FIFO_DEPTH);
    // The 16550 dequeue is registered. Reserve room for that in-flight byte
    // and the byte already presented while capacity is being withdrawn.
    assign con_tx_ready = count_Q1H < CNT_W'(TX_FIFO_DEPTH - 2);
    assign empty = count_Q1H == '0;
    assign push  = con_tx_valid && !full;
    assign head  = fifo_Q1H[rd_ptr_Q1H];
    assign needs_escape = escape_i && (head == HB_REQ_SOF || head == HB_RESP_SOF);

    // A response block has the slot whenever the bridge is busy, except between an escape prefix and
    // its literal: the two-byte escape is never split by a block
    assign bridge_turn  = tx_slot && phy_tx_ready && pkt_tx_busy && pkt_tx_valid && !owed_Q1H;
    assign console_turn = tx_slot && phy_tx_ready && (owed_Q1H || (!pkt_tx_busy && !empty));
    assign project_idle = rx_state_Q1H == RX_IDLE && !pkt_tx_busy && !owed_Q1H;
    assign pkt_tx_ready = bridge_turn;
    // An escaped literal leaves in two slots: the 0xA5 prefix (no pop), then the byte itself (pop)
    assign pop          = console_turn && (owed_Q1H || !needs_escape);
    assign owed_next    = console_turn ? (!owed_Q1H && needs_escape) : owed_Q1H;

    assign phy_tx_valid = bridge_turn || console_turn;
    assign phy_tx_byte  = bridge_turn ? pkt_tx_byte : ((needs_escape && !owed_Q1H) ? HB_REQ_SOF : head);

    `N2A_DFF_RST(owed_Q1H, owed_next, clk, rst)
    `N2A_MEM_WRITE(fifo_Q1H, clk, push, wr_ptr_Q1H, con_tx_byte)
    logic [PTR_W-1:0] wr_ptr_Q1H_next;
    assign wr_ptr_Q1H_next = wr_ptr_Q1H + PTR_W'(push);
    `N2A_DFF_RST(wr_ptr_Q1H, wr_ptr_Q1H_next, clk, rst)
    logic [PTR_W-1:0] rd_ptr_Q1H_next;
    assign rd_ptr_Q1H_next = rd_ptr_Q1H + PTR_W'(pop);
    `N2A_DFF_RST(rd_ptr_Q1H, rd_ptr_Q1H_next, clk, rst)
    logic [CNT_W-1:0] count_Q1H_next;
    assign count_Q1H_next = count_Q1H + CNT_W'(push) - CNT_W'(pop);
    `N2A_DFF_RST(count_Q1H, count_Q1H_next, clk, rst)
    logic [15:0] con_tx_dropped_next;
    assign con_tx_dropped_next = con_tx_dropped + 16'(con_tx_valid && full);
    `N2A_DFF_RST(con_tx_dropped, con_tx_dropped_next, clk, rst)

    `N2A_ASSERT_ERROR_NEVER(n2l_uart_mux_double_grant, clk, rst, bridge_turn && console_turn)
    `N2A_ASSERT_ERROR_NEVER(n2l_uart_mux_rx_queue_underflow, clk, rst, rx_pop && (rx_count_Q1H == '0))
    `N2A_ASSERT_ERROR_KNOWN(n2l_uart_mux_phy_rx_known, clk, rst, phy_rx_valid)
endmodule
