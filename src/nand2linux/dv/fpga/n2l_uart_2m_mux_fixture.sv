// Public byte-side mux pacing with the board's exact divisor-6 policy.
module n2l_uart_2m_mux_fixture #(
    // Quarter-clocks per exact 2 Mbaud bit: 25 at 12.5 MHz, 50 at 25 MHz
    parameter int EXACT_2M_QUARTERS = 25
) (
    input  logic        clk,
    input  logic        rst,
    input  logic [19:0] bit_clks,
    input  logic        con_tx_valid,
    input  logic [7:0]  con_tx_byte,
    input  logic        phy_rx_valid,
    input  logic [7:0]  phy_rx_byte,
    output logic        con_rx_valid,
    output logic [7:0]  con_rx_byte,
    output logic        phy_tx_valid,
    output logic [7:0]  phy_tx_byte,
    output logic        uart_tx,
    output logic        phy_tx_drained,
    output logic        pkt_rx_valid,
    output logic [7:0]  pkt_rx_bytes [0:15],
    output logic        pkt_rx_flush,
    output logic        bulk_rx_valid,
    output logic [7:0]  bulk_rx_byte,
    output logic        bulk_rx_abort,
    output logic        pkt_tx_ready,
    output logic [15:0] con_tx_dropped,
    output logic [15:0] con_rx_dropped,
    output logic [23:0] char_clks
);
    logic unused_628_con_tx_ready_0;
    logic unused_628_project_idle_1;

    n2l_uart_mux #(.EXACT_2M_DIVISOR6 (1'b1), .EXACT_2M_QUARTERS (EXACT_2M_QUARTERS)) u_mux (
        .clk (clk), .rst (rst), .bit_clks (bit_clks), .escape_i (1'b0),
        .con_tx_ready(unused_628_con_tx_ready_0),
        .con_tx_valid (con_tx_valid), .con_tx_byte (con_tx_byte),
        .con_rx_valid (con_rx_valid), .con_rx_byte (con_rx_byte),
        .phy_tx_valid (phy_tx_valid), .phy_tx_byte (phy_tx_byte),
        .phy_tx_ready(1'b1), .project_idle(unused_628_project_idle_1),
        .phy_rx_valid (phy_rx_valid), .phy_rx_byte (phy_rx_byte),
        .pkt_rx_valid (pkt_rx_valid), .pkt_rx_bytes (pkt_rx_bytes),
        .pkt_rx_flush (pkt_rx_flush),
        .bulk_rx_valid (bulk_rx_valid), .bulk_rx_byte (bulk_rx_byte),
        .bulk_rx_abort (bulk_rx_abort),
        .bulk_rx_fault (1'b0), .bulk_rx_admit (1'b0), .bulk_rx_cancel (1'b0),
        .pkt_tx_busy (1'b0), .pkt_tx_valid (1'b0), .pkt_tx_byte (8'd0),
        .pkt_tx_ready (pkt_tx_ready),
        .con_tx_dropped (con_tx_dropped), .con_rx_dropped (con_rx_dropped),
        .char_clks (char_clks)
    );
    logic unused_phy_rx_valid, unused_phy_tx_ready, unused_phy_tx_busy;
    logic unused_phy_rx_busy;
    logic [7:0] unused_phy_rx_byte;
    logic [15:0] unused_phy_rx_errors;
    n2l_uart_phy #(.EXACT_2M_DIVISOR6 (1'b1), .EXACT_2M_QUARTERS (EXACT_2M_QUARTERS)) u_phy (
        .clk (clk), .rst (rst), .bit_clks (bit_clks),
        .tx_valid (phy_tx_valid), .tx_byte (phy_tx_byte),
        .tx_ready (unused_phy_tx_ready), .tx_drained (phy_tx_drained),
        .rx_valid (unused_phy_rx_valid), .rx_byte (unused_phy_rx_byte),
        .rx (1'b1), .tx (uart_tx), .tx_busy (unused_phy_tx_busy),
        .rx_busy (unused_phy_rx_busy), .rx_frame_errors (unused_phy_rx_errors)
    );
    logic unused_phy_outputs;
    assign unused_phy_outputs = ^{unused_phy_rx_valid, unused_phy_tx_ready,
                                  unused_phy_tx_busy, unused_phy_rx_busy,
                                  unused_phy_rx_byte, unused_phy_rx_errors};
endmodule
