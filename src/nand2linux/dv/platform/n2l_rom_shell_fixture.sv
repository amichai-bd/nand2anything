// ROM-enabled DV composition; reuse the halt fixture clock, model and ports.
module n2l_rom_shell_fixture (
    output bit          clk,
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
    output int          model_refreshes,
    output int          model_reads,
    output int          model_writes,
    output int          model_unwritten,
    // The model's last column command: count, type and line byte offset
    // (RAM-relative). Sampled by the oracle once per clock, 1 ns after the
    // falling edge, i.e. after the device edge (DRAM_CLK = ~clk) of that cycle.
    output int          sdram_event_count,
    output logic        sdram_event_write,
    output int          sdram_event_offset
);
    timeunit 1ns;
    timeprecision 1ps;
    // Explicit sinks: these passive observations do not belong to the ROM
    // oracle. Match the halt fixture port widths without empty connections.
    logic [12:0] unused_sdram_pin_address;
    logic [1:0] unused_sdram_pin_bank;
    logic [3:0] unused_sdram_pin_mask;
    logic [31:0] unused_sdram_pin_data;
    logic [2:0] unused_sdram_pin_command;
    logic unused_sdram_pin_clock, unused_sdram_pin_cke, unused_sdram_pin_cs_n;
    logic [3:0] unused_warm_live, unused_warm_accept_live;
    int unused_warm_accept_count, unused_warm_accept_writes;
    logic unused_warm_first_seen;
    n2l_pkg::t_retire unused_warm_first_retire;
    logic [16:0] unused_warm_drain_sample;
    logic [31:0] unused_warm_drain_evictions, unused_warm_drain_posts;
    logic unused_rst_func, unused_warm_busy, unused_warm_failed;
    logic unused_platform_ready, unused_dram_cke_o;
    logic [69:0] unused_csr_observe;
    logic [11:0] unused_perf_events;
    n2l_halt_fixture #(.BOOT_ROM_ENABLE(1'b1)) u_fixture (
        .perf_events(unused_perf_events),
        .dv_ps2_clk (1'b1), .dv_ps2_data (1'b1),
        .rst_func(unused_rst_func),
        .warm_busy(unused_warm_busy),
        .warm_failed(unused_warm_failed),
        .platform_ready(unused_platform_ready),
        .dram_cke_o(unused_dram_cke_o),
        .warm_live(unused_warm_live),
        .warm_accept_live(unused_warm_accept_live),
        .warm_accept_count(unused_warm_accept_count),
        .warm_accept_writes(unused_warm_accept_writes),
        .warm_first_seen(unused_warm_first_seen),
        .warm_first_retire(unused_warm_first_retire),
        .warm_drain_sample(unused_warm_drain_sample),
        .warm_drain_evictions(unused_warm_drain_evictions),
        .warm_drain_posts(unused_warm_drain_posts),
        // G2 public pin observations are unused by the ROM-shell oracle.
        .sdram_pin_address(unused_sdram_pin_address),
        .sdram_pin_bank(unused_sdram_pin_bank),
        .sdram_pin_mask(unused_sdram_pin_mask),
        .sdram_pin_data(unused_sdram_pin_data),
        .sdram_pin_command(unused_sdram_pin_command),
        .sdram_pin_clock(unused_sdram_pin_clock),
        .sdram_pin_cke(unused_sdram_pin_cke),
        .sdram_pin_cs_n(unused_sdram_pin_cs_n),
        .clk(clk),
        .rst(rst),
        .halt(halt),
        .halted(halted),
        .rx_valid(rx_valid),
        .rx_byte(rx_byte),
        .tx_valid(tx_valid),
        .tx_byte(tx_byte),
        .host_cmd(host_cmd),
        .host_address(host_address),
        .host_data(host_data),
        .host_mask(host_mask),
        .host_status(host_status),
        .host_read_data(host_read_data),
        .image_load(image_load),
        .image_path(image_path),
        .image_loaded(image_loaded),
        .image_words(image_words),
        .cycles(cycles),
        .retire_count(retire_count),
        .retire_valid(retire_valid),
        .retire(retire),
        .csr_observe(unused_csr_observe),
        .retire_tail(retire_tail),
        .memset_code_base(memset_code_base),
        .memset_code_end(memset_code_end),
        .memset_registers(memset_registers),
        .memset_inside_registers(memset_inside_registers),
        .memset_known(memset_known),
        .memset_inside_known(memset_inside_known),
        .memset_entry_registers(memset_entry_registers),
        .memset_entry_known(memset_entry_known),
        .memset_entry_seen(memset_entry_seen),
        .memset_inside_seen(memset_inside_seen),
        .memset_entry_cycle(memset_entry_cycle),
        .memset_entry_count(memset_entry_count),
        .memset_inside_cycle(memset_inside_cycle),
        .memset_inside_count(memset_inside_count),
        .memset_inside_pc(memset_inside_pc),
        .console_count(console_count),
        .console_byte(console_byte),
        .console_bit_clks(console_bit_clks),
        .boot_rom_enabled(boot_rom_enabled),
        .sdram_initialized(sdram_initialized),
        .model_refreshes(model_refreshes),
        .model_reads(model_reads),
        .model_writes(model_writes),
        .model_unwritten(model_unwritten),
        .sdram_event_count(sdram_event_count),
        .sdram_event_write(sdram_event_write),
        .sdram_event_offset(sdram_event_offset)
    );
endmodule
