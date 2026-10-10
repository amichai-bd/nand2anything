// Simulation-only performance-analysis composition (wiki/src/nand2linux/perf/HAS.md).
// The unchanged n2l_halt_fixture closure (n2l_soc over the pin-level SDRAM
// model, ROM overlay disabled, preloaded image) plus the passive telemetry
// monitors. Every monitor input is a read-only hierarchical observation; no
// monitor output reaches the SoC, so telemetry cannot alter architectural
// results or request order (proved by test_perf_monitor non-perturbation).
//
// Telemetry control (Python driver):
//   perf_en           accumulate (low: nothing counts)
//   perf_phase        phase bank of the current cycle (15 = warmup)
//   perf_trigger_pc   phase k is entered at the first retirement of PC k
//   perf_trigger_mask (bit k enables trigger k; only a later phase is entered)
//   perf_phase_set    one-cycle pulse: enter perf_phase_value (UART markers);
//                     15 starts a warmup that the scheduled switch ends
//   perf_dump         one-cycle pulse: write workdir-relative perf_counters.txt
// The dump opens the file at the pulse edge, every monitor writes its lines
// one edge later and the file closes the edge after; perf_dumped pulses then.

module n2l_perf_fixture #(
    // Per-side cache geometry (n2l_soc); the 4 KiB profile sets both set
    // widths to 6
    parameter int ICACHE_SET_ADRS_WIDTH = n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int ICACHE_WAY_WIDTH      = n2l_cache_pkg::ICACHE_WAY_WIDTH,
    parameter int DCACHE_SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int DCACHE_WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH,
    // 0 builds the identical closure without any telemetry monitor
    parameter bit TELEMETRY = 1'b1,
    parameter bit SDRAM_FAST = 1'b1,
    parameter bit MC_BACKPRESSURE_STUDY = 1'b0
) (
    output bit          clk,
    output logic        clk_mem,
    input  logic        rst,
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
    output logic [63:0] cycles,
    output logic [63:0] retire_count,
    output logic        retire_valid,
    output n2l_pkg::t_retire retire,
    output logic [2047:0] retire_tail,
    output logic [31:0] console_count,
    output logic [7:0]  console_byte,
    output logic        sdram_initialized,
    input  logic        perf_en,
    input  logic        perf_phase_set,
    input  logic [3:0]  perf_phase_value,
    input  logic [511:0] perf_trigger_pc,
    input  logic [15:0] perf_trigger_mask,
    output logic [3:0]  perf_phase,
    // Exact instruction-defined windows: at the first cycle with retire_count
    // >= perf_sched_instret the phase becomes perf_sched_phase (once per
    // arming); counting stops for good once retire_count >= perf_stop_instret
    // (0 disables). Both take effect from the next cycle.
    input  logic        perf_sched_valid,
    input  logic [63:0] perf_sched_instret,
    input  logic [3:0]  perf_sched_phase,
    input  logic [63:0] perf_stop_instret,
    output logic        perf_stopped,
    input  logic        perf_dump,
    output logic        perf_dumped,
    output logic [5:0]  perf_class,
    output logic [63:0] perf_mismatches,
    // Snapshots (n2l_perf_snapshot.svh): capture at the first clean boundary
    // after snap_req rises; snap_load applies image_path's records under reset;
    // restore_arm dumps restored.state at the first clean restored boundary.
    input  logic        snap_req,
    input  logic [7:0]  snap_index,
    output logic        snap_done,
    output logic [63:0] snap_cycle,
    input  logic        snap_load,
    output int          snap_records,
    input  logic        restore_arm,
    input  logic [1:0]  restore_priv,
    output logic        restore_checked,
    // Optional diagnostic streams (n2l_perf_trace.svh), capped per stream
    input  logic        trace_events,
    input  logic        trace_retire,
    input  int          trace_limit,
    // Read-only copy of the SDRAM command pins for the directed pin oracle
    output logic [18:0] sdram_pins,
    // Passive pre-edge protocol observations, never functional feedback.
    output n2l_sdram_pkg::t_mc_cross_request cross_cpu_offer,
    output n2l_sdram_pkg::t_mc_cross_request cross_fast_offer,
    output logic [2:0] cross_cpu_read_take,
    output logic [2:0] cross_fast_read_take,
    output logic [2:0] cross_cpu_read_ready,
    output logic [2:0] cross_fast_read_ready,
    output logic [1:0] cross_cpu_write_post,
    output logic [1:0] cross_fast_write_post,
    output logic cross_cpu_promote, cross_fast_promote,
    output logic cross_aligned, cross_abort, cross_drained,
    input logic cross_hold_backend
);
    timeunit 1ns;
    timeprecision 1ps;

    // Explicit sinks for halt-fixture observations this composition does not use.
    logic [11:0] unused_perf_events;
    logic [69:0] unused_csr_observe;
    logic [31:0] unused_memset_code_base, unused_memset_code_end, unused_memset_inside_pc;
    logic [191:0] unused_memset_registers, unused_memset_inside_registers;
    logic [5:0] unused_memset_known, unused_memset_inside_known;
    logic [127:0] unused_memset_entry_registers;
    logic [3:0] unused_memset_entry_known;
    logic unused_memset_entry_seen, unused_memset_inside_seen;
    logic [63:0] unused_memset_entry_cycle, unused_memset_entry_count;
    logic [63:0] unused_memset_inside_cycle, unused_memset_inside_count;
    logic [19:0] unused_console_bit_clks;
    logic unused_boot_rom_enabled, unused_rst_func, unused_warm_busy, unused_warm_failed;
    logic unused_platform_ready, unused_dram_cke_o, unused_warm_first_seen;
    logic [3:0] unused_warm_live, unused_warm_accept_live;
    int unused_warm_accept_count, unused_warm_accept_writes;
    n2l_pkg::t_retire unused_warm_first_retire;
    logic [16:0] unused_warm_drain_sample;
    logic [31:0] unused_warm_drain_evictions, unused_warm_drain_posts;
    int model_refreshes, model_reads, model_writes, unused_model_unwritten;
    int unused_sdram_event_count, unused_sdram_event_offset;
    logic unused_sdram_event_write;
    logic [12:0] sdram_pin_address;
    logic [1:0] sdram_pin_bank;
    logic [3:0] unused_sdram_pin_mask;
    logic [31:0] unused_sdram_pin_data;
    logic [2:0] sdram_pin_command;
    logic unused_sdram_pin_clock, unused_sdram_pin_cke, sdram_pin_cs_n;

    assign clk_mem = u_fixture.clk_mem;
    assign cross_cpu_offer = u_fixture.u_n2l_soc.cpu_mc_request;
    assign cross_fast_offer = u_fixture.u_n2l_soc.fast_mc_request;
    // Observe the actual TQ-side outcomes, not crossing-derived aliases.
    assign cross_cpu_read_take = {
        u_fixture.u_n2l_soc.fill_line_req.valid && u_fixture.u_n2l_soc.d_fill_ready &&
            !u_fixture.u_n2l_soc.fill_select_rom,
        u_fixture.u_n2l_soc.sdram_data_line_req.valid,
        u_fixture.u_n2l_soc.fetch_line_req.valid && u_fixture.u_n2l_soc.i_fetch_ready &&
            !u_fixture.u_n2l_soc.fetch_select_rom};
    assign cross_fast_read_take = {
        u_fixture.u_n2l_soc.u_n2l_mem_ctrl.u_fill_queue.enqueue_valid &&
            u_fixture.u_n2l_soc.u_n2l_mem_ctrl.u_fill_queue.enqueue_ready,
        u_fixture.u_n2l_soc.u_n2l_mem_ctrl.data_slot_capture,
        u_fixture.u_n2l_soc.u_n2l_mem_ctrl.u_fetch_queue.enqueue_valid &&
            u_fixture.u_n2l_soc.u_n2l_mem_ctrl.u_fetch_queue.enqueue_ready};
    assign cross_cpu_read_ready = {u_fixture.u_n2l_soc.d_fill_ready,
        u_fixture.u_n2l_soc.cpu_mc_view.data_ready, u_fixture.u_n2l_soc.i_fetch_ready};
    assign cross_fast_read_ready = {u_fixture.u_n2l_soc.u_n2l_mem_ctrl.u_fill_queue.enqueue_ready,
        u_fixture.u_n2l_soc.u_n2l_mem_ctrl.data_req_ready,
        u_fixture.u_n2l_soc.u_n2l_mem_ctrl.u_fetch_queue.enqueue_ready};
    assign cross_cpu_write_post = {cross_cpu_offer.line_write.valid, cross_cpu_offer.word_write.wr_en};
    assign cross_fast_write_post = {cross_fast_offer.line_write.valid, u_fixture.u_n2l_soc.u_n2l_mem_ctrl.post_word};
    assign cross_cpu_promote = u_fixture.u_n2l_soc.d_fill_promote;
    assign cross_fast_promote = u_fixture.u_n2l_soc.u_n2l_mem_ctrl.fill_promote_valid;
    assign cross_aligned = u_fixture.u_n2l_soc.memory_last;
    assign cross_abort = u_fixture.soc_rst || u_fixture.u_n2l_soc.mc_reset;
    assign cross_drained = u_fixture.u_n2l_soc.cpu_mc_view.drained;
    if (MC_BACKPRESSURE_STUDY) begin : g_backend_backpressure
        // DV-only legal backend backpressure: both the sequencer's internal
        // take and its MC consumer see the same held-low ready. An operation
        // already captured continues; new operations cannot be accepted.
        always @(posedge cross_hold_backend)
        begin
            force u_fixture.u_n2l_soc.u_n2l_sdram_ctrl.request_ready = 1'b0;
            // Conservative stale publication, seen identically by the TQ
            // and qualified crossing. Keep real queue depth/capacity intact.
            // Force the registered status bit, not the combinational hold view:
            // forcing one member of that view makes Verilator treat the whole
            // view as one net and report false CPU/D-cache feedback (UNOPTFLAT).
            // After release the bit stays low until the next view update.
            force u_fixture.u_n2l_soc.g_mc_crossing.u_mc_crossing.status_q.fill_ready = 1'b0;
        end
        always @(negedge cross_hold_backend)
        begin
            release u_fixture.u_n2l_soc.u_n2l_sdram_ctrl.request_ready;
            release u_fixture.u_n2l_soc.g_mc_crossing.u_mc_crossing.status_q.fill_ready;
        end
    end else begin : g_no_backend_backpressure
        logic unused_hold_backend;
        assign unused_hold_backend = cross_hold_backend;
    end
    assign sdram_pins = {sdram_pin_cs_n, sdram_pin_command, sdram_pin_bank, sdram_pin_address};
    n2l_halt_fixture #(.BOOT_ROM_ENABLE(1'b0), .SDRAM_FAST(SDRAM_FAST),
        .ICACHE_SET_ADRS_WIDTH(ICACHE_SET_ADRS_WIDTH), .ICACHE_WAY_WIDTH(ICACHE_WAY_WIDTH),
        .DCACHE_SET_ADRS_WIDTH(DCACHE_SET_ADRS_WIDTH), .DCACHE_WAY_WIDTH(DCACHE_WAY_WIDTH)) u_fixture (
        .clk, .rst, .dv_ps2_clk(1'b1), .dv_ps2_data(1'b1), .halt, .halted,
        .rx_valid, .rx_byte, .tx_valid, .tx_byte,
        .host_cmd, .host_address, .host_data, .host_mask, .host_status, .host_read_data,
        .image_load, .image_path, .image_loaded, .image_words,
        .perf_events(unused_perf_events), .cycles, .retire_count, .retire_valid, .retire, .retire_tail,
        .csr_observe(unused_csr_observe),
        .memset_code_base(unused_memset_code_base), .memset_code_end(unused_memset_code_end),
        .memset_registers(unused_memset_registers), .memset_inside_registers(unused_memset_inside_registers),
        .memset_known(unused_memset_known), .memset_inside_known(unused_memset_inside_known),
        .memset_entry_registers(unused_memset_entry_registers), .memset_entry_known(unused_memset_entry_known),
        .memset_entry_seen(unused_memset_entry_seen), .memset_inside_seen(unused_memset_inside_seen),
        .memset_entry_cycle(unused_memset_entry_cycle), .memset_entry_count(unused_memset_entry_count),
        .memset_inside_cycle(unused_memset_inside_cycle), .memset_inside_count(unused_memset_inside_count),
        .memset_inside_pc(unused_memset_inside_pc),
        .console_count, .console_byte, .console_bit_clks(unused_console_bit_clks),
        .boot_rom_enabled(unused_boot_rom_enabled), .sdram_initialized,
        .rst_func(unused_rst_func), .warm_busy(unused_warm_busy), .warm_failed(unused_warm_failed),
        .platform_ready(unused_platform_ready), .warm_live(unused_warm_live),
        .warm_accept_live(unused_warm_accept_live), .warm_accept_count(unused_warm_accept_count),
        .warm_accept_writes(unused_warm_accept_writes), .warm_first_seen(unused_warm_first_seen),
        .warm_first_retire(unused_warm_first_retire), .warm_drain_sample(unused_warm_drain_sample),
        .warm_drain_evictions(unused_warm_drain_evictions), .warm_drain_posts(unused_warm_drain_posts),
        .dram_cke_o(unused_dram_cke_o),
        .model_refreshes, .model_reads,
        .model_writes, .model_unwritten(unused_model_unwritten),
        .sdram_event_count(unused_sdram_event_count), .sdram_event_write(unused_sdram_event_write),
        .sdram_event_offset(unused_sdram_event_offset),
        .sdram_pin_address, .sdram_pin_bank, .sdram_pin_mask(unused_sdram_pin_mask),
        .sdram_pin_data(unused_sdram_pin_data), .sdram_pin_command, .sdram_pin_clock(unused_sdram_pin_clock),
        .sdram_pin_cke(unused_sdram_pin_cke), .sdram_pin_cs_n
    );

    //----------------------------------------------------------
    // Dump sequencing: open, write (all monitors), close.
    //----------------------------------------------------------
    int fd;
    logic dump_open, dump_write, dump_close;
    logic en, sched_done;
    assign en = perf_en && !rst && !perf_stopped;
    always @(posedge clk) begin
        if (rst) begin
            perf_stopped <= 1'b0;
            sched_done <= 1'b0;
        end else begin
            if (perf_stop_instret != 0 && retire_count >= perf_stop_instret) perf_stopped <= 1'b1;
            if (!perf_sched_valid) sched_done <= 1'b0;
            else if (retire_count >= perf_sched_instret) sched_done <= 1'b1;
        end
    end
    always @(posedge clk) begin
        dump_write <= dump_open;
        dump_close <= dump_write;
        perf_dumped <= dump_close;
        if (perf_dump && !dump_open && !dump_write && !dump_close) begin
            fd <= $fopen("perf_counters.txt", "w");
            dump_open <= 1'b1;
        end else dump_open <= 1'b0;
        if (dump_open && fd == 0) $fatal(1, "n2l_perf_fixture: cannot open perf_counters.txt");
        if (dump_close) $fclose(fd);
    end
    initial begin
        dump_open = 0; dump_write = 0; dump_close = 0; perf_dumped = 0; fd = 0;
    end

    //----------------------------------------------------------
    // Phase register: a retirement at an enabled trigger PC enters that
    // later phase from the next cycle (the triggering cycle counts in the old
    // phase); entry cycle and retired count of each phase are dumped. The
    // architectural phase keeps following triggers and sets during a warmup:
    // setting 15 only raises the warmup flag, and the scheduled switch clears
    // it and enters max(scheduled phase, architectural phase).
    //----------------------------------------------------------
    logic [63:0] phase_cycle [16];
    logic [63:0] phase_instret [16];
    logic [15:0] phase_seen;
    logic [3:0] arch_phase;
    logic warmup;
    always @(posedge clk) begin
        logic [3:0] next_arch, next_phase;
        logic next_warmup;
        next_arch = arch_phase;
        next_warmup = warmup;
        if (perf_phase_set) begin
            if (perf_phase_value == 4'd15) next_warmup = 1'b1;
            else next_arch = perf_phase_value;
        end else if (retire_valid && !retire.trap)
            for (int k = 0; k < 15; k++)
                if (perf_trigger_mask[k] && retire.pc == perf_trigger_pc[k*32 +: 32] && 4'(k) > next_arch)
                    next_arch = 4'(k);
        if (perf_sched_valid && !sched_done && retire_count >= perf_sched_instret) begin
            next_warmup = 1'b0;
            if (perf_sched_phase > next_arch) next_arch = perf_sched_phase;
        end
        next_phase = next_warmup ? 4'd15 : next_arch;
        if (rst) begin
            perf_phase <= 4'd0;
            arch_phase <= 4'd0;
            warmup <= 1'b0;
            phase_seen <= 16'd1;
            phase_cycle[0] <= 0;
            phase_instret[0] <= 0;
        end else begin
            perf_phase <= next_phase;
            arch_phase <= next_arch;
            warmup <= next_warmup;
            if (next_phase != perf_phase) begin
                phase_seen[next_phase] <= 1'b1;
                phase_cycle[next_phase] <= cycles + 1;
                phase_instret[next_phase] <= retire_count + 64'(retire_valid);
            end
        end
        if (dump_write)
            for (int k = 0; k < 16; k++)
                if (phase_seen[k]) $fwrite(fd, "P %0d %0d %0d\n", k, phase_cycle[k], phase_instret[k]);
    end

    //----------------------------------------------------------
    // Read-only observation points
    //----------------------------------------------------------
    `define N2L_PERF_CPU u_fixture.u_n2l_soc.u_rv_cpu
    `define N2L_PERF_CTRL u_fixture.u_n2l_soc.u_rv_cpu.u_rv_ctrl
    `define N2L_PERF_IF u_fixture.u_n2l_soc.u_rv_cpu.u_rv_if
    `define N2L_PERF_MMU u_fixture.u_n2l_soc.u_rv_cpu.u_rv_mmu
    `define N2L_PERF_IC u_fixture.u_n2l_soc.u_rv_icache
    `define N2L_PERF_DC u_fixture.u_n2l_soc.u_rv_dcache
    `define N2L_PERF_DTQ u_fixture.u_n2l_soc.u_rv_dcache.u_rv_cache_top.gen_data_tq.u_rv_dcache_tq
    `define N2L_PERF_MC u_fixture.u_n2l_soc.u_n2l_mem_ctrl
    `define N2L_PERF_SD u_fixture.u_n2l_soc.u_n2l_sdram_ctrl

    // Telemetry monitors: absent when TELEMETRY = 0 (the off build of the
    // on/off equivalence check); the signatures and phase logic remain.
    if (TELEMETRY) begin : g_telemetry
        n2l_perf_pkg::t_cpi_class cycle_class;
        logic [3:0] cycle_sub;
        logic [2:0] d_stage, f_stage;
        logic [3:0] d_admit_reason;
        logic [2:0] ic_owner_state [2];
        logic [27:0] ic_owner_line [2];
        logic [1:0] ic_owner_speculative, ic_owner_demand;
        always_comb for (int i = 0; i < 2; i++) begin
            ic_owner_state[i] = `N2L_PERF_IC.owner_Q1H[i].state;
            ic_owner_line[i] = `N2L_PERF_IC.owner_Q1H[i].line;
            ic_owner_speculative[i] = `N2L_PERF_IC.owner_Q1H[i].speculative;
            ic_owner_demand[i] = `N2L_PERF_IC.owner_Q1H[i].demand;
        end
        logic ic_inv_busy;
        assign ic_inv_busy = `N2L_PERF_IC.inv_state_Q1H != 2'd0 || `N2L_PERF_IC.invalidate;

        // Front-end sub-tags (#306), captured with an FE_ADMIT or FE_L1
        // bubble: the I-side admission condition of the demand lookup, and
        // the cache-pipe stage of the owner the fetch line is waiting on
        // (Q2 tag compare or Q3 miss detection, demand or prefetch owner)
        logic [3:0] fe_admit_sub, fe_l1_sub;
        logic ic_spec_owner, ic_match_spec, ic_in_q2, ic_in_q3;
        always_comb begin
            ic_spec_owner = (ic_owner_state[0] != 3'd0 && !ic_owner_demand[0]) ||
                            (ic_owner_state[1] != 3'd0 && !ic_owner_demand[1]);
            if (`N2L_PERF_IC.demand_issue) fe_admit_sub = 4'd0;
            else if (!`N2L_PERF_IC.demand_need) fe_admit_sub = 4'd5;
            else if (!`N2L_PERF_IC.free_owner_valid) fe_admit_sub = ic_spec_owner ? 4'd1 : 4'd2;
            else if (!`N2L_PERF_IC.cache_ready) fe_admit_sub = 4'd3;
            else if (`N2L_PERF_IC.tq_free_count < 2) fe_admit_sub = 4'd4;
            else if (ic_inv_busy) fe_admit_sub = 4'd6;
            else fe_admit_sub = 4'd7;
            ic_match_spec = ic_owner_speculative[`N2L_PERF_IC.owner_match[1]];
            ic_in_q2 = `N2L_PERF_IC.iss_valid_Q2H && `N2L_PERF_IC.iss_line_Q2H == `N2L_PERF_IC.fetch_line;
            ic_in_q3 = `N2L_PERF_IC.iss_valid_Q3H && `N2L_PERF_IC.iss_line_Q3H == `N2L_PERF_IC.fetch_line;
            if (ic_in_q2) fe_l1_sub = ic_match_spec ? 4'd1 : 4'd0;
            else if (ic_in_q3 && `N2L_PERF_IC.answered_Q3H && `N2L_PERF_IC.pipe_miss_Q3H)
                fe_l1_sub = ic_match_spec ? 4'd3 : 4'd2;
            else if (ic_in_q3) fe_l1_sub = 4'd4;
            else fe_l1_sub = 4'd5;
        end
        localparam string FE_NAMES [32] = '{
            "fe.admit.issue", "fe.admit.full_spec", "fe.admit.full_demand", "fe.admit.cache_not_ready",
            "fe.admit.tq", "fe.admit.no_need", "fe.admit.invalidate", "fe.admit.other",
            "fe.admit.s8", "fe.admit.s9", "fe.admit.s10", "fe.admit.s11",
            "fe.admit.s12", "fe.admit.s13", "fe.admit.s14", "fe.admit.s15",
            "fe.l1.q2_demand", "fe.l1.q2_prefetch", "fe.l1.q3_miss_demand", "fe.l1.q3_miss_prefetch",
            "fe.l1.q3_other", "fe.l1.lookup_other", "fe.l1.s6", "fe.l1.s7",
            "fe.l1.s8", "fe.l1.s9", "fe.l1.s10", "fe.l1.s11",
            "fe.l1.s12", "fe.l1.s13", "fe.l1.s14", "fe.l1.s15"};
        logic [31:0] fe_inc;
        always_comb begin
            fe_inc = '0;
            if (cycle_class == n2l_perf_pkg::CPI_FE_ADMIT) fe_inc[{1'b0, cycle_sub}] = 1'b1;
            if (cycle_class == n2l_perf_pkg::CPI_FE_L1) fe_inc[16 + int'(cycle_sub)] = 1'b1;
        end
        n2l_perf_bank #(.N(32), .NAMES(FE_NAMES)) u_fe_split (
            .clk, .en, .phase(perf_phase), .inc(fe_inc), .dump(dump_write), .fd);

        // Translation telemetry: walker sub-tags, miss causes, flushes.
        // The one hookup of the TLB invalidation and TLB state: the trace
        // reads the request through u_xlate.flush. The request is counted in
        // its Q102 cycle and applied one edge later, when each TLB's kill
        // vector names the entries it drops (selective invalidation, #323).
        localparam int TLB_E = n2l_pkg::TLB_ENTRIES;
        logic [3:0] itlb_sub, dwalk_sub, held_sub;
        logic xlate_flush_event;
        logic [2:0] xlate_flush_form;
        logic [TLB_E-1:0] tlb_valid [2], tlb_overlap [2], tlb_kill [2];
        logic [n2l_pkg::SV32_VPN_W-1:0] tlb_vpn [2][TLB_E];
        logic tlb_mega [2][TLB_E];
        logic [$clog2(TLB_E)-1:0] tlb_victim [2];
        logic tlb_fill [2];
        always_comb begin
            tlb_valid[0] = `N2L_PERF_MMU.u_rv_tlb_fetch.valid_Q1H;
            tlb_valid[1] = `N2L_PERF_MMU.u_rv_tlb_data.valid_Q1H;
            tlb_overlap[0] = `N2L_PERF_MMU.u_rv_tlb_fetch.overlap_vec;
            tlb_overlap[1] = `N2L_PERF_MMU.u_rv_tlb_data.overlap_vec;
            tlb_kill[0] = `N2L_PERF_MMU.u_rv_tlb_fetch.kill_vec;
            tlb_kill[1] = `N2L_PERF_MMU.u_rv_tlb_data.kill_vec;
            tlb_victim[0] = `N2L_PERF_MMU.u_rv_tlb_fetch.victim;
            tlb_victim[1] = `N2L_PERF_MMU.u_rv_tlb_data.victim;
            tlb_fill[0] = `N2L_PERF_MMU.itlb_fill_Q100H;
            tlb_fill[1] = `N2L_PERF_MMU.dtlb_fill_Q102H;
            for (int e = 0; e < TLB_E; e++) begin
                tlb_vpn[0][e] = `N2L_PERF_MMU.u_rv_tlb_fetch.entries_Q1H[e].vpn;
                tlb_vpn[1][e] = `N2L_PERF_MMU.u_rv_tlb_data.entries_Q1H[e].vpn;
                tlb_mega[0][e] = `N2L_PERF_MMU.u_rv_tlb_fetch.entries_Q1H[e].megapage;
                tlb_mega[1][e] = `N2L_PERF_MMU.u_rv_tlb_data.entries_Q1H[e].megapage;
            end
        end
        n2l_perf_xlate #(.ENTRIES(TLB_E)) u_xlate (
            .clk, .rst, .en, .phase(perf_phase), .dump(dump_write), .fd,
            .cycle_class, .cycle_sub,
            .priv(`N2L_PERF_CPU.u_rv_csr.csr_state.priv),
            .data_eff_priv(`N2L_PERF_CPU.u_rv_csr.mmu_eff_priv_Q102H),
            .mmu_state(`N2L_PERF_MMU.mmu_state_Q102H),
            .mmu_start(`N2L_PERF_MMU.mmu_start_Q102H),
            .data_walk_start(`N2L_PERF_MMU.data_walk_start_Q102H),
            .captured_fetch(`N2L_PERF_MMU.captured_fetch_Q102H),
            .xs_state(`N2L_PERF_MMU.xs_state_Q102H),
            .walk_drop(`N2L_PERF_MMU.walk_drop_Q102H),
            .fetch_kill(`N2L_PERF_MMU.fetch_kill_Q102H),
            .walk_ends(`N2L_PERF_MMU.walk_ends_Q102H),
            .walk_fault(`N2L_PERF_MMU.next_fault_Q102H),
            .older_in_flight(`N2L_PERF_CTRL.ctrl_valid_Q101H || `N2L_PERF_CTRL.pipe_data_access_Q102H ||
                             `N2L_PERF_CTRL.pipe_data_access_Q103H || `N2L_PERF_CTRL.ctrl_valid_Q104H ||
                             `N2L_PERF_CTRL.ctrl_valid_Q105H),
            .dmem_busy(`N2L_PERF_CTRL.dmem_busy_Q102H),
            .flush(`N2L_PERF_CTRL.mmu_ctrl.inval_Q102H),
            .inval_apply(`N2L_PERF_MMU.tlb_inval_Q103H.valid),
            .is_sfence(`N2L_PERF_CTRL.dec_ctrl_Q102H.is_sfence_vma),
            .rs1(`N2L_PERF_CTRL.dec_ctrl_Q102H.rs1),
            .rs2(`N2L_PERF_CTRL.dec_ctrl_Q102H.rs2),
            .csr_op(`N2L_PERF_CTRL.dec_ctrl_Q102H.csr_op),
            .csr_imm_en(`N2L_PERF_CTRL.dec_ctrl_Q102H.csr_imm_en),
            .csr_imm(`N2L_PERF_CTRL.dec_ctrl_Q102H.csr_imm),
            .tlb_valid, .tlb_kill, .tlb_overlap, .tlb_vpn, .tlb_mega, .tlb_victim, .tlb_fill,
            .fill_vpn(`N2L_PERF_MMU.fill_entry_Q102H.vpn),
            .fill_mega(`N2L_PERF_MMU.fill_entry_Q102H.megapage),
            .itlb_sub, .dwalk_sub, .held_sub,
            .flush_event(xlate_flush_event), .flush_form(xlate_flush_form)
        );

        n2l_perf_cpi u_cpi (
            .clk, .rst, .en, .phase(perf_phase), .dump(dump_write), .fd,
            .valid_Q100H(`N2L_PERF_IF.valid_Q100H),
            .fetch_advance_Q100H(`N2L_PERF_IF.fetch_advance_Q100H),
            .fetch_redirect_Q100H(`N2L_PERF_IF.fetch_redirect_Q100H),
            // A decode-stage branch prediction redirects fetch without a
            // Q102H redirect: its bubble is a branch redirect bubble
            .redirect_Q100H(`N2L_PERF_IF.redirect_Q100H || `N2L_PERF_IF.predict_redirect_Q100H),
            .fetch_xlate_ready_Q100H(`N2L_PERF_IF.fetch_xlate_Q100H.ready),
            .imem_ready_Q101H(`N2L_PERF_IF.imem_ready_Q101H),
            .debug_halt_req(`N2L_PERF_CTRL.debug_halt_req),
            .ic_bypass(`N2L_PERF_IC.bypass), .ic_inv_busy,
            .ic_fetch_line(`N2L_PERF_IC.fetch_line),
            .ic_owner_state, .ic_owner_line,
            .instruction_valid_Q101H(`N2L_PERF_CTRL.ctrl_valid_Q101H),
            .ctrl_valid_q_Q102H(`N2L_PERF_CTRL.ctrl_valid_q_Q102H),
            .ctrl_valid_q_Q103H(`N2L_PERF_CTRL.ctrl_valid_q_Q103H),
            .ctrl_valid_Q104H(`N2L_PERF_CTRL.ctrl_valid_Q104H),
            .ctrl_valid_Q105H(`N2L_PERF_CTRL.ctrl_valid_Q105H),
            .ready_Q101H(`N2L_PERF_CTRL.ready_Q101H),
            .advance_Q102H(`N2L_PERF_CTRL.advance_Q102H),
            .next_ctrl_valid_Q103H(`N2L_PERF_CTRL.next_ctrl_valid_Q103H),
            .pipe_hold(`N2L_PERF_CTRL.pipe_hold),
            .debug_halt_ack(`N2L_PERF_CTRL.debug_halt_ack),
            .store_quota_hold(`N2L_PERF_DC.store_quota_miss || `N2L_PERF_DC.store_hold_wait),
            .flush_Q101H(`N2L_PERF_CTRL.flush_Q101H),
            .branch_taken_Q102H(`N2L_PERF_CTRL.branch_taken_Q102H || `N2L_PERF_IF.predict_redirect_Q100H),
            .refetch_redirect_Q102H(`N2L_PERF_CTRL.refetch_redirect_Q102H),
            .trap_redirect_Q102H(`N2L_PERF_CTRL.trap_redirect_Q102H),
            .replay_flush(`N2L_PERF_CTRL.replay_flush),
            .replay_Q104H(`N2L_PERF_CTRL.replay_Q104H),
            .hint_miss(`N2L_PERF_CTRL.hint_miss),
            .q103_replay(`N2L_PERF_CTRL.q103_replay),
            .q103_replay_miss(`N2L_PERF_CTRL.q103_replay_miss),
            .load_use_hazard_Q102H(`N2L_PERF_CTRL.load_use_hazard_Q102H),
            .csr_counter_hazard_Q102H(`N2L_PERF_CTRL.csr_counter_hazard_Q102H),
            .irq_settle_hazard_Q102H(`N2L_PERF_CTRL.irq_settle_hazard_Q102H),
            .guard_hazard_Q102H(`N2L_PERF_CTRL.guard_hazard_Q102H),
            .muldiv_stall_Q102H(`N2L_PERF_CTRL.muldiv_stall_Q102H),
            .walk_hold_Q102H(`N2L_PERF_CTRL.walk_hold_Q102H),
            .mmu_stall_Q102H(`N2L_PERF_CTRL.mmu_stall_Q102H),
            .atomic_stall_Q102H(`N2L_PERF_CTRL.atomic_stall_Q102H),
            .dmem_stall_Q102H(`N2L_PERF_CTRL.dmem_stall_Q102H),
            .wfi_stall_Q102H(`N2L_PERF_CTRL.wfi_stall_Q102H),
            .retire_trap_Q105H(`N2L_PERF_CTRL.trap_Q105H),
            .fe_sub(f_stage), .fe_admit_sub, .fe_l1_sub, .itlb_sub, .dwalk_sub, .held_sub,
            .admit_sub(d_admit_reason[2:0]), .dmiss_sub(d_stage),
            .cycle_class, .cycle_sub
        );

        logic [n2l_cache_pkg::FETCH_RETAINED_LINES-1:0] ic_last_hit;
        always_comb for (int i = 0; i < n2l_cache_pkg::FETCH_RETAINED_LINES; i++) ic_last_hit[i] = `N2L_PERF_IC.last_hit[i];
        n2l_perf_ifetch #(.SET_W(ICACHE_SET_ADRS_WIDTH)) u_ifetch (
            .clk, .rst, .en, .phase(perf_phase), .dump(dump_write), .fd,
            .fetch_rd_en(`N2L_PERF_IC.fetch_rd_en_Q100H),
            .ready(`N2L_PERF_IC.ready_Q101H),
            .bypass(`N2L_PERF_IC.bypass),
            .invalidate(`N2L_PERF_IC.invalidate),
            .inv_busy(ic_inv_busy),
            .fetch_redirect(`N2L_PERF_IF.fetch_redirect_Q100H),
            .fetch_line(`N2L_PERF_IC.fetch_line),
            .fetch_word(`N2L_PERF_IC.fetch_word),
            .buf_valid(`N2L_PERF_IC.buf_valid_Q1H),
            .buf_prefetched(`N2L_PERF_IC.buf_prefetched_Q1H),
            .buf_hit_any(`N2L_PERF_IC.buf_hit_any),
            .buf_hit_slot(`N2L_PERF_IC.buf_hit_slot),
            .buf_write(`N2L_PERF_IC.buf_write),
            .buf_write_slot(`N2L_PERF_IC.buf_write_slot),
            .buf_write_match(`N2L_PERF_IC.buf_write_match),
            .buf_write_prefetched(`N2L_PERF_IC.buf_write_prefetched),
            .buf_write_line(`N2L_PERF_IC.buf_write_line),
            .last_consumed(`N2L_PERF_IC.last_consumed_Q1H),
            .last_hit(ic_last_hit),
            .owner_state(ic_owner_state),
            .owner_speculative(ic_owner_speculative),
            .owner_demand(ic_owner_demand),
            .free_owner_valid(`N2L_PERF_IC.free_owner_valid),
            .speculative_pending(`N2L_PERF_IC.speculative_pending),
            .cache_ready(`N2L_PERF_IC.cache_ready),
            .tq_free_count(`N2L_PERF_IC.tq_free_count),
            .demand_need(`N2L_PERF_IC.demand_need),
            .demand_issue(`N2L_PERF_IC.demand_issue),
            .prefetch_issue(`N2L_PERF_IC.prefetch_issue || `N2L_PERF_IC.ahead_issue),
            .ahead_issue(`N2L_PERF_IC.ahead_issue),
            .ahead_hit(`N2L_PERF_IC.ahead_hit_now),
            .ahead_cancel(`N2L_PERF_IC.ahead_cancel_Q3H),
            .ahead_consumed(`N2L_PERF_IC.fetch_consumed && !`N2L_PERF_IC.buf_hit_any && `N2L_PERF_IC.ahead_hit_any),
            .ahead_transfer(`N2L_PERF_IC.ahead_transfer),
            .ahead_valid({`N2L_PERF_IC.ahead_Q1H[1].valid, `N2L_PERF_IC.ahead_Q1H[0].valid}),
            .demand_hit_now(`N2L_PERF_IC.demand_hit_now),
            .prefetch_hit_now(`N2L_PERF_IC.prefetch_hit_now),
            .demand_miss(`N2L_PERF_IC.pmon_events.icache_demand_miss),
            .prefetch_miss(!`N2L_PERF_IC.bypass && `N2L_PERF_IC.answered_Q3H &&
                           `N2L_PERF_IC.iss_tag_Q3H == n2l_cache_pkg::CACHE_REQ_PREFETCH && `N2L_PERF_IC.pipe_miss_Q3H),
            .miss_line(`N2L_PERF_IC.iss_line_Q3H),
            .fill_lands(`N2L_PERF_IC.fill_lands),
            .fill_is_prefetch(`N2L_PERF_IC.fill_is_prefetch),
            .ram_accept(`N2L_PERF_IC.ram_accept && !`N2L_PERF_IC.bypass),
            .ram_line(`N2L_PERF_IC.line_req.line_addr)
        );

        logic [2:0] dtq_state [8];
        logic [7:0] dtq_rd, dtq_wr;
        always_comb for (int i = 0; i < 8; i++) begin
            dtq_state[i] = `N2L_PERF_DTQ.tq_entry[i].state;
            dtq_rd[i] = `N2L_PERF_DTQ.tq_entry[i].rd_indication;
            dtq_wr[i] = `N2L_PERF_DTQ.tq_entry[i].wr_indication;
        end
        n2l_perf_dside #(.SET_W(DCACHE_SET_ADRS_WIDTH), .TQ(8)) u_dside (
            .clk, .rst, .en, .phase(perf_phase), .dump(dump_write), .fd,
            .bypass(`N2L_PERF_DC.bypass),
            .read_access(`N2L_PERF_DC.pmon_events.dcache_read_access),
            .read_miss(`N2L_PERF_DC.pmon_events.dcache_read_miss),
            .pte_read_miss(`N2L_PERF_DC.pte_rd_miss_Q3H),
            .answered(`N2L_PERF_DC.answered_Q3H),
            .iss_tag(`N2L_PERF_DC.iss_tag_Q3H),
            .iss_read(`N2L_PERF_DC.iss_read_Q3H),
            .iss_write(`N2L_PERF_DC.iss_write_Q3H),
            .iss_merged(`N2L_PERF_DC.iss_merged_Q3H),
            .pipe_hit(`N2L_PERF_DC.pipe_hit_Q3H),
            .pipe_miss(`N2L_PERF_DC.pipe_miss_Q3H),
            .iss_line(`N2L_PERF_DC.iss_line_Q3H),
            .refill(`N2L_PERF_DC.fm2cache_rd_rsp.valid),
            .writeback(`N2L_PERF_DC.evict_request),
            .clean_start(`N2L_PERF_DC.clean_start),
            .clean_busy(`N2L_PERF_DC.clean_busy),
            .clean_writeback(`N2L_PERF_DC.evict_request && `N2L_PERF_DC.clean_Q3H),
            .req_merged(`N2L_PERF_DTQ.req_merged),
            .rd_forward(`N2L_PERF_DTQ.rd_req_forward),
            .mem_hold(`N2L_PERF_DC.mem_hold_Q105H),
            .store_quota_hold(`N2L_PERF_DC.store_quota_miss || `N2L_PERF_DC.store_hold_wait),
            .lookup_valid(`N2L_PERF_DC.lookup_valid_Q102H),
            .lookup_is_ram(`N2L_PERF_DC.lookup_is_ram),
            .lookup_pte(`N2L_PERF_DC.lookup_pte_Q102H),
            .lookup_atomic(`N2L_PERF_DC.lookup_atomic_Q102H),
            .ready_q102(`N2L_PERF_DC.ready_Q102H),
            .credit_blocked(`N2L_PERF_DC.ordinary_ram_admission_blocked),
            .cache_ready(`N2L_PERF_DC.cache_ready),
            .tq_free_count(`N2L_PERF_DC.tq_free_count),
            .miss_now(`N2L_PERF_DC.miss_now_Q3H),
            .hold_wait(`N2L_PERF_DC.hold_wait_Q1H),
            .store_hold(`N2L_PERF_DC.store_hold),
            .fill_busy(`N2L_PERF_DC.fill_outstanding_Q1H || `N2L_PERF_DC.fm_buf_valid_Q1H ||
                       `N2L_PERF_DC.fill_request || (`N2L_PERF_DC.fill_pending_count_Q1H != '0)),
            .warm_match(`N2L_PERF_DC.warm_match),
            .tq_free(`N2L_PERF_DTQ.free_entries),
            .tq_state(dtq_state), .tq_rd(dtq_rd), .tq_wr(dtq_wr),
            .pending_store_lines(`N2L_PERF_DC.pending_store_lines),
            .fill_owned(`N2L_PERF_DC.fill_owned),
            .fill_q_count(`N2L_PERF_DC.fill_q_count),
            .fill_offer(`N2L_PERF_DC.fill_req.valid),
            .fill_ready(`N2L_PERF_DC.fill_req_ready),
            .fill_id(`N2L_PERF_DC.fill_req_id),
            .fill_line(`N2L_PERF_DC.fill_req.line_addr),
            .fill_late(`N2L_PERF_DC.fill_late),
            .fill_late_id(`N2L_PERF_DC.fill_late_id),
            .admit_reason(d_admit_reason)
        );

        // Branch prediction (#308): fetch-stage BTB predictions followed,
        // decode-stage predictions and stale-entry refetches, and the Q102H
        // outcome of every resolved transfer
        localparam int BPN = 9;
        localparam string BPNAMES [BPN] = '{
            "bpred.fetch_predict", "bpred.decode_predict", "bpred.decode_stale_refetch",
            "bpred.transfer", "bpred.transfer_taken", "bpred.predicted_correct",
            "bpred.mispredict_target", "bpred.mispredict_direction", "bpred.unpredicted_taken"};
        logic [BPN-1:0] bp_inc;
        logic bp_resolve, bp_raw_taken, bp_pred_taken;
        always_comb begin
            bp_resolve = `N2L_PERF_CTRL.ctrl_valid_Q102H && `N2L_PERF_CTRL.advance_Q102H &&
                         !`N2L_PERF_CTRL.replay_flush && !`N2L_PERF_CTRL.trap_redirect_Q102H &&
                         (`N2L_PERF_CTRL.is_branch_Q102H || `N2L_PERF_CTRL.is_jump_Q102H);
            bp_raw_taken = (`N2L_PERF_CTRL.is_branch_Q102H && `N2L_PERF_CTRL.branch_cond_met_Q102H) ||
                           `N2L_PERF_CTRL.is_jump_Q102H;
            bp_pred_taken = `N2L_PERF_CTRL.bp_pred_Q102H.taken;
            bp_inc = '0;
            bp_inc[0] = `N2L_PERF_IF.fetch_advance_Q100H && `N2L_PERF_IF.btb_taken_Q100H;
            bp_inc[1] = `N2L_PERF_IF.predict_redirect_Q100H && `N2L_PERF_IF.decode_predict_Q101H;
            bp_inc[2] = `N2L_PERF_IF.predict_redirect_Q100H && `N2L_PERF_IF.btb_stale_Q101H;
            bp_inc[3] = bp_resolve;
            bp_inc[4] = bp_resolve && bp_raw_taken;
            bp_inc[5] = bp_resolve && bp_raw_taken && `N2L_PERF_CTRL.predict_hit_Q102H;
            bp_inc[6] = bp_resolve && bp_raw_taken && bp_pred_taken && !`N2L_PERF_CTRL.predict_hit_Q102H;
            bp_inc[7] = bp_resolve && !bp_raw_taken && bp_pred_taken;
            bp_inc[8] = bp_resolve && bp_raw_taken && !bp_pred_taken;
        end
        n2l_perf_bank #(.N(BPN), .NAMES(BPNAMES)) u_bp (.clk, .en, .phase(perf_phase), .inc(bp_inc),
                                                       .dump(dump_write), .fd);

        logic memory_last, controller_mc_last;
        if (SDRAM_FAST) begin : g_fast_memory_observation
            assign memory_last = u_fixture.u_n2l_soc.g_controller_crossing.u_crossing.mem_last;
            assign controller_mc_last = u_fixture.u_n2l_soc.candidate_ctrl_last;
        end else begin : g_slow_memory_observation
            assign memory_last = 1'b1;
            assign controller_mc_last = 1'b1;
        end
        n2l_perf_mem #(.MEMORY_RATIO(SDRAM_FAST ? 4 : 1),
                       .READ_CAPTURE(SDRAM_FAST ? 3 : n2l_sdram_pkg::SDRAM_READ_CAPTURE)) u_mem (
            .clk_mem(clk_mem), .clk_mc(`N2L_PERF_MC.clk), .mem_last(memory_last), .ctrl_mc_last(controller_mc_last), .clk, .rst, .en, .phase(perf_phase), .dump(dump_write), .fd,
            .fetch_req_valid(`N2L_PERF_MC.fetch_line_req.valid),
            .fetch_req_ready(`N2L_PERF_MC.fetch_req_ready),
            .fetch_req_id(`N2L_PERF_MC.fetch_req_id),
            .data_req_valid(`N2L_PERF_MC.data_line_req.valid),
            .data_req_ready(`N2L_PERF_MC.data_req_ready),
            .fill_req_valid(`N2L_PERF_MC.fill_line_req.valid),
            .fill_req_ready(`N2L_PERF_MC.fill_req_ready),
            .fill_req_id(`N2L_PERF_MC.fill_req_id),
            .line_write(`N2L_PERF_MC.wr_line_req.valid),
            .word_write(`N2L_PERF_MC.wr_req_Q103H.wr_en),
            .fetch_q_count(`N2L_PERF_MC.unused_fetch_count),
            .fill_q_count(`N2L_PERF_MC.unused_fill_count),
            .data_slot_valid(`N2L_PERF_MC.data_slot_valid_Q1H),
            .wb_count(`N2L_PERF_MC.wb_count_Q1H),
            .wb_merge(`N2L_PERF_MC.wb_merge),
            .wb_urgent(`N2L_PERF_MC.wb_urgent),
            .fetch_cand(`N2L_PERF_MC.fetch_cand),
            .data_cand(`N2L_PERF_MC.data_cand),
            .fill_cand(`N2L_PERF_MC.fill_cand),
            .accept(`N2L_PERF_MC.accept),
            .pick_write(`N2L_PERF_MC.pick_write),
            .pick_fill(`N2L_PERF_MC.pick_fill),
            .pick_data(`N2L_PERF_MC.pick_data),
            .pick_fetch(`N2L_PERF_MC.pick_fetch),
            .pick_id(`N2L_PERF_MC.pick_id),
            .held(`N2L_PERF_MC.held_Q1H),
            .forward_valid(`N2L_PERF_MC.forward_valid),
            .forward_owner(`N2L_PERF_MC.forward_owner),
            .forward_id(`N2L_PERF_MC.forward_id),
            .inflight(`N2L_PERF_MC.inflight_Q1H),
            .inflight_write(`N2L_PERF_MC.inflight_write_Q1H),
            .read_done(`N2L_PERF_MC.read_done),
            .write_done(`N2L_PERF_MC.write_done),
            .fetch_late(u_fixture.u_n2l_soc.sdram_fetch_late),
            .fetch_late_id(u_fixture.u_n2l_soc.mc_fetch_return_id),
            .data_late(u_fixture.u_n2l_soc.sdram_data_late),
            .fill_late(u_fixture.u_n2l_soc.sdram_fill_late),
            .fill_late_id(u_fixture.u_n2l_soc.mc_fill_return_id),
            .sdram_req_valid(`N2L_PERF_MC.sdram_req_valid),
            .sdram_req_ready(`N2L_PERF_MC.sdram_req_ready),
            .sdram_phase(`N2L_PERF_SD.state_Q1H.phase),
            .sdram_cs_n(sdram_pin_cs_n),
            .sdram_cmd(sdram_pin_command),
            .sdram_ba(sdram_pin_bank),
            .sdram_addr(sdram_pin_address)
        );

        logic [27:0] d_offer_line [5];
        logic [27:0] mc_fill_line [5];
        logic [27:0] mc_fetch_line [2];
        always_comb begin
            for (int i = 0; i < 5; i++) begin
                d_offer_line[i] = `N2L_PERF_DC.fill_q_line[i];
                mc_fill_line[i] = `N2L_PERF_MC.u_fill_queue.entries[i].line;
            end
            for (int i = 0; i < 2; i++) mc_fetch_line[i] = `N2L_PERF_MC.u_fetch_queue.entries[i].line;
        end
        n2l_perf_core u_core (
            .clk, .rst, .en, .phase(perf_phase), .dump(dump_write), .fd,
            .pmon(`N2L_PERF_CPU.pmon_events),
            .cycle_class, .cycle_sub,
            .retire_valid, .retire_trap(retire.trap), .priv(retire.priv),
            .trap_take(`N2L_PERF_CTRL.trap_Q102H),
            .trap_cause(`N2L_PERF_CTRL.csr_resp_Q102H.trap_cause),
            .replay_taken(`N2L_PERF_CTRL.ctrl_valid_Q103H && `N2L_PERF_CTRL.q103_replay && !`N2L_PERF_CTRL.pipe_hold),
            .replay_miss(`N2L_PERF_CTRL.q103_replay_miss),
            .refetch_redirect(`N2L_PERF_CTRL.refetch_redirect_Q102H),
            .fetch_valid(`N2L_PERF_IF.imem_rd_en_Q100H),
            .fetch_ready(`N2L_PERF_IF.imem_ready_Q101H),
            .dmem_slot(`N2L_PERF_CTRL.dmem_slot_Q102H),
            .dmem_ready(`N2L_PERF_CTRL.dmem_ready_Q102H),
            .ic_line_valid(`N2L_PERF_IC.line_req.valid),
            .ic_line_ready(`N2L_PERF_IC.line_req_ready),
            .dc_fill_valid(`N2L_PERF_DC.fill_req.valid),
            .dc_fill_ready(`N2L_PERF_DC.fill_req_ready),
            .dc_data_valid(`N2L_PERF_MC.data_line_req.valid),
            .dc_data_ready(`N2L_PERF_MC.data_req_ready),
            .mmu_state(`N2L_PERF_MMU.mmu_state_Q102H),
            .mmu_start(`N2L_PERF_MMU.mmu_start_Q102H),
            .mmu_capture_fetch(!`N2L_PERF_MMU.data_walk_start_Q102H),
            .walk_drop(`N2L_PERF_MMU.walk_drop_Q102H),
            .pte_leaf(`N2L_PERF_MMU.pte_leaf_Q106H && !`N2L_PERF_MMU.pte_invalid_Q106H),
            .pte_pointer(`N2L_PERF_MMU.pte_pointer_Q106H),
            .d_hold_line(`N2L_PERF_DC.hold_line_Q1H),
            .d_offer_line, .d_offer_read(`N2L_PERF_DC.fill_q_read),
            .d_offer_count(`N2L_PERF_DC.fill_q_count),
            .mc_fill_line, .mc_fill_count(`N2L_PERF_MC.unused_fill_count),
            .mc_fetch_line, .mc_fetch_count(`N2L_PERF_MC.unused_fetch_count),
            .mc_inflight(`N2L_PERF_MC.inflight_Q1H),
            .mc_inflight_write(`N2L_PERF_MC.inflight_write_Q1H),
            .mc_owner(`N2L_PERF_MC.owner_Q1H),
            .mc_active_line(`N2L_PERF_MC.active_addr_Q1H),
            .mc_held(`N2L_PERF_MC.held_Q1H),
            .sdram_refreshing(`N2L_PERF_SD.state_Q1H.phase == n2l_sdram_pkg::SDRAM_REFRESH),
            .i_fetch_line(`N2L_PERF_IC.fetch_line),
            .i_owner_state(ic_owner_state), .i_owner_line(ic_owner_line),
            .d_stage, .f_stage
        );

        assign perf_class = cycle_class;
        // Self-check total: the CPI tracker's slot-validity mismatches (must be 0).
        assign perf_mismatches = u_cpi.mismatches;
    end else begin : g_no_telemetry
        assign perf_class = '0;
        assign perf_mismatches = '0;
    end

`include "src/nand2linux/dv/performance/n2l_perf_snapshot.svh"
`include "src/nand2linux/dv/performance/n2l_perf_trace.svh"
endmodule
