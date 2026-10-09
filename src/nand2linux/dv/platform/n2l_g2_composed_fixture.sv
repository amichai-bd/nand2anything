// G2 passive observation adapter: unchanged canonical halt/SDRAM composition.
// Hierarchy names are source-checked. No forces, state injection or product hooks.
module n2l_g2_composed_fixture #(
    // Per-side cache geometry under test, forwarded to the halt fixture's SoC
    parameter int ICACHE_SET_ADRS_WIDTH = n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH,
    parameter int ICACHE_WAY_WIDTH      = n2l_cache_pkg::ICACHE_WAY_WIDTH,
    parameter int DCACHE_SET_ADRS_WIDTH = n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH,
    parameter int DCACHE_WAY_WIDTH      = n2l_cache_pkg::DCACHE_WAY_WIDTH
) (
    output logic clk,
    input logic rst, halt, rx_valid,
    input logic [7:0] rx_byte,
    input logic [1:0] host_cmd,
    input logic [31:0] host_address, host_data,
    input logic [3:0] host_mask,
    input logic image_load,
    input logic [4095:0] image_path,
    output logic image_loaded, halted,
    output logic [7:0] host_status,
    output logic [31:0] host_read_data,
    output logic uart_irq_pin, plic_uart_source,
    output logic [63:0] retire_count,
    output logic retire_valid,
    output n2l_pkg::t_retire retire,
    output logic [2047:0] retire_tail,
    output logic lookup_atomic, data_ready, atomic_start, atomic_request,
    output logic cache_accept, cache_write, cache_ready, memory_hold,
    output logic redirect, data_busy, reservation_clear,
    output logic [31:0] execute_pc, slot_pc, request_address, request_data,
    output logic [3:0] request_mask,
    output logic device_wait,  // a Q103H device access waits behind an unresolved RAM access (#304)
    output logic core_accept, core_write, uart_read, uart_pop, uart_push, uart_resident,
    output logic [7:0] uart_push_byte, uart_head_byte,
    output logic [31:0] core_address, core_data,
    output logic [3:0] core_mask,
    output logic [31:0] ma2_pc, wb_pc, trap_cause,
    output logic ma2_valid, wb_valid, trap_accept,
    output logic fetch_accept, decode_valid,
    output logic [31:0] fetch_pc, decode_pc,
    output logic [n2l_cache_pkg::FETCH_RETAINED_LINES-1:0] ibuffer_valid,
    output logic [28*n2l_cache_pkg::FETCH_RETAINED_LINES-1:0] ibuffer_lines,
    output logic fetch_translation_ready, fetch_translation_page_fault,
    output logic instruction_lookup, instruction_read, instruction_invalidate,
    output logic ic_cancel, ic_accept_ahead,
    output logic [27:0] ic_cancel_line,
    output logic ic_accept, ic_terminal, ic_hit_terminal, ic_drained, ic_owners_drained,
    output logic ic_buffer_write, ic_array_write, ic_far_request, dc_writeback,
    output logic ic_invalidating, ic_clear_tags,
    output logic [27:0] ic_accept_line, ic_terminal_line, ic_hit_line, ic_far_line, dc_writeback_line,
    output logic [2:0] ic_accept_tag,
    output logic [ICACHE_SET_ADRS_WIDTH+ICACHE_WAY_WIDTH-1:0] ic_array_address,
    output logic [127:0] ic_array_data,
    output logic dc_fill_accept, dc_fill_return, dc_drained, mc_drained,
    output logic [2:0] dc_fill_id, dc_return_id,
    output logic [27:0] dc_fill_line,
    // The I-cache geometry, for the array-address oracle
    output logic [7:0] ic_set_bits, ic_way_bits
);
    timeunit 1ns;
    timeprecision 1ps;
    // Passive child diagnostics not consumed by this gate. Typed sinks follow
    // the ROM-wrapper policy; no empty-pin warning exceptions are added.
    logic unused_tx_valid;
    logic [7:0] unused_tx_byte;
    int unused_image_words;
    logic [63:0] unused_cycles;
    logic [31:0] unused_memset_code_base;
    logic [31:0] unused_memset_code_end;
    logic [191:0] unused_memset_registers;
    logic [191:0] unused_memset_inside_registers;
    logic [5:0] unused_memset_known;
    logic [5:0] unused_memset_inside_known;
    logic [127:0] unused_memset_entry_registers;
    logic [3:0] unused_memset_entry_known;
    logic unused_memset_entry_seen;
    logic unused_memset_inside_seen;
    logic [63:0] unused_memset_entry_cycle;
    logic [63:0] unused_memset_entry_count;
    logic [63:0] unused_memset_inside_cycle;
    logic [63:0] unused_memset_inside_count;
    logic [31:0] unused_memset_inside_pc;
    logic [31:0] unused_console_count;
    logic [7:0] unused_console_byte;
    logic [19:0] unused_console_bit_clks;
    logic unused_boot_rom_enabled;
    logic unused_sdram_initialized;
    logic unused_rst_func;
    logic unused_warm_busy;
    logic unused_warm_failed;
    logic unused_platform_ready;
    logic [3:0] unused_warm_live;
    logic [3:0] unused_warm_accept_live;
    int unused_warm_accept_count;
    int unused_warm_accept_writes;
    logic unused_warm_first_seen;
    n2l_pkg::t_retire unused_warm_first_retire;
    logic [16:0] unused_warm_drain_sample;
    logic [31:0] unused_warm_drain_evictions;
    logic [31:0] unused_warm_drain_posts;
    logic unused_dram_cke_o;
    int unused_model_refreshes;
    int unused_model_reads;
    int unused_model_writes;
    int unused_model_unwritten;
    int unused_sdram_event_count;
    logic unused_sdram_event_write;
    int unused_sdram_event_offset;
    logic [12:0] unused_sdram_pin_address;
    logic [1:0] unused_sdram_pin_bank;
    logic [3:0] unused_sdram_pin_mask;
    logic [31:0] unused_sdram_pin_data;
    logic [2:0] unused_sdram_pin_command;
    logic unused_sdram_pin_clock;
    logic unused_sdram_pin_cke;
    logic unused_sdram_pin_cs_n;
    logic [69:0] unused_csr_observe;
    // Passive public cache/MC handshakes for pending-store fault coverage.
    assign dc_fill_accept = u_platform.u_n2l_soc.fill_line_req.valid && u_platform.u_n2l_soc.d_fill_ready;
    assign dc_fill_return = u_platform.u_n2l_soc.fill_late;
    assign dc_fill_id = u_platform.u_n2l_soc.d_fill_id;
    assign dc_return_id = u_platform.u_n2l_soc.d_fill_return_id;
    assign dc_fill_line = u_platform.u_n2l_soc.fill_line_req.line_addr;
    assign dc_drained = u_platform.u_n2l_soc.dcache_drained;
    assign mc_drained = u_platform.u_n2l_soc.mc_drained;
    assign ic_set_bits = 8'(ICACHE_SET_ADRS_WIDTH);
    assign ic_way_bits = 8'(ICACHE_WAY_WIDTH);
    logic [11:0] unused_perf_events;
    n2l_halt_fixture #(.ICACHE_SET_ADRS_WIDTH(ICACHE_SET_ADRS_WIDTH), .ICACHE_WAY_WIDTH(ICACHE_WAY_WIDTH),
                       .DCACHE_SET_ADRS_WIDTH(DCACHE_SET_ADRS_WIDTH), .DCACHE_WAY_WIDTH(DCACHE_WAY_WIDTH)) u_platform (
        .perf_events(unused_perf_events),
        .dv_ps2_clk (1'b1), .dv_ps2_data (1'b1),
        .clk(clk),
        .rst(rst),
        .halt(halt),
        .halted(halted),
        .rx_valid(rx_valid),
        .rx_byte(rx_byte),
        .tx_valid(unused_tx_valid),
        .tx_byte(unused_tx_byte),
        .host_cmd(host_cmd),
        .host_address(host_address),
        .host_data(host_data),
        .host_mask(host_mask),
        .host_status(host_status),
        .host_read_data(host_read_data),
        .image_load(image_load),
        .image_path(image_path),
        .image_loaded(image_loaded),
        .image_words(unused_image_words),
        .cycles(unused_cycles),
        .retire_count(retire_count),
        .retire_valid(retire_valid),
        .retire(retire),
        .csr_observe(unused_csr_observe),
        .retire_tail(retire_tail),
        .memset_code_base(unused_memset_code_base),
        .memset_code_end(unused_memset_code_end),
        .memset_registers(unused_memset_registers),
        .memset_inside_registers(unused_memset_inside_registers),
        .memset_known(unused_memset_known),
        .memset_inside_known(unused_memset_inside_known),
        .memset_entry_registers(unused_memset_entry_registers),
        .memset_entry_known(unused_memset_entry_known),
        .memset_entry_seen(unused_memset_entry_seen),
        .memset_inside_seen(unused_memset_inside_seen),
        .memset_entry_cycle(unused_memset_entry_cycle),
        .memset_entry_count(unused_memset_entry_count),
        .memset_inside_cycle(unused_memset_inside_cycle),
        .memset_inside_count(unused_memset_inside_count),
        .memset_inside_pc(unused_memset_inside_pc),
        .console_count(unused_console_count),
        .console_byte(unused_console_byte),
        .console_bit_clks(unused_console_bit_clks),
        .boot_rom_enabled(unused_boot_rom_enabled),
        .sdram_initialized(unused_sdram_initialized),
        .rst_func(unused_rst_func),
        .warm_busy(unused_warm_busy),
        .warm_failed(unused_warm_failed),
        .platform_ready(unused_platform_ready),
        .warm_live(unused_warm_live),
        .warm_accept_live(unused_warm_accept_live),
        .warm_accept_count(unused_warm_accept_count),
        .warm_accept_writes(unused_warm_accept_writes),
        .warm_first_seen(unused_warm_first_seen),
        .warm_first_retire(unused_warm_first_retire),
        .warm_drain_sample(unused_warm_drain_sample),
        .warm_drain_evictions(unused_warm_drain_evictions),
        .warm_drain_posts(unused_warm_drain_posts),
        .dram_cke_o(unused_dram_cke_o),
        .model_refreshes(unused_model_refreshes),
        .model_reads(unused_model_reads),
        .model_writes(unused_model_writes),
        .model_unwritten(unused_model_unwritten),
        .sdram_event_count(unused_sdram_event_count),
        .sdram_event_write(unused_sdram_event_write),
        .sdram_event_offset(unused_sdram_event_offset),
        .sdram_pin_address(unused_sdram_pin_address),
        .sdram_pin_bank(unused_sdram_pin_bank),
        .sdram_pin_mask(unused_sdram_pin_mask),
        .sdram_pin_data(unused_sdram_pin_data),
        .sdram_pin_command(unused_sdram_pin_command),
        .sdram_pin_clock(unused_sdram_pin_clock),
        .sdram_pin_cke(unused_sdram_pin_cke),
        .sdram_pin_cs_n(unused_sdram_pin_cs_n)
    );
    assign lookup_atomic = u_platform.u_n2l_soc.dmem_lookup_atomic_Q102H;
    assign uart_irq_pin = u_platform.u_n2l_soc.uart_irq;
    assign plic_uart_source = u_platform.u_n2l_soc.u_rv_plic.irq_sources[1];
    assign data_ready = u_platform.u_n2l_soc.u_rv_cpu.dmem_ready_Q102H;
    assign atomic_start = u_platform.u_n2l_soc.u_rv_cpu.ma_ctrl_Q102H.atomic_req_valid_Q102H &&
                          !u_platform.u_n2l_soc.u_rv_cpu.atomic_busy_Q102H;
    assign atomic_request = u_platform.u_n2l_soc.u_rv_cpu.u_rv_ma.atomic_mem_req_valid_Q103H;
    assign cache_ready = u_platform.u_n2l_soc.u_rv_dcache.cache_ready;
    assign cache_accept = u_platform.u_n2l_soc.u_rv_dcache.core_issue && cache_ready;
    assign cache_write = u_platform.u_n2l_soc.ram_req_Q103H.wr_en;
    assign request_address = {u_platform.u_n2l_soc.ram_req_Q103H.word_idx[29:0], 2'b00};
    assign request_data = u_platform.u_n2l_soc.ram_req_Q103H.wr_word;
    assign request_mask = u_platform.u_n2l_soc.ram_req_Q103H.lane_wr_en;
    assign memory_hold = u_platform.u_n2l_soc.mem_hold_Q105H;
    assign data_busy = u_platform.u_n2l_soc.u_rv_cpu.dmem_busy_Q102H;
    assign execute_pc = u_platform.u_n2l_soc.u_rv_cpu.pc_Q102H;
    assign slot_pc = u_platform.u_n2l_soc.u_rv_cpu.pc_Q103H;
    assign redirect = u_platform.u_n2l_soc.u_rv_cpu.if_ctrl.sel_next_pc_branch_target_Q102H ||
                      u_platform.u_n2l_soc.u_rv_cpu.if_ctrl.trap_redirect_Q102H;
    assign reservation_clear = u_platform.u_n2l_soc.u_rv_cpu.u_rv_ma.ctrl.dmem_wr_en_Q103H ||
                               u_platform.u_n2l_soc.u_rv_cpu.ma_ctrl_Q102H.trap_redirect_Q102H;
    assign device_wait = u_platform.u_n2l_soc.dmem_device_wait_Q103H;
    assign core_accept = u_platform.u_n2l_soc.core2dmem_req_valid_Q103H &&
                         u_platform.u_n2l_soc.core2dmem_ready_Q103H;
    assign core_write = u_platform.u_n2l_soc.core2dmem_req_Q103H.cmd == n2l_pkg::MEM_CMD_WRITE;
    assign core_address = u_platform.u_n2l_soc.core2dmem_req_Q103H.address;
    assign core_data = u_platform.u_n2l_soc.core2dmem_req_Q103H.wr_data;
    assign core_mask = u_platform.u_n2l_soc.core2dmem_req_Q103H.byte_en;
    assign uart_push = u_platform.u_n2l_soc.u_rv_uart16550.rx_push &&
                       !u_platform.u_n2l_soc.u_rv_uart16550.rx_reset;
    assign uart_push_byte = u_platform.u_n2l_soc.u_rv_uart16550.rx_byte;
    assign uart_resident = u_platform.u_n2l_soc.u_rv_uart16550.dr;
    assign uart_head_byte = u_platform.u_n2l_soc.u_rv_uart16550.rx_mem_q[
        u_platform.u_n2l_soc.u_rv_uart16550.rx_rd_ptr_q];
    assign uart_pop = u_platform.u_n2l_soc.u_rv_uart16550.rx_pop &&
                      u_platform.u_n2l_soc.u_rv_uart16550.dr;
    assign uart_read = u_platform.u_n2l_soc.uart_req_Q103H.rd_en &&
                       u_platform.u_n2l_soc.core2dmem_ready_Q103H;
    assign ma2_valid = u_platform.u_n2l_soc.u_rv_cpu.u_rv_ctrl.ctrl_valid_Q104H;
    assign wb_valid = u_platform.u_n2l_soc.u_rv_cpu.u_rv_ctrl.ctrl_valid_Q105H;
    assign trap_accept = u_platform.u_n2l_soc.u_rv_cpu.u_rv_ctrl.trap_Q102H;
    assign trap_cause = u_platform.u_n2l_soc.u_rv_cpu.csr_resp_Q102H.trap_cause;
    assign ma2_pc = u_platform.u_n2l_soc.u_rv_cpu.pc_Q104H;
    assign wb_pc = u_platform.u_n2l_soc.u_rv_cpu.pc_Q105H;
    assign fetch_accept = u_platform.u_n2l_soc.u_rv_cpu.fetch_advance_Q100H;
    assign fetch_pc = u_platform.u_n2l_soc.u_rv_cpu.fetch_vaddr_Q100H;
    assign decode_valid = u_platform.u_n2l_soc.u_rv_cpu.instruction_valid_Q101H;
    assign decode_pc = u_platform.u_n2l_soc.u_rv_cpu.pc_Q101H;
    assign ibuffer_valid = u_platform.u_n2l_soc.u_rv_icache.buf_valid_Q1H;
    for (genvar i = 0; i < n2l_cache_pkg::FETCH_RETAINED_LINES; i++) begin : gen_fetch_buffer_observation
        assign ibuffer_lines[i*28 +: 28] = u_platform.u_n2l_soc.u_rv_icache.buf_line_Q1H[i];
    end
    assign fetch_translation_ready = u_platform.u_n2l_soc.u_rv_cpu.fetch_xlate_Q100H.ready;
    assign fetch_translation_page_fault = u_platform.u_n2l_soc.u_rv_cpu.fetch_xlate_Q100H.page_fault;
    assign instruction_lookup = u_platform.u_n2l_soc.imem_lookup_Q100H;
    assign instruction_read = u_platform.u_n2l_soc.imem_rd_en_Q100H;
    assign instruction_invalidate = u_platform.u_n2l_soc.fence_i_Q102H;
    assign ic_cancel = u_platform.u_n2l_soc.u_rv_icache.ahead_cancel_Q3H;
    assign ic_cancel_line = u_platform.u_n2l_soc.u_rv_icache.iss_line_Q3H;
    assign ic_accept_ahead = u_platform.u_n2l_soc.u_rv_icache.ahead_issue;
    assign ic_accept = u_platform.u_n2l_soc.u_rv_icache.u_rv_cache_top.accepted_request.valid;
    assign ic_accept_line = u_platform.u_n2l_soc.u_rv_icache.u_rv_cache_top.accepted_request.address[31:4];
    assign ic_accept_tag = u_platform.u_n2l_soc.u_rv_icache.u_rv_cache_top.accepted_request.tag;
    assign ic_terminal = u_platform.u_n2l_soc.u_rv_icache.cache2core_rsp.valid;
    assign ic_terminal_line = u_platform.u_n2l_soc.u_rv_icache.cache2core_rsp.address[31:4];
    assign ic_hit_terminal = u_platform.u_n2l_soc.u_rv_icache.iss_valid_Q3H &&
                             u_platform.u_n2l_soc.u_rv_icache.pipe_hit_Q3H;
    assign ic_hit_line = u_platform.u_n2l_soc.u_rv_icache.iss_line_Q3H;
    // 2'd0 is INV_IDLE, the first t_inv_state encoding: Verilator 5.052
    // faults (V3Broken) on a hierarchical enum constant of the now
    // parameterized n2l_icache, so the value is compared by encoding.
    assign ic_invalidating = u_platform.u_n2l_soc.fence_i_Q102H ||
        u_platform.u_n2l_soc.u_rv_icache.inv_state_Q1H != 2'd0;
    assign ic_clear_tags = u_platform.u_n2l_soc.u_rv_icache.clear_tags;
    assign ic_drained = u_platform.u_n2l_soc.icache_drained;
    assign ic_owners_drained = u_platform.u_n2l_soc.u_rv_icache.owners_drained;
    assign ic_buffer_write = u_platform.u_n2l_soc.u_rv_icache.buffer_write;
    assign ic_array_write = u_platform.u_n2l_soc.u_rv_icache.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_enable_i;
    assign ic_array_address = u_platform.u_n2l_soc.u_rv_icache.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_address_i;
    assign ic_array_data = u_platform.u_n2l_soc.u_rv_icache.u_rv_cache_top.u_rv_cache_pipe_wrap.u_rv_cache_array_data.u_ram.write_data_i;
    assign ic_far_request = u_platform.u_n2l_soc.fetch_line_req.valid;
    assign ic_far_line = u_platform.u_n2l_soc.fetch_line_req.line_addr;
    assign dc_writeback = u_platform.u_n2l_soc.u_rv_dcache.wr_line_req.valid;
    assign dc_writeback_line = u_platform.u_n2l_soc.u_rv_dcache.wr_line_req.line_addr;
endmodule
