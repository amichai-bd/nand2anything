`include "src/common/rtl/macros.vh"
// Pin-level composition for the isolated DMA experiment. No CPU or cache.
module n2p_dma_fixture #(
    parameter int BIT_CLOCKS = 25,
    parameter int SLOT_COUNT = 2,
    parameter bit BOARD_PHASE = 1'b0
) (
    input  logic clk,
    input  logic rst,
    input  logic uart_rx,
    output logic uart_tx,
    output logic fault,
    output logic verified,
    output logic initialized,
    output logic [15:0] frame_errors,
    output logic phy_rx_busy,
    output logic phy_tx_busy,
    output logic [31:0] committed_frames,
    output logic [31:0] line_writes,
    output logic [31:0] line_reads,
    output logic [31:0] wait_cycles,
    output int model_writes,
    output int model_reads,
    output int model_refreshes
);
    logic phy_rx_valid, phy_tx_valid, phy_tx_ready;
    // n2p_dma paces one byte per character time, so the PHY never reports
    // drain completion to it; the line idles when phy_tx_busy falls.
    logic unused_phy_tx_drained;
    logic [7:0] phy_rx_byte, phy_tx_byte;
    logic req_valid, req_write, req_ready, resp_valid, sdram_idle;
    logic [25:0] req_address;
    logic [127:0] req_data, resp_data;
    logic [15:0] req_mask;
    logic [12:0] dram_addr;
    logic [1:0] dram_bank;
    logic dram_cas_n, dram_cke, dram_clk, dram_cs_n;
    logic dram_dqml, dram_dqmh, dram_ras_n, dram_we_n;
    tri [15:0] dram_dq;
    logic [31:0] unused_refresh_count;
    logic unused_memory_safe, unused_reinit_done, unused_engine_ready;
    int unused_unwritten, unused_event_count, unused_event_offset;
    logic unused_event_write;

    n2l_uart_phy u_phy (
        .clk(clk), .rst(rst), .bit_clks(20'(BIT_CLOCKS)),
        .tx_valid(phy_tx_valid), .tx_byte(phy_tx_byte),
        .tx_ready(phy_tx_ready), .tx_drained(unused_phy_tx_drained),
        .rx_valid(phy_rx_valid), .rx_byte(phy_rx_byte),
        .rx_frame_errors(frame_errors),
        .rx(uart_rx), .tx(uart_tx), .tx_busy(phy_tx_busy),
        .rx_busy(phy_rx_busy)
    );
    n2p_dma #(.BIT_CLOCKS(BIT_CLOCKS), .SLOT_COUNT(SLOT_COUNT)) u_dma (
        .clk(clk), .rst(rst), .initialized(initialized),
        .rx_valid(phy_rx_valid), .rx_byte(phy_rx_byte),
        .rx_frame_errors(frame_errors),
        .tx_valid(phy_tx_valid), .tx_byte(phy_tx_byte), .fault(fault),
        .verified(verified),
        .request_valid(req_valid), .request_write(req_write),
        .request_address(req_address), .request_data(req_data),
        .request_mask(req_mask), .request_ready(req_ready),
        .response_valid(resp_valid), .response_data(resp_data),
        .sdram_idle(sdram_idle), .committed_frames(committed_frames),
        .line_writes(line_writes), .line_reads(line_reads),
        .wait_cycles(wait_cycles)
    );
    // n2p_dma has no transmit backpressure input: it relies on its own
    // one-byte-per-character pacing never filling the PHY FIFO. A push the
    // PHY would refuse silently drops a reply byte, so fail at the cause.
    `N2A_ASSERT_NEVER(a_phy_tx_overflow, clk, rst, phy_tx_valid && !phy_tx_ready)
    n2p_sdram_ctrl #(.REFRESH_INTERVAL(62), .REFRESH_DEADLINE(97),
                     .READ_CAPTURE(BOARD_PHASE ? 1 : 2)) u_sdram (
        .clk(clk), .rst(rst), .request_valid(req_valid),
        .request_write(req_write), .request_address(req_address),
        .request_data(req_data), .request_mask(req_mask),
        .request_ready(req_ready), .response_valid(resp_valid),
        .response_data(resp_data), .idle(sdram_idle),
        .initialized(initialized), .refresh_count(unused_refresh_count),
        .mem_quiesce(1'b0), .commit_pending(1'b0), .reset_commit(1'b0),
        .memory_safe(unused_memory_safe), .reinit_done(unused_reinit_done),
        .engine_ready(unused_engine_ready),
        .DRAM_ADDR(dram_addr), .DRAM_BA(dram_bank),
        .DRAM_CAS_N(dram_cas_n), .DRAM_CKE(dram_cke),
        .DRAM_CLK(dram_clk), .DRAM_CS_N(dram_cs_n), .DRAM_DQ(dram_dq),
        .DRAM_DQML(dram_dqml), .DRAM_DQMH(dram_dqmh),
        .DRAM_RAS_N(dram_ras_n), .DRAM_WE_N(dram_we_n)
    );
    n2p_sdram_model #(.ALLOW_UNWRITTEN(1'b0),
                      .READ_EDGE_DELAY(BOARD_PHASE ? 1 : 2)) u_model (
        .rst(rst), .dram_clk(dram_clk), .addr(dram_addr),
        .bank(dram_bank), .ras_n(dram_ras_n), .cas_n(dram_cas_n),
        .we_n(dram_we_n), .cke(dram_cke), .cs_n(dram_cs_n),
        .dqml(dram_dqml), .dqmh(dram_dqmh), .dq(dram_dq),
        .refreshes(model_refreshes), .reads(model_reads),
        .writes(model_writes), .unwritten_reads(unused_unwritten),
        .event_count(unused_event_count), .event_write(unused_event_write),
        .event_offset(unused_event_offset)
    );
endmodule
