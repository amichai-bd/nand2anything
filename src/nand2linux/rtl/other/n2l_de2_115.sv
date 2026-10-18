// nand2linux board top for the Terasic DE2-115 (EP4CE115F29C7,
// wiki/src/nand2linux/fpga/DE2-115.md)
//----------------------------------------------------------
// The only nand2linux board top (wiki/project/architecture.md): the SoC,
// console PHY, boot-DMA path, JTAG keyboard endpoint and status logic.
// 1. Clock: the 50 MHz CLOCK_50 into a Cyclone IV E PLL (n2l_de2_115_pll)
//    supplies CPU/MC25, controller100, device100/-3ns, pixel25 and
//    pixel DAC25/180deg clocks. KEY[0] is reset; software time units
//    remain12.5MHz through CLK_SCALE below.
// 2. SDRAM: both IS42S16320D parts form the x32 bus, all four byte lanes,
//    CL2/BL4, unchanged64MiB map: bank25:24/row23:12/A12=0/column11:2.
//    The controller-side4:1 crossing keeps MC and boot ownership at25MHz.
// 3. Console UART on JP5 GPIO[0] (RX, from the host cable's TXD) and
//    GPIO[1] (TX, to the cable's RXD), 3.3 V.
// 4. PS/2: the on-board PS/2 connector feeds n2l_soc's receive-only window.
// 5. VGA: the ADV7123 DAC takes 8-bit channels; each 4-bit SoC channel is
//    replicated ({c, c}) so full scale stays full scale. VGA_BLANK_N is held
//    high (the SoC already drives black outside the active area) and
//    VGA_SYNC_N low (no sync on green).
// 6. LEDs: LEDR[9:0] carry the status bits (fpga/DE2-115.md); the remaining
//    LEDs and the 7-segment digits are off.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_de2_115 #(
    // Boot ROM image name forwarded to the SoC's cached boot ROM. The default
    // is the builder-generated hex read from the project directory; the
    // Quartus staging step overrides it with the staged vendor image name.
    parameter BOOT_ROM_HEX_NAME = "n2l_boot_rom.hex",
    parameter bit BOOT_DMA_ENABLE = 1'b0,
    // Per-side cache geometry (log2 sets, log2 ways; n2l_cache_pkg
    // "Geometry"): I 512 sets x 8 ways x 16 B = 64 KiB, physically indexed;
    // D 256 sets x 4 ways x 16 B = 16 KiB
    parameter int ICACHE_SET_ADRS_WIDTH = 9,
    parameter int ICACHE_WAY_WIDTH      = 3,
    parameter int DCACHE_SET_ADRS_WIDTH = 8,
    parameter int DCACHE_WAY_WIDTH      = 2
)(
    input  logic        CLOCK_50,
    input  logic [1:0]  KEY,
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
    inout  tri   [31:0] DRAM_DQ,
    output logic [3:0]  DRAM_DQM,
    output logic        DRAM_RAS_N,
    output logic        DRAM_WE_N
);
    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

    // The one board clock value: the PLL divides 50 MHz by 2 for it
    // (n2l_de2_115_pll) and the SDRAM refresh scheduling and the PS/2 timeout
    // scale to it. CLK_SCALE (the clock over the 12.5 MHz timebase unit) keeps
    // every software- and host-visible rate: the 16550 prescale (each
    // divisor keeps its baud, 2 Mbaud stays exact at 12.5 clocks per bit),
    // the CLINT's 12.5 MHz mtime timebase (the device tree is unchanged) and
    // the boot-DMA wall-clock limits
    localparam int SOC_CLK_HZ = 25_000_000;
    localparam int CLK_SCALE  = SOC_CLK_HZ / 12_500_000;
    localparam bit UART_EXACT_2M_DIVISOR6 = 1'b1;
    // Quarter-clocks per exact 2 Mbaud bit: 50 = 12.5 clocks (12, 13, 12, 13)
    localparam int UART_EXACT_2M_QUARTERS = SOC_CLK_HZ / 500_000;
    // Controller-domain cycles: independent of every software-visible rate.
    localparam int REFRESH_DEADLINE_CYCLES = n2l_sdram_pkg::SDRAM_FAST_REFRESH_DEADLINE;
    localparam int REFRESH_INTERVAL_CYCLES = n2l_sdram_pkg::SDRAM_FAST_REFRESH_INTERVAL;
    localparam int READ_CAPTURE_CYCLES = n2l_sdram_pkg::SDRAM_FAST_READ_CAPTURE;

    logic        clk;
    logic        clk_mem;
    logic        clk_sdram;
    logic        clk_vga;
    logic        clk_vga_dac;
    logic [3:0]  vga_r4;
    logic [3:0]  vga_g4;
    logic [3:0]  vga_b4;
    logic        pll_locked;
    logic        rst_ref;
    logic        rst;
    // Warm reset: the SoC's functional reset (cold or warm) for the
    // console PHY; the supervisor levels have no board consumer yet
    logic        unused_rst_func;
    logic        warm_busy_unused;
    logic        warm_failed_unused;
    logic        platform_ready_unused;
    logic        dram_clk_unused;
    logic loader_rx_valid, loader_tx_ready, loader_isolated, uart_link_reset;
    logic [7:0] loader_rx_byte;
    logic [15:0] loader_rx_errors, boot_phy_rx_errors;
    logic        console_tx_valid;
    logic [7:0]  console_tx_byte;
    logic        console_rx_valid;
    logic [7:0]  console_rx_byte;
    logic [19:0] console_bit_clks;
    logic        uart_irq;
    logic        uart_tx_unused;
    logic        debug_halt_ack;
    logic        host_mem_req_ready;
    n2l_pkg::t_host_mem_resp host_mem_resp;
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
    logic        boot_link_ready, boot_handoff_fault;
    logic        boot_engine_fault;
    n2l_pkg::t_retire retire_Q104H;
    logic        retire_valid_Q104H;
    logic        sdram_initialized;
    logic        phy_tx_busy;
    logic        unused_phy_tx_ready;
    logic        unused_phy_tx_drained;
    logic        phy_rx_busy;
    logic [15:0] phy_rx_frame_errors;
    logic [23:0] heartbeat_Q1H;
    logic [20:0] retire_count_Q1H;
    logic        left_boot_rom_Q1H;
    logic [21:0] rx_stretch_Q1H;
    logic [21:0] tx_stretch_Q1H;

    //----------------------------------------------------------
    // Clocks and reset
    //----------------------------------------------------------

    // The PLL is reset by the raw button through the reference-domain
    // synchroniser; the SoC reset waits for lock and two SoC clock edges
    n2l_reset_sync u_n2l_reset_sync_ref (
        .clk         (CLOCK_50),
        .async_reset (!KEY[0]),
        .rst         (rst_ref)
    );

    n2l_de2_115_pll u_n2l_de2_115_pll (
        .ref_clk_50MHz (CLOCK_50),
        .areset        (rst_ref),
        .clk_soc       (clk),
        .clk_mem       (clk_mem),
        .clk_sdram     (clk_sdram),
        .clk_vga       (clk_vga),
        .clk_vga_dac   (clk_vga_dac),
        .locked        (pll_locked)
    );

    n2l_reset_sync u_n2l_reset_sync_soc (
        .clk         (clk),
        .async_reset (!KEY[0] || !pll_locked),
        .rst         (rst)
    );

    // The device clock is the phase-shifted PLL output, not the controller's ~clk
    assign DRAM_CLK = clk_sdram;

    //----------------------------------------------------------
    // The SoC
    //----------------------------------------------------------

    logic jtag_tck, jtag_tdi, jtag_tdo, jtag_capture, jtag_shift, jtag_update, jtag_update_ir;
    logic [1:0] jtag_ir;
    n2a_jtag_virtual u_jtag_virtual (
        .tck_o(jtag_tck), .tdi_o(jtag_tdi), .tdo_i(jtag_tdo), .ir_o(jtag_ir),
        .capture_o(jtag_capture), .shift_o(jtag_shift), .update_o(jtag_update),
        .update_ir_o(jtag_update_ir));

    n2l_soc #(
        .UART_MEM_ENABLE(1'b1),
        .SDRAM_FAST                 (1'b1),
        .UART16550_SIM_FAST_TX      (1'b0),
        .UART16550_DIVISOR_PRESCALE (CLK_SCALE),
        .UART_EXACT_2M_DIVISOR6     (UART_EXACT_2M_DIVISOR6),
        .UART_EXACT_2M_QUARTERS     (UART_EXACT_2M_QUARTERS),
        .CLINT_MTIME_DIVIDE         (CLK_SCALE),
        .BOOT_DMA_ENABLE            (BOOT_DMA_ENABLE),
        .ICACHE_SET_ADRS_WIDTH      (ICACHE_SET_ADRS_WIDTH),
        .ICACHE_WAY_WIDTH           (ICACHE_WAY_WIDTH),
        .DCACHE_SET_ADRS_WIDTH      (DCACHE_SET_ADRS_WIDTH),
        .DCACHE_WAY_WIDTH           (DCACHE_WAY_WIDTH),
        .BOOT_ROM_ENABLE            (1'b1),
        .BOOT_ROM_HEX_NAME          (BOOT_ROM_HEX_NAME),
        .SDRAM_REFRESH_INTERVAL_CYCLES (REFRESH_INTERVAL_CYCLES),
        .SDRAM_REFRESH_DEADLINE_CYCLES (REFRESH_DEADLINE_CYCLES),
        .SDRAM_READ_CAPTURE_CYCLES     (READ_CAPTURE_CYCLES),
        // The PS/2 receiver's timeout domain is this SoC clock:
        // 25 MHz, 5000 clocks for 200 us
        .SOC_CLK_HZ                 (SOC_CLK_HZ)
    ) u_n2l_soc (
        .clk                (clk),
        .clk_mem(clk_mem), .clk_sdram(clk_sdram),
        .rst                (rst),
        .debug_halt_req     (1'b0),
        .debug_pc_rst       (1'b0),
        .debug_halt_ack     (debug_halt_ack),
        .uart_rx            (1'b1),
        .uart_tx            (uart_tx_unused),
        .ext_irq_sources    ('0),
        .console_tx_valid   (console_tx_valid),
        .console_tx_byte    (console_tx_byte),
        .console_rx_valid   (BOOT_DMA_ENABLE && !boot_cpu_run ? boot_phy_rx_valid : console_rx_valid),
        .console_rx_byte    (BOOT_DMA_ENABLE && !boot_cpu_run ? boot_phy_rx_byte : console_rx_byte),
        .console_rx_frame_errors(BOOT_DMA_ENABLE && !boot_cpu_run ? boot_phy_rx_errors : phy_rx_frame_errors),
        .console_tx_ready(BOOT_DMA_ENABLE && !boot_cpu_run ? boot_phy_tx_ready : unused_phy_tx_ready),
        .console_tx_drained(BOOT_DMA_ENABLE && !boot_cpu_run ? boot_tx_drained : unused_phy_tx_drained),
        .console_rx_idle(BOOT_DMA_ENABLE && !boot_cpu_run ? !boot_rx_busy : !phy_rx_busy),
        .loader_tx_valid(boot_phy_tx_valid), .loader_tx_byte(boot_phy_tx_byte),
        .loader_tx_ready(loader_tx_ready), .loader_rx_valid(loader_rx_valid),
        .loader_rx_byte(loader_rx_byte), .loader_rx_errors(loader_rx_errors),
        .loader_isolated(loader_isolated), .uart_link_reset(uart_link_reset),
        .uart_irq           (uart_irq),
        .console_bit_clks   (console_bit_clks),
        .host_mem_req       ('0),
        .host_mem_req_ready (host_mem_req_ready),
        .host_mem_resp      (host_mem_resp),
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
        .retire_Q105H       (retire_Q104H),
        .retire_valid_Q105H (retire_valid_Q104H),
        .vga_pix_clk        (clk_vga),
        .vga_hsync          (VGA_HS),
        .vga_vsync          (VGA_VS),
        .vga_r              (vga_r4),
        .vga_g              (vga_g4),
        .vga_b              (vga_b4),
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
        .DRAM_DQ            (DRAM_DQ), .DRAM_DQ_i('0), .DRAM_DQ_o(unused_split_dq_output), .DRAM_DQ_oe(unused_split_dq_enable),
        .DRAM_DQM           (DRAM_DQM),
        .DRAM_RAS_N         (DRAM_RAS_N),
        .DRAM_WE_N          (DRAM_WE_N),
        .sdram_initialized  (sdram_initialized),
        .rst_func           (unused_rst_func),
        .warm_busy          (warm_busy_unused),
        .warm_failed        (warm_failed_unused),
        .platform_ready     (platform_ready_unused)
    );

    //----------------------------------------------------------
    // Console UART on the GPIO header (reset with the SoC's functional reset
    // so a warm reset restarts the shifter and FIFO with the 16550)
    //----------------------------------------------------------

    n2l_uart_phy #(.EXACT_2M_DIVISOR6 (UART_EXACT_2M_DIVISOR6),
                   .EXACT_2M_QUARTERS (UART_EXACT_2M_QUARTERS)) u_n2l_uart_phy (
        .clk             (clk),
        .rst             (uart_link_reset || (BOOT_DMA_ENABLE && !boot_cpu_run)),
        .bit_clks        (console_bit_clks),
        .tx_valid        (console_tx_valid && (!BOOT_DMA_ENABLE || boot_cpu_run)),
        .tx_byte         (console_tx_byte),
        .tx_ready        (unused_phy_tx_ready),
        .tx_drained      (unused_phy_tx_drained),
        .rx_valid        (console_rx_valid),
        .rx_byte         (console_rx_byte),
        .rx              (UART_RX),
        .tx              (cpu_uart_tx),
        .tx_busy         (phy_tx_busy),
        .rx_busy         (phy_rx_busy),
        .rx_frame_errors (phy_rx_frame_errors)
    );

    generate
        if (BOOT_DMA_ENABLE) begin : gen_boot_dma_board
            logic [31:0] unused_boot_writes, unused_boot_reads, unused_boot_waits;
            logic unused_boot_phy_tx_busy;
            n2l_boot_dma_board #(.CLK_SCALE(CLK_SCALE)) u_n2l_boot_dma_board (
                .clk(clk), .rst(uart_link_reset || loader_isolated || (!boot_link_ready && !boot_cpu_run)),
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
                .fault(boot_engine_fault),
                .line_writes(unused_boot_writes),
                .line_reads(unused_boot_reads),
                .wait_cycles(unused_boot_waits)
            );
            n2l_boot_uart_handoff #(.EXACT_2M_QUARTERS(UART_EXACT_2M_QUARTERS)) u_boot_uart_handoff (
                .clk(clk), .rst(uart_link_reset || boot_cpu_run || loader_isolated),
                .rx_valid(loader_rx_valid), .rx_byte(loader_rx_byte),
                .rx_errors(boot_rx_errors), .rx_idle(!boot_rx_busy),
                .tx_ready(loader_tx_ready), .tx_drained(boot_tx_drained),
                .engine_tx_valid(boot_tx_valid), .engine_tx_byte(boot_tx_byte),
                .engine_tx_ready(boot_tx_ready),
                .engine_rx_valid(boot_rx_valid),
                .phy_bit_clks(boot_phy_bit_clks),
                .phy_tx_valid(boot_phy_tx_valid),
                .phy_tx_byte(boot_phy_tx_byte),
                .high_rate(boot_link_ready), .fault(boot_handoff_fault)
            );
            assign boot_rx_byte = loader_rx_byte;
            assign boot_rx_errors = loader_rx_errors;
            n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1),
                           .EXACT_2M_QUARTERS(UART_EXACT_2M_QUARTERS)) u_boot_uart_phy (
                .clk(clk), .rst(uart_link_reset || boot_cpu_run),
                .bit_clks(boot_phy_bit_clks),
                .tx_valid(console_tx_valid && !boot_cpu_run), .tx_byte(console_tx_byte),
                .tx_ready(boot_phy_tx_ready), .tx_drained(boot_tx_drained),
                .rx_valid(boot_phy_rx_valid), .rx_byte(boot_phy_rx_byte),
                .rx(UART_RX), .tx(boot_uart_tx),
                .tx_busy(unused_boot_phy_tx_busy),
                .rx_busy(boot_rx_busy),
                .rx_frame_errors(boot_phy_rx_errors)
            );
            assign UART_TX = boot_cpu_run ? cpu_uart_tx : boot_uart_tx;
        end else begin : gen_legacy_uart
            assign boot_dma_req_valid = 1'b0;
            assign boot_dma_req_write = 1'b0;
            assign boot_dma_req_address = '0;
            assign boot_dma_req_data = '0;
            assign boot_dma_req_mask = '0;
            assign boot_dma_verified_release = 1'b0;
            assign boot_record_valid = 1'b0;
            assign boot_record_generation = '0;
            assign boot_record_entry = '0;
            assign boot_record_dtb = '0;
            assign boot_uart_tx = 1'b1;
            assign boot_tx_valid = 1'b0;
            assign boot_tx_byte = '0;
            assign boot_rx_valid = 1'b0;
            assign boot_rx_byte = '0;
            assign boot_rx_busy = 1'b0;
            assign boot_rx_errors = '0;
            assign boot_phy_rx_errors = '0;
            assign boot_tx_ready = 1'b0;
            assign boot_tx_drained = 1'b1;
            assign boot_phy_rx_valid = 1'b0;
            assign boot_phy_rx_byte = '0;
            assign boot_phy_tx_valid = 1'b0;
            assign boot_phy_tx_byte = '0;
            assign boot_phy_tx_ready = 1'b0;
            assign boot_phy_bit_clks = 20'(25 * CLK_SCALE);
            assign boot_link_ready = 1'b0;
            assign boot_handoff_fault = 1'b0;
            assign boot_engine_fault = 1'b0;
            assign UART_TX = cpu_uart_tx;
        end
    endgenerate

    //----------------------------------------------------------
    // Display pins
    //----------------------------------------------------------

    // The ADV7123 latches RGB on the rising VGA_CLK edge; the 180-degree
    // pixel clock puts that edge mid-way through each pixel. HS/VS bypass
    // the DAC and go straight to the connector.
    assign VGA_R       = {vga_r4, vga_r4};
    assign VGA_G       = {vga_g4, vga_g4};
    assign VGA_B       = {vga_b4, vga_b4};
    assign VGA_CLK     = clk_vga_dac;
    assign VGA_BLANK_N = 1'b1;
    assign VGA_SYNC_N  = 1'b0;

    //----------------------------------------------------------
    // Status LEDs
    //----------------------------------------------------------

    // Free-running heartbeat (bit 23 toggles about 1.5 times a second at
    // 25 MHz) and a retire-driven counter (the core is executing)
    logic [23:0] heartbeat_Q1H_next;
    assign heartbeat_Q1H_next = heartbeat_Q1H + 24'd1;
    `N2A_DFF_RST(heartbeat_Q1H, heartbeat_Q1H_next, clk, rst)
    logic [20:0] retire_count_Q1H_next;
    assign retire_count_Q1H_next = retire_count_Q1H + 21'(retire_valid_Q104H);
    `N2A_DFF_RST(retire_count_Q1H, retire_count_Q1H_next, clk, rst)
    // Sticky: a retire outside the boot ROM window (the loader jumped)
    logic left_boot_rom_Q1H_next;
    assign left_boot_rom_Q1H_next = left_boot_rom_Q1H ||
             (retire_valid_Q104H &&
              (retire_Q104H.pc >= n2l_pkg::N2L_BOOTROM_BASE_ADDR + n2l_pkg::N2L_BOOTROM_SIZE_BYTES));
    `N2A_DFF_RST(left_boot_rom_Q1H, left_boot_rom_Q1H_next, clk, rst)
    // UART activity stretched to a visible flash
    logic [21:0] rx_stretch_Q1H_next;
    assign rx_stretch_Q1H_next = phy_rx_busy ? '1 : (rx_stretch_Q1H - 22'(rx_stretch_Q1H != '0));
    `N2A_DFF_RST(rx_stretch_Q1H, rx_stretch_Q1H_next, clk, rst)
    logic [21:0] tx_stretch_Q1H_next;
    assign tx_stretch_Q1H_next = phy_tx_busy ? '1 : (tx_stretch_Q1H - 22'(tx_stretch_Q1H != '0));
    `N2A_DFF_RST(tx_stretch_Q1H, tx_stretch_Q1H_next, clk, rst)

    assign LEDR[0] = heartbeat_Q1H[23];
    assign LEDR[1] = pll_locked;
    assign LEDR[2] = sdram_initialized;
    assign LEDR[3] = rx_stretch_Q1H != '0;
    assign LEDR[4] = tx_stretch_Q1H != '0;
    assign LEDR[5] = retire_count_Q1H[20];
    assign LEDR[6] = left_boot_rom_Q1H;
    assign LEDR[7] = phy_rx_frame_errors != '0 ||
                     (BOOT_DMA_ENABLE && (boot_rx_errors != '0 ||
                         boot_handoff_fault || boot_engine_fault || boot_dma_fault));
    assign LEDR[8] = uart_irq;
    assign LEDR[9] = !KEY[1];
    assign LEDR[17:10] = '0;
    assign LEDG = '0;
    // Active-low segments: all dark
    assign HEX0 = '1;
    assign HEX1 = '1;
    assign HEX2 = '1;
    assign HEX3 = '1;
    assign HEX4 = '1;
    assign HEX5 = '1;
    assign HEX6 = '1;
    assign HEX7 = '1;

    // Supervisor levels without a board consumer (no LED is part of the
    // acceptance); witnessed explicitly
    logic unused_warm_levels;
    assign unused_warm_levels = ^{warm_busy_unused, warm_failed_unused, platform_ready_unused};

endmodule
