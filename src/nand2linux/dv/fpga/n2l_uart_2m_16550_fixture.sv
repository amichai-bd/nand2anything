// Public register writes and byte output with the board's divisor-6 policy.
module n2l_uart_2m_16550_fixture #(
    // The board prescale and exact 2 Mbaud quarters: 1/25 at 12.5 MHz,
    // 2/50 at 25 MHz
    parameter int DIVISOR_PRESCALE = 1,
    parameter int EXACT_2M_QUARTERS = 25
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        wr_valid,
    input  logic [31:0] wr_word,
    input  logic [3:0]  wr_lanes,
    input  logic        rd_valid,
    input  logic [3:0]  rd_lanes,
    input  logic        word_idx,
    output logic [31:0] rd_word,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    output logic        tx_valid,
    output logic [7:0]  tx_byte,
    output logic        uart_irq,
    output logic [15:0] divisor
);
    n2l_pkg::t_mem_word_req core_req;
    n2l_pkg::t_mem_word_req host_req;
    logic [31:0] core_word;
    logic [31:0] host_word;

    always_comb begin
        core_req = '0;
        host_req = '0;
        core_req.wr_en = wr_valid;
        core_req.rd_en = rd_valid;
        core_req.wr_word = wr_word;
        core_req.lane_wr_en = wr_valid ? wr_lanes : rd_lanes;
        core_req.word_idx = n2l_pkg::RV_ADDR_W'(word_idx);
    end
    n2l_uart16550 #(
        .SIM_FAST_TX (1'b0),
        .DIVISOR_PRESCALE (DIVISOR_PRESCALE),
        .EXACT_2M_DIVISOR6 (1'b1),
        .EXACT_2M_QUARTERS (EXACT_2M_QUARTERS)
    ) u_uart (
        .clk (clk), .rst (rst), .ready_Q103H (1'b1),
        .req_Q103H (core_req), .host_req (host_req),
        .rd_word_Q104H (core_word), .host_rd_word (host_word),
        .tx_ready(1'b1),
        .tx_valid (tx_valid), .tx_byte (tx_byte),
        .rx_valid (rx_valid), .rx_byte (rx_byte), .phy_rx_frame_errors(16'd0), .mux_rx_dropped(16'd0),
        .uart_irq (uart_irq), .divisor (divisor)
    );
    assign rd_word = core_word;
endmodule
