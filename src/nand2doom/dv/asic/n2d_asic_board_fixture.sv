// DV-only board-shaped harness: supplies clocks outside the actual ASIC core.
// Expose the external SDRAM driver's side of the resolved board data bus.
module n2d_asic_board_fixture (
    input logic CLOCK_50, UART_RX, PS2_CLK, PS2_DAT,
    input logic [0:0] KEY,
    output logic UART_TX,
    output logic [7:0] VGA_R, VGA_G, VGA_B,
    output logic VGA_HS, VGA_VS, VGA_CLK, VGA_BLANK_N, VGA_SYNC_N,
    output logic [17:0] LEDR,
    output logic [8:0] LEDG,
    output logic [6:0] HEX0, HEX1, HEX2, HEX3, HEX4, HEX5, HEX6, HEX7,
    output logic [12:0] DRAM_ADDR,
    output logic [1:0] DRAM_BA,
    output logic DRAM_CAS_N, DRAM_CKE, DRAM_CLK, DRAM_CS_N,
    output logic [3:0] DRAM_DQM,
    output logic DRAM_RAS_N, DRAM_WE_N,
    output logic [15:0] dram_data_o,
    input logic [15:0] dram_data_i,
    input logic dram_drive_i,
    input logic scan_tck_i, scan_tdi_i, scan_capture_i, scan_shift_i,
    input logic scan_update_i, scan_update_ir_i,
    input logic [1:0] scan_ir_i,
    output logic scan_tdo_o
);
    logic clk_25, locked, initialized, halted, reset_active;
    logic [3:0] red, green, blue;
    logic [1:0] dqm;
    logic dq_oe;
    n2d_de2_115_clock u_clock (.reference_clk_i(CLOCK_50),
        .reset_i(!KEY[0]), .clk_25_o(clk_25), .locked_o(locked));
    n2d_asic_soc u_core (
        .clk_i(clk_25), .reset_ni(KEY[0]), .clock_ready_i(locked),
        .uart_rx_i(UART_RX), .uart_tx_o(UART_TX),
        .ps2_clk_i(PS2_CLK), .ps2_data_i(PS2_DAT),
        .scan_tck_i, .scan_tdi_i, .scan_capture_i, .scan_shift_i,
        .scan_update_i, .scan_update_ir_i, .scan_ir_i, .scan_tdo_o,
        .vga_red_o(red), .vga_green_o(green), .vga_blue_o(blue),
        .vga_hsync_o(VGA_HS), .vga_vsync_o(VGA_VS), .vga_clk_o(VGA_CLK),
        .sdram_address_o(DRAM_ADDR), .sdram_bank_o(DRAM_BA),
        .sdram_dqm_o(dqm), .sdram_cke_o(DRAM_CKE), .sdram_cs_n_o(DRAM_CS_N),
        .sdram_ras_n_o(DRAM_RAS_N), .sdram_cas_n_o(DRAM_CAS_N),
        .sdram_we_n_o(DRAM_WE_N), .sdram_clk_o(DRAM_CLK),
        .sdram_dq_i(dram_data_i), .sdram_dq_o(dram_data_o), .sdram_dq_oe_o(dq_oe),
        .initialized_o(initialized), .halt_ack_o(halted), .reset_active_o(reset_active));
    assign VGA_R = {red, red};
    assign VGA_G = {green, green};
    assign VGA_B = {blue, blue};
    assign VGA_BLANK_N = 1'b1;
    assign VGA_SYNC_N = 1'b0;
    assign DRAM_DQM = {2'b11, dqm};
    assign LEDR = {14'b0, reset_active, halted, initialized, locked};
    assign LEDG = '0;
    assign HEX0 = '1;
    assign HEX1 = '1;
    assign HEX2 = '1;
    assign HEX3 = '1;
    assign HEX4 = '1;
    assign HEX5 = '1;
    assign HEX6 = '1;
    assign HEX7 = '1;
    // The BFM must never drive against the controller's split output-enable.
    always @(posedge clk_25) begin
        if (dram_drive_i && dq_oe) $fatal(1, "ASIC SDRAM DQ contention");
    end
endmodule
