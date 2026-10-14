// nand2linux ASIC top (wiki/src/nand2linux/platform/HAS.md "ASIC top and
// clocking")
//----------------------------------------------------------
// The integrated SoC for open-PDK physical design: n2l_de2_115 with the
// Cyclone IV PLL replaced by chip clock inputs, the board LED/HEX/BLANK/SYNC
// pins dropped and the Virtual JTAG hub replaced by scan ports. Everything
// else is the board top unchanged: n2l_soc with the DE2-115 parameters, the
// console PHY, the boot-DMA board path, the boot UART handoff and the JTAG
// keyboard endpoint.
// 1. Clocks. clk_mem (100 MHz) comes from a pad. clk_cpu (25 MHz) is clk_mem
//    divided by four with both edges on clk_mem rising edges, the c0/c1
//    relationship of n2l_de2_115_pll (25 MHz/0 vs 100 MHz/0) that the
//    synchronous 4:1 SDRAM crossing depends on. clk_pix (25 MHz) comes from
//    a separate pad and is asynchronous to both; the DAC clock is ~clk_pix
//    (the board's 180-degree c4). DRAM_CLK is the forwarded ~clk_mem: the
//    device edge falls 5 ns after each controller launch, inside the cycle,
//    replacing the board's -3 ns c2 (device edge +7 ns).
// 2. Reset: rst_n is the board's KEY[0] (active low, asynchronous); the SoC
//    reset asserts asynchronously and releases on the second clk_cpu edge.
//    There is no PLL lock to wait for.
// 3. JTAG: the nine Virtual JTAG scan signals of n2a_jtag_virtual are chip
//    ports, so the keyboard endpoint logic is kept exactly.
// 4. VGA: the SoC's RGB444 lanes leave unreplicated; HS/VS as on the board.
// 5. DRAM_DQ stays the SoC's resolved bus (the tristate is inside
//    n2l_sdram_ctrl); a pad ring binds it to a bidirectional pad.
//----------------------------------------------------------
// Clock divider. The count advances on clk_mem; level_q is the clk_cpu
// level of the current clk_mem cycle (two cycles high, two low) and
// next_level_q, registered on the falling clk_mem edge, the level of the
// coming cycle. clk_cpu selects next_level_q while clk_mem is high and
// level_q while it is low, so each clk_cpu edge is the clk_mem rising edge
// itself through one multiplexer: no register stage delays it (a register
// output clock would launch clk_cpu after clk_mem data in simulation and
// lag it in silicon). Each select change meets equal inputs except the
// intended edge: at a rising clk_mem edge level_q changes to the selected
// next_level_q, and at a falling edge next_level_q changes after the
// select has left it. The count is free running and every start value is
// legal: any start phase keeps the rising-edge alignment, and the crossing
// finds its phase after reset (n2l_sdram_crossing mem_last).
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_asic_top #(
    // Boot ROM image name forwarded to the SoC's boot ROM, as on the board top
    parameter BOOT_ROM_HEX_NAME = "n2l_boot_rom.hex",
    // DE2-115 cache geometry (n2l_cache_pkg "Geometry")
    parameter int ICACHE_SET_ADRS_WIDTH = 9,
    parameter int ICACHE_WAY_WIDTH      = 3,
    parameter int DCACHE_SET_ADRS_WIDTH = 8,
    parameter int DCACHE_WAY_WIDTH      = 2
)(
    // Clock and reset pads
    input  logic        clk_mem,
    input  logic        clk_pix,
    input  logic        rst_n,

    // Console and boot UART (shared pins through the boot handoff) and PS/2
    input  logic        UART_RX,
    output logic        UART_TX,
    input  logic        PS2_CLK,
    input  logic        PS2_DAT,

    // VGA: RGB444, syncs and the DAC clock
    output logic [3:0]  VGA_R,
    output logic [3:0]  VGA_G,
    output logic [3:0]  VGA_B,
    output logic        VGA_HS,
    output logic        VGA_VS,
    output logic        VGA_CLK,

    // SDR SDRAM (x32)
    output logic [12:0] DRAM_ADDR,
    output logic [1:0]  DRAM_BA,
    output logic        DRAM_CAS_N,
    output logic        DRAM_CKE,
    output logic        DRAM_CLK,
    output logic        DRAM_CS_N,
    inout  tri   [31:0] DRAM_DQ,
    output logic [3:0]  DRAM_DQM,
    output logic        DRAM_RAS_N,
    output logic        DRAM_WE_N,

    // JTAG keyboard endpoint scan ports (the n2a_jtag_virtual signal set)
    input  logic        jtag_tck,
    input  logic        jtag_tdi,
    output logic        jtag_tdo,
    input  logic [1:0]  jtag_ir,
    input  logic        jtag_capture,
    input  logic        jtag_shift,
    input  logic        jtag_update,
    input  logic        jtag_update_ir
);

    // The board top's clock facts (n2l_de2_115): one 25 MHz SoC clock value
    // and the rates that scale from it
    localparam int SOC_CLK_HZ = 25_000_000;
    localparam int CLK_SCALE  = SOC_CLK_HZ / 12_500_000;
    localparam bit UART_EXACT_2M_DIVISOR6 = 1'b1;
    localparam int UART_EXACT_2M_QUARTERS = SOC_CLK_HZ / 500_000;
    localparam int REFRESH_DEADLINE_CYCLES = n2l_sdram_pkg::SDRAM_FAST_REFRESH_DEADLINE;
    localparam int REFRESH_INTERVAL_CYCLES = n2l_sdram_pkg::SDRAM_FAST_REFRESH_INTERVAL;
    localparam int READ_CAPTURE_CYCLES = n2l_sdram_pkg::SDRAM_FAST_READ_CAPTURE;

    logic        clk_cpu;
    logic        clk_mem_n;
    logic        clk_sdram;
    logic        rst;
    logic        rst_func;
    logic        warm_busy_unused;
    logic        warm_failed_unused;
    logic        platform_ready_unused;
    logic        dram_clk_unused;
    logic        console_tx_valid;
    logic [7:0]  console_tx_byte;
    logic        console_rx_valid;
    logic [7:0]  console_rx_byte;
    logic [19:0] console_bit_clks;
    logic        uart_irq_unused;
    logic        uart_tx_unused;
    logic        debug_halt_ack_unused;
    logic        host_mem_req_ready_unused;
    n2l_pkg::t_host_mem_resp host_mem_resp_unused;
    logic        boot_dma_req_valid, boot_dma_req_write, boot_dma_req_ready;
    logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] boot_dma_req_address;
    logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] boot_dma_req_data, boot_dma_resp_data;
    logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0] boot_dma_req_mask;
    logic        boot_dma_resp_valid, boot_dma_verified_release;
    logic        boot_dma_drained, boot_dma_fault, boot_cpu_run, boot_dma_sdram_idle;
    logic        boot_record_valid;
    logic [31:0] boot_record_generation, boot_record_entry, boot_record_dtb;
    logic        boot_uart_tx, cpu_uart_tx;
    logic        boot_tx_valid, boot_tx_ready, boot_tx_drained;
    logic [7:0]  boot_tx_byte, boot_rx_byte;
    logic        boot_rx_valid, boot_rx_busy;
    logic [15:0] boot_rx_errors;
    logic        boot_phy_rx_valid, boot_phy_tx_valid, boot_phy_tx_ready;
    logic [7:0]  boot_phy_rx_byte, boot_phy_tx_byte;
    logic [19:0] boot_phy_bit_clks;
    logic        boot_link_ready;
    logic        boot_handoff_fault_unused;
    logic        boot_engine_fault_unused;
    n2l_pkg::t_retire retire_unused;
    logic        retire_valid_unused;
    logic        sdram_initialized;
    logic        phy_tx_busy_unused;
    logic        phy_tx_ready_unused;
    logic        phy_tx_drained_unused;
    logic        phy_rx_busy_unused;
    logic [15:0] phy_rx_frame_errors;

    //----------------------------------------------------------
    // Clocks and reset
    //----------------------------------------------------------

    logic [1:0] div_count_q;
    logic [1:0] div_count_next;
    logic       level_q;
    logic       next_level_q;
    assign div_count_next = div_count_q + 2'd1;
    `N2A_DFF(div_count_q, div_count_next, clk_mem)
    assign level_q = !div_count_q[1];
    assign clk_mem_n = !clk_mem;
    `N2A_DFF(next_level_q, !div_count_next[1], clk_mem_n)
    assign clk_cpu = clk_mem ? next_level_q : level_q;

    // Forwarded device clock: the device edge 5 ns after each launch
    assign clk_sdram = clk_mem_n;
    assign DRAM_CLK  = clk_sdram;

    n2l_reset_sync u_n2l_reset_sync_soc (
        .clk         (clk_cpu),
        .async_reset (!rst_n),
        .rst         (rst)
    );

    //----------------------------------------------------------
    // The SoC (parameters and connections as n2l_de2_115, BOOT_DMA_ENABLE=1)
    //----------------------------------------------------------

    n2l_soc #(
        .SDRAM_FAST                 (1'b1),
        .UART16550_SIM_FAST_TX      (1'b0),
        .UART16550_DIVISOR_PRESCALE (CLK_SCALE),
        .UART_EXACT_2M_DIVISOR6     (UART_EXACT_2M_DIVISOR6),
        .UART_EXACT_2M_QUARTERS     (UART_EXACT_2M_QUARTERS),
        .CLINT_MTIME_DIVIDE         (CLK_SCALE),
        .BOOT_DMA_ENABLE            (1'b1),
        .ICACHE_SET_ADRS_WIDTH      (ICACHE_SET_ADRS_WIDTH),
        .ICACHE_WAY_WIDTH           (ICACHE_WAY_WIDTH),
        .DCACHE_SET_ADRS_WIDTH      (DCACHE_SET_ADRS_WIDTH),
        .DCACHE_WAY_WIDTH           (DCACHE_WAY_WIDTH),
        .BOOT_ROM_ENABLE            (1'b1),
        .BOOT_ROM_HEX_NAME          (BOOT_ROM_HEX_NAME),
        .SDRAM_REFRESH_INTERVAL_CYCLES (REFRESH_INTERVAL_CYCLES),
        .SDRAM_REFRESH_DEADLINE_CYCLES (REFRESH_DEADLINE_CYCLES),
        .SDRAM_READ_CAPTURE_CYCLES     (READ_CAPTURE_CYCLES),
        .SOC_CLK_HZ                 (SOC_CLK_HZ)
    ) u_n2l_soc (
        .clk                (clk_cpu),
        .clk_mem(clk_mem), .clk_sdram(clk_sdram),
        .rst                (rst),
        .debug_halt_req     (1'b0),
        .debug_pc_rst       (1'b0),
        .debug_halt_ack     (debug_halt_ack_unused),
        .uart_rx            (1'b1),
        .uart_tx            (uart_tx_unused),
        .ext_irq_sources    ('0),
        .console_tx_valid   (console_tx_valid),
        .console_tx_byte    (console_tx_byte),
        .console_rx_valid   (console_rx_valid),
        .console_rx_byte    (console_rx_byte),
        .console_rx_frame_errors(phy_rx_frame_errors),
        .uart_irq           (uart_irq_unused),
        .console_bit_clks   (console_bit_clks),
        .host_mem_req       ('0),
        .host_mem_req_ready (host_mem_req_ready_unused),
        .host_mem_resp      (host_mem_resp_unused),
        .boot_dma_req_valid (boot_dma_req_valid),
        .boot_dma_req_write (boot_dma_req_write),
        .boot_dma_req_address(boot_dma_req_address),
        .boot_dma_req_data  (boot_dma_req_data),
        .boot_dma_req_mask  (boot_dma_req_mask),
        .boot_dma_req_ready (boot_dma_req_ready),
        .boot_dma_resp_valid(boot_dma_resp_valid),
        .boot_dma_resp_data (boot_dma_resp_data),
        .boot_dma_verified_release(boot_dma_verified_release),
        .boot_dma_drained   (boot_dma_drained),
        .boot_dma_fault     (boot_dma_fault),
        .boot_cpu_run       (boot_cpu_run),
        .boot_dma_sdram_idle(boot_dma_sdram_idle),
        .boot_record_valid (boot_record_valid),
        .boot_record_generation(boot_record_generation),
        .boot_record_entry (boot_record_entry),
        .boot_record_dtb   (boot_record_dtb),
        .retire_Q105H       (retire_unused),
        .retire_valid_Q105H (retire_valid_unused),
        .vga_pix_clk        (clk_pix),
        .vga_hsync          (VGA_HS),
        .vga_vsync          (VGA_VS),
        .vga_r              (VGA_R),
        .vga_g              (VGA_G),
        .vga_b              (VGA_B),
        .jtag_tck(jtag_tck), .jtag_tdi(jtag_tdi), .jtag_tdo(jtag_tdo), .jtag_ir(jtag_ir),
        .jtag_capture(jtag_capture), .jtag_shift(jtag_shift), .jtag_update(jtag_update),
        .jtag_update_ir(jtag_update_ir),
        .ps2_clk            (PS2_CLK),
        .ps2_data           (PS2_DAT),
        .DRAM_ADDR          (DRAM_ADDR),
        .DRAM_BA            (DRAM_BA),
        .DRAM_CAS_N         (DRAM_CAS_N),
        .DRAM_CKE           (DRAM_CKE),
        .DRAM_CLK           (dram_clk_unused),
        .DRAM_CS_N          (DRAM_CS_N),
        .DRAM_DQ            (DRAM_DQ),
        .DRAM_DQM           (DRAM_DQM),
        .DRAM_RAS_N         (DRAM_RAS_N),
        .DRAM_WE_N          (DRAM_WE_N),
        .sdram_initialized  (sdram_initialized),
        .rst_func           (rst_func),
        .warm_busy          (warm_busy_unused),
        .warm_failed        (warm_failed_unused),
        .platform_ready     (platform_ready_unused)
    );

    //----------------------------------------------------------
    // Console UART PHY (functional reset, as on the board)
    //----------------------------------------------------------

    n2l_uart_phy #(.EXACT_2M_DIVISOR6 (UART_EXACT_2M_DIVISOR6),
                   .EXACT_2M_QUARTERS (UART_EXACT_2M_QUARTERS)) u_n2l_uart_phy (
        .clk             (clk_cpu),
        .rst             (rst_func),
        .bit_clks        (console_bit_clks),
        .tx_valid        (console_tx_valid),
        .tx_byte         (console_tx_byte),
        .tx_ready        (phy_tx_ready_unused),
        .tx_drained      (phy_tx_drained_unused),
        .rx_valid        (console_rx_valid),
        .rx_byte         (console_rx_byte),
        .rx              (UART_RX),
        .tx              (cpu_uart_tx),
        .tx_busy         (phy_tx_busy_unused),
        .rx_busy         (phy_rx_busy_unused),
        .rx_frame_errors (phy_rx_frame_errors)
    );

    //----------------------------------------------------------
    // Boot DMA board path and boot UART handoff (n2l_de2_115
    // gen_boot_dma_board)
    //----------------------------------------------------------

    logic [31:0] boot_writes_unused, boot_reads_unused, boot_waits_unused;
    logic boot_phy_tx_busy_unused;
    n2l_boot_dma_board #(.CLK_SCALE(CLK_SCALE)) u_n2l_boot_dma_board (
        .clk(clk_cpu), .rst(rst || (!boot_link_ready && !boot_cpu_run)),
        .rx_valid(boot_rx_valid), .rx_byte(boot_rx_byte),
        .rx_errors(boot_rx_errors), .rx_idle(!boot_rx_busy),
        .tx_valid(boot_tx_valid), .tx_byte(boot_tx_byte),
        .tx_ready(boot_tx_ready), .tx_drained(boot_tx_drained),
        .sdram_idle(boot_dma_sdram_idle),
        .sdram_initialized(sdram_initialized),
        .dma_drained(boot_dma_drained), .mux_fault(boot_dma_fault),
        .dma_req_valid(boot_dma_req_valid),
        .dma_req_write(boot_dma_req_write),
        .dma_req_address(boot_dma_req_address),
        .dma_req_data(boot_dma_req_data),
        .dma_req_mask(boot_dma_req_mask),
        .dma_req_ready(boot_dma_req_ready),
        .dma_resp_valid(boot_dma_resp_valid),
        .dma_resp_data(boot_dma_resp_data),
        .verified_release(boot_dma_verified_release),
        .record_valid(boot_record_valid),
        .record_generation(boot_record_generation),
        .record_entry(boot_record_entry),
        .record_dtb(boot_record_dtb),
        .fault(boot_engine_fault_unused),
        .line_writes(boot_writes_unused),
        .line_reads(boot_reads_unused),
        .wait_cycles(boot_waits_unused)
    );
    n2l_boot_uart_handoff #(.EXACT_2M_QUARTERS(UART_EXACT_2M_QUARTERS)) u_boot_uart_handoff (
        .clk(clk_cpu), .rst(rst || boot_cpu_run),
        .rx_valid(boot_phy_rx_valid), .rx_byte(boot_phy_rx_byte),
        .rx_errors(boot_rx_errors), .rx_idle(!boot_rx_busy),
        .tx_ready(boot_phy_tx_ready), .tx_drained(boot_tx_drained),
        .engine_tx_valid(boot_tx_valid), .engine_tx_byte(boot_tx_byte),
        .engine_tx_ready(boot_tx_ready),
        .engine_rx_valid(boot_rx_valid),
        .phy_bit_clks(boot_phy_bit_clks),
        .phy_tx_valid(boot_phy_tx_valid),
        .phy_tx_byte(boot_phy_tx_byte),
        .high_rate(boot_link_ready), .fault(boot_handoff_fault_unused)
    );
    assign boot_rx_byte = boot_phy_rx_byte;
    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1),
                   .EXACT_2M_QUARTERS(UART_EXACT_2M_QUARTERS)) u_boot_uart_phy (
        .clk(clk_cpu), .rst(rst || boot_cpu_run),
        .bit_clks(boot_phy_bit_clks),
        .tx_valid(boot_phy_tx_valid), .tx_byte(boot_phy_tx_byte),
        .tx_ready(boot_phy_tx_ready), .tx_drained(boot_tx_drained),
        .rx_valid(boot_phy_rx_valid), .rx_byte(boot_phy_rx_byte),
        .rx(UART_RX), .tx(boot_uart_tx),
        .tx_busy(boot_phy_tx_busy_unused),
        .rx_busy(boot_rx_busy),
        .rx_frame_errors(boot_rx_errors)
    );
    assign UART_TX = boot_cpu_run ? cpu_uart_tx : boot_uart_tx;

    assign VGA_CLK = !clk_pix;

    // Board status and supervisor levels without a chip pin (the board top
    // drives LEDs from some of them); witnessed explicitly
    logic unused_status;
    assign unused_status = ^{warm_busy_unused, warm_failed_unused, platform_ready_unused,
                             dram_clk_unused, uart_irq_unused, uart_tx_unused,
                             debug_halt_ack_unused, host_mem_req_ready_unused,
                             host_mem_resp_unused, boot_handoff_fault_unused,
                             boot_engine_fault_unused, retire_unused, retire_valid_unused,
                             phy_tx_busy_unused, phy_tx_ready_unused,
                             phy_tx_drained_unused, phy_rx_busy_unused,
                             boot_writes_unused, boot_reads_unused, boot_waits_unused,
                             boot_phy_tx_busy_unused};

endmodule
