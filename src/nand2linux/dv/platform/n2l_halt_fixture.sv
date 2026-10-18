// Halt/resume redirect regression adapter for the cached SoC (cocotb).
//
// A DV-only public-port composition of the unchanged n2l_soc over the
// pin-level n2l_sdram_model: the same product closure the loader smoke
// exercises (caches, memory controller, SDRAM controller, bus, devices),
// with complete observation of the debug halt handshake, the Q105H retire
// record and the host response, so that the halt_checks.py oracle (the
// independent reviewer's reproducer and the redirect-kind x gap x request-delay
// effect-equivalence matrix) runs on the canonical implementation. No DUT
// internal is forced. Warm-reset DV additionally exports narrowly named
// read-only source hierarchy taps and pre-edge snapshots; Python consumes
// only these public ports, never generated simulator internals.
//
// Composition decisions (wiki/src/nand2linux/platform/DV.md "Halt/resume
// redirect regression"):
//   SDRAM backend    the canonical system has no flat RAM or packet host.
//                    Host writes through host_mem_req do not load SDRAM:
//                    the image is
//                    loaded into the SDRAM model through its backdoor, under
//                    reset, by this fixture's image_load port. The host port
//                    is still exposed for reads (through the data cache) and
//                    for its status, unused by the halt oracle.
//   BOOT_ROM_ENABLE = 0 by default; n2l_rom_shell_fixture alone selects 1.
//                    The halt programs link at the RAM base 0x8000_0000
//                    where the 4 KiB boot ROM overlay would intercept every
//                    fetch; the overlay is verified by the boot ROM contract
//                    and loader smoke, plus the separate full ROM-shell gate.
//   VGA_ENABLE = 0   selects SCANOUT_ENABLE 0 on the still-instantiated
//                    n2l_vga: its window registers and RAMs remain, the
//                    raster scan-out is not generated and the lanes are tied off.
//   SDRAM profile    the package's 25 MHz defaults (refresh 160/195, capture
//                    CL2 = the model's CL); the board's 62/97/CL-1 are a
//                    separate obligation.
// Every image load (each halt case) asserts SoC reset, reinitializes the
// model's protocol state through its DV-only reinitialize() (the part has no
// reset pin; the controller restarts its power-up sequence and must again
// satisfy the model's power-up/refresh/mode checks) and writes the word hex
// image into the model's storage. Storage persists across loads (no clear on
// reset). The driver protocol: image_path is a packed
// big-endian filename (at most 512 bytes), image_load under reset, image_loaded
// the next edge. Word hex format: an optional `@<word index>` line then one
// eight-digit hex word per line, as linux_driver.load_words writes it.

