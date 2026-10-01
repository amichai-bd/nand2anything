module n2p_dma_bandwidth_fixture (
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
    n2p_dma_fixture #(.BIT_CLOCKS(6), .SLOT_COUNT(32),
                      .BOARD_PHASE(1'b1)) u_fixture (.*);
endmodule
