`include "src/common/rtl/macros.vh"

// Symmetric chip-to-chip GPIO link (wiki/src/nand2playground/c2c/HAS.md).
// Both boards instantiate this same module; the board wiring crosses each
// output to the peer's matching input. Each direction carries one nibble per
// two-phase handshake: the sender drives c2c_tx_d_o, then one cycle later
// toggles c2c_tx_req_o and holds both until the peer's c2c_tx_ack_i equals
// the request level. Bytes travel low nibble first. No clock crosses the
// boards and no cross-board timing constraint exists.
//
// READY_N is active low so an unconfigured peer, whose pins float to weak
// pull-ups, reads as absent. The link is up only after the peer has been seen
// ready for UP_DELAY cycles; while down, both halves hold their reset state,
// so the two sides restart with request and acknowledge levels at zero.
//
// rst is synchronous here and asynchronous inside the common synchronizers;
// its release is synchronous to clk, so the mixed use is intended.
/* verilator lint_off SYNCASYNCNET */
module n2p_c2c_link #(
    parameter int unsigned UP_DELAY = 16
) (
    input  logic       clk,
    input  logic       rst,
    // Byte stream from the local design to the peer.
    input  logic       tx_valid_i,
    input  logic [7:0] tx_byte_i,
    output logic       tx_ready_o,
    // Byte stream from the peer to the local design.
    output logic       rx_valid_o,
    output logic [7:0] rx_byte_o,
    input  logic       rx_ready_i,
    output logic       link_up_o,
    output logic       peer_ready_o,
    // Board pins. Outputs are registered.
    output logic       c2c_ready_n_o,
    output logic       c2c_tx_req_o,
    output logic [3:0] c2c_tx_d_o,
    output logic       c2c_rx_ack_o,
    input  logic       c2c_peer_ready_n_i,
    input  logic       c2c_rx_req_i,
    input  logic [3:0] c2c_rx_d_i,
    input  logic       c2c_tx_ack_i
);
    localparam int unsigned COUNT_W = $clog2(UP_DELAY + 1);
    localparam logic [COUNT_W-1:0] COUNT_LAST = COUNT_W'(UP_DELAY);

    typedef enum logic [1:0] {
        TX_IDLE,
        TX_SETUP,
        TX_WAIT
    } tx_state_t;

    logic               peer_ready_n_sync;
    logic               rx_req_sync;
    logic [3:0]         rx_d_sync;
    logic               tx_ack_sync;
    logic               link_rst;

    logic [COUNT_W-1:0] self_count_q, self_count_d;
    logic [COUNT_W-1:0] up_count_q, up_count_d;
    logic               ready_n_q, ready_n_d;
    logic               link_up_q, link_up_d;

    tx_state_t          tx_state_q, tx_state_d;
    logic               tx_req_q, tx_req_d;
    logic [3:0]         tx_d_q, tx_d_d;
    logic [3:0]         tx_high_q, tx_high_d;
    logic               tx_high_pending_q, tx_high_pending_d;

    logic               rx_ack_q, rx_ack_d;
    logic [3:0]         rx_low_q, rx_low_d;
    logic               rx_have_low_q, rx_have_low_d;
    logic [7:0]         rx_byte_q, rx_byte_d;
    logic               rx_valid_q, rx_valid_d;

    `N2A_ASSERT_PARAM(g_invalid_up_delay, UP_DELAY >= 4,
        "n2p_c2c_link UP_DELAY must be at least 4")

    // Pins from the peer: reset values model the absent, pulled-up peer.
    n2a_cdc_bit_sync #(.STAGES(2), .RESET_VALUE(1'b1)) u_ready_sync (
        .clk_i(clk), .reset_i(rst), .async_i(c2c_peer_ready_n_i),
        .sync_o(peer_ready_n_sync)
    );
    // REQ gets one more stage than the data so data captured on a detected
    // toggle has settled for at least one extra local cycle.
    n2a_cdc_bit_sync #(.STAGES(3), .RESET_VALUE(1'b0)) u_req_sync (
        .clk_i(clk), .reset_i(rst), .async_i(c2c_rx_req_i),
        .sync_o(rx_req_sync)
    );
    n2a_cdc_bit_sync #(.STAGES(2), .RESET_VALUE(1'b0)) u_ack_sync (
        .clk_i(clk), .reset_i(rst), .async_i(c2c_tx_ack_i),
        .sync_o(tx_ack_sync)
    );
    for (genvar i = 0; i < 4; i++) begin : g_data_sync
        n2a_cdc_bit_sync #(.STAGES(2), .RESET_VALUE(1'b0)) u_sync (
            .clk_i(clk), .reset_i(rst), .async_i(c2c_rx_d_i[i]),
            .sync_o(rx_d_sync[i])
        );
    end

    // Local READY_N stays high for UP_DELAY cycles after every reset so a
    // short reset is still long enough for the peer to observe.
    // The peer-ready counter brings the link up UP_DELAY cycles after the peer
    // is first seen ready and drops it as soon as the peer disappears.
    always_comb begin
        self_count_d = (self_count_q == COUNT_LAST) ? self_count_q
                                                    : self_count_q + 1'b1;
        ready_n_d = (self_count_q != COUNT_LAST);
        if (peer_ready_n_sync || ready_n_q) begin
            up_count_d = '0;
            link_up_d = 1'b0;
        end else begin
            up_count_d = (up_count_q == COUNT_LAST) ? up_count_q
                                                    : up_count_q + 1'b1;
            link_up_d = (up_count_q == COUNT_LAST);
        end
    end

    assign link_rst = rst || !link_up_q;

    // Transmit: load a nibble, toggle REQ one cycle later, wait for ACK.
    always_comb begin
        tx_state_d = tx_state_q;
        tx_req_d = tx_req_q;
        tx_d_d = tx_d_q;
        tx_high_d = tx_high_q;
        tx_high_pending_d = tx_high_pending_q;
        tx_ready_o = link_up_q && (tx_state_q == TX_IDLE) && !tx_high_pending_q;

        unique case (tx_state_q)
            TX_IDLE: begin
                if (tx_high_pending_q) begin
                    tx_d_d = tx_high_q;
                    tx_high_pending_d = 1'b0;
                    tx_state_d = TX_SETUP;
                end else if (tx_valid_i && tx_ready_o) begin
                    tx_d_d = tx_byte_i[3:0];
                    tx_high_d = tx_byte_i[7:4];
                    tx_high_pending_d = 1'b1;
                    tx_state_d = TX_SETUP;
                end
            end
            TX_SETUP: begin
                tx_req_d = !tx_req_q;
                tx_state_d = TX_WAIT;
            end
            TX_WAIT: begin
                if (tx_ack_sync == tx_req_q) begin
                    tx_state_d = TX_IDLE;
                end
            end
            default: tx_state_d = TX_IDLE;
        endcase
    end

    // Receive: a REQ level different from our ACK is a new nibble. The high
    // nibble is acknowledged only when the byte register can take it, which
    // back-pressures the peer through the handshake itself.
    always_comb begin
        rx_ack_d = rx_ack_q;
        rx_low_d = rx_low_q;
        rx_have_low_d = rx_have_low_q;
        rx_byte_d = rx_byte_q;
        rx_valid_d = rx_valid_q && !rx_ready_i;

        if (rx_req_sync != rx_ack_q) begin
            if (!rx_have_low_q) begin
                rx_low_d = rx_d_sync;
                rx_have_low_d = 1'b1;
                rx_ack_d = rx_req_sync;
            end else if (!rx_valid_d) begin
                rx_byte_d = {rx_d_sync, rx_low_q};
                rx_valid_d = 1'b1;
                rx_have_low_d = 1'b0;
                rx_ack_d = rx_req_sync;
            end
        end
    end

    assign rx_valid_o = rx_valid_q;
    assign rx_byte_o = rx_byte_q;
    assign link_up_o = link_up_q;
    assign peer_ready_o = !peer_ready_n_sync;
    assign c2c_ready_n_o = ready_n_q;
    assign c2c_tx_req_o = tx_req_q;
    assign c2c_tx_d_o = tx_d_q;
    assign c2c_rx_ack_o = rx_ack_q;

    `N2A_DFF_RST_VAL(self_count_q, self_count_d, clk, rst, '0)
    `N2A_DFF_RST_VAL(ready_n_q, ready_n_d, clk, rst, 1'b1)
    `N2A_DFF_RST_VAL(up_count_q, up_count_d, clk, rst, '0)
    `N2A_DFF_RST_VAL(link_up_q, link_up_d, clk, rst, 1'b0)

    `N2A_DFF_RST_VAL(tx_state_q, tx_state_d, clk, link_rst, TX_IDLE)
    `N2A_DFF_RST_VAL(tx_req_q, tx_req_d, clk, link_rst, 1'b0)
    `N2A_DFF_RST_VAL(tx_d_q, tx_d_d, clk, link_rst, 4'h0)
    `N2A_DFF_RST_VAL(tx_high_q, tx_high_d, clk, link_rst, 4'h0)
    `N2A_DFF_RST_VAL(tx_high_pending_q, tx_high_pending_d, clk, link_rst, 1'b0)
    `N2A_DFF_RST_VAL(rx_ack_q, rx_ack_d, clk, link_rst, 1'b0)
    `N2A_DFF_RST_VAL(rx_low_q, rx_low_d, clk, link_rst, 4'h0)
    `N2A_DFF_RST_VAL(rx_have_low_q, rx_have_low_d, clk, link_rst, 1'b0)
    `N2A_DFF_RST_VAL(rx_byte_q, rx_byte_d, clk, link_rst, 8'h00)
    `N2A_DFF_RST_VAL(rx_valid_q, rx_valid_d, clk, link_rst, 1'b0)

    `N2A_ASSERT_CLOCKED_FATAL_WHEN(clk, rst, link_up_q, !$isunknown(rx_req_sync),
        "n2p_c2c_link synchronized REQ is unknown while the link is up")
endmodule
/* verilator lint_on SYNCASYNCNET */