`include "src/common/rtl/macros.vh"

module n2l_halt_fixture #(
    // Only the separate ROM-shell composition overrides this default.
    parameter bit BOOT_ROM_ENABLE = 1'b0,
    parameter bit SDRAM_FAST = 1'b0,
    parameter bit DV_PS2_INPUTS = 1'b0,
    // Per-side cache geometry (n2l_soc): the product default is 16 KiB per
    // side; a set width of 6 selects the small (4 KiB) eviction-pressure
    // profile of that side
    parameter int ICACHE_SET_ADRS_WIDTH = n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int ICACHE_WAY_WIDTH      = n2l_cache_pkg::ICACHE_WAY_WIDTH,
    parameter int DCACHE_SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int DCACHE_WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH
) (
    output bit          clk,
    input  logic        rst,
    input  logic        dv_ps2_clk, dv_ps2_data,
    input  logic        halt,
    output logic        halted,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    output logic        tx_valid,
    output logic [7:0]  tx_byte,
    input  logic [1:0]  host_cmd,
    input  logic [31:0] host_address,
    input  logic [31:0] host_data,
    input  logic [3:0]  host_mask,
    output logic [7:0]  host_status,
    output logic [31:0] host_read_data,
    input  logic        image_load,
    input  logic [4095:0] image_path,
    output logic        image_loaded,
    output int          image_words,
    output logic [11:0] perf_events,
    output logic [63:0] cycles,
    output logic [63:0] retire_count,
    output logic        retire_valid,
    output n2l_pkg::t_retire retire,
    output logic [2047:0] retire_tail,
    output logic [69:0] csr_observe,
    output logic [31:0] memset_code_base, memset_code_end,
    output logic [191:0] memset_registers, memset_inside_registers,
    output logic [5:0] memset_known, memset_inside_known,
    output logic [127:0] memset_entry_registers,
    output logic [3:0] memset_entry_known,
    output logic memset_entry_seen, memset_inside_seen,
    output logic [63:0] memset_entry_cycle, memset_entry_count,
    output logic [63:0] memset_inside_cycle, memset_inside_count,
    output logic [31:0] memset_inside_pc,
    output logic [31:0] console_count,
    output logic [7:0]  console_byte,
    output logic [19:0] console_bit_clks,
    output logic        boot_rom_enabled,
    output logic        sdram_initialized,
    // Warm reset: the SoC's functional reset level, supervisor levels,
    // readiness, and the device CKE pin (never lowered by a warm reset)
    output logic        rst_func,
    output logic        warm_busy,
    output logic        warm_failed,
    output logic        platform_ready,
    // Warm-reset passive phase witnesses: bit0 LR reservation, bit1 live walker,
    // bit2 queued MC writeback (not merely a write already issued on pins).
    // Acceptance snapshots use pre-NBA values.
    output logic [3:0]  warm_live,
    output logic [3:0]  warm_accept_live,
    output int          warm_accept_count,
    output int          warm_accept_writes,
    output logic        warm_first_seen,
    output n2l_pkg::t_retire warm_first_retire,
    // Pre-NBA drain event: bit order is owned by reset/DV.md. Counters are
    // sampled BEFORE consuming this event; the next sample must count it.
    output logic [16:0] warm_drain_sample,
    output logic [31:0] warm_drain_evictions, warm_drain_posts,
    output logic        dram_cke_o,
    output int          model_refreshes,
    output int          model_reads,
    output int          model_writes,
    output int          model_unwritten,
    // The model's last column command: count, type and line byte offset
    // (RAM-relative). Sampled by the oracle once per clock, 1 ns after the
    // falling edge, i.e. after the device edge (DRAM_CLK = ~clk) of that cycle.
    output int          sdram_event_count,
    output logic        sdram_event_write,
    output int          sdram_event_offset,
    // Read-only copies of the public SoC/device wires, for G2 burst witnesses.
    output logic [12:0] sdram_pin_address,
    output logic [1:0] sdram_pin_bank,
    output logic [3:0] sdram_pin_mask,
    output logic [31:0] sdram_pin_data,
    output logic [2:0] sdram_pin_command,
    output logic sdram_pin_clock, sdram_pin_cke, sdram_pin_cs_n
);
    logic unused_628_loader_tx_ready_0;
    logic unused_628_loader_rx_valid_1;
    logic [7:0] unused_628_loader_rx_byte_2;
    logic [15:0] unused_628_loader_rx_errors_3;
    logic unused_628_loader_isolated_4;
    logic unused_628_uart_link_reset_5;

    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

    // This fixture carries the only procedural delays of its closure (the clock
    // and the oracle's sampling offset); its time unit and precision are
    // declared here, not inherited from source order
    timeunit 1ns;
    timeprecision 1ps;

    // Passive PMON events; bit mapping belongs to performance/store_miss_events.py.
    assign perf_events[0] = u_n2l_soc.u_rv_cpu.pmon_events.ifetch_wait;
    assign perf_events[1] = u_n2l_soc.u_rv_cpu.pmon_events.data_hold;
    assign perf_events[2] = u_n2l_soc.u_rv_cpu.pmon_events.data_admission_hold;
    assign perf_events[3] = u_n2l_soc.u_rv_cpu.pmon_events.icache_queue_blocked;
    assign perf_events[4] = u_n2l_soc.u_rv_cpu.pmon_events.dcache_fill_blocked;
    assign perf_events[5] = u_n2l_soc.u_rv_cpu.pmon_events.dcache_read_miss;
    assign perf_events[6] = u_n2l_soc.u_rv_cpu.pmon_events.dcache_write_miss;
    assign perf_events[7] = u_n2l_soc.u_rv_cpu.pmon_events.dcache_refill;
    assign perf_events[8] = u_n2l_soc.u_rv_cpu.pmon_events.dcache_writeback;
    assign perf_events[9] = u_n2l_soc.u_rv_cpu.pmon_events.mem_backpressure;
    assign perf_events[10] = u_n2l_soc.u_rv_cpu.pmon_events.mem_read_service;
    assign perf_events[11] = u_n2l_soc.u_rv_cpu.pmon_events.mem_write_pending;
    // Before-edge CSR association only: no counter or CSR response values.
    assign csr_observe = {u_n2l_soc.u_rv_cpu.ma_ctrl_Q103H.ready_Q103H,
        u_n2l_soc.u_rv_cpu.u_rv_csr.csr_req_valid_Q102H,
        u_n2l_soc.u_rv_cpu.u_rv_ctrl.trap_Q102H,
        u_n2l_soc.u_rv_cpu.u_rv_ctrl.ctrl_valid_Q105H,
        u_n2l_soc.u_rv_cpu.u_rv_ctrl.ctrl_valid_Q104H,
        u_n2l_soc.u_rv_cpu.u_rv_ctrl.ctrl_valid_Q103H,
        u_n2l_soc.u_rv_cpu.pc_Q102H, u_n2l_soc.u_rv_cpu.instruction_Q102H};

    import n2l_pkg::*;

    n2l_memset_shadow u_memset_shadow (
        .clk(clk), .rst(rst), .cycles(cycles), .retire_count(retire_count),
        .retire_valid(retire_valid), .rf_write_en(retire.rf_write_en),
        .rf_rd(retire.rf_rd), .rf_data(retire.rf_data),
        .pc(retire.pc), .instruction(retire.instruction), .trap(retire.trap),
        .code_base(memset_code_base), .code_end(memset_code_end),
        .registers(memset_registers), .known(memset_known),
        .entry_registers(memset_entry_registers), .entry_known(memset_entry_known),
        .entry_seen(memset_entry_seen), .entry_cycle(memset_entry_cycle), .entry_count(memset_entry_count),
        .inside_seen(memset_inside_seen), .inside_cycle(memset_inside_cycle), .inside_count(memset_inside_count),
        .inside_pc(memset_inside_pc), .inside_registers(memset_inside_registers), .inside_known(memset_inside_known)
    );

    // The default system clock: 25 MHz (40 ns)
    initial clk = 0;
    always #20ns clk = ~clk;

    logic soc_rst;
    if (SDRAM_FAST) begin : g_memory_reset_release
        n2l_reset_sync u_release (.clk(clk), .async_reset(rst), .rst(soc_rst));
    end else begin : g_legacy_reset_release
        assign soc_rst = rst;
    end

    bit clk_mem, clk_device;
    if (SDRAM_FAST) begin : g_fast_clocks
        // CPU rises at 20+40k ns; memory rises at 10k ns.
        initial clk_mem = 1;
        always #5ns clk_mem = ~clk_mem;
        initial begin
            clk_device = 0;
            #7ns;
            forever begin
                clk_device = 1;
                #5ns;
                clk_device = 0;
                #5ns;
            end
        end
    end else begin : g_legacy_clocks
        assign clk_mem = clk;
        assign clk_device = ~clk;
    end

    // SDRAM pins between the SoC and the model
    logic [12:0] dram_addr;
    logic [1:0]  dram_ba;
    logic        dram_cas_n, dram_cke, dram_clk, dram_cs_n, dram_ras_n, dram_we_n;
    logic [3:0] dram_dqm;
    tri   [31:0] dram_dq;

    assign sdram_pin_address = dram_addr;
    assign sdram_pin_bank = dram_ba;
    assign sdram_pin_mask = dram_dqm;
    assign sdram_pin_data = dram_dq;
    assign sdram_pin_command = {dram_ras_n, dram_cas_n, dram_we_n};
    assign sdram_pin_clock = dram_clk;
    assign sdram_pin_cke = dram_cke;
    logic sdram_fast_profile /* verilator public_flat_rd */;
    assign sdram_fast_profile = SDRAM_FAST;
    assign sdram_pin_cs_n = dram_cs_n;

    t_host_mem_req  host_req;
    t_host_mem_resp host_resp;
    logic           unused_host_ready, unused_uart_tx, unused_uart_irq, unused_hsync, unused_vsync;
    logic           unused_boot_dma_ready, unused_boot_dma_valid;
    logic           unused_boot_dma_drained, unused_boot_dma_fault, unused_boot_cpu_run;
    logic           unused_boot_dma_sdram_idle;
    logic [127:0]   unused_boot_dma_data;
    logic [3:0]     unused_r, unused_g, unused_b;

    assign host_req = '{cmd: t_mem_cmd'(host_cmd), address: host_address,
                        wr_data: host_data, byte_en: host_mask};
    assign host_status    = host_resp.status;
    assign host_read_data = host_resp.rd_data;
    assign boot_rom_enabled = BOOT_ROM_ENABLE;

    // Read-only diagnostic taps, not a product interface or control hook.
    // Bit 3: an accepted D fill owner (registered) has not yet returned.
    assign warm_live = {|u_n2l_soc.u_rv_dcache.fill_owned,
                        u_n2l_soc.u_n2l_mem_ctrl.wb_nonempty,
                        u_n2l_soc.u_rv_cpu.mmu_Q102H.busy,
                        u_n2l_soc.u_rv_cpu.u_rv_ma.u_rv_atomic.reservation_valid};
    always @(posedge clk) begin
        warm_drain_sample <= {rst, rst_func,
            u_n2l_soc.ram_wr_req_Q103H.wr_en, u_n2l_soc.fill_line_req.valid,
            u_n2l_soc.data_line_req.valid, u_n2l_soc.fetch_line_req.valid,
            u_n2l_soc.ram_wr_line_req.valid, u_n2l_soc.u_rv_dcache.evict_request,
            u_n2l_soc.u_rv_dcache.write_complete, u_n2l_soc.u_rv_dcache.cache2core_rsp.valid,
            u_n2l_soc.u_rv_dcache.iss_valid_Q3H, u_n2l_soc.u_rv_dcache.iss_valid_Q2H,
            u_n2l_soc.u_rv_dcache.fill_installing_Q3H,
            u_n2l_soc.mc_drained, u_n2l_soc.dcache_drained,
            u_n2l_soc.warm_producers_stopped, warm_busy};
        warm_drain_evictions <= u_n2l_soc.u_rv_dcache.evict_count;
        warm_drain_posts <= u_n2l_soc.u_n2l_mem_ctrl.line_write_count;
    end
    always @(posedge clk) begin
        if (rst) begin
            warm_accept_count <= 0;
            warm_accept_live <= '0;
            warm_accept_writes <= 0;
        end else if (u_n2l_soc.u_n2l_warm_reset.request_accept) begin
            warm_accept_count <= warm_accept_count + 1;
            warm_accept_live <= warm_live;
            // The SDRAM model updates writes at the preceding device edge.
            // Commands before request acceptance cannot count as warm drain.
            warm_accept_writes <= model_writes;
        end
        if (rst_func) begin
            warm_first_seen <= 1'b0;
            warm_first_retire <= '0;
        end else if (!warm_first_seen && retire_valid) begin
            // Same pre-edge public retirement event as retire_count/tail.
            warm_first_seen <= 1'b1;
            warm_first_retire <= retire;
        end
    end

    logic unused_jtag_tdo;
    n2l_soc #(
        .SDRAM_FAST        (SDRAM_FAST),
        .BOOT_ROM_ENABLE   (BOOT_ROM_ENABLE),
        .CACHES_ENABLE     (1'b1),
        .ICACHE_SET_ADRS_WIDTH (ICACHE_SET_ADRS_WIDTH),
        .ICACHE_WAY_WIDTH      (ICACHE_WAY_WIDTH),
        .DCACHE_SET_ADRS_WIDTH (DCACHE_SET_ADRS_WIDTH),
        .DCACHE_WAY_WIDTH      (DCACHE_WAY_WIDTH),
        .VGA_ENABLE        (1'b0)
    ) u_n2l_soc (
        .clk                (clk),
        .clk_mem(clk_mem), .clk_sdram(clk_device),
        .rst                (soc_rst),
        .debug_halt_req     (halt),
        .debug_pc_rst       (1'b0),
        .debug_halt_ack     (halted),
        .uart_rx            (1'b1),
        .uart_tx            (unused_uart_tx),
        .ext_irq_sources    ('0),
         .console_tx_ready(1'b1), .console_tx_drained(1'b1), .console_rx_idle(1'b1),
        .loader_tx_valid(1'b0), .loader_tx_byte(8'b0), .loader_tx_ready(unused_628_loader_tx_ready_0),
        .loader_rx_valid(unused_628_loader_rx_valid_1), .loader_rx_byte(unused_628_loader_rx_byte_2), .loader_rx_errors(unused_628_loader_rx_errors_3), .loader_isolated(unused_628_loader_isolated_4), .uart_link_reset(unused_628_uart_link_reset_5),
        .console_tx_valid   (tx_valid),
        .console_tx_byte    (tx_byte),
        .console_rx_valid   (rx_valid),
        .console_rx_byte    (rx_byte),
        .console_rx_frame_errors(16'd0),
        .uart_irq           (unused_uart_irq),
        .console_bit_clks   (console_bit_clks),
        .vga_pix_clk        (1'b0),
        .vga_hsync          (unused_hsync),
        .vga_vsync          (unused_vsync),
        .vga_r              (unused_r),
        .vga_g              (unused_g),
        .vga_b              (unused_b),
        // Existing targets retain idle pins. Only the explicitly opted-in
        // software consumer drives a real serial receiver through public pins.
        .jtag_tck(1'b0), .jtag_tdi(1'b0), .jtag_tdo(unused_jtag_tdo), .jtag_ir(2'b0),
        .jtag_capture(1'b0), .jtag_shift(1'b0), .jtag_update(1'b0), .jtag_update_ir(1'b0),
        .ps2_clk            (DV_PS2_INPUTS ? dv_ps2_clk : 1'b1),
        .ps2_data           (DV_PS2_INPUTS ? dv_ps2_data : 1'b1),
        .host_mem_req       (host_req),
        .host_mem_req_ready (unused_host_ready),
        .host_mem_resp      (host_resp),
        .boot_dma_req_valid (1'b0),
        .boot_dma_req_write (1'b0),
        .boot_dma_req_address('0),
        .boot_dma_req_data  ('0),
        .boot_dma_req_mask  ('0),
        .boot_dma_req_ready (unused_boot_dma_ready),
        .boot_dma_resp_valid(unused_boot_dma_valid),
        .boot_dma_resp_data (unused_boot_dma_data),
        .boot_dma_verified_release(1'b0),
        .boot_dma_drained   (unused_boot_dma_drained),
        .boot_dma_fault     (unused_boot_dma_fault),
        .boot_cpu_run       (unused_boot_cpu_run),
        .boot_dma_sdram_idle(unused_boot_dma_sdram_idle),
        .boot_record_valid (1'b0),
        .boot_record_generation('0),
        .boot_record_entry ('0),
        .boot_record_dtb   ('0),
        .retire_Q105H       (retire),
        .retire_valid_Q105H (retire_valid),
        .DRAM_ADDR          (dram_addr),
        .DRAM_BA            (dram_ba),
        .DRAM_CAS_N         (dram_cas_n),
        .DRAM_CKE           (dram_cke),
        .DRAM_CLK           (dram_clk),
        .DRAM_CS_N          (dram_cs_n),
        .DRAM_DQ            (dram_dq), .DRAM_DQ_i('0), .DRAM_DQ_o(unused_split_dq_output), .DRAM_DQ_oe(unused_split_dq_enable),
        .DRAM_DQM          (dram_dqm),
        .DRAM_RAS_N         (dram_ras_n),
        .DRAM_WE_N          (dram_we_n),
        .sdram_initialized  (sdram_initialized),
        .rst_func           (rst_func),
        .warm_busy          (warm_busy),
        .warm_failed        (warm_failed),
        .platform_ready     (platform_ready)
    );
    assign dram_cke_o = dram_cke;

    // Never-written halfwords read the poison and are counted, not fatal: the
    // instruction fetch buffer may read the line after a short program's end
    n2l_sdram_model #(.ALLOW_UNWRITTEN (1'b1), .CLOCK_HZ(SDRAM_FAST ? n2l_sdram_pkg::SDRAM_FAST_CLOCK_HZ : n2l_sdram_pkg::SDRAM_CLOCK_HZ), .IO_DELAY_PS(SDRAM_FAST ? 12000 : 0)) u_n2l_sdram_model (
        .rst (soc_rst), .dram_clk (dram_clk), .addr (dram_addr), .bank (dram_ba),
        .ras_n (dram_ras_n), .cas_n (dram_cas_n), .we_n (dram_we_n), .cke (dram_cke), .cs_n (dram_cs_n),
        .dqm (dram_dqm), .dq (dram_dq),
        .refreshes (model_refreshes), .reads (model_reads), .writes (model_writes),
        .unwritten_reads (model_unwritten),
        .event_count (sdram_event_count), .event_write (sdram_event_write), .event_offset (sdram_event_offset)
    );

    //----------------------------------------------------------
    // Image load: word hex into the SDRAM model, under reset only
    //----------------------------------------------------------

    // Word hex grammar (what linux_driver.load_words writes): an address line
    // `@` + 1..8 hex digits giving a WORD index, and word lines of exactly 8
    // hex digits; trailing CR/LF only. Every token is validated as text and the
    // word index is range-checked against the RAM window BEFORE it is
    // multiplied into a byte offset, so an overlong, signed, malformed or
    // out-of-range address is rejected instead of wrapping (e.g. `@40000000`
    // would otherwise alias word 0 after 32-bit overflow).
    localparam int RAM_WORDS = N2L_RAM_SIZE_BYTES / 4;

    // Strip trailing "\n" / "\r"; return the token
    function automatic string token_of(input string line);
        int last;
        last = line.len();
        while (last > 0 && (line.getc(last - 1) == "\n" || line.getc(last - 1) == "\r")) last--;
        return (last == 0) ? "" : line.substr(0, last - 1);
    endfunction

    // `text` must be 1..max_digits hex digits (no sign, no prefix, no blanks);
    // the value is accumulated exactly in 32 bits (max_digits <= 8)
    function automatic bit parse_hex(input string text, input int max_digits, output logic [31:0] value);
        byte c;
        value = '0;
        if (text.len() < 1 || text.len() > max_digits || max_digits > 8) return 1'b0;
        for (int i = 0; i < text.len(); i++) begin
            c = text.getc(i);
            // 8-bit character arithmetic throughout (the literal 10 is 8 bits
            // wide too), then the low nibble; each result is 0..15 by the guards
            if (c >= "0" && c <= "9")      value = {value[27:0], 4'(c - "0")};
            else if (c >= "a" && c <= "f") value = {value[27:0], 4'(c - "a" + 8'd10)};
            else if (c >= "A" && c <= "F") value = {value[27:0], 4'(c - "A" + 8'd10)};
            else return 1'b0;
        end
        return 1'b1;
    endfunction

    // Word index -> RAM-relative byte offset; the model's backdoor takes the
    // byte offset inside the 64 MiB window and splits the little-endian word
    function automatic void load_image(input string path);
        int          fd;
        int          word_index;
        int          words;
        logic [31:0] index_value;
        logic [31:0] word;
        string       line;
        string       tok;
        fd = $fopen(path, "r");
        if (fd == 0) $fatal(1, "n2l_halt_fixture: cannot open image %s", path);
        word_index = 0;
        words      = 0;
        while ($fgets(line, fd) != 0) begin
            tok = token_of(line);
            if (tok.len() == 0) continue;
            if (tok.getc(0) == "@") begin
                if (!parse_hex(tok.substr(1, tok.len() - 1), 8, index_value))
                    $fatal(1, "n2l_halt_fixture: malformed address line '%s'", tok);
                if (index_value >= 32'(RAM_WORDS))
                    $fatal(1, "n2l_halt_fixture: word index %0h outside the RAM window (%0h words)", index_value, RAM_WORDS);
                word_index = int'(index_value);
            end else begin
                if (!parse_hex(tok, 8, word) || tok.len() != 8)
                    $fatal(1, "n2l_halt_fixture: malformed word line '%s' (exactly 8 hex digits)", tok);
                if (word_index >= RAM_WORDS)
                    $fatal(1, "n2l_halt_fixture: image runs past the RAM window at word %0h", word_index);
                u_n2l_sdram_model.backdoor_write_word(n2l_sdram_pkg::SDRAM_ADDR_W'(word_index * 4), word);
                word_index++;
                words++;
            end
        end
        $fclose(fd);
        if (words == 0) $fatal(1, "n2l_halt_fixture: empty image %s", path);
        image_words = words;
    endfunction

    initial image_words = 0;

    always @(posedge clk) begin
        if (image_load) begin
            if (!rst) $fatal(1, "image load requires reset");
            u_n2l_sdram_model.reinitialize();
            load_image(string'(image_path));
            image_loaded <= 1;
        end else image_loaded <= 0;
        if (rst) begin
            cycles        <= 0;
            retire_count  <= 0;
            retire_tail   <= 0;
            console_count <= 0;
            console_byte  <= 0;
        end else begin
            cycles <= cycles + 1;
            if (retire_valid) begin
                retire_count <= retire_count + 1;
                retire_tail  <= {retire_tail[1983:0], retire.pc, retire.instruction};
            end
            if (tx_valid) begin
                console_count <= console_count + 1;
                console_byte  <= tx_byte;
            end
        end
    end

    // The platform's external checks, over the public ports
    // Cold reset is synchronous. At its first sampled edge the old Q104H
    // offer can still be visible; reset wins over commit/counting at that
    // edge. Check the resulting state at the next sample, even if reset was
    // only one cycle (do not disable either property with rst).
    `N2A_ASSERT_ERROR(no_retire_in_reset, clk, 1'b0, rst |=> !retire_valid)
    `N2A_ASSERT_ERROR(reset_clears_retire_evidence, clk, 1'b0,
                 rst |=> ((retire_count == 0) && (retire_tail == 0)))
    `N2A_ASSERT_ERROR_NEVER(retire_while_halted, clk, rst, halted && retire_valid)
    // SoC halt request = external halt OR warm quiesce. Public warm_busy is
    // exactly that supervisor's quiesce level, including the pre-commit drain.
    // Do not disable this invariant during warm reset: unsolicited ack fails.
    `N2A_ASSERT_ERROR(halted_only_when_requested, clk, rst, halted |-> (halt || warm_busy))

    logic unused_fixture_fields;
    assign unused_fixture_fields = ^{unused_host_ready, unused_uart_tx, unused_uart_irq,
                                     unused_hsync, unused_vsync,
                                     unused_r, unused_g, unused_b};
endmodule
