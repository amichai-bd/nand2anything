// Full ASIC core observation fixture. The ROM is deliberately a structural fixture,
// never a product image; the boot CPU stays held throughout this smoke.
module n2l_asic_core_fixture (
    input  logic        clk,           // 25 MHz CPU/MC/peripherals
    input  logic        clk_mem,       // 100 MHz, aligned 4:1 with clk
    input  logic        clk_sdram,     // 100 MHz, nominal -3 ns from clk_mem
    input  logic        clk_vga,       // 25 MHz, aligned with clk
    input  logic        clk_vga_dac,   // 25 MHz, +20 ns from clk_vga
    input  logic        clocks_valid,
    input  logic        async_reset,
    input  logic        status_key,
    input  logic        jtag_tck, jtag_tdi,
    output logic        jtag_tdo,
    input  logic [1:0]  jtag_ir,
    input  logic        jtag_capture, jtag_shift, jtag_update, jtag_update_ir,
    output logic [17:0] LEDR,
    output logic [8:0]  LEDG,
    output logic [6:0]  HEX0,
    output logic [6:0]  HEX1,
    output logic [6:0]  HEX2,
    output logic [6:0]  HEX3,
    output logic [6:0]  HEX4,
    output logic [6:0]  HEX5,
    output logic [6:0]  HEX6,
    output logic [6:0]  HEX7,

    // Console UART on JP5 GPIO[0]/GPIO[1] and the on-board PS/2 connector
    // (receive-only inputs)
    input  logic        UART_RX,
    output logic        UART_TX,
    input  logic        PS2_CLK,
    input  logic        PS2_DAT,

    // ADV7123 VGA DAC (driven by n2l_soc's text console)
    output logic [7:0]  VGA_R,
    output logic [7:0]  VGA_G,
    output logic [7:0]  VGA_B,
    output logic        VGA_HS,
    output logic        VGA_VS,
    output logic        VGA_CLK,
    output logic        VGA_BLANK_N,
    output logic        VGA_SYNC_N,

    // SDR SDRAM
    output logic [12:0] DRAM_ADDR,
    output logic [1:0]  DRAM_BA,
    output logic        DRAM_CAS_N,
    output logic        DRAM_CKE,
    output logic        DRAM_CLK,
    output logic        DRAM_CS_N,
    input  logic [31:0] DRAM_DQ_i,
    output logic [31:0] DRAM_DQ_o,
    output logic        DRAM_DQ_oe,
    output logic [3:0]  DRAM_DQM,
    output logic        DRAM_RAS_N,
    output logic        DRAM_WE_N,
    output logic boot_high_rate, boot_cpu_released, boot_error
);
    n2l_asic_core #(.BOOT_ROM_HEX_NAME("n2l_boot_rom_fixture.hex")) u_core (
        .clk(clk),
        .clk_mem(clk_mem),
        .clk_sdram(clk_sdram),
        .clk_vga(clk_vga),
        .clk_vga_dac(clk_vga_dac),
        .clocks_valid(clocks_valid),
        .async_reset(async_reset),
        .status_key(status_key),
        .jtag_tck(jtag_tck),
        .jtag_tdi(jtag_tdi),
        .jtag_tdo(jtag_tdo),
        .jtag_ir(jtag_ir),
        .jtag_capture(jtag_capture),
        .jtag_shift(jtag_shift),
        .jtag_update(jtag_update),
        .jtag_update_ir(jtag_update_ir),
        .LEDR(LEDR),
        .LEDG(LEDG),
        .HEX0(HEX0),
        .HEX1(HEX1),
        .HEX2(HEX2),
        .HEX3(HEX3),
        .HEX4(HEX4),
        .HEX5(HEX5),
        .HEX6(HEX6),
        .HEX7(HEX7),
        .UART_RX(UART_RX),
        .UART_TX(UART_TX),
        .PS2_CLK(PS2_CLK),
        .PS2_DAT(PS2_DAT),
        .VGA_R(VGA_R),
        .VGA_G(VGA_G),
        .VGA_B(VGA_B),
        .VGA_HS(VGA_HS),
        .VGA_VS(VGA_VS),
        .VGA_CLK(VGA_CLK),
        .VGA_BLANK_N(VGA_BLANK_N),
        .VGA_SYNC_N(VGA_SYNC_N),
        .DRAM_ADDR(DRAM_ADDR),
        .DRAM_BA(DRAM_BA),
        .DRAM_CAS_N(DRAM_CAS_N),
        .DRAM_CKE(DRAM_CKE),
        .DRAM_CLK(DRAM_CLK),
        .DRAM_CS_N(DRAM_CS_N),
        .DRAM_DQ_i(DRAM_DQ_i),
        .DRAM_DQ_o(DRAM_DQ_o),
        .DRAM_DQ_oe(DRAM_DQ_oe),
        .DRAM_DQM(DRAM_DQM),
        .DRAM_RAS_N(DRAM_RAS_N),
        .DRAM_WE_N(DRAM_WE_N)
    );
    assign boot_high_rate = u_core.boot_link_ready;
    assign boot_cpu_released = u_core.boot_cpu_run;
    assign boot_error = u_core.boot_handoff_fault || u_core.boot_engine_fault || u_core.boot_dma_fault;
endmodule
