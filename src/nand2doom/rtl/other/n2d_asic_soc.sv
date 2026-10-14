// Full nand2doom padless ASIC core: DE2-115-equivalent product geometry.
// Clock generation, pads, package and the 64 MiB SDRAM device are external.
// Every digital controller, cache, on-chip memory and input/video function
// remains inside this boundary; scan inputs are the neutral TAP interface.
module n2d_asic_soc
    import n2d_pkg::*;
(
    input logic clk_i,
    input logic reset_ni,
    input logic clock_ready_i,
    input logic uart_rx_i,
    output logic uart_tx_o,
    input logic ps2_clk_i, ps2_data_i,
    input logic scan_tck_i, scan_tdi_i, scan_capture_i, scan_shift_i,
    input logic scan_update_i, scan_update_ir_i,
    input logic [1:0] scan_ir_i,
    output logic scan_tdo_o,
    output logic [3:0] vga_red_o, vga_green_o, vga_blue_o,
    output logic vga_hsync_o, vga_vsync_o, vga_clk_o,
    output logic [12:0] sdram_address_o,
    output logic [1:0] sdram_bank_o, sdram_dqm_o,
    output logic sdram_cke_o, sdram_cs_n_o, sdram_ras_n_o,
    output logic sdram_cas_n_o, sdram_we_n_o, sdram_clk_o,
    input logic [15:0] sdram_dq_i,
    output logic [15:0] sdram_dq_o,
    output logic sdram_dq_oe_o,
    output logic initialized_o, halt_ack_o, reset_active_o
);
    logic reset, system_reset, init_done, halt_ack;
    /* verilator lint_off UNUSEDSIGNAL */
    logic [2:0] memory_request_prefetch;
    logic [2:0] memory_request_valid, memory_request_ready, memory_request_write;
    logic [77:0] memory_request_address;
    logic [383:0] memory_request_write_data, memory_response_data;
    logic [47:0] memory_request_byte_enable;
    /* verilator lint_on UNUSEDSIGNAL */
    logic [2:0] memory_response_valid, memory_response_error;
    logic [12:0] address;
    logic [1:0] bank, dqm;
    logic cke, cs_n, ras_n, cas_n, we_n, dq_oe;
    logic [15:0] dq_out, dq_in;

    n2a_reset_sync u_reset (.clk_i,
        .async_reset_i(!reset_ni || !clock_ready_i), .reset_o(reset));
    assign system_reset = reset || !init_done;
    assign reset_active_o = system_reset;
    assign initialized_o = init_done;
    assign halt_ack_o = halt_ack;

    // Architectural observation ports are simulation/debug monitors, not pins.
    /* verilator lint_off PINCONNECTEMPTY */
    // The whole debug link runs at the 3 Mbaud load rate (io/HAS.md "Link
    // rate"); two full-width 320x200 framebuffer banks fit the DE2-115 M9K
    // budget (video/HAS.md), as does the 32 KiB four-way D-cache
    // (memory/HAS.md).
    n2d_system #(.UART_BAUD(N2D_UART_LOAD_BAUD),
                 .FRAMEBUFFER_FULL_WIDTH(1'b1), .DCACHE_WAYS(4),
                 .DCACHE_PREFETCH_LINES(2), .EXTERNAL_JTAG(1'b1)) u_system (
        .scan_tck_i, .scan_tdi_i, .scan_capture_i, .scan_shift_i,
        .scan_update_i, .scan_update_ir_i, .scan_ir_i, .scan_tdo_o,
        .clk_i(clk_i),
        .reset_i(system_reset),
        .uart_rx_i(uart_rx_i),
        .ps2_clk_i(ps2_clk_i),
        .ps2_data_i(ps2_data_i),
        .uart_tx_o(uart_tx_o),
        .halt_ack_o(halt_ack),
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
        .vga_red_o(vga_red_o),
        .vga_green_o(vga_green_o),
        .vga_blue_o(vga_blue_o),
        .vga_hsync_o(vga_hsync_o),
        .vga_vsync_o(vga_vsync_o),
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
        .clk_i(clk_i), .reset_i(reset),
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
        .init_done_o(init_done), .sdram_address_o(address), .sdram_bank_o(bank),
        .sdram_cke_o(cke), .sdram_cs_n_o(cs_n), .sdram_ras_n_o(ras_n),
        .sdram_cas_n_o(cas_n), .sdram_we_n_o(we_n), .sdram_dqm_o(dqm),
        .sdram_dq_o(dq_out), .sdram_dq_oe_o(dq_oe), .sdram_dq_i(dq_in));

    // Board-equivalent falling-edge launches, before external pads/loads.
    assign sdram_clk_o = ~clk_i;
    assign vga_clk_o = ~clk_i;
    assign sdram_address_o = address;
    assign sdram_bank_o = bank;
    assign sdram_cke_o = cke;
    assign sdram_cs_n_o = cs_n;
    assign sdram_ras_n_o = ras_n;
    assign sdram_cas_n_o = cas_n;
    assign sdram_we_n_o = we_n;
    assign sdram_dqm_o = dqm;
    assign sdram_dq_o = dq_out;
    assign sdram_dq_oe_o = dq_oe;
    assign dq_in = sdram_dq_i;
endmodule
