// Standalone CPU-free DE10-Lite DMA experiment. No boot or programming action.
// The external UART adapter must use 3.3 V levels on Arduino D0/D1.
module n2p_dma_de10_lite (
    input  logic        MAX10_CLK1_50,
    input  logic        KEY0_N,
    input  logic        UART_RX,
    output logic        UART_TX,
    output logic [9:0]  LEDR,
    output logic [12:0] DRAM_ADDR,
    output logic [1:0]  DRAM_BA,
    output logic        DRAM_CAS_N,
    output logic        DRAM_CKE,
    output logic        DRAM_CLK,
    output logic        DRAM_CS_N,
    inout  tri   [15:0] DRAM_DQ,
    output logic        DRAM_DQML,
    output logic        DRAM_RAS_N,
    output logic        DRAM_DQMH,
    output logic        DRAM_WE_N
);
    logic clk, clk_sdram, locked, rst;
    logic rx_valid, tx_valid, rx_busy_unused, tx_busy_unused;
    // n2p_dma paces one byte per character time and has no backpressure
    // input; the simulation fixture asserts the PHY FIFO never refuses it.
    logic tx_ready_unused, tx_drained_unused;
    logic [7:0] rx_byte, tx_byte;
    logic [15:0] frame_errors;
    logic req_valid, req_write, req_ready, resp_valid, initialized, sdram_idle;
    logic [25:0] req_addr;
    logic [127:0] req_data, resp_data;
    logic [15:0] req_mask;
    logic fault, verified, dram_clk_unused;
    logic [31:0] committed_frames, line_writes_unused, line_reads_unused;
    logic [31:0] wait_cycles_unused, refresh_count_unused;
    logic memory_safe_unused, reinit_done_unused, engine_ready_unused;

    n2p_dma_pll u_n2p_dma_pll (
        .ref_clk_50MHz(MAX10_CLK1_50), .areset(~KEY0_N),
        .clk_logic(clk), .clk_sdram(clk_sdram), .locked(locked)
    );
    n2l_reset_sync u_reset (.clk(clk), .async_reset(~KEY0_N | ~locked), .rst(rst));
    n2l_uart_phy u_uart (
        .clk(clk), .rst(rst), .bit_clks(20'd6),
        .tx_valid(tx_valid), .tx_byte(tx_byte),
        .tx_ready(tx_ready_unused), .tx_drained(tx_drained_unused),
        .rx_valid(rx_valid), .rx_byte(rx_byte),
        .rx(UART_RX), .tx(UART_TX),
        .tx_busy(tx_busy_unused), .rx_busy(rx_busy_unused),
        .rx_frame_errors(frame_errors)
    );
    n2p_dma #(.BIT_CLOCKS(6), .SLOT_COUNT(32)) u_dma (
        .clk(clk), .rst(rst), .initialized(initialized),
        .rx_valid(rx_valid), .rx_byte(rx_byte),
        .rx_frame_errors(frame_errors),
        .tx_valid(tx_valid), .tx_byte(tx_byte), .fault(fault),
        .verified(verified),
        .request_valid(req_valid), .request_write(req_write),
        .request_address(req_addr), .request_data(req_data),
        .request_mask(req_mask), .request_ready(req_ready),
        .response_valid(resp_valid), .response_data(resp_data),
        .sdram_idle(sdram_idle), .committed_frames(committed_frames),
        .line_writes(line_writes_unused), .line_reads(line_reads_unused),
        .wait_cycles(wait_cycles_unused)
    );
    n2p_sdram_ctrl #(.REFRESH_INTERVAL(62), .REFRESH_DEADLINE(97),
                     .READ_CAPTURE(1)) u_sdram (
        .clk(clk), .rst(rst), .request_valid(req_valid),
        .request_write(req_write), .request_address(req_addr),
        .request_data(req_data), .request_mask(req_mask),
        .request_ready(req_ready), .response_valid(resp_valid),
        .response_data(resp_data), .idle(sdram_idle),
        .initialized(initialized), .refresh_count(refresh_count_unused),
        .mem_quiesce(1'b0), .commit_pending(1'b0), .reset_commit(1'b0),
        .memory_safe(memory_safe_unused), .reinit_done(reinit_done_unused),
        .engine_ready(engine_ready_unused),
        .DRAM_ADDR(DRAM_ADDR), .DRAM_BA(DRAM_BA),
        .DRAM_CAS_N(DRAM_CAS_N), .DRAM_CKE(DRAM_CKE),
        .DRAM_CLK(dram_clk_unused), .DRAM_CS_N(DRAM_CS_N),
        .DRAM_DQ(DRAM_DQ), .DRAM_DQML(DRAM_DQML),
        .DRAM_RAS_N(DRAM_RAS_N), .DRAM_DQMH(DRAM_DQMH),
        .DRAM_WE_N(DRAM_WE_N)
    );
    assign DRAM_CLK = clk_sdram;
    assign LEDR = {committed_frames[5:0], |frame_errors, fault, verified, initialized};
endmodule
