// Same physical SoC boundary as the synthetic owner test, with the DMA boot
// record and actual reset ROM selected before the CPU is released.
module n2l_boot_dma_rom_fixture (
    input  logic         clk,
    input  logic         rst,
    input  logic         dma_req_valid,
    input  logic         dma_req_write,
    input  logic [25:0]  dma_req_address,
    input  logic [127:0] dma_req_data,
    input  logic [15:0]  dma_req_mask,
    output logic         dma_req_ready,
    output logic         dma_resp_valid,
    output logic [127:0] dma_resp_data,
    input  logic         verified_release,
    input  logic         boot_record_valid,
    input  logic [31:0]  boot_record_generation,
    input  logic [31:0]  boot_record_entry,
    input  logic [31:0]  boot_record_dtb,
    input  logic         warm_request,
    output logic [7:0]   warm_host_status,
    output logic         warm_busy,
    output logic         warm_failed,
    output logic         dma_drained,
    output logic         dma_fault,
    output logic         cpu_run,
    output logic         rst_func,
    output logic         retire_valid,
    output logic [31:0]  retire_pc,
    output logic [31:0]  retire_instruction,
    output logic         sdram_initialized,
    output int           model_reads,
    output int           model_writes,
    output int           model_refreshes
);
    logic unused_boot_serial_tx, unused_boot_link_high_rate, unused_boot_link_fault;
    logic [15:0] unused_boot_rx_errors;
    logic unused_warm_reset_active, unused_warm_request_accept;
    logic [3:0] unused_warm_phase;
    logic unused_engine_ready_actual, unused_cpu_request_active;
    logic unused_fixture_cpu_clk, unused_fast_memory_enabled, unused_fixture_mem_clk;
    logic unused_fixture_mem_last, unused_fixture_cold_reset, unused_phase_mutant;
    n2l_boot_dma_soc_fixture #(.ROM_BOOT(1'b1)) u_fixture (
        .fixture_cpu_clk(unused_fixture_cpu_clk), .fast_memory_enabled(unused_fast_memory_enabled),
        .fixture_mem_clk(unused_fixture_mem_clk), .fixture_mem_last(unused_fixture_mem_last),
        .fixture_cold_reset(unused_fixture_cold_reset), .phase_mutant(unused_phase_mutant),
        .stall_engine_ready(1'b0), .stall_producers_stopped(1'b0),
        .boot_serial_rx(1'b1), .boot_serial_tx(unused_boot_serial_tx),
        .boot_link_high_rate(unused_boot_link_high_rate),
        .boot_link_fault(unused_boot_link_fault), .boot_rx_errors(unused_boot_rx_errors),
        .warm_reset_active(unused_warm_reset_active),
        .warm_request_accept(unused_warm_request_accept),
        .warm_phase(unused_warm_phase),
        .engine_ready_actual(unused_engine_ready_actual),
        .cpu_request_active(unused_cpu_request_active),
        .*
    );
endmodule
