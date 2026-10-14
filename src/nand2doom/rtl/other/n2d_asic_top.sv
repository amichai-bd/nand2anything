// Integrated ASIC top of the full nand2doom SoC (platform/HAS.md "ASIC top").
// It equals n2d_de2_115 (same n2d_system parameters, memory controller,
// reset order and SDRAM/VGA clocking) with only what a chip forces:
// - The 25 MHz system clock enters on clk_25_i; there is no PLL. reset_n_i
//   takes the place of KEY[0] and the PLL lock.
// - No LED, 7-segment, VGA_BLANK_N/SYNC_N or DQM[3:2] constants: one x16
//   SDRAM, 4-bit RGB and HS/VS go straight to pads.
// - DRAM_DQ is split into dram_dq_o/dram_dq_oe_o/dram_dq_i for a
//   bidirectional pad cell; there is no tri-state net in the core.
// - The keyboard endpoint's nine Virtual JTAG scan signals are chip ports
//   (n2d_system JTAG_SCAN_PORTS), so synthesis keeps the endpoint exactly.
// DRAM_CLK and VGA_CLK stay the inverted 25 MHz clock.
module n2d_asic_top
    import n2d_pkg::*;
(
    input  logic        clk_25_i,
    input  logic        reset_n_i,
    input  logic        uart_rx_i,
    output logic        uart_tx_o,
    input  logic        ps2_clk_i,
    input  logic        ps2_data_i,
    input  logic        jtag_tck_i,
    input  logic        jtag_tdi_i,
    input  logic        jtag_capture_i,
    input  logic        jtag_shift_i,
    input  logic        jtag_update_i,
    input  logic        jtag_update_ir_i,
    input  logic [1:0]  jtag_ir_i,
    output logic        jtag_tdo_o,
    output logic [3:0]  vga_r_o,
    output logic [3:0]  vga_g_o,
    output logic [3:0]  vga_b_o,
    output logic        vga_hs_o,
    output logic        vga_vs_o,
    output logic        vga_clk_o,
    output logic        dram_clk_o,
    output logic        dram_cke_o,
    output logic        dram_cs_n_o,
    output logic        dram_ras_n_o,
    output logic        dram_cas_n_o,
    output logic        dram_we_n_o,
    output logic [1:0]  dram_ba_o,
    output logic [12:0] dram_addr_o,
    output logic [1:0]  dram_dqm_o,
    output logic [15:0] dram_dq_o,
    output logic        dram_dq_oe_o,
    input  logic [15:0] dram_dq_i
);
    logic reset, system_reset;
    logic init_done;
    // Instruction line traffic is read-only; its write payload is unused.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [2:0] memory_request_prefetch;
    logic [2:0] memory_request_valid, memory_request_ready, memory_request_write;
    logic [77:0] memory_request_address;
    logic [383:0] memory_request_write_data, memory_response_data;
    logic [47:0] memory_request_byte_enable;
    /* verilator lint_on UNUSEDSIGNAL */
    logic [2:0] memory_response_valid, memory_response_error;

    n2a_reset_sync u_reset (.clk_i(clk_25_i),
        .async_reset_i(!reset_n_i), .reset_o(reset));
    // The SDRAM initializes first; UART and CPU start together afterward.
    assign system_reset = reset || !init_done;

    // Architectural observation ports are simulation/debug monitors, not pins.
    /* verilator lint_off PINCONNECTEMPTY */
    // The DE2-115 configuration: 3 Mbaud load-rate debug link, full-width
    // framebuffer banks, 32 KiB four-way D-cache with two prefetch lines.
    n2d_system #(.UART_BAUD(N2D_UART_LOAD_BAUD),
                 .FRAMEBUFFER_FULL_WIDTH(1'b1), .DCACHE_WAYS(4),
                 .DCACHE_PREFETCH_LINES(2), .JTAG_SCAN_PORTS(1'b1)) u_system (
        .clk_i(clk_25_i),
        .reset_i(system_reset),
        .uart_rx_i,
        .ps2_clk_i,
        .ps2_data_i,
        .uart_tx_o,
        .jtag_tck_i,
        .jtag_tdi_i,
        .jtag_capture_i,
        .jtag_shift_i,
        .jtag_update_i,
        .jtag_update_ir_i,
        .jtag_ir_i,
        .jtag_tdo_o,
        .halt_ack_o(),
        .observation_valid_o(),
        .observation_order_o(),
        .observation_pc_o(),
        .observation_instruction_o(),
        .observation_next_pc_o(),
        .observation_rd_address_o(),
        .observation_rd_write_o(),
        .observation_rd_write_data_o(),
        .observation_memory_valid_o(),
        .observation_memory_write_o(),
        .observation_memory_address_o(),
        .observation_memory_read_data_o(),
        .observation_memory_write_data_o(),
        .observation_memory_read_mask_o(),
        .observation_memory_write_mask_o(),
        .observation_trap_o(),
        .observation_cause_o(),
        .observation_trap_value_o(),
        .framebuffer_write_valid_o(),
        .framebuffer_write_address_o(),
        .framebuffer_write_data_o(),
        .framebuffer_write_strobe_o(),
        .framebuffer_front_bank_o(),
        .framebuffer_swap_pending_o(),
        .instruction_hit_event_o(),
        .instruction_miss_event_o(),
        .data_hit_event_o(),
        .data_miss_event_o(),
        .debug_memory_request_valid_o(),
        .ps2_event_consumed_o(),
        .system_completion_o(),
        .system_tick_o(),
        .pixel_x_o(),
        .pixel_y_o(),
        .visible_o(),
        .vga_red_o(vga_r_o),
        .vga_green_o(vga_g_o),
        .vga_blue_o(vga_b_o),
        .vga_hsync_o(vga_hs_o),
        .vga_vsync_o(vga_vs_o),
        .frame_start_o(),
        .frame_end_o(),
        .frame_sequence_o(),
        .memory_request_valid_o(memory_request_valid),
        .memory_request_prefetch_o(memory_request_prefetch),
        .memory_request_ready_i(memory_request_ready),
        .memory_request_write_o(memory_request_write),
        .memory_request_address_o(memory_request_address),
        .memory_request_write_data_o(memory_request_write_data),
        .memory_request_byte_enable_o(memory_request_byte_enable),
        .memory_response_valid_i(memory_response_valid),
        .memory_response_data_i(memory_response_data),
        .memory_response_error_i(memory_response_error));
    /* verilator lint_on PINCONNECTEMPTY */

    n2d_memory_controller u_memory (
        .clk_i(clk_25_i), .reset_i(reset),
        .instruction_request_valid_i(memory_request_valid[0]),
        .data_request_prefetch_i(memory_request_prefetch[1]),
        .instruction_request_ready_o(memory_request_ready[0]),
        .instruction_request_address_i(memory_request_address[0 +: 26]),
        .instruction_response_valid_o(memory_response_valid[0]),
        .instruction_response_data_o(memory_response_data[0 +: 128]),
        .instruction_response_error_o(memory_response_error[0]),
        .data_request_valid_i(memory_request_valid[1]),
        .data_request_ready_o(memory_request_ready[1]),
        .data_request_address_i(memory_request_address[26 +: 26]),
        .data_response_valid_o(memory_response_valid[1]),
        .data_response_data_o(memory_response_data[128 +: 128]),
        .data_response_error_o(memory_response_error[1]),
        .data_request_write_i(memory_request_write[1]),
        .data_request_write_data_i(memory_request_write_data[128 +: 128]),
        .data_request_byte_enable_i(memory_request_byte_enable[16 +: 16]),
        .debug_request_valid_i(memory_request_valid[2]),
        .debug_request_ready_o(memory_request_ready[2]),
        .debug_request_address_i(memory_request_address[52 +: 26]),
        .debug_response_valid_o(memory_response_valid[2]),
        .debug_response_data_o(memory_response_data[256 +: 128]),
        .debug_response_error_o(memory_response_error[2]),
        .debug_request_write_i(memory_request_write[2]),
        .debug_request_write_data_i(memory_request_write_data[256 +: 128]),
        .debug_request_byte_enable_i(memory_request_byte_enable[32 +: 16]),
        .init_done_o(init_done), .sdram_address_o(dram_addr_o),
        .sdram_bank_o(dram_ba_o), .sdram_cke_o(dram_cke_o),
        .sdram_cs_n_o(dram_cs_n_o), .sdram_ras_n_o(dram_ras_n_o),
        .sdram_cas_n_o(dram_cas_n_o), .sdram_we_n_o(dram_we_n_o),
        .sdram_dqm_o(dram_dqm_o), .sdram_dq_o(dram_dq_o),
        .sdram_dq_oe_o(dram_dq_oe_o), .sdram_dq_i(dram_dq_i));

    // Falling-edge external clocks: SDRAM commands/data and the VGA DAC
    // sample half a cycle after the rising 25 MHz launch.
    assign dram_clk_o = ~clk_25_i;
    assign vga_clk_o = ~clk_25_i;
endmodule
