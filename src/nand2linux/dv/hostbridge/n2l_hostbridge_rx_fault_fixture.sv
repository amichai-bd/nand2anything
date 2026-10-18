// Simulation-only exact 2 Mbaud RX fault composition (hostbridge/DV.md
// "Injected RX faults during a frame stream"): the host drives the serial
// pin into the product n2l_uart_phy, whose byte side feeds the bridge fixture
// (product mux, bridge and n2l_hostwin), and the product 16550 receives the
// console bytes and reports the PHY frame-error count like n2l_soc does.
// host_write_o is a DV probe of the fixture's host-port write strobe; it is
// not part of the fitted SoC or memory map.
module n2l_hostbridge_rx_fault_fixture (
    input  logic        clk_i,
    input  logic        reset_i,
    input  logic        host_rx_i,
    output logic        host_tx_o,
    output logic        wire_tx_valid_o,
    output logic [7:0]  wire_tx_byte_o,
    input  logic        uart_wr_valid_i,
    input  logic        uart_rd_valid_i,
    input  logic [1:0]  uart_word_idx_i,
    input  logic [3:0]  uart_lanes_i,
    input  logic [31:0] uart_wdata_i,
    output logic [31:0] uart_rdata_o,
    input  logic        mem_wr_valid_i,
    input  logic [9:0]  mem_wr_index_i,
    input  logic [31:0] mem_wr_data_i,
    output logic        owned_o,
    output logic [15:0] divisor_o,
    output logic [23:0] char_clks_o,
    output logic [15:0] mux_rx_dropped_o,
    output logic [15:0] mux_tx_dropped_o,
    output logic        host_write_o
);
    n2l_pkg::t_mem_word_req core_req;
    n2l_pkg::t_mem_word_req host_req;
    logic [31:0] core_word;
    logic [31:0] host_word_unused;
    logic con_tx_valid, con_rx_valid, uart_irq_unused;
    logic [7:0] con_tx_byte, con_rx_byte;
    logic phy_rx_valid;
    logic [7:0] phy_rx_byte;
    logic [15:0] phy_rx_frame_errors;
    logic phy_tx_ready_unused, phy_tx_drained_unused, phy_tx_busy_unused, phy_rx_busy_unused;
    logic pkt_rx_flush_unused, mailbox_irq_unused;
    logic [31:0] token_unused;
    logic [7:0] host_status_unused;

    always_comb begin
        core_req = '0;
        host_req = '0;
        core_req.wr_en = uart_wr_valid_i;
        core_req.rd_en = uart_rd_valid_i;
        core_req.word_idx = n2l_pkg::RV_ADDR_W'(uart_word_idx_i);
        core_req.lane_wr_en = uart_lanes_i;
        core_req.wr_word = uart_wdata_i;
    end
    n2l_uart16550 #(.SIM_FAST_TX(1'b0), .DIVISOR_PRESCALE(1),
                     .EXACT_2M_DIVISOR6(1'b1)) u_uart (
        .clk(clk_i), .rst(reset_i), .ready_Q103H(1'b1),
        .req_Q103H(core_req), .host_req(host_req),
        .rd_word_Q104H(core_word), .host_rd_word(host_word_unused),
        .tx_ready(1'b1),
        .tx_valid(con_tx_valid), .tx_byte(con_tx_byte),
        .rx_valid(con_rx_valid), .rx_byte(con_rx_byte),
        .phy_rx_frame_errors(phy_rx_frame_errors), .mux_rx_dropped(mux_rx_dropped_o),
        .uart_irq(uart_irq_unused), .divisor(divisor_o));
    assign uart_rdata_o = core_word;

    // The mux paces board-to-host bytes at one per character time, so the
    // PHY TX FIFO never fills and its ready is not needed.
    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1)) u_phy (
        .clk(clk_i), .rst(reset_i), .bit_clks({4'd0, divisor_o}),
        .tx_valid(wire_tx_valid_o), .tx_byte(wire_tx_byte_o),
        .tx_ready(phy_tx_ready_unused), .tx_drained(phy_tx_drained_unused),
        .rx_valid(phy_rx_valid), .rx_byte(phy_rx_byte),
        .rx(host_rx_i), .tx(host_tx_o),
        .tx_busy(phy_tx_busy_unused), .rx_busy(phy_rx_busy_unused),
        .rx_frame_errors(phy_rx_frame_errors));

    n2l_hostbridge_fixture #(.TOKEN_TIMEOUT_CYCLES(1_000_000), .PACED(1'b1),
                              .EXACT_2M(1'b1)) u_fixture (
        .clk_i(clk_i), .reset_i(reset_i), .tx_hold_i(1'b0), .mem_error_i(1'b0),
        .wire_rx_valid_i(phy_rx_valid), .wire_rx_byte_i(phy_rx_byte),
        .wire_tx_valid_o(wire_tx_valid_o), .wire_tx_byte_o(wire_tx_byte_o),
        .con_tx_valid_i(con_tx_valid), .con_tx_byte_i(con_tx_byte),
        .con_rx_valid_o(con_rx_valid), .con_rx_byte_o(con_rx_byte),
        .mem_wr_valid_i(mem_wr_valid_i), .mem_wr_index_i(mem_wr_index_i),
        .mem_wr_data_i(mem_wr_data_i),
        .owned_o(owned_o), .token_o(token_unused),
        .con_tx_dropped_o(mux_tx_dropped_o),
        .con_rx_dropped_o(mux_rx_dropped_o), .char_clks_o(char_clks_o),
        .host_status_o(host_status_unused), .pkt_rx_flush_o(pkt_rx_flush_unused),
        .mailbox_irq_o(mailbox_irq_unused));

    // Hierarchical read is a deliberate DV probe of the host-port write strobe.
    assign host_write_o = u_fixture.host_write;
endmodule
