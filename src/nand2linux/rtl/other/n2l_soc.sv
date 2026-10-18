// Canonical nand2linux SoC: RV32IMA/Sv32, I/D caches and SDRAM only.
// The board and DV fixtures share the same CPU/memory/peripheral composition.
// ROM overlay and the 16550 console/byte PHY remain separate from the external
// host/image/debug interface. There is no flat-memory or packet-host selector.
// VGA uses its explicit pixel clock; board timing parameters stay in the top.
// The receive-only PS/2 keyboard window (input/HAS.md): n2l_ps2 over
// the common n2a_ps2_rx at SOC_CLK_HZ, one validated bus request per legal
// core access, PLIC source 2, host port ERROR for the window.
// Warm reset (wiki/src/nand2linux/reset/): n2l_warm_reset on its
// N2L_N2L_WARM_RESET window drives the split reset tree: rst_func = rst ||
// rst_warm resets the core, caches, boot ROM, bus, devices and memory
// controller; the SDRAM command engine keeps the cold reset and parks/REINITs
// on the atomic commit. The engine<->MC path is quarantined by the epoch mask
// from the commit until readiness; rst_func is exported for the board PHY.

`include "src/common/rtl/macros.vh"

module n2l_soc #(
    parameter bit UART_MEM_ENABLE = 1'b0,
    // Reset vector: canonical RAM/boot-ROM overlay base.
    parameter logic [n2l_pkg::RV_ADDR_W-1:0] RESET_PC = n2l_pkg::N2L_RESET_PC,
    // CLINT mtime source; the DV harness selects the retire-indexed source for
    // Spike compare runs, everything else keeps the clock-driven default
    parameter int  CLINT_MTIME_SOURCE = n2l_pkg::CLINT_MTIME_SOURCE_CLOCK,
    // SoC clocks per clock-driven mtime tick: the SoC clock over the
    // 12.5 MHz timebase unit (1 in simulation, 2 on the 25 MHz DE2-115)
    parameter int  CLINT_MTIME_DIVIDE = 1,
    // 16550 console TX: immediate drain (default) or the programmed baud
    parameter bit  UART16550_SIM_FAST_TX = 1'b1,
    // Static cache-retention control for the existing bypass contract; no
    // runtime plusarg or alternate memory backend is selected by this control.
    parameter bit  CACHES_ENABLE = 1'b1,
    // Per-side cache geometry (n2l_cache_pkg "Geometry"): log2 sets and log2
    // ways of each cache. The defaults are the product geometry: I 512 sets x
    // 8 ways x 16 B = 64 KiB (physically indexed, no page rule), D 256 sets x
    // 4 ways x 16 B = 16 KiB (one way within the 4 KiB page, so its set count
    // is at most 256). A set width of 6 (64 sets) is the small
    // eviction-pressure profile of either side
    parameter int  ICACHE_SET_ADRS_WIDTH = n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int  ICACHE_WAY_WIDTH      = n2l_cache_pkg::ICACHE_WAY_WIDTH,
    parameter int  DCACHE_SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int  DCACHE_WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH,
    // 16550 clocks per bit per divisor unit (MAS_uart16550.md): 16 in
    // simulation; on the board the SoC clock over the 12.5 MHz timebase
    // unit (2 on the 25 MHz DE2-115), so every divisor keeps its baud
    parameter int  UART16550_DIVISOR_PRESCALE = 16,
    // Board-only exact 2 Mbaud for divisor 6: EXACT_2M_QUARTERS quarter-clocks
    // per bit (25 = 6.25 clocks at 12.5 MHz, 50 = 12.5 clocks at 25 MHz)
    parameter bit  UART_EXACT_2M_DIVISOR6 = 1'b0,
    parameter int  UART_EXACT_2M_QUARTERS = 25,
    // Boot ROM overlay uses only the explicitly staged fixed image.
    parameter bit  BOOT_ROM_ENABLE = 1'b0,
    // When selected, a cold-reset DMA owner loads SDRAM before CPU release.
    // The board keeps this off until the UART DMA and integrity gate exist.
    parameter bit  BOOT_DMA_ENABLE = 1'b0,
    // Untyped boot image name forwarded to the cached boot ROM's common ROM;
    // the board top passes the staged vendor image name through it
    parameter      BOOT_ROM_HEX_NAME = "n2l_boot_rom.hex",
    parameter bit SDRAM_FAST = 1'b0,
    // Backward-compatible padless SDRAM data boundary.
    parameter bit SDRAM_DQ_SPLIT = 1'b0,
    // SDRAM refresh scheduling in controller clocks (the package's 25 MHz profile by
    // default; the board scales them to its clock)
    parameter int  SDRAM_REFRESH_INTERVAL_CYCLES = SDRAM_FAST ? n2l_sdram_pkg::SDRAM_FAST_REFRESH_INTERVAL : n2l_sdram_pkg::SDRAM_REFRESH_INTERVAL,
    parameter int  SDRAM_REFRESH_DEADLINE_CYCLES = SDRAM_FAST ? n2l_sdram_pkg::SDRAM_FAST_REFRESH_DEADLINE : n2l_sdram_pkg::SDRAM_REFRESH_DEADLINE,
    // The SDRAM read-capture beat (the package's CL - 1, the same for the
    // simulation model and the real part)
    parameter int  SDRAM_READ_CAPTURE_CYCLES     = SDRAM_FAST ? n2l_sdram_pkg::SDRAM_FAST_READ_CAPTURE : n2l_sdram_pkg::SDRAM_READ_CAPTURE,
    // VGA text console scan-out (MAS_vga.md): 0 keeps the window's
    // registers and RAMs and ties the display lanes off (no pixel-domain
    // logic); the default drives the 640x480 raster from vga_pix_clk
    parameter bit  VGA_ENABLE = 1'b1,
    // The frequency of `clk`, the domain the PS/2 receiver times its 200 us
    // frame timeout in (wiki/src/common/ps2/HAS.md): the repository's 25 MHz
    // default in simulation (5000 clocks); each board passes its own clock
    // (DE2-115 25 MHz, 5000 clocks). Never the pixel or
    // SDRAM clock.
    parameter int  SOC_CLK_HZ = 25_000_000
)
(
    input  logic                     clk,
    input  logic                     rst,
    input  logic                     clk_mem, clk_sdram,

    input  logic                     debug_halt_req,
    input  logic                     debug_pc_rst,
    output logic                     debug_halt_ack,

    input  logic                     uart_rx,
    output logic                     uart_tx,

    // Level-sensitive PLIC sources from outside the SoC (the DV harness); bit 0
    // is source 0 ("no interrupt") and is ignored, bit 1 is the 16550 UART's
    // slot and is driven by uart_irq inside the SoC (the external bit is masked)
    input  logic [n2l_pkg::PLIC_SOURCE_COUNT:0] ext_irq_sources,

    // 16550 console (MAS_uart16550.md): a byte leaving the transmitter, a byte
    // arriving at the receiver, and the level interrupt (also PLIC source 1)
    output logic                     console_tx_valid,
    output logic [7:0]               console_tx_byte,
    input  logic                     console_tx_ready, console_tx_drained, console_rx_idle,
    input  logic                     loader_tx_valid,
    input  logic [7:0]               loader_tx_byte,
    output logic                     loader_tx_ready, loader_rx_valid,
    output logic [7:0]               loader_rx_byte,
    output logic [15:0]              loader_rx_errors,
    output logic                     loader_isolated, uart_link_reset,
    input  logic                     console_rx_valid,
    input  logic [7:0]               console_rx_byte,
    input  logic [15:0]              console_rx_frame_errors,
    output logic                     uart_irq,
    // Clocks per bit of the console's programmed divisor, for the board's
    // bit-serial PHY (n2l_uart_phy)
    output logic [19:0]              console_bit_clks,

    // VGA text console (MAS_vga.md): the 25 MHz pixel clock and the
    // 4-bit-per-channel DAC lanes (the DE2-115 top widens them to the ADV7123) with active-low syncs; the reset is synchronized inside
    input  logic                     vga_pix_clk,
    output logic                     vga_hsync,
    output logic                     vga_vsync,
    output logic [3:0]               vga_r,
    output logic [3:0]               vga_g,
    output logic [3:0]               vga_b,

    // PS/2 keyboard pins (input/HAS.md): asynchronous, idle high,
    // synchronised inside n2a_ps2_rx; receive-only (never driven)
    input  logic                     ps2_clk,
    input  logic                     ps2_data,

    // Vendor-neutral Virtual JTAG scan boundary; reset follows the FIFO epoch.
    input logic jtag_tck, jtag_capture, jtag_shift, jtag_update, jtag_update_ir, jtag_tdi,
    input logic [1:0] jtag_ir,
    output logic jtag_tdo,

    // External host/image-load port (testbench); no packet-host arbitration.
    input  n2l_pkg::t_host_mem_req    host_mem_req,
    output logic                     host_mem_req_ready,
    output n2l_pkg::t_host_mem_resp   host_mem_resp,

    // Boot-only 16-byte SDRAM line requester. The future image gate owns
    // verified_release; this SoC only enforces drained, one-way handoff.
    input  logic                                      boot_dma_req_valid,
    input  logic                                      boot_dma_req_write,
    input  logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    boot_dma_req_address,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    boot_dma_req_data,
    input  logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    boot_dma_req_mask,
    output logic                                      boot_dma_req_ready,
    output logic                                      boot_dma_resp_valid,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    boot_dma_resp_data,
    input  logic                                      boot_dma_verified_release,
    output logic                                      boot_dma_drained,
    output logic                                      boot_dma_fault,
    output logic                                      boot_cpu_run,
    output logic                                      boot_dma_sdram_idle,
    input  logic                                      boot_record_valid,
    input  logic [31:0]                               boot_record_generation,
    input  logic [31:0]                               boot_record_entry,
    input  logic [31:0]                               boot_record_dtb,

    output n2l_pkg::t_retire          retire_Q105H,
    output logic                     retire_valid_Q105H,

    // SDR SDRAM pins (platform/MAS.md "SDRAM command sequencer"; Terasic DRAM_* names):
    // the harness attaches n2l_sdram_model, the board the IS42S16320D
    output logic [12:0]              DRAM_ADDR,
    output logic [1:0]               DRAM_BA,
    output logic                     DRAM_CAS_N,
    output logic                     DRAM_CKE,
    output logic                     DRAM_CLK,
    output logic                     DRAM_CS_N,
    inout  tri   [31:0]              DRAM_DQ,
    input  logic [31:0]              DRAM_DQ_i,
    output logic [31:0]              DRAM_DQ_o,
    output logic                     DRAM_DQ_oe,
    output logic [3:0]                 DRAM_DQM,
    output logic                     DRAM_RAS_N,

    output logic                     DRAM_WE_N,
    // The SDRAM controller finished its power-up sequence (board status LED)
    output logic                     sdram_initialized,

    // Warm reset: the functional reset level every SoC-clock consumer
    // outside this module takes (the board's console PHY), the supervisor's
    // busy/fault levels, and readiness (tag sweeps done, engine ready)
    output logic                     rst_func,
    output logic                     warm_busy,
    output logic                     warm_failed,
    output logic                     platform_ready
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    `N2A_ASSERT_PARAM(n2l_uart_mem_baud_mode, !UART_MEM_ENABLE || !UART16550_SIM_FAST_TX,
        "common endpoint sharing requires the backpressured 16550 baud-mode FIFO")

    logic rst_func_i;
    logic bench_hold, bench_halt, bench_clean, bench_cache_reset, bench_held;
    logic bench_quiesce, bench_reset, bench_block, bench_record, bench_run;
    logic bench_port_busy, bench_hold_failed, bench_epoch_failed, bench_tx_block;
    logic bench_mem_drained, crossing_drained, bench_preboot, cpu_reset, cache_reset;
    logic boot_dma_cpu_run, legacy_cpu_ready, legacy_cpu_response;
    logic [127:0] legacy_cpu_data;
    logic owner_valid, owner_write, owner_ready, owner_response;
    logic [25:0] owner_address;
    logic [127:0] owner_data, owner_line;
    logic [15:0] owner_mask;
    logic bench_ram_valid, bench_ram_write, bench_ram_ready, bench_ram_response;
    logic [25:0] bench_ram_address;
    logic [127:0] bench_ram_data;
    logic [15:0] bench_ram_mask;
    logic mux_tx_valid, mux_rx_valid, mux_tx_ready, mux_idle, mux_con_ready;
    logic [7:0] mux_tx_byte, mux_rx_byte;
    logic pixel_reset;
    (* ASYNC_REG = "TRUE" *) logic pixel_ack_meta, pixel_ack;
    n2l_pkg::t_host_mem_req bench_screen_req;
    logic bench_screen_ready;
    n2l_pkg::t_host_mem_resp bench_screen_rsp;
    logic host_ready_internal;
    n2l_pkg::t_host_mem_resp host_rsp_internal;
    logic screen_owner_q, screen_owner_d, host_pending_q, host_pending_d;
    logic memory_quiesce, memory_pending;
    assign memory_quiesce = warm_mem_quiesce || bench_quiesce;
    assign memory_pending = warm_commit_pending || bench_quiesce;
    assign uart_link_reset = rst || warm_rst;
    `N2A_DFF_RST(pixel_ack_meta, pixel_reset, clk, rst)
    `N2A_DFF_RST(pixel_ack, pixel_ack_meta, clk, rst)
    assign bench_preboot = UART_MEM_ENABLE && BOOT_DMA_ENABLE && !boot_dma_cpu_run && bench_hold;
    assign boot_cpu_run = boot_dma_cpu_run || bench_run;
    assign loader_isolated = bench_preboot || bench_record;
    assign cpu_reset = rst_func_i || (BOOT_DMA_ENABLE && !boot_cpu_run);
    assign cache_reset = rst_func_i || bench_cache_reset;
    assign bench_mem_drained = mc_drained && crossing_drained && !bus_host_inflight &&
        !rom_fetch_pending && !rom_fill_pending && mc_fetch_pending == '0 &&
        mc_fill_pending == '0 && !engine_req_valid && !sdram_resp_valid;

    logic [n2l_pkg::RV_INSN_W-1:0] imem_instruction_Q101H;
    logic [n2l_pkg::RV_ADDR_W-1:0] imem_word_addr_Q100H;
    logic                         imem_rd_en_Q100H;
    logic                         imem_lookup_Q100H;
    logic                         imem_ready_Q101H;
    logic                         imem_access_fault_Q101H;
    logic                         dmem_lookup_Q102H;
    logic                         dmem_lookup_write_Q102H;
    logic                         dmem_lookup_pte_Q102H;
    logic                         dmem_lookup_atomic_Q102H;
    logic                         dmem_ready_Q102H;
    logic                         dmem_busy_Q102H;
    logic                         mem_hold_Q105H;
    logic                         dmem_pte_retry_Q105H;
    n2l_pkg::t_mem_line_wr         ram_wr_line_req;
    logic                         host_ram_rd_done;
    logic                         fence_i_Q102H;
    // fence.i cleans the D-cache before the I-cache sweep (platform/MAS.md)
    logic                         dclean_busy;
    // Back-to-back admission (#304): a Q103H device access behind an
    // unresolved older RAM access raises no device request and replays
    logic                         dcache_older_unresolved_Q104H;
    logic                         dmem_device_wait_Q103H;
    logic                         icache_fetch_quiet;
    logic                         caches_enable;
    logic                         ram_resp_same_cycle;
    logic                         ram_wr_ready;
    n2l_cache_pkg::t_cache_wr_free ram_wr_free;
    `N2A_ASSERT_PARAM(g_soc_wr_free_width, $bits(n2l_cache_pkg::t_cache_wr_free) == n2l_sdram_pkg::MC_WB_CNT_W,
        "n2l_soc: the D-cache's wr_free width must equal the MC write-buffer count width")
    // The SDRAM stack's side of the channels
    logic                         sdram_rst;
    n2l_pkg::t_mem_line_req        sdram_fetch_line_req;
    n2l_pkg::t_mem_line_resp       sdram_fetch_line_resp;
    logic                         sdram_fetch_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] sdram_fetch_late_line;
    n2l_pkg::t_mem_line_req        sdram_data_line_req;
    n2l_pkg::t_mem_line_resp       sdram_data_line_resp;
    logic                         sdram_data_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] sdram_data_late_line;
    n2l_pkg::t_mem_line_req        sdram_fill_line_req;
    n2l_pkg::t_mem_line_resp       sdram_fill_line_resp;
    logic                         sdram_fill_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] sdram_fill_late_line;
    n2l_pkg::t_mem_word_req        sdram_wr_req_Q103H;
    n2l_pkg::t_mem_line_wr         sdram_wr_line_req;
    logic                         sdram_resp_same_cycle;
    logic                         sdram_wr_ready;
    logic                         sdram_writes_pending;
    logic                                      sdram_req_valid;
    logic                                      sdram_req_write;
    logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    sdram_req_address;
    logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    sdram_req_data;
    logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    sdram_req_mask;
    logic                                      sdram_req_ready;
    logic                                      sdram_resp_valid;
    logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    sdram_resp_data;
    logic                                      engine_req_valid;
    logic                                      engine_req_write;
    logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    engine_req_address;
    logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    engine_req_data;
    logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    engine_req_mask;
    logic                                      engine_req_ready;
    logic                                      cpu_sdram_resp_valid;
    logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    cpu_sdram_resp_data;
    logic                                      sdram_idle;
    assign boot_dma_sdram_idle = sdram_idle;
    logic [31:0]                               sdram_refresh_count;
    // The caches' channels, the memory-facing copies (boot ROM lines masked
    // off), and the boot ROM's answers
    n2l_pkg::t_mem_line_req        mem_fetch_line_req;
    n2l_pkg::t_mem_line_req        mem_data_line_req;
    n2l_pkg::t_mem_line_req        mem_fill_line_req;
    n2l_pkg::t_mem_line_resp       mem_fetch_line_resp;
    n2l_pkg::t_mem_line_resp       mem_data_line_resp;
    n2l_pkg::t_mem_line_resp       mem_fill_line_resp;
    logic                         mem_fetch_late;
    logic                         mem_data_late;
    logic                         mem_fill_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] mem_fetch_late_line;
    logic [n2l_pkg::CACHE_LINE_W-1:0] mem_data_late_line;
    logic [n2l_pkg::CACHE_LINE_W-1:0] mem_fill_late_line;
    logic                         rom_fetch_hit;
    logic                         rom_data_hit;
    logic                         rom_fill_hit;
    logic                         rom_fetch_late;
    logic                         rom_data_late;
    logic                         rom_fill_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] rom_fetch_late_line;
    logic [n2l_pkg::CACHE_LINE_W-1:0] rom_data_late_line;
    logic [n2l_pkg::CACHE_LINE_W-1:0] rom_fill_late_line;
    logic [15:0]                  console_divisor;
    n2l_pkg::t_mem_line_req        fetch_line_req;
    logic [n2l_pkg::RV_ADDR_W-1:0] fetch_byte_addr_Q100H;
    n2l_pkg::t_mem_line_resp       fetch_line_resp;
    logic                         fetch_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] fetch_late_line;
    n2l_pkg::t_mem_line_req        data_line_req;
    n2l_pkg::t_mem_line_resp       data_line_resp;
    logic                         data_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] data_late_line;
    n2l_pkg::t_mem_line_req        fill_line_req;
    n2l_pkg::t_mem_line_resp       fill_line_resp;
    logic                         fill_late;
    logic [n2l_pkg::CACHE_LINE_W-1:0] fill_late_line;
    n2l_pkg::t_mem_word_req        ram_wr_req_Q103H;
    logic                         icache_any_valid;
    logic                         dcache_any_valid;
    logic [n2l_pkg::RV_ADDR_W-1:0] dmem_addr_Q102H;
    // The address and write flag of the platform data check (n2l_cpu)
    logic [n2l_pkg::RV_ADDR_W-1:0] dmem_check_addr_Q102H;
    logic                         dmem_check_write_Q102H;
    logic                         dmem_access_fault_Q102H;
    // The walker's PTE address and its platform check (n2l_bus)
    logic [n2l_pkg::RV_ADDR_W-1:0] dmem_pte_check_addr_Q102H;
    logic                         dmem_pte_access_fault_Q102H;
    n2l_pkg::t_core2mem_req        core2dmem_req_Q103H;
    assign dmem_device_wait_Q103H = core2dmem_req_valid_Q103H && dcache_older_unresolved_Q104H &&
                                    !n2l_pkg::bus_addr_is_ram(core2dmem_req_Q103H.address);
    logic                         core2dmem_req_valid_Q103H;
    logic                         core2dmem_ready_Q103H;
    n2l_pkg::t_core2mem_resp       mem_resp_Q105H;

    n2l_pkg::t_mem_word_req        ram_req_Q103H;
    logic [3:0]                  ram_read_byte_en_Q103H;
    n2l_pkg::t_mem_word_req        host_ram_req;
    logic [n2l_pkg::RV_XLEN-1:0]   ram_rd_word_Q105H;
    logic [n2l_pkg::RV_XLEN-1:0]   host_ram_rd_word;
    n2l_pkg::t_mem_word_req        clint_req_Q103H;
    n2l_pkg::t_mem_word_req        host_clint_req;
    logic [n2l_pkg::RV_XLEN-1:0]   clint_rd_word_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0]   host_clint_rd_word;
    n2l_pkg::t_mem_word_req        plic_req_Q103H;
    n2l_pkg::t_mem_word_req        host_plic_req;
    logic [n2l_pkg::RV_XLEN-1:0]   plic_rd_word_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0]   host_plic_rd_word;
    n2l_pkg::t_mem_word_req        uart_req_Q103H;
    n2l_pkg::t_mem_word_req        host_uart_req;
    logic [n2l_pkg::RV_XLEN-1:0]   uart_rd_word_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0]   host_uart_rd_word;
    n2l_pkg::t_mem_word_req        vga_req_Q103H;
    n2l_pkg::t_mem_word_req        host_vga_req;
    logic [n2l_pkg::RV_XLEN-1:0]   vga_rd_word_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0]   host_vga_rd_word;
    // Shared host window and mailbox
    n2l_pkg::t_mem_word_req        hostwin_req_Q103H, mailbox_req_Q103H, host_hostwin_req, host_mailbox_req;
    logic [n2l_pkg::RV_XLEN-1:0]   hostwin_rd_word_Q104H, mailbox_rd_word_Q104H, host_hostwin_rd_word, host_mailbox_rd_word;
    logic                         mailbox_irq;
    n2l_pkg::t_ps2_req             ps2_req_Q103H;
    logic [n2l_pkg::RV_XLEN-1:0]   ps2_rd_word_Q104H;
    logic                         ps2_rd_error_Q104H;
    logic                         ps2_request_ready;
    logic                         ps2_response_valid;
    logic                         ps2_irq;
    logic                         dmem_word_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0]   dmem_wr_data_check_Q102H;
    logic                         dmem_atomic_Q102H;
    logic [n2l_pkg::PLIC_SOURCE_COUNT:0]    plic_sources;
    logic [n2l_pkg::PLIC_CONTEXT_COUNT-1:0] plic_ctx_eip;
    n2l_pkg::t_irq_lines           irq_lines;

    n2l_pkg::t_host_mem_req        selected_host_mem_req;
    // UART host bridge: the 16550's bytes go through the mux, the bridge
    // borrows the host port when it has a request (the external host port is
    // idle in every board and DV use while the bridge works)
    n2l_pkg::t_host_mem_req        hb_host_req;
    logic                         uart_tx_valid, uart_rx_valid;
    logic [7:0]                   uart_tx_byte, uart_rx_byte;
    logic                         hb_pkt_rx_valid, hb_pkt_rx_flush_unused;
    logic bulk_rx_valid, bulk_rx_abort, bulk_rx_fault, bulk_rx_admit, bulk_rx_cancel;
    logic [7:0] bulk_rx_byte;
    logic [7:0]                   hb_pkt_rx_bytes [0:15];
    logic                         hb_pkt_tx_busy, hb_pkt_tx_valid, hb_pkt_tx_ready;
    logic [7:0]                   hb_pkt_tx_byte;
    logic                         jtag_inject_valid, jtag_inject_ready;
    logic [7:0]                   jtag_inject_byte;
    logic                         hb_owned;
    logic [31:0]                  hb_token_unused;
    logic [15:0]                  hb_con_tx_dropped_unused, hb_con_rx_dropped;
    logic [23:0]                  hb_char_clks_unused;
    logic                         clint_timer_irq;
    logic                         clint_sw_irq;
    logic [63:0]                  clint_mtime;
    // Warm reset
    n2l_pkg::t_mem_word_req        warm_reset_req_Q103H;
    n2l_pkg::t_mem_word_req        host_warm_reset_req;
    logic [n2l_pkg::RV_XLEN-1:0]   warm_reset_rd_word_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0]   host_warm_reset_rd_word;
    logic                         sdram_rst_func;
    logic                         warm_quiesce_req;
    logic                         warm_producers_stopped;
    logic                         warm_mem_quiesce;
    logic                         warm_commit_pending;
    logic                         warm_memory_safe;
    logic                         warm_reset_commit;
    logic                         warm_rst;
    logic                         warm_reinit_done;
    logic                         warm_epoch_blocked;
    logic                         warm_cold_ready;
    logic                         icache_init_done;
    logic                         dcache_init_done;
    logic                         icache_drained;
    logic                         dcache_drained;
    logic                         mc_drained;
    logic                         sdram_engine_ready;
    logic                         bus_host_inflight;
    logic                         sdram_req_valid_gated;
    logic                         sdram_resp_valid_gated;

    //----------------------------------------------------------
    // Warm-reset bounds (reset MAS "Bounds"): derived from the pinned
    // package/cache capacities and this instance's refresh profile (both
    // timing profiles through the SDRAM_* parameters). These are estimates
    // to validate with injected-stall tests, not proven limits.
    //----------------------------------------------------------

    localparam int WARM_RATIO = SDRAM_FAST ? 4 : 1;
    localparam int WARM_TRC = SDRAM_FAST ? n2l_sdram_pkg::SDRAM_FAST_TRC : n2l_sdram_pkg::SDRAM_TRC;
    localparam int WARM_INTERVAL = SDRAM_REFRESH_INTERVAL_CYCLES / WARM_RATIO;
    localparam int WARM_DEADLINE = (SDRAM_REFRESH_DEADLINE_CYCLES + WARM_RATIO - 1) / WARM_RATIO;
    localparam int WARM_T_READ    = 1 + n2l_sdram_pkg::SDRAM_TRCD + (SDRAM_READ_CAPTURE_CYCLES + n2l_sdram_pkg::SDRAM_BURST_BEATS) +
                                    1 + n2l_sdram_pkg::SDRAM_TRP + 1;
    localparam int WARM_T_WRITE   = 1 + n2l_sdram_pkg::SDRAM_TRCD + n2l_sdram_pkg::SDRAM_BURST_BEATS + n2l_sdram_pkg::SDRAM_TWR +
                                    1 + n2l_sdram_pkg::SDRAM_TRP + 1;
    // One accepted operation plus the MC handoff
    localparam int WARM_T_OP      = (((WARM_T_READ > WARM_T_WRITE) ? WARM_T_READ : WARM_T_WRITE) + WARM_RATIO - 1) / WARM_RATIO + (SDRAM_FAST ? 5 : 2);
    // Admitted work at the stop (v5 §2 rows): three data stages, two PTE reads
    // of a data walk, two of a fetch walk, one fetch, D-cache TQ fill owners
    // plus one conservative transient, I-cache TQ fills, MC D5/I2/aux1 slots;
    // queued/active D fill addresses remain covered by their TQ owners. Victims of the
    // same rows, the MC write buffer and its one in-flight write
    localparam int WARM_N_READ    = 3 + 2 + 2 + 1 + (n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY + 1) + n2l_cache_pkg::CACHE_NUM_TQ_ENTRY + (5 + 2 + 1);
    localparam int WARM_N_WRITE   = 3 + 2 + 2 + (n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY + 1) + n2l_sdram_pkg::MC_WB_DEPTH + 1;
    localparam int WARM_T_OPS     = (WARM_N_READ + WARM_N_WRITE) * WARM_T_OP;
    localparam int WARM_T_REFRESH = (1 + WARM_TRC + WARM_RATIO - 1) / WARM_RATIO;
    // Post-fixed-point bound of T = T_ops + T_ref x (1 + ceil((T + D) / I)):
    // n <= (2I + T_ops + D) / (I - T_ref), rounded up
    localparam int WARM_N_REFRESH = (2 * WARM_INTERVAL + WARM_T_OPS + WARM_DEADLINE +
                                     (WARM_INTERVAL - WARM_T_REFRESH) - 1) /
                                    (WARM_INTERVAL - WARM_T_REFRESH);
    localparam int WARM_T_DRAIN   = WARM_T_OPS + WARM_T_REFRESH * WARM_N_REFRESH;
    // REINIT: PRECHARGE ALL, tRP, eight REFRESH/tRC, MODE, tMRD
    localparam int WARM_T_REINIT  = (1 + n2l_sdram_pkg::SDRAM_TRP + 8 * (1 + WARM_TRC) + 1 + n2l_sdram_pkg::SDRAM_TMRD + WARM_RATIO - 1) / WARM_RATIO + (SDRAM_FAST ? 2 : 0);
    localparam int WARM_RESET_PULSE = 16;
    localparam int WARM_BOUND_K   = 2;
    localparam int WARM_QUIESCE_BOUND = WARM_BOUND_K * WARM_T_DRAIN;
    // Park after the operation in flight, at most two refreshes, offer, commit
    localparam int WARM_SAFE_BOUND    = WARM_BOUND_K * (WARM_T_OP + 2 * WARM_T_REFRESH + 4);
    localparam int WARM_REINIT_BOUND  = WARM_BOUND_K * (WARM_T_REINIT + WARM_RESET_PULSE);
    // Release readiness: the D-side tag sweep (one set per cycle) and the
    // engine's IDLE. The I side clears its flop valid bits in one cycle and
    // has no sweep, so its set count does not bound readiness
    localparam int WARM_READY_I_SETS  = 1;
    localparam int WARM_READY_D_SETS  = 2 ** DCACHE_SET_ADRS_WIDTH;
    localparam int WARM_READY_BOUND   = WARM_BOUND_K *
        (((WARM_READY_I_SETS > WARM_READY_D_SETS) ? WARM_READY_I_SETS : WARM_READY_D_SETS) + 8);

    //----------------------------------------------------------
    // Core
    //----------------------------------------------------------

    // The CLINT owns MTIP/MSIP; the PLIC owns MEIP (context 0) and the external
    // half of SEIP (context 1)
    assign irq_lines.s_ext_irq = plic_ctx_eip[1];
    assign irq_lines.ext_irq   = plic_ctx_eip[0];
    assign irq_lines.timer_irq = clint_timer_irq;
    assign irq_lines.sw_irq    = clint_sw_irq;

    // PLIC sources: source 1 is the 16550 console's level interrupt, source 2
    // (N2L_PS2_PLIC_SOURCE) the PS/2 FIFO level, every other source is
    // a platform input (the external bits 1 and 2 cannot reach it)
    // Sources 1 UART, 2 PS/2, 3 mailbox; the rest are the external bits.
    // The external bit 3 does not reach the PLIC (witnessed, like bits 2:1
    // are waived, so the board's tied-off bus keeps its width)
    assign plic_sources = {ext_irq_sources[n2l_pkg::PLIC_SOURCE_COUNT:n2l_pkg::N2L_MAILBOX_PLIC_SOURCE + 1],
                           mailbox_irq, ps2_irq, uart_irq, ext_irq_sources[0]};
    logic unused_ext_irq_source3;
    assign unused_ext_irq_source3 = ext_irq_sources[n2l_pkg::N2L_MAILBOX_PLIC_SOURCE];

    // Warm reset: the functional reset is the cold reset or the
    // supervisor's level; the supervisor itself and the SDRAM command engine
    // take the cold reset only
    assign rst_func_i = rst || warm_rst || bench_reset ||
        (BOOT_DMA_ENABLE && !boot_cpu_run && !bench_preboot && !bench_record);
    assign rst_func       = rst_func_i;
    assign sdram_rst_func = rst_func_i;

    // Keep the logical-OR reset coercion: Z || 0 is X,
    // unlike a bare wire. Defined 0/1 debug behavior is unchanged.
    n2l_pkg::t_pmon_events icache_pmon_events, dcache_pmon_events, memory_pmon_events;
    n2l_pkg::t_pmon_events platform_pmon_events;
    assign platform_pmon_events = icache_pmon_events | dcache_pmon_events | memory_pmon_events;

    n2l_cpu #(.RESET_PC (RESET_PC)) u_rv_cpu (
        .external_reservation_clear (bench_ram_valid && bench_ram_ready && bench_ram_write),
        .platform_pmon_events (platform_pmon_events),
        .clk                        (clk),
        .rst                        (cpu_reset),
        .debug_halt_req             (debug_halt_req || bench_halt || warm_quiesce_req || bench_block),
        .debug_pc_rst               (debug_pc_rst || 1'b0),
        .debug_halt_ack             (debug_halt_ack),
        .irq_lines                  (irq_lines),
        .mtime                      (clint_mtime),
        .imem_instruction_Q101H     (imem_instruction_Q101H),
        // The bus checks fetch and data addresses before issue, so the core
        // traps precisely (causes 1/5/7) and the Q104H error is never seen
        .imem_access_fault_Q101H    (imem_access_fault_Q101H),
        .dmem_access_fault_Q102H    (dmem_access_fault_Q102H),
        .dmem_pte_access_fault_Q102H(dmem_pte_access_fault_Q102H),
        .dmem_rd_data_Q105H         (mem_resp_Q105H.rd_data),
        // The caches answer the fetch word and the data access one cycle
        // ahead (MAS_cache.md); the core holds while they refill
        .imem_ready_Q101H           (imem_ready_Q101H),
        .dmem_ready_Q102H           (dmem_ready_Q102H),
        .dmem_busy_Q102H            (dmem_busy_Q102H),
        .mem_hold_Q105H             (mem_hold_Q105H),
        .dmem_pte_retry_Q105H       (dmem_pte_retry_Q105H),
        .dmem_retry_Q103H           (dmem_device_wait_Q103H),
        .imem_word_addr_Q100H       (imem_word_addr_Q100H),
        .imem_rd_en_Q100H           (imem_rd_en_Q100H),
        .imem_lookup_Q100H          (imem_lookup_Q100H),
        .dmem_lookup_Q102H          (dmem_lookup_Q102H),
        .dmem_lookup_write_Q102H    (dmem_lookup_write_Q102H),
        .dmem_lookup_pte_Q102H      (dmem_lookup_pte_Q102H),
        .dmem_lookup_atomic_Q102H   (dmem_lookup_atomic_Q102H),
        .dmem_word_Q102H            (dmem_word_Q102H),
        .dmem_wr_data_check_Q102H   (dmem_wr_data_check_Q102H),
        .dmem_atomic_Q102H          (dmem_atomic_Q102H),
        .fence_i_Q102H              (fence_i_Q102H),
        .dmem_addr_Q102H            (dmem_addr_Q102H),
        .dmem_check_addr_Q102H      (dmem_check_addr_Q102H),
        .dmem_pte_check_addr_Q102H  (dmem_pte_check_addr_Q102H),
        .dmem_check_write_Q102H     (dmem_check_write_Q102H),
        .core2dmem_req_Q103H        (core2dmem_req_Q103H),
        .core2dmem_req_valid_Q103H  (core2dmem_req_valid_Q103H),
        .core2dmem_ready_Q103H      (core2dmem_ready_Q103H),
        .retire_Q105H               (retire_Q105H),
        .retire_valid_Q105H         (retire_valid_Q105H)
    );

    //----------------------------------------------------------
    // Bus, RAM, CLINT, PLIC, and console UART
    //----------------------------------------------------------

    logic bench_screen_select;
    assign bench_screen_select = bench_screen_req.cmd != n2l_pkg::MEM_CMD_NONE &&
        hb_host_req.cmd == n2l_pkg::MEM_CMD_NONE && host_mem_req.cmd == n2l_pkg::MEM_CMD_NONE &&
        !host_pending_q;
    assign selected_host_mem_req = bench_screen_select ? bench_screen_req :
        (hb_host_req.cmd != n2l_pkg::MEM_CMD_NONE) ? hb_host_req : host_mem_req;
    assign host_pending_d = host_rsp_internal.status != n2l_pkg::HOST_MEM_STATUS_IDLE ? 1'b0 :
        (selected_host_mem_req.cmd != n2l_pkg::MEM_CMD_NONE && host_ready_internal) ? 1'b1 : host_pending_q;
    `N2A_DFF_RST(host_pending_q, host_pending_d, clk, rst_func_i)
    assign screen_owner_d = bench_screen_select && host_ready_internal ? 1'b1 :
        host_rsp_internal.status != n2l_pkg::HOST_MEM_STATUS_IDLE ? 1'b0 : screen_owner_q;
    `N2A_DFF_RST(screen_owner_q, screen_owner_d, clk, rst_func_i)
    assign bench_screen_ready = bench_screen_select && host_ready_internal;
    assign bench_screen_rsp = screen_owner_q ? host_rsp_internal : '0;
    assign host_mem_req_ready = host_ready_internal && !bench_screen_select && !screen_owner_q;
    assign host_mem_resp = screen_owner_q ? '0 : host_rsp_internal;

    // rv_if presents the word address; the bus decodes the byte address (a
    // wire: a package-scoped part-select in a port list is an implicit net
    // to Quartus)
    assign fetch_byte_addr_Q100H = {imem_word_addr_Q100H[n2l_pkg::RV_ADDR_W-3:0], 2'b00};

    n2l_bus u_n2l_bus (
        .clk                 (clk),
        .rst                 (rst_func_i),
        .fetch_addr_Q100H    (fetch_byte_addr_Q100H),
        .data_addr_Q102H     (dmem_check_addr_Q102H),
        .data_write_Q102H    (dmem_check_write_Q102H),
        .data_word_Q102H     (dmem_word_Q102H),
        .data_wr_data_Q102H  (dmem_wr_data_check_Q102H),
        .data_atomic_Q102H   (dmem_atomic_Q102H),
        .data_pte_Q102H      (dmem_lookup_pte_Q102H),
        .fetch_access_fault_Q101H (imem_access_fault_Q101H),
        .data_access_fault_Q102H  (dmem_access_fault_Q102H),
        .pte_addr_Q102H           (dmem_pte_check_addr_Q102H),
        .pte_access_fault_Q102H   (dmem_pte_access_fault_Q102H),
        .ready_Q103H         (core2dmem_ready_Q103H),
        .mem_req_Q103H       (core2dmem_req_Q103H),
        .mem_req_valid_Q103H (core2dmem_req_valid_Q103H),
        .device_wait_Q103H   (dmem_device_wait_Q103H),
        .ram_rd_word_Q105H   (ram_rd_word_Q105H),
        .clint_rd_word_Q104H (clint_rd_word_Q104H),
        .plic_rd_word_Q104H  (plic_rd_word_Q104H),
        .uart_rd_word_Q104H  (uart_rd_word_Q104H),
        .vga_rd_word_Q104H   (vga_rd_word_Q104H),
        .hostwin_rd_word_Q104H (hostwin_rd_word_Q104H),
        .mailbox_rd_word_Q104H (mailbox_rd_word_Q104H),
        .hostwin_req_Q103H   (hostwin_req_Q103H),
        .mailbox_req_Q103H   (mailbox_req_Q103H),
        .ps2_rd_word_Q104H   (ps2_rd_word_Q104H),
        .ps2_rd_error_Q104H  (ps2_rd_error_Q104H),
        .ps2_req_Q103H       (ps2_req_Q103H),
        .warm_reset_rd_word_Q104H (warm_reset_rd_word_Q104H),
        .ram_req_Q103H       (ram_req_Q103H),
        .ram_read_byte_en_Q103H (ram_read_byte_en_Q103H),
        .clint_req_Q103H     (clint_req_Q103H),
        .plic_req_Q103H      (plic_req_Q103H),
        .uart_req_Q103H      (uart_req_Q103H),
        .vga_req_Q103H       (vga_req_Q103H),
        .warm_reset_req_Q103H    (warm_reset_req_Q103H),
        .mem_resp_Q105H      (mem_resp_Q105H),
        .quiesce             (warm_quiesce_req || bench_block || (bench_hold && !bench_screen_select)),
        .host_inflight       (bus_host_inflight),
        .host_mem_req        (selected_host_mem_req),
        .host_ram_rd_word    (host_ram_rd_word),
        .host_ram_rd_done    (host_ram_rd_done),
        .host_clint_rd_word  (host_clint_rd_word),
        .host_plic_rd_word   (host_plic_rd_word),
        .host_uart_rd_word   (host_uart_rd_word),
        .host_vga_rd_word    (host_vga_rd_word),
        .host_hostwin_rd_word (host_hostwin_rd_word),
        .host_mailbox_rd_word (host_mailbox_rd_word),
        .host_hostwin_req    (host_hostwin_req),
        .host_mailbox_req    (host_mailbox_req),
        .host_warm_reset_rd_word (host_warm_reset_rd_word),
        .host_ram_req        (host_ram_req),
        .host_clint_req      (host_clint_req),
        .host_plic_req       (host_plic_req),
        .host_uart_req       (host_uart_req),
        .host_vga_req        (host_vga_req),
        .host_warm_reset_req     (host_warm_reset_req),
        .host_mem_req_ready  (host_ready_internal),
        .host_mem_resp       (host_rsp_internal)
    );

    //----------------------------------------------------------
    // Caches and the RAM behind them (MAS_cache.md)
    //----------------------------------------------------------

    assign caches_enable = CACHES_ENABLE;

    // Instruction cache (MAS_cache.md): the fetch word of the
    // translated PC through a four-line fetch buffer, refilled through the
    // RAM's fetch line channel, swept by fence.i after the D-cache clean
    logic i_fetch_ready, mc_fetch_ready, fetch_select_rom;
    logic rom_fetch_pending, next_rom_fetch_pending;
    logic [1:0] mc_fetch_pending, next_mc_fetch_pending;
    logic [2:0] i_fetch_id, i_fetch_return_id, mc_fetch_return_id, rom_fetch_id;
    n2l_pkg::t_mem_line_req accepted_rom_fetch_req;
    // Preserve each I owner across the ROM overlay without sharing its
    // response cycle with an outstanding MC fetch group.
    assign fetch_select_rom = BOOT_ROM_ENABLE && n2l_pkg::boot_rom_line_in_window(
        fetch_line_req.line_addr, n2l_pkg::N2L_BOOTROM_BASE_ADDR[31:4],
        28'(n2l_pkg::N2L_BOOTROM_SIZE_BYTES / n2l_pkg::CACHE_LINE_BYTES));
    assign i_fetch_ready = !rom_fetch_pending && (fetch_select_rom ?
        (mc_fetch_pending == '0) : mc_fetch_ready);
    assign accepted_rom_fetch_req.valid = fetch_line_req.valid && fetch_select_rom && i_fetch_ready;
    assign accepted_rom_fetch_req.line_addr = fetch_line_req.line_addr;
    assign next_rom_fetch_pending = accepted_rom_fetch_req.valid || (rom_fetch_pending && !rom_fetch_late);
    `N2A_DFF_RST(rom_fetch_pending, next_rom_fetch_pending, clk, rst_func_i)
    `N2A_DFF_RST_EN(rom_fetch_id, i_fetch_id, clk, accepted_rom_fetch_req.valid, rst_func_i, '0)
    assign next_mc_fetch_pending = mc_fetch_pending + 2'(mem_fetch_line_req.valid && mc_fetch_ready) - 2'(sdram_fetch_late);
    `N2A_DFF_RST(mc_fetch_pending, next_mc_fetch_pending, clk, rst_func_i)
    assign i_fetch_return_id = rom_fetch_late ? rom_fetch_id : mc_fetch_return_id;
    `N2A_ASSERT_ERROR_NEVER(soc_fetch_response_collision, clk, rst_func_i, rom_fetch_late && sdram_fetch_late)
    `N2A_ASSERT_ERROR(soc_fetch_pending_bound, clk, rst_func_i, mc_fetch_pending <= 2'd2)
    // fence.i: once the I-cache is quiet, no fetch reaches memory until the
    // D-cache clean has posted its last write-back
    `N2A_ASSERT_ERROR(soc_no_fetch_during_dclean, clk, rst_func_i,
                 (caches_enable && dclean_busy && icache_fetch_quiet) |-> !fetch_line_req.valid)
    n2l_icache #(.SET_ADRS_WIDTH (ICACHE_SET_ADRS_WIDTH), .WAY_WIDTH (ICACHE_WAY_WIDTH)) u_rv_icache (
        .pmon_events (icache_pmon_events),
        .clk                   (clk),
        .rst                   (cache_reset),
        .enable                (caches_enable),
        .fetch_word_addr_Q100H (imem_word_addr_Q100H),
        .fetch_lookup_Q100H    (imem_lookup_Q100H),
        .fetch_rd_en_Q100H     (imem_rd_en_Q100H),
        .invalidate            (fence_i_Q102H || bench_clean),
        .dclean_busy           (dclean_busy),
        .fetch_quiet           (icache_fetch_quiet),
        .ram_resp_same_cycle   (ram_resp_same_cycle),
        .line_req_ready(i_fetch_ready), .line_req_id(i_fetch_id), .line_late_id(i_fetch_return_id),
        .line_req              (fetch_line_req),
        .line_resp             (fetch_line_resp),
        .line_late             (fetch_late),
        .line_late_line        (fetch_late_line),
        .instruction_Q101H     (imem_instruction_Q101H),
        .ready_Q101H           (imem_ready_Q101H),
        .any_valid             (icache_any_valid),
        .init_done             (icache_init_done),
        .drained               (icache_drained)
    );

    // Data cache (write-back): looked up by the bus's Q103H
    // RAM request, answering in Q105H or holding the core; the I-cache
    // refill and host reads look through it
    logic unused_rom_fill_hit;
    assign unused_rom_fill_hit = rom_fill_hit;
    logic d_fill_ready, d_fill_demand, d_fill_promote;
    logic [2:0] d_fill_id, d_fill_return_id, mc_fill_return_id;
    logic [27:0] d_fill_promote_line, d_fill_return_addr, mc_fill_return_addr;
    logic mc_fill_ready, fill_select_rom, rom_fill_pending, next_rom_fill_pending;
    logic [3:0] mc_fill_pending, next_mc_fill_pending;
    logic [2:0] rom_fill_id;
    logic [27:0] rom_fill_addr;
    n2l_pkg::t_mem_line_req accepted_rom_fill_req;
    // A ROM fill is admitted only between SDRAM fill groups. This preserves
    // the single return port without discarding a coincident ROM/MC response.
    assign fill_select_rom = BOOT_ROM_ENABLE && n2l_pkg::boot_rom_line_in_window(
        fill_line_req.line_addr, n2l_pkg::N2L_BOOTROM_BASE_ADDR[31:4],
        28'(n2l_pkg::N2L_BOOTROM_SIZE_BYTES / n2l_pkg::CACHE_LINE_BYTES));
    assign d_fill_ready = !rom_fill_pending && (fill_select_rom ?
        (mc_fill_pending == '0) : mc_fill_ready);
    assign accepted_rom_fill_req.valid = fill_line_req.valid && fill_select_rom && d_fill_ready;
    assign accepted_rom_fill_req.line_addr = fill_line_req.line_addr;
    assign next_rom_fill_pending = accepted_rom_fill_req.valid || (rom_fill_pending && !rom_fill_late);
    `N2A_DFF_RST(rom_fill_pending, next_rom_fill_pending, clk, rst_func_i)
    `N2A_DFF_RST_EN(rom_fill_id, d_fill_id, clk, accepted_rom_fill_req.valid, rst_func_i, '0)
    `N2A_DFF_RST_EN(rom_fill_addr, fill_line_req.line_addr, clk, accepted_rom_fill_req.valid, rst_func_i, '0)
    assign next_mc_fill_pending = mc_fill_pending + 4'(mem_fill_line_req.valid && mc_fill_ready) - 4'(sdram_fill_late);
    `N2A_DFF_RST(mc_fill_pending, next_mc_fill_pending, clk, rst_func_i)
    assign d_fill_return_id = rom_fill_late ? rom_fill_id : mc_fill_return_id;
    assign d_fill_return_addr = rom_fill_late ? rom_fill_addr : mc_fill_return_addr;
    `N2A_ASSERT_ERROR_NEVER(soc_fill_response_collision, clk, rst_func_i, rom_fill_late && sdram_fill_late)
    `N2A_ASSERT_ERROR(soc_fill_pending_bound, clk, rst_func_i, mc_fill_pending <= 4'd8)
    n2l_dcache #(.SET_ADRS_WIDTH (DCACHE_SET_ADRS_WIDTH), .WAY_WIDTH (DCACHE_WAY_WIDTH)) u_rv_dcache (
        .pmon_events (dcache_pmon_events),
        .clk                   (clk),
        .rst                   (cache_reset),
        .enable                (caches_enable),
        .lookup_addr_Q102H     (dmem_addr_Q102H),
        .lookup_valid_Q102H    (dmem_lookup_Q102H),
        .lookup_write_Q102H    (dmem_lookup_write_Q102H),
        .lookup_pte_Q102H      (dmem_lookup_pte_Q102H),
        .lookup_atomic_Q102H   (dmem_lookup_atomic_Q102H),
        .ready_Q102H           (dmem_ready_Q102H),
        .busy_Q102H            (dmem_busy_Q102H),
        .ready_Q103H           (core2dmem_ready_Q103H),
        .req_Q103H             (ram_req_Q103H),
        .read_byte_en_Q103H    (ram_read_byte_en_Q103H),
        .rd_word_Q105H         (ram_rd_word_Q105H),
        .mem_hold_Q105H        (mem_hold_Q105H),
        .pte_retry_Q105H       (dmem_pte_retry_Q105H),
        .host_rd_req           (host_ram_req),
        .host_rd_word          (host_ram_rd_word),
        .host_rd_done          (host_ram_rd_done),
        .ram_resp_same_cycle   (ram_resp_same_cycle),
        .ram_wr_ready          (ram_wr_ready),
        .ram_wr_free           (ram_wr_free),
        .line_req              (data_line_req),
        .line_resp             (data_line_resp),
        .line_late             (data_late),
        .line_late_line        (data_late_line),
        .fill_req_ready(d_fill_ready), .fill_req_id(d_fill_id), .fill_req_demand(d_fill_demand),
        .fill_promote_valid(d_fill_promote), .fill_promote_line(d_fill_promote_line),
        .fill_late_id(d_fill_return_id), .fill_late_addr(d_fill_return_addr),
        .fill_req              (fill_line_req),
        .fill_resp             (fill_line_resp),
        .fill_late             (fill_late),
        .fill_late_line        (fill_late_line),
        .wr_req_Q103H          (ram_wr_req_Q103H),
        .wr_line_req           (ram_wr_line_req),
        .any_valid             (dcache_any_valid),
        .init_done             (dcache_init_done),
        .drained               (dcache_drained),
        .older_unresolved_Q104H (dcache_older_unresolved_Q104H),
        .clean_start           (fence_i_Q102H || bench_clean),
        .clean_fetch_quiet     (icache_fetch_quiet),
        .clean_busy            (dclean_busy)
    );

    //----------------------------------------------------------
    // Canonical SDRAM memory path
    //----------------------------------------------------------

    //----------------------------------------------------------
    // Boot ROM overlay (MAS_n2l_soc.md "Boot ROM")
    //----------------------------------------------------------

    generate
        if (BOOT_ROM_ENABLE) begin : gen_boot_rom
            // Reads of the bootrom window answer from the ROM, never from the RAM
            n2l_boot_rom #(
                .PLUSARG_INIT      (1'b0),
                .BOOT_RECORD_ENABLE(BOOT_DMA_ENABLE),
                .BENCH_RECORD_ENABLE(UART_MEM_ENABLE),
                .BOOT_ROM_HEX_NAME (BOOT_ROM_HEX_NAME)
            ) u_n2l_boot_rom (
                .clk             (clk),
                .rst             (rst_func_i),
                .bench_record_valid(bench_record),
        .boot_record_valid(boot_record_valid),
                .boot_record_generation(boot_record_generation),
                .boot_record_entry(boot_record_entry),
                .boot_record_dtb(boot_record_dtb),
                .fetch_line_req  (accepted_rom_fetch_req),
                .data_line_req   (data_line_req),
                .fill_line_req   (accepted_rom_fill_req),
                .fetch_hit       (rom_fetch_hit),
                .data_hit        (rom_data_hit),
                .fill_hit        (rom_fill_hit),
                .fetch_late      (rom_fetch_late),
                .fetch_late_line (rom_fetch_late_line),
                .data_late       (rom_data_late),
                .data_late_line  (rom_data_late_line),
                .fill_late       (rom_fill_late),
                .fill_late_line  (rom_fill_late_line)
            );
        end else begin : gen_no_boot_rom
            logic unused_boot_record_inputs;
            assign unused_boot_record_inputs = ^{boot_record_valid,
                boot_record_generation, boot_record_entry, boot_record_dtb, accepted_rom_fill_req.line_addr, accepted_rom_fetch_req.line_addr};
            assign rom_fetch_hit       = 1'b0;
            assign rom_data_hit        = 1'b0;
            assign rom_fill_hit        = 1'b0;
            assign rom_fetch_late      = 1'b0;
            assign rom_data_late       = 1'b0;
            assign rom_fill_late       = 1'b0;
            assign rom_fetch_late_line = '0;
            assign rom_data_late_line  = '0;
            assign rom_fill_late_line  = '0;
        end
    endgenerate

    // The memory sees every request the ROM did not take
    always_comb begin
        mem_fetch_line_req       = fetch_line_req;
        mem_data_line_req        = data_line_req;
        mem_fill_line_req        = fill_line_req;
        mem_fetch_line_req.valid = fetch_line_req.valid && !fetch_select_rom && !rom_fetch_pending;
        mem_data_line_req.valid  = data_line_req.valid  && !rom_data_hit;
        mem_fill_line_req.valid  = fill_line_req.valid && !fill_select_rom && !rom_fill_pending;
    end
    // Mux for each channel's response: the ROM's answer or the memory's
    assign fetch_late      = mem_fetch_late | rom_fetch_late;
    assign data_late       = mem_data_late  | rom_data_late;
    assign fill_late       = mem_fill_late  | rom_fill_late;
    assign fetch_late_line = rom_fetch_late ? rom_fetch_late_line : mem_fetch_late_line;
    assign data_late_line  = rom_data_late  ? rom_data_late_line  : mem_data_late_line;
    assign fill_late_line  = rom_fill_late  ? rom_fill_late_line  : mem_fill_late_line;
    // (packed {valid, line}: Quartus rejects a named assignment pattern here)
    assign fetch_line_resp = rom_fetch_late ? {1'b1, rom_fetch_late_line} : mem_fetch_line_resp;
    assign data_line_resp  = rom_data_late  ? {1'b1, rom_data_late_line}  : mem_data_line_resp;
    assign fill_line_resp  = rom_fill_late  ? {1'b1, rom_fill_late_line}  : mem_fill_line_resp;

    //----------------------------------------------------------
    // RAM backend steering
    //----------------------------------------------------------

    // SDRAM is the only memory backend. Keep the logical
    // reset coercion (Z || 0 -> X) and every packed request/response bit.
    assign sdram_rst = rst || 1'b0;
    assign sdram_fetch_line_req = mem_fetch_line_req;
    assign sdram_data_line_req  = mem_data_line_req;
    assign sdram_fill_line_req  = mem_fill_line_req;
    assign sdram_wr_req_Q103H   = ram_wr_req_Q103H;
    assign sdram_wr_line_req    = ram_wr_line_req;
    assign mem_fetch_line_resp = sdram_fetch_line_resp;
    assign mem_fetch_late      = sdram_fetch_late;
    assign mem_fetch_late_line = sdram_fetch_late_line;
    assign mem_data_line_resp  = sdram_data_line_resp;
    assign mem_data_late       = sdram_data_late;
    assign mem_data_late_line  = sdram_data_late_line;
    assign mem_fill_line_resp  = sdram_fill_line_resp;
    assign mem_fill_late       = sdram_fill_late;
    assign mem_fill_late_line  = sdram_fill_late_line;
    assign ram_resp_same_cycle = sdram_resp_same_cycle;
    assign ram_wr_ready        = sdram_wr_ready;

    // Memory controller: the same channels onto one SDRAM operation at a time
    logic unused_mc_data_ready;
    n2l_mem_ctrl u_n2l_mem_ctrl (
        .fetch_req_ready(mc_fetch_ready), .data_req_ready(unused_mc_data_ready), .fill_req_ready(mc_fill_ready),
        .fetch_req_id(i_fetch_id), .fill_req_id(d_fill_id), .fill_req_demand(d_fill_demand),
        .fill_promote_valid(d_fill_promote), .fill_promote_line(d_fill_promote_line),
        .fetch_late_id(mc_fetch_return_id), .fill_late_id(mc_fill_return_id), .fill_late_addr(mc_fill_return_addr),
        .pmon_events (memory_pmon_events),
        .clk                   (clk),
        .rst                   (sdram_rst_func),
        .fetch_line_req        (sdram_fetch_line_req),
        .fetch_line_resp       (sdram_fetch_line_resp),
        .fetch_late            (sdram_fetch_late),
        .fetch_late_line       (sdram_fetch_late_line),
        .data_line_req         (sdram_data_line_req),
        .data_line_resp        (sdram_data_line_resp),
        .data_late             (sdram_data_late),
        .data_late_line        (sdram_data_late_line),
        .fill_line_req         (sdram_fill_line_req),
        .fill_line_resp        (sdram_fill_line_resp),
        .fill_late             (sdram_fill_late),
        .fill_late_line        (sdram_fill_late_line),
        .wr_req_Q103H          (sdram_wr_req_Q103H),
        .wr_line_req           (sdram_wr_line_req),
        .wr_ready              (sdram_wr_ready),
        .wr_free               (ram_wr_free),
        .resp_same_cycle       (sdram_resp_same_cycle),
        .writes_pending        (sdram_writes_pending),
        .quiesce               (memory_quiesce),
        .drained               (mc_drained),
        .sdram_req_valid       (sdram_req_valid),
        .sdram_req_write       (sdram_req_write),
        .sdram_req_address     (sdram_req_address),
        .sdram_req_data        (sdram_req_data),
        .sdram_req_mask        (sdram_req_mask),
        .sdram_req_ready       (sdram_req_ready),
        .sdram_resp_valid      (sdram_resp_valid_gated),
        .sdram_resp_data       (cpu_sdram_resp_data),
        .sdram_idle            (sdram_idle),
        .sdram_initialized     (sdram_initialized),
        .sdram_refresh_count   (sdram_refresh_count)
    );

    // Epoch quarantine still gates the CPU memory-controller leg.
    assign sdram_req_valid_gated  = sdram_req_valid && !warm_epoch_blocked;
    assign sdram_resp_valid_gated = cpu_sdram_resp_valid && !warm_epoch_blocked;

    generate
        if (BOOT_DMA_ENABLE) begin : gen_boot_dma_owner
            n2l_boot_sdram_mux u_n2l_boot_sdram_mux (
                .clk               (clk),
                // The warm-reset supervisor reaches rst_warm only after the
                // CPU/cache traffic has drained and the SDRAM engine accepted
                // its safe commit. Re-arm boot DMA for a new verified image.
                .rst               (rst || warm_rst),
                // A post-commit reset fault is sticky. An image may still be
                // received after the SDRAM engine recovers, but only a cold
                // reset can clear the fault and permit CPU release.
                .verified_release  (boot_dma_verified_release && !warm_busy && !warm_failed),
                .cpu_run           (boot_dma_cpu_run),
                .dma_drained       (boot_dma_drained),
                .protocol_fault    (boot_dma_fault),
                .dma_req_valid     (boot_dma_req_valid),
                .dma_req_write     (boot_dma_req_write),
                .dma_req_address   (boot_dma_req_address),
                .dma_req_data      (boot_dma_req_data),
                .dma_req_mask      (boot_dma_req_mask),
                .dma_req_ready     (boot_dma_req_ready),
                .dma_resp_valid    (boot_dma_resp_valid),
                .dma_resp_data     (boot_dma_resp_data),
                .cpu_req_valid     (sdram_req_valid_gated),
                .cpu_req_write     (sdram_req_write),
                .cpu_req_address   (sdram_req_address),
                .cpu_req_data      (sdram_req_data),
                .cpu_req_mask      (sdram_req_mask),
                .cpu_req_ready     (legacy_cpu_ready),
                .cpu_resp_valid    (legacy_cpu_response),
                .cpu_resp_data     (legacy_cpu_data),
                .ctrl_req_valid    (owner_valid),
                .ctrl_req_write    (owner_write),
                .ctrl_req_address  (owner_address),
                .ctrl_req_data     (owner_data),
                .ctrl_req_mask     (owner_mask),
                .ctrl_req_ready    (owner_ready),
                .ctrl_resp_valid   (owner_response),
                .ctrl_resp_data    (owner_line),
                .ctrl_idle         (sdram_idle),
                .ctrl_initialized  (sdram_initialized)
            );
        end else begin : gen_cpu_owner
            logic unused_boot_dma_inputs;
            assign unused_boot_dma_inputs = ^{boot_dma_req_valid, boot_dma_req_write,
                boot_dma_req_address, boot_dma_req_data, boot_dma_req_mask,
                boot_dma_verified_release};
            assign boot_dma_cpu_run       = 1'b1;
            assign boot_dma_req_ready = 1'b0;
            assign boot_dma_resp_valid = 1'b0;
            assign boot_dma_resp_data = '0;
            assign boot_dma_drained   = 1'b0;
            assign boot_dma_fault     = 1'b0;
            assign owner_valid   = sdram_req_valid_gated;
            assign owner_write   = sdram_req_write;
            assign owner_address = sdram_req_address;
            assign owner_data    = sdram_req_data;
            assign owner_mask    = sdram_req_mask;
            assign legacy_cpu_ready    = owner_ready;
            assign legacy_cpu_response = owner_response;
            assign legacy_cpu_data  = owner_line;
        end
    endgenerate

    // Dedicated coherent held owner and distinct bench CPU epoch. The DMA
    // engine never observes bench writes as its own verified image.
    assign engine_req_valid = bench_held ? bench_ram_valid : bench_record ?
        (sdram_req_valid_gated && !bench_block) : owner_valid;
    assign engine_req_write = bench_held ? bench_ram_write : bench_record ? sdram_req_write : owner_write;
    assign engine_req_address = bench_held ? bench_ram_address : bench_record ? sdram_req_address : owner_address;
    assign engine_req_data = bench_held ? bench_ram_data : bench_record ? sdram_req_data : owner_data;
    assign engine_req_mask = bench_held ? bench_ram_mask : bench_record ? sdram_req_mask : owner_mask;
    assign owner_ready = engine_req_ready && !bench_held && !bench_record;
    assign owner_response = sdram_resp_valid && !bench_held && !bench_record;
    assign owner_line = sdram_resp_data;
    assign bench_ram_ready = engine_req_ready && bench_held && !bench_block;
    assign bench_ram_response = sdram_resp_valid && bench_held;
    assign sdram_req_ready = bench_record ? (engine_req_ready && !bench_held && !bench_block) : legacy_cpu_ready;
    assign cpu_sdram_resp_valid = bench_record ? (sdram_resp_valid && !bench_held && !bench_block) : legacy_cpu_response;
    assign cpu_sdram_resp_data = bench_record ? sdram_resp_data : legacy_cpu_data;

    // SDR SDRAM controller on the DRAM_* pin set; the device behind the
    // pins is the harness's n2l_sdram_model or the board's IS42S16320D. On
    // the board the top drives DRAM_CLK from the PLL's phase-shifted output
    // and leaves this DRAM_CLK (= ~clk) unconnected (fpga/DE2-115.md).
    logic controller_clk, controller_clk_unused;
    logic ctrl_valid, ctrl_write, ctrl_ready, ctrl_response, ctrl_idle, ctrl_initialized;
    logic [25:0] ctrl_address;
    logic [127:0] ctrl_data, ctrl_line;
    logic [15:0] ctrl_mask;
    logic [31:0] ctrl_refresh_count;
    logic ctrl_commit, ctrl_pending, ctrl_safe, ctrl_done, ctrl_engine_ready;
    generate
    if (SDRAM_FAST) begin : g_controller_crossing
        logic unused_mem_last;
        assign controller_clk = clk_mem;
        assign DRAM_CLK = clk_sdram;
        n2l_sdram_crossing u_crossing (
            .drained(crossing_drained),
            .clk_cpu(clk), .clk_mem(clk_mem), .rst(sdram_rst),
            .request_valid(engine_req_valid), .request_write(engine_req_write),
            .request_address(engine_req_address), .request_data(engine_req_data),
            .request_mask(engine_req_mask), .request_ready(engine_req_ready),
            .response_valid(sdram_resp_valid), .response_data(sdram_resp_data),
            .idle(sdram_idle), .initialized(sdram_initialized), .refresh_count(sdram_refresh_count),
            .quiesce(memory_quiesce), .commit_pending(memory_pending), .reset_commit(warm_reset_commit),
            .memory_safe(warm_memory_safe), .reinit_done(warm_reinit_done), .engine_ready(sdram_engine_ready),
            .ctrl_valid(ctrl_valid), .ctrl_write(ctrl_write), .ctrl_address(ctrl_address),
            .ctrl_data(ctrl_data), .ctrl_mask(ctrl_mask), .ctrl_ready(ctrl_ready),
            .ctrl_response(ctrl_response), .ctrl_line(ctrl_line), .ctrl_idle(ctrl_idle),
            .ctrl_initialized(ctrl_initialized), .ctrl_refresh_count(ctrl_refresh_count),
            .ctrl_safe(ctrl_safe), .ctrl_done(ctrl_done), .ctrl_engine_ready(ctrl_engine_ready),
            .ctrl_commit(ctrl_commit), .ctrl_pending(ctrl_pending), .mem_last(unused_mem_last)
        );
    end else begin : g_controller_one_clock
        logic unused_fast_clocks;
        assign unused_fast_clocks = clk_mem ^ clk_sdram;
        assign controller_clk = clk;
        assign DRAM_CLK = controller_clk_unused;
        assign ctrl_valid = engine_req_valid;
        assign ctrl_write = engine_req_write;
        assign ctrl_address = engine_req_address;
        assign ctrl_data = engine_req_data;
        assign ctrl_mask = engine_req_mask;
        assign engine_req_ready = ctrl_ready;
        assign sdram_resp_valid = ctrl_response;
        assign sdram_resp_data = ctrl_line;
        assign sdram_idle = ctrl_idle;
        assign sdram_initialized = ctrl_initialized;
        assign sdram_refresh_count = ctrl_refresh_count;
        assign warm_memory_safe = ctrl_safe;
        assign warm_reinit_done = ctrl_done;
        assign sdram_engine_ready = ctrl_engine_ready;
        assign ctrl_commit = warm_reset_commit;
        assign ctrl_pending = memory_pending;
        assign crossing_drained = !engine_req_valid && !ctrl_response;
    end
    endgenerate

    // Resolve FPGA pins at this boundary. The child always sees the same
    // sampled input and output/OE, without an internal bidirectional net.
    logic [31:0] sdram_dq_input;
    generate
        if (SDRAM_DQ_SPLIT) begin : g_split_dq
            assign sdram_dq_input = DRAM_DQ_i;
        end else begin : g_resolved_dq
            assign sdram_dq_input = DRAM_DQ;
            assign DRAM_DQ = DRAM_DQ_oe ? DRAM_DQ_o : 32'bz;
            `N2A_UNUSED_BITS(unused_split_input, DRAM_DQ_i)
        end
    endgenerate

    n2l_sdram_ctrl #(
        .FAST_IO               (SDRAM_FAST),
        .DQ_SPLIT              (1'b1),
        .REFRESH_INTERVAL      (SDRAM_REFRESH_INTERVAL_CYCLES),
        .REFRESH_DEADLINE      (SDRAM_REFRESH_DEADLINE_CYCLES),
        .READ_CAPTURE          (SDRAM_READ_CAPTURE_CYCLES)
    ) u_n2l_sdram_ctrl (
        .clk                   (controller_clk),
        .rst                   (sdram_rst),
        .request_valid         (ctrl_valid),
        .request_write         (ctrl_write),
        .request_address       (ctrl_address),
        .request_data          (ctrl_data),
        .request_mask          (ctrl_mask),
        .request_ready         (ctrl_ready),
        .response_valid        (ctrl_response),
        .response_data         (ctrl_line),
        .idle                  (ctrl_idle),
        .initialized           (ctrl_initialized),
        .refresh_count         (ctrl_refresh_count),
        .mem_quiesce           (memory_quiesce),
        .commit_pending        (ctrl_pending),
        .reset_commit          (ctrl_commit),
        .memory_safe           (ctrl_safe),
        .reinit_done           (ctrl_done),
        .engine_ready          (ctrl_engine_ready),
        .DRAM_ADDR             (DRAM_ADDR),
        .DRAM_BA               (DRAM_BA),
        .DRAM_CAS_N            (DRAM_CAS_N),
        .DRAM_CKE              (DRAM_CKE),
        .DRAM_CLK              (controller_clk_unused),
        .DRAM_CS_N             (DRAM_CS_N),
        .DRAM_DQ               (),
        .DRAM_DQ_i             (sdram_dq_input),
        .DRAM_DQ_o             (DRAM_DQ_o),
        .DRAM_DQ_oe            (DRAM_DQ_oe),
        .DRAM_DQM             (DRAM_DQM),
        .DRAM_RAS_N            (DRAM_RAS_N),
        .DRAM_WE_N             (DRAM_WE_N)
    );

    // SiFive-compatible CLINT at N2L_CLINT_BASE_ADDR (MAS_clint.md)
    n2l_clint #(.MTIME_SOURCE (CLINT_MTIME_SOURCE), .MTIME_DIVIDE (CLINT_MTIME_DIVIDE)) u_rv_clint (
        .clk           (clk),
        .rst           (rst_func_i),
        .ready_Q103H   (core2dmem_ready_Q103H),
        .retire_valid_Q104H (retire_valid_Q105H),
        .req_Q103H     (clint_req_Q103H),
        .host_req      (host_clint_req),
        .rd_word_Q104H (clint_rd_word_Q104H),
        .host_rd_word  (host_clint_rd_word),
        .timer_irq     (clint_timer_irq),
        .sw_irq        (clint_sw_irq),
        .mtime_value   (clint_mtime)
    );

    // RISC-V PLIC at N2L_PLIC_BASE_ADDR (MAS_plic.md): context 0 is hart 0 M,
    // context 1 is hart 0 S
    n2l_plic u_rv_plic (
        .clk           (clk),
        .rst           (rst_func_i),
        .ready_Q103H   (core2dmem_ready_Q103H),
        .req_Q103H     (plic_req_Q103H),
        .host_req      (host_plic_req),
        .rd_word_Q104H (plic_rd_word_Q104H),
        .host_rd_word  (host_plic_rd_word),
        .irq_sources   (plic_sources),
        .ctx_eip       (plic_ctx_eip)
    );

    // 16550 console at N2L_UART16550_BASE_ADDR (MAS_uart16550.md); TX bytes
    // leave at once (SIM_FAST_TX), the divisor stays functional for readback
    // and the receive timeout
    n2l_uart16550 #(
        .SIM_FAST_TX      (UART16550_SIM_FAST_TX),
        .DIVISOR_PRESCALE (UART16550_DIVISOR_PRESCALE),
        .EXACT_2M_DIVISOR6 (UART_EXACT_2M_DIVISOR6),
        .EXACT_2M_QUARTERS (UART_EXACT_2M_QUARTERS)
    ) u_rv_uart16550 (
        .clk           (clk),
        .rst           (rst_func_i),
        .ready_Q103H   (core2dmem_ready_Q103H),
        .req_Q103H     (uart_req_Q103H),
        .host_req      (host_uart_req),
        .rd_word_Q104H (uart_rd_word_Q104H),
        .host_rd_word  (host_uart_rd_word),
        .tx_ready(!UART_MEM_ENABLE || mux_con_ready),
        .tx_valid      (uart_tx_valid),
        .tx_byte       (uart_tx_byte),
        .rx_valid      (uart_rx_valid),
        .rx_byte       (uart_rx_byte),
        .phy_rx_frame_errors(console_rx_frame_errors),
        .mux_rx_dropped(hb_con_rx_dropped),
        .uart_irq      (uart_irq),
        .divisor       (console_divisor)
    );
    // The bit period the board PHY shifts at (20 bits: 65535 * 16 fits)
    assign console_bit_clks = 20'(console_divisor) * 20'(UART16550_DIVISOR_PRESCALE);

    generate
    if (UART_MEM_ENABLE) begin : g_uart_mem
        logic uart_runtime_q, uart_runtime_d;
        assign uart_runtime_d = uart_runtime_q || (retire_valid_Q105H &&
            retire_Q105H.pc >= 32'h8000_1000 && retire_Q105H.pc < 32'h8400_0000);
        `N2A_DFF_ARST_VAL(uart_runtime_q, uart_runtime_d, clk, uart_link_reset, '0)
        logic ep_hold, frame_start, frame_abort, header_valid, response_done;
        logic [7:0] command, response_status;
        logic req_valid, req_ready, req_write, rsp_valid, rsp_error;
        logic [31:0] req_address, req_data, rsp_data;
        logic [15:0] errors_q, errors_d, project_errors_q, project_errors_d;
        logic rx_error, project_rx_valid, project_rx_error, project_tx_ready;
        logic [7:0] project_rx_byte, project_tx_byte;
        logic project_tx_valid, runtime, legacy_owned;
        logic hold_reset;
        assign errors_d = console_rx_frame_errors;
        assign rx_error = console_rx_frame_errors != errors_q;
        `N2A_DFF_ARST_VAL(errors_q, errors_d, clk, uart_link_reset, '0)
        assign project_errors_d = project_errors_q + 16'(project_rx_error);
        `N2A_DFF_ARST_VAL(project_errors_q, project_errors_d, clk, uart_link_reset, '0)
        assign loader_rx_errors = project_errors_q;
        assign runtime = bench_record || (BOOT_DMA_ENABLE ? boot_dma_cpu_run : uart_runtime_q);
        assign project_tx_byte = runtime ? mux_tx_byte : BOOT_DMA_ENABLE ? loader_tx_byte : mux_tx_byte;
        assign project_tx_valid = runtime ? mux_tx_valid : BOOT_DMA_ENABLE ? loader_tx_valid : mux_tx_valid;
        assign mux_tx_ready = project_tx_ready && (runtime || !BOOT_DMA_ENABLE);
        assign loader_tx_ready = project_tx_ready && !runtime && BOOT_DMA_ENABLE && !loader_isolated;
        assign loader_rx_valid = project_rx_valid && !runtime && BOOT_DMA_ENABLE && !loader_isolated;
        assign loader_rx_byte = project_rx_byte;
        assign mux_rx_valid = project_rx_valid && (runtime || !BOOT_DMA_ENABLE);
        assign mux_rx_byte = project_rx_byte;
        n2l_uart_mem_link u_link (
            .clk(clk), .rst(uart_link_reset), .runtime(runtime),
            .runtime_idle(mux_idle && !bus_host_inflight && hb_host_req.cmd == n2l_pkg::MEM_CMD_NONE),
            .bench_session(bench_hold), .admission_blocked(bench_block), .tx_block(bench_tx_block),
            .rx_byte(console_rx_byte), .rx_valid(console_rx_valid), .rx_error(rx_error),
            .tx_byte(console_tx_byte), .tx_valid(console_tx_valid), .tx_ready(console_tx_ready),
            .project_tx_byte(project_tx_byte), .project_tx_valid(project_tx_valid),
            .project_tx_ready(project_tx_ready), .project_rx_byte(project_rx_byte),
            .project_rx_valid(project_rx_valid), .project_rx_error(project_rx_error),
            .legacy_owned(legacy_owned), .hold_req(ep_hold), .held(bench_held),
            .frame_start(frame_start), .frame_abort(frame_abort), .header_valid(header_valid),
            .response_done(response_done), .command(command), .response_status(response_status),
            .req_valid(req_valid), .req_ready(req_ready), .req_write(req_write),
            .req_address(req_address), .req_data(req_data),
            .rsp_valid(rsp_valid), .rsp_error(rsp_error), .rsp_data(rsp_data)
        );
        n2l_uart_mem_epoch u_epoch (
            .clk(clk), .rst(uart_link_reset), .ep_hold(ep_hold),
            .frame_start(frame_start), .frame_abort(frame_abort), .header_valid(header_valid),
            .response_done(response_done), .command(command), .response_status(response_status),
            .rx_valid(console_rx_valid), .rx_error(rx_error), .tx_drained(console_tx_drained),
            .rx_idle(console_rx_idle), .coherent_held(bench_held),
            .transactions_drained(bench_mem_drained && !bench_port_busy), .memory_safe(warm_memory_safe),
            .pixel_reset_ack(pixel_ack), .caches_initialized(icache_init_done && dcache_init_done),
            .engine_ready(sdram_engine_ready), .hold_req(bench_hold), .quiesce(bench_quiesce),
            .functional_reset(bench_reset), .admission_blocked(bench_block),
            .bench_record(bench_record), .bench_run(bench_run), .failed(bench_epoch_failed),
            .tx_block(bench_tx_block)
        );
        assign hold_reset = uart_link_reset || bench_reset;
        n2l_uart_mem_hold u_hold (
            .clk(clk), .rst(hold_reset), .hold_req(bench_hold),
            .cpu_held(debug_halt_ack || cpu_reset),
            .caches_drained(icache_drained && dcache_drained),
            .memory_drained(bench_mem_drained && (sdram_idle || bench_quiesce)),
            .caches_initialized(icache_init_done && dcache_init_done), .port_busy(bench_port_busy),
            .halt_req(bench_halt), .clean_start(bench_clean), .cache_reset(bench_cache_reset),
            .held(bench_held), .failed(bench_hold_failed)
        );
        n2l_uart_mem_port u_port (
            .clk(clk), .rst(uart_link_reset), .held(bench_held),
            .req_valid(req_valid), .req_ready(req_ready), .req_write(req_write),
            .req_address(req_address), .req_data(req_data),
            .rsp_valid(rsp_valid), .rsp_error(rsp_error), .rsp_data(rsp_data), .busy(bench_port_busy),
            .ram_valid(bench_ram_valid), .ram_write(bench_ram_write), .ram_address(bench_ram_address),
            .ram_data(bench_ram_data), .ram_mask(bench_ram_mask), .ram_ready(bench_ram_ready),
            .ram_response(bench_ram_response), .ram_idle(sdram_idle), .ram_line(sdram_resp_data),
            .screen_req(bench_screen_req), .screen_ready(bench_screen_ready), .screen_rsp(bench_screen_rsp)
        );
        `N2A_ASSERT_CLOCKED_ARST_FATAL(clk, uart_link_reset,
            !(legacy_owned && bench_preboot), "legacy and bench loader owners overlap")
    end else begin : g_no_uart_mem
        logic unused_bench_inputs;
        assign unused_bench_inputs = ^{console_tx_ready, console_tx_drained, console_rx_idle,
            loader_tx_valid, loader_tx_byte, pixel_ack, crossing_drained, bench_mem_drained,
            bench_port_busy, bench_tx_block, bench_ram_response, mux_idle,
            bench_screen_ready, bench_screen_rsp};
        assign console_tx_valid = mux_tx_valid;
        assign console_tx_byte = mux_tx_byte;
        assign mux_tx_ready = 1'b1;
        assign mux_rx_valid = console_rx_valid;
        assign mux_rx_byte = console_rx_byte;
        assign loader_tx_ready = 1'b0;
        assign loader_rx_valid = 1'b0;
        assign loader_rx_byte = '0;
        assign loader_rx_errors = '0;
        assign bench_hold = 1'b0;
        assign bench_halt = 1'b0;
        assign bench_clean = 1'b0;
        assign bench_cache_reset = 1'b0;
        assign bench_held = 1'b0;
        assign bench_quiesce = 1'b0;
        assign bench_reset = 1'b0;
        assign bench_block = 1'b0;
        assign bench_record = 1'b0;
        assign bench_run = 1'b0;
        assign bench_tx_block = 1'b0;
        assign bench_port_busy = 1'b0;
        assign bench_hold_failed = 1'b0;
        assign bench_epoch_failed = 1'b0;
        assign bench_ram_valid = 1'b0;
        assign bench_ram_write = 1'b0;
        assign bench_ram_address = '0;
        assign bench_ram_data = '0;
        assign bench_ram_mask = '0;
        assign bench_screen_req = '0;
    end
    endgenerate

    // UART host bridge (hostbridge/HAS.md): the console wire carries the
    // 16550 bytes and 0xA5-framed host packets; the bridge reads vga_text and
    // accesses run-mode memory through the SoC's own host port
    n2l_uart_mux #(.FAST (UART16550_SIM_FAST_TX),
                   .EXACT_2M_DIVISOR6 (UART_EXACT_2M_DIVISOR6),
                   .EXACT_2M_QUARTERS (UART_EXACT_2M_QUARTERS)) u_n2l_uart_mux (
        .clk            (clk),
        .rst            (rst_func_i),
        .bit_clks       (console_bit_clks),
        .escape_i       (hb_owned),
        .con_tx_ready(mux_con_ready),
        .con_tx_valid   (uart_tx_valid),
        .con_tx_byte    (uart_tx_byte),
        .con_rx_valid   (uart_rx_valid),
        .con_rx_byte    (uart_rx_byte),
        .phy_tx_valid   (mux_tx_valid),
        .phy_tx_byte    (mux_tx_byte),
        .phy_tx_ready(mux_tx_ready), .project_idle(mux_idle),
        .phy_rx_valid   (mux_rx_valid),
        .phy_rx_byte    (mux_rx_byte),
        .pkt_rx_valid   (hb_pkt_rx_valid), .bulk_rx_valid(bulk_rx_valid), .bulk_rx_byte(bulk_rx_byte), .bulk_rx_abort(bulk_rx_abort), .bulk_rx_fault(bulk_rx_fault), .bulk_rx_admit(bulk_rx_admit), .bulk_rx_cancel(bulk_rx_cancel),
        .pkt_rx_bytes   (hb_pkt_rx_bytes),
        .pkt_rx_flush   (hb_pkt_rx_flush_unused),
        .pkt_tx_busy    (hb_pkt_tx_busy),
        .pkt_tx_valid   (hb_pkt_tx_valid),
        .pkt_tx_byte    (hb_pkt_tx_byte),
        .pkt_tx_ready   (hb_pkt_tx_ready),
        .con_tx_dropped (hb_con_tx_dropped_unused),
        .con_rx_dropped (hb_con_rx_dropped),
        .char_clks      (hb_char_clks_unused)
    );

    // Shared host window (64 KiB on-chip, read/write from both sides) and the drop
    // mailbox (hostbridge/HAS.md): device windows like the VGA RAM
    n2l_hostwin u_n2l_hostwin (
        .clk               (clk),
        .rst               (rst_func_i),
        .ready_Q103H       (core2dmem_ready_Q103H),
        .win_req_Q103H     (hostwin_req_Q103H),
        .mbx_req_Q103H     (mailbox_req_Q103H),
        .win_rd_word_Q104H (hostwin_rd_word_Q104H),
        .mbx_rd_word_Q104H (mailbox_rd_word_Q104H),
        .host_win_req      (host_hostwin_req),
        .host_mbx_req      (host_mailbox_req),
        .host_win_rd_word  (host_hostwin_rd_word),
        .host_mbx_rd_word  (host_mailbox_rd_word),
        .mailbox_irq       (mailbox_irq)
    );

    n2l_hostbridge #(
        .TOKEN_TIMEOUT_CYCLES (2 * SOC_CLK_HZ)
    ) u_n2l_hostbridge (
        .clk          (clk),
        .rst          (rst_func_i),
        .pkt_rx_valid (hb_pkt_rx_valid), .bulk_rx_valid(bulk_rx_valid), .bulk_rx_byte(bulk_rx_byte), .bulk_rx_abort(bulk_rx_abort), .bulk_rx_fault(bulk_rx_fault), .bulk_rx_admit(bulk_rx_admit), .bulk_rx_cancel(bulk_rx_cancel),
        .pkt_rx_bytes (hb_pkt_rx_bytes),
        .pkt_tx_busy  (hb_pkt_tx_busy),
        .pkt_tx_valid (hb_pkt_tx_valid),
        .pkt_tx_byte  (hb_pkt_tx_byte),
        .pkt_tx_ready (hb_pkt_tx_ready),
        .host_req     (hb_host_req),
        .host_req_ready (host_mem_req_ready),
        .host_resp    (host_mem_resp),
        .owned        (hb_owned),
        .token        (hb_token_unused)
    );

    // VGA text console at N2L_N2L_VGA_BASE_ADDR (MAS_vga.md): control
    // registers, character RAM, and font RAM on the bus side; the scan-out
    // runs on vga_pix_clk with its own synchronized reset
    n2l_vga #(.SCANOUT_ENABLE (VGA_ENABLE)) u_n2l_vga (
        .pixel_reset_ack(pixel_reset),
        .clk           (clk),
        .rst           (rst_func_i),
        .ready_Q103H   (core2dmem_ready_Q103H),
        .req_Q103H     (vga_req_Q103H),
        .host_req      (host_vga_req),
        .rd_word_Q104H (vga_rd_word_Q104H),
        .host_rd_word  (host_vga_rd_word),
        .pix_clk       (vga_pix_clk),
        .vga_hsync     (vga_hsync),
        .vga_vsync     (vga_vsync),
        .vga_r         (vga_r),
        .vga_g         (vga_g),
        .vga_b         (vga_b)
    );

    // Receive-only PS/2 keyboard at N2L_N2L_PS2_BASE_ADDR (wiki/src/nand2linux/input/HAS.md):
    // the bus's one-shot request is presented already qualified by
    // ready_Q103H and the response slot drains under the same ready_Q103H, so
    // presentation is acceptance (request_ready is 1 outside reset, asserted
    // below); DATA pops at that edge, the registered response answers the
    // Q104H slot and holds with it through a stall. The receiver times its
    // 200 us frame timeout at SOC_CLK_HZ.
    n2a_jtag_keyboard u_jtag_keyboard (
        .clk_i(clk), .reset_i(rst_func_i), .tck_i(jtag_tck), .ir_i(jtag_ir),
        .capture_i(jtag_capture), .shift_i(jtag_shift), .update_i(jtag_update),
        .update_ir_i(jtag_update_ir), .tdi_i(jtag_tdi), .tdo_o(jtag_tdo),
        .inject_valid_o(jtag_inject_valid), .inject_byte_o(jtag_inject_byte),
        .inject_ready_i(jtag_inject_ready));

    n2l_ps2 #(.CLOCK_HZ (SOC_CLK_HZ)) u_n2l_ps2 (
        .clk_i              (clk),
        .reset_i            (rst_func_i),
        .ps2_clk_i          (ps2_clk),
        .ps2_data_i         (ps2_data),
        .request_valid_i    (ps2_req_Q103H.valid),
        .request_write_i    (ps2_req_Q103H.write),
        .request_register_i (ps2_req_Q103H.register_sel),
        .request_data_i     (ps2_req_Q103H.wr_data),
        .request_strobe_i   (ps2_req_Q103H.strobe),
        .request_ready_o    (ps2_request_ready),
        .response_valid_o   (ps2_response_valid),
        .response_error_o   (ps2_rd_error_Q104H),
        .response_data_o    (ps2_rd_word_Q104H),
        .response_ready_i   (core2dmem_ready_Q103H),
        .data_pending_o     (ps2_irq),
        .inject_valid_i     (jtag_inject_valid),
        .inject_byte_i      (jtag_inject_byte),
        .inject_ready_o     (jtag_inject_ready)
    );
    //----------------------------------------------------------
    // Warm-reset supervisor (wiki/src/nand2linux/reset/MAS.md) on the
    // N2L_N2L_WARM_RESET window; cold-reset domain only
    //----------------------------------------------------------

    // Readiness: both tag sweeps complete and the engine in IDLE after its
    // (re)initialisation; `initialized` alone rises at MODE entry
    // After a DMA-enabled warm reset the CPU caches stay held until a new
    // verified image releases the CPU. The reset supervisor can finish its
    // release wait once SDRAM is ready; cache sweeps follow CPU release.
    assign warm_cold_ready = sdram_engine_ready &&
                             ((BOOT_DMA_ENABLE && !boot_cpu_run) ||
                              (icache_init_done && dcache_init_done));
    // No admitted work remains anywhere: the core frozen with no memory
    // operation in flight, both caches drained, the controller empty, no host
    // transaction
    assign warm_producers_stopped = debug_halt_ack && icache_drained && dcache_drained &&
                                    mc_drained && !bus_host_inflight;

    n2l_warm_reset #(
        .QUIESCE_BOUND_CYCLES (WARM_QUIESCE_BOUND),
        .SAFE_BOUND_CYCLES    (WARM_SAFE_BOUND),
        .RESET_PULSE_CYCLES   (WARM_RESET_PULSE),
        .REINIT_BOUND_CYCLES  (WARM_REINIT_BOUND),
        .READY_BOUND_CYCLES   (WARM_READY_BOUND)
    ) u_n2l_warm_reset (
        .clk               (clk),
        .rst_cold          (rst),
        .ready_Q103H       (core2dmem_ready_Q103H),
        .req_Q103H         (warm_reset_req_Q103H),
        .host_req          (host_warm_reset_req),
        .rd_word_Q104H     (warm_reset_rd_word_Q104H),
        .host_rd_word      (host_warm_reset_rd_word),
        .cold_ready        (warm_cold_ready),
        .quiesce_req       (warm_quiesce_req),
        .producers_stopped (warm_producers_stopped),
        .mem_quiesce       (warm_mem_quiesce),
        .commit_pending    (warm_commit_pending),
        .memory_safe       (warm_memory_safe),
        .reset_commit      (warm_reset_commit),
        .rst_warm          (warm_rst),
        .reinit_done       (warm_reinit_done),
        .epoch_blocked     (warm_epoch_blocked),
        .warm_failed       (warm_failed),
        .warm_busy         (warm_busy)
    );
    assign platform_ready = warm_cold_ready;

    // Legacy packet-wire compatibility port remains idle; the real console
    // uses console_tx/rx_* and the board's n2l_uart_phy, unchanged above.
    assign uart_tx = 1'b1;

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR(n2l_bench_hold_failed_closed, clk, rst,
        bench_hold_failed |-> bench_halt && !bench_held)
    `N2A_ASSERT_ERROR(n2l_bench_epoch_failed_closed, clk, rst,
        bench_epoch_failed |-> bench_block && bench_hold)
    // PLIC source 1 is the console's line and nothing else: the PLIC's input
    // is the UART's output, and the external bit 1 never reaches it (the
    // registered view: the PLIC input and UART IIR describe the same
    // committed state, regardless of the external bit)
    `N2A_ASSERT_ERROR(n2l_soc_plic_source1_is_uart_irq, clk, rst,
                 (u_rv_plic.irq_sources[1] == u_rv_uart16550.uart_irq) &&
                 (u_rv_plic.irq_sources[1] == uart_irq))
    // Both registered UART IRQ and its IIR view reset in the functional epoch.
    `N2A_ASSERT_ERROR(n2l_soc_ext_source1_masked, clk, rst_func_i,
                 u_rv_plic.irq_sources[1] == u_rv_uart16550.irq_now)
    // PLIC source 2 is the PS/2 FIFO level (enable && nonempty) and nothing
    // else; the external bit 2 never reaches it
    `N2A_ASSERT_ERROR(n2l_soc_plic_source2_is_ps2_irq, clk, rst,
                 (u_rv_plic.irq_sources[n2l_pkg::N2L_PS2_PLIC_SOURCE] == u_n2l_ps2.data_pending_o) &&
                 (u_rv_plic.irq_sources[n2l_pkg::N2L_PS2_PLIC_SOURCE] == ps2_irq))
    // PLIC source 3 is the mailbox's pending level and nothing else
    `N2A_ASSERT_ERROR(n2l_soc_plic_source3_is_mailbox_irq, clk, rst,
                 (u_rv_plic.irq_sources[n2l_pkg::N2L_MAILBOX_PLIC_SOURCE] == u_n2l_hostwin.mailbox_irq) &&
                 (u_rv_plic.irq_sources[n2l_pkg::N2L_MAILBOX_PLIC_SOURCE] == mailbox_irq))
    // The PS/2 handshake is one-shot by construction: a presented request is
    // accepted in its cycle, and the peripheral's response slot is occupied
    // exactly while the bus's Q104H slot is a PS/2 access
    `N2A_ASSERT_ERROR(n2l_soc_ps2_request_accepted_when_presented, clk, rst,
                 ps2_req_Q103H.valid |-> ps2_request_ready)
    `N2A_ASSERT_ERROR(n2l_soc_ps2_response_tracks_bus_slot, clk, rst,
                 ps2_response_valid == u_n2l_bus.core_ps2_Q104H)
    // RAM host writes are unsupported, independent of cache occupancy.
    // DV image loading is a separate reset-epoch model interface.
    `N2A_ASSERT_ERROR_NEVER(n2l_soc_host_ram_write_unsupported, clk, rst,
                       host_ram_req.wr_en)
    // With the caches enabled no store reaches the RAM directly (write-back);
    // in bypass every store is the bus's RAM write
    `N2A_ASSERT_ERROR(n2l_soc_dcache_write_path, clk, rst,
                 caches_enable ? !ram_wr_req_Q103H.wr_en
                               : ((ram_wr_req_Q103H.wr_en == ram_req_Q103H.wr_en) &&
                                  (!ram_req_Q103H.wr_en ||
                                   ((ram_wr_req_Q103H.word_idx == ram_req_Q103H.word_idx) &&
                                    (ram_wr_req_Q103H.wr_word == ram_req_Q103H.wr_word) &&
                                    (ram_wr_req_Q103H.lane_wr_en == ram_req_Q103H.lane_wr_en)))))
    // Direct wiring replaces backend exclusion. Case equality preserves the
    // constant-true steering invariant even for unknown payload bits.
    `N2A_ASSERT_ERROR(n2l_soc_backend_steering, clk, rst,
                 (sdram_fetch_line_req === mem_fetch_line_req) &&
                 (sdram_data_line_req === mem_data_line_req) &&
                 (sdram_fill_line_req === mem_fill_line_req) &&
                 (sdram_wr_req_Q103H === ram_wr_req_Q103H) &&
                 (sdram_wr_line_req === ram_wr_line_req))
    // A bootrom-window read never reaches the RAM backends
    `N2A_ASSERT_ERROR_NEVER(n2l_soc_rom_line_to_memory, clk, rst,
                       (rom_fetch_hit && mem_fetch_line_req.valid) ||
                       (rom_data_hit && mem_data_line_req.valid) ||
                       (rom_fill_hit && mem_fill_line_req.valid))
    // A host RAM read is answered through the data cache adapter
    `N2A_ASSERT_ERROR(n2l_soc_host_read_through_dcache, clk, rst,
                 host_ram_rd_done |-> $past(host_ram_req.rd_en, 1) || $past(host_ram_req.rd_en, 2) ||
                                      $past(host_ram_req.rd_en, 3) || $past(host_ram_req.rd_en, 4) ||
                                      u_rv_dcache.host_pending_Q1H)
    // Warm reset: the composed quarantine and stop invariants of the
    // reset MAS. At the commit the controller is empty and the engine parked
    // (no operation in flight, no response owed); from the commit until
    // readiness no engine response or controller request appears, so the
    // epoch mask never hides a legitimate transaction; the stop term implies
    // no same-edge admission from either cache; the functional reset never
    // overlaps the commit cycle. The engine's cold-only reset is its
    // unchanged .rst (sdram_rst) binding above, not an assertion.
    `N2A_ASSERT_ERROR(n2l_soc_warm_commit_when_empty, clk, rst,
                 warm_reset_commit |-> (mc_drained && !sdram_req_valid && !sdram_resp_valid))
    `N2A_ASSERT_ERROR(n2l_soc_warm_epoch_quiet, clk, rst,
                 warm_epoch_blocked |-> (!sdram_resp_valid && !sdram_req_valid))
    `N2A_ASSERT_ERROR(n2l_soc_warm_stop_no_admission, clk, rst,
                 warm_producers_stopped |-> !(fetch_line_req.valid || data_line_req.valid || fill_line_req.valid ||
                                             ram_wr_req_Q103H.wr_en || ram_wr_line_req.valid))
    `N2A_ASSERT_ERROR_NEVER(n2l_soc_warm_rst_with_commit, clk, rst, warm_rst && warm_reset_commit)
    `N2A_ASSERT_ERROR_NEVER(n2l_soc_boot_dma_cpu_memory_quiet, clk, rst,
                       BOOT_DMA_ENABLE && !boot_cpu_run &&
                       (sdram_req_valid || sdram_writes_pending ||
                        fetch_line_req.valid || data_line_req.valid ||
                        fill_line_req.valid || ram_wr_req_Q103H.wr_en ||
                        ram_wr_line_req.valid))
    `N2A_ASSERT_ERROR(n2l_soc_boot_dma_warm_rearms_loader, clk, rst,
                 (BOOT_DMA_ENABLE && warm_rst) |-> !boot_cpu_run)
    `N2A_ASSERT_ERROR(n2l_soc_boot_dma_failed_epoch_holds_cpu, clk, rst,
                 (BOOT_DMA_ENABLE && warm_failed && warm_epoch_blocked) |-> !boot_cpu_run)

endmodule
