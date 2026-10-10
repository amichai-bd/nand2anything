// Real boot UART/DMA protocol feeding the ROM-enabled SoC and SDRAM model.
module n2l_boot_dma_pin_rom_fixture (
    input logic clk, rst, serial_rx,
    output logic serial_tx, high_rate, handoff_fault, engine_fault,
    output logic boot_rx_valid, mux_fault, cpu_run, record_valid,
    output logic [31:0] record_generation, record_entry, record_dtb,
    output logic [31:0] line_writes, line_reads, wait_cycles,
    output logic sdram_initialized, retire_valid,
    output logic [31:0] retire_pc, retire_instruction,
    output int model_reads, model_writes, model_refreshes
);
    logic [19:0] phy_bit_clks;
    logic [7:0] phy_rx_byte, phy_tx_byte, engine_tx_byte;
    logic phy_rx_valid, phy_rx_busy, phy_tx_valid, phy_tx_ready;
    logic phy_tx_drained, unused_phy_tx_busy;
    logic [15:0] phy_rx_errors;
    logic engine_tx_valid, engine_tx_ready;
    logic dma_req_valid, dma_req_write, dma_req_ready, dma_resp_valid;
    logic [25:0] dma_req_address;
    logic [127:0] dma_req_data, dma_resp_data;
    logic [15:0] dma_req_mask;
    logic verified_release, dma_drained, dma_fault;
    logic unused_boot_serial_tx, unused_boot_link_high_rate, unused_boot_link_fault;
    logic [15:0] unused_boot_rx_errors;
    logic [7:0] unused_warm_host_status;
    logic unused_warm_busy, unused_warm_failed, unused_warm_reset_active;
    logic unused_warm_request_accept, unused_engine_ready_actual;
    logic unused_cpu_request_active, unused_rst_func;
    logic [3:0] unused_warm_phase;

    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1)) u_phy (
        .clk(clk), .rst(rst || cpu_run), .bit_clks(phy_bit_clks),
        .tx_valid(phy_tx_valid), .tx_byte(phy_tx_byte),
        .tx_ready(phy_tx_ready), .tx_drained(phy_tx_drained),
        .rx_valid(phy_rx_valid), .rx_byte(phy_rx_byte),
        .rx(serial_rx), .tx(serial_tx), .tx_busy(unused_phy_tx_busy),
        .rx_busy(phy_rx_busy), .rx_frame_errors(phy_rx_errors)
    );
    n2l_boot_uart_handoff u_handoff (
        .clk(clk), .rst(rst || cpu_run),
        .rx_valid(phy_rx_valid), .rx_byte(phy_rx_byte),
        .rx_errors(phy_rx_errors), .rx_idle(!phy_rx_busy),
        .tx_ready(phy_tx_ready), .tx_drained(phy_tx_drained),
        .engine_tx_valid(engine_tx_valid), .engine_tx_byte(engine_tx_byte),
        .engine_tx_ready(engine_tx_ready), .engine_rx_valid(boot_rx_valid),
        .phy_bit_clks(phy_bit_clks), .phy_tx_valid(phy_tx_valid),
        .phy_tx_byte(phy_tx_byte), .high_rate(high_rate), .fault(handoff_fault)
    );
    n2l_boot_dma_board u_dma (
        .clk(clk), .rst(rst || (!high_rate && !cpu_run)),
        .rx_valid(boot_rx_valid), .rx_byte(phy_rx_byte),
        .rx_errors(phy_rx_errors), .rx_idle(!phy_rx_busy),
        .tx_valid(engine_tx_valid), .tx_byte(engine_tx_byte),
        .tx_ready(engine_tx_ready), .tx_drained(phy_tx_drained),
        // DV tap: the shared SoC fixture does not export this mux idle signal.
        .sdram_idle(u_fixture.u_soc.boot_dma_sdram_idle),
        .sdram_initialized(sdram_initialized),
        .dma_drained(dma_drained), .mux_fault(dma_fault),
        .dma_req_valid(dma_req_valid), .dma_req_write(dma_req_write),
        .dma_req_address(dma_req_address), .dma_req_data(dma_req_data),
        .dma_req_mask(dma_req_mask), .dma_req_ready(dma_req_ready),
        .dma_resp_valid(dma_resp_valid), .dma_resp_data(dma_resp_data),
        .verified_release(verified_release),
        .record_valid(record_valid), .record_generation(record_generation),
        .record_entry(record_entry), .record_dtb(record_dtb),
        .fault(engine_fault), .line_writes(line_writes),
        .line_reads(line_reads), .wait_cycles(wait_cycles)
    );
    assign mux_fault = dma_fault;
    logic unused_fixture_cpu_clk, unused_fast_memory_enabled, unused_fixture_mem_clk;
    logic unused_fixture_mem_last, unused_fixture_cold_reset, unused_phase_mutant;
    n2l_boot_dma_soc_fixture #(.ROM_BOOT(1'b1)) u_fixture (
        .fixture_cpu_clk(unused_fixture_cpu_clk), .fast_memory_enabled(unused_fast_memory_enabled),
        .fixture_mem_clk(unused_fixture_mem_clk), .fixture_mem_last(unused_fixture_mem_last),
        .fixture_cold_reset(unused_fixture_cold_reset), .phase_mutant(unused_phase_mutant),
        .clk(clk), .rst(rst), .dma_req_valid(dma_req_valid),
        .dma_req_write(dma_req_write), .dma_req_address(dma_req_address),
        .dma_req_data(dma_req_data), .dma_req_mask(dma_req_mask),
        .dma_req_ready(dma_req_ready), .dma_resp_valid(dma_resp_valid),
        .dma_resp_data(dma_resp_data), .verified_release(verified_release),
        .boot_record_valid(record_valid),
        .boot_record_generation(record_generation),
        .boot_record_entry(record_entry), .boot_record_dtb(record_dtb),
        .warm_request(1'b0), .stall_engine_ready(1'b0),
        .stall_producers_stopped(1'b0), .boot_serial_rx(1'b1),
        .boot_serial_tx(unused_boot_serial_tx),
        .boot_link_high_rate(unused_boot_link_high_rate),
        .boot_link_fault(unused_boot_link_fault),
        .boot_rx_errors(unused_boot_rx_errors),
        .warm_host_status(unused_warm_host_status),
        .warm_busy(unused_warm_busy), .warm_failed(unused_warm_failed),
        .warm_reset_active(unused_warm_reset_active),
        .warm_request_accept(unused_warm_request_accept),
        .warm_phase(unused_warm_phase),
        .engine_ready_actual(unused_engine_ready_actual),
        .cpu_request_active(unused_cpu_request_active),
        .dma_drained(dma_drained), .dma_fault(dma_fault),
        .cpu_run(cpu_run), .rst_func(unused_rst_func),
        .retire_valid(retire_valid), .retire_pc(retire_pc),
        .retire_instruction(retire_instruction),
        .sdram_initialized(sdram_initialized), .model_reads(model_reads),
        .model_writes(model_writes), .model_refreshes(model_refreshes)
    );
endmodule
