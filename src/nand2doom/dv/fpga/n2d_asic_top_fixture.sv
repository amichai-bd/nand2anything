// Lockstep equivalence of n2d_asic_top against the n2d_de2_115 board fixture
// (platform/DV.md "ASIC top"). Both tops see the same pins: the board fixture
// is the stimulus/observation surface the DE2-115 board test already drives,
// and the ASIC top runs beside it on the board's 25 MHz clock (~DRAM_CLK),
// with reset released when KEY[0] and the PLL lock (LEDR[0]) both are high,
// exactly the board's reset-synchronizer input. Its DQ pad sees the external
// SDRAM driver or, when the model does not drive, its own output.
//
// On every falling CLOCK_50 edge (mid-way through each 25 MHz phase, never
// at a 25 MHz edge, so neither top is mid-update) each ASIC output is compared with the board pin it
// replaces (RGB against the replicated 8-bit channels, DQM against
// DRAM_DQM[1:0], DQ output enable and data against the board's controller
// side) and the reset/init/halt status and JTAG TDO against the board's
// internal nets. The scan ports stay idle, as the board's portable TAP does.
module n2d_asic_top_fixture (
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
    output logic [31:0] compare_count_o,
    output logic [31:0] mismatch_count_o,
    output logic [31:0] first_mismatch_o
);
    n2d_de2_115_fixture u_board_fixture (.*);

    logic asic_clk, asic_reset_n, asic_uart_tx, asic_jtag_tdo;
    logic [3:0] asic_vga_r, asic_vga_g, asic_vga_b;
    logic asic_vga_hs, asic_vga_vs, asic_vga_clk, asic_dram_clk, asic_dram_cke, asic_dram_cs_n;
    logic asic_dram_ras_n, asic_dram_cas_n, asic_dram_we_n, asic_dram_dq_oe;
    logic [1:0] asic_dram_ba, asic_dram_dqm;
    logic [12:0] asic_dram_addr;
    logic [15:0] asic_dram_dq_out, asic_dram_dq_in;

    assign asic_clk = ~DRAM_CLK;
    assign asic_reset_n = KEY[0] && LEDR[0];
    assign asic_dram_dq_in = dram_drive_i ? dram_data_i : (asic_dram_dq_oe ? asic_dram_dq_out : 16'h0000);

    n2d_asic_top u_asic (
        .clk_25_i(asic_clk), .reset_n_i(asic_reset_n),
        .uart_rx_i(UART_RX), .uart_tx_o(asic_uart_tx),
        .ps2_clk_i(PS2_CLK), .ps2_data_i(PS2_DAT),
        .jtag_tck_i(1'b0), .jtag_tdi_i(1'b0), .jtag_capture_i(1'b0),
        .jtag_shift_i(1'b0), .jtag_update_i(1'b0), .jtag_update_ir_i(1'b0),
        .jtag_ir_i(2'b00), .jtag_tdo_o(asic_jtag_tdo),
        .vga_r_o(asic_vga_r), .vga_g_o(asic_vga_g), .vga_b_o(asic_vga_b),
        .vga_hs_o(asic_vga_hs), .vga_vs_o(asic_vga_vs), .vga_clk_o(asic_vga_clk),
        .dram_clk_o(asic_dram_clk), .dram_cke_o(asic_dram_cke), .dram_cs_n_o(asic_dram_cs_n),
        .dram_ras_n_o(asic_dram_ras_n), .dram_cas_n_o(asic_dram_cas_n),
        .dram_we_n_o(asic_dram_we_n), .dram_ba_o(asic_dram_ba), .dram_addr_o(asic_dram_addr),
        .dram_dqm_o(asic_dram_dqm), .dram_dq_o(asic_dram_dq_out),
        .dram_dq_oe_o(asic_dram_dq_oe), .dram_dq_i(asic_dram_dq_in));

    // One bit per compared group; first_mismatch_o keeps the first nonzero
    // vector so a failure names the diverging interface.
    logic [15:0] mismatch;
    assign mismatch = {
        u_board_fixture.u_board.u_system.jtag_tdo_o != asic_jtag_tdo,
        u_board_fixture.u_board.u_system.halt_ack_o != u_asic.u_system.halt_ack_o,
        u_board_fixture.u_board.system_reset != u_asic.system_reset,
        u_board_fixture.u_board.init_done != u_asic.init_done,
        u_board_fixture.u_board.dq_oe != asic_dram_dq_oe,
        asic_dram_dq_oe && (u_board_fixture.u_board.dq_out != asic_dram_dq_out),
        DRAM_DQM != {2'b11, asic_dram_dqm},
        {DRAM_RAS_N, DRAM_CAS_N, DRAM_WE_N} != {asic_dram_ras_n, asic_dram_cas_n, asic_dram_we_n},
        {DRAM_CKE, DRAM_CS_N} != {asic_dram_cke, asic_dram_cs_n},
        {DRAM_BA, DRAM_ADDR} != {asic_dram_ba, asic_dram_addr},
        DRAM_CLK != asic_dram_clk,
        VGA_CLK != asic_vga_clk,
        {VGA_HS, VGA_VS} != {asic_vga_hs, asic_vga_vs},
        {VGA_R, VGA_G, VGA_B} != {asic_vga_r, asic_vga_r, asic_vga_g, asic_vga_g, asic_vga_b, asic_vga_b},
        UART_TX != asic_uart_tx,
        1'b0
    };

    initial begin
        compare_count_o = '0;
        mismatch_count_o = '0;
        first_mismatch_o = '0;
    end
    always @(negedge CLOCK_50) begin
        compare_count_o <= compare_count_o + 32'd1;
        if (mismatch != '0) begin
            mismatch_count_o <= mismatch_count_o + 32'd1;
            if (mismatch_count_o == '0) first_mismatch_o <= {16'd0, mismatch};
        end
    end
endmodule
