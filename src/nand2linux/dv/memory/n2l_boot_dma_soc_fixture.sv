// Full SoC boundary: synthetic boot DMA writes SDRAM before first CPU retire.
module n2l_boot_dma_soc_fixture #(
    parameter bit UART_MEM_ENABLE = 1'b0,
    parameter bit ROM_BOOT = 1'b0,
    parameter bit FAST_MEMORY = 1'b0
) (
    input logic bench_rx_valid,
    input logic [7:0] bench_rx_byte,
    input logic bench_tx_ready, bench_tx_drained,
    output logic bench_tx_valid,
    output logic [7:0] bench_tx_byte,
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
    input  logic         stall_engine_ready,
    input  logic         stall_producers_stopped,
    input  logic         boot_serial_rx,
    output logic         boot_serial_tx,
    output logic         boot_link_high_rate,
    output logic         boot_link_fault,
    output logic [15:0]  boot_rx_errors,
    output logic [7:0]   warm_host_status,
    output logic         warm_busy,
    output logic         warm_failed,
    output logic         warm_reset_active,
    output logic         warm_request_accept,
    output logic [3:0]   warm_phase,
    output logic         engine_ready_actual,
    output logic         cpu_request_active,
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
    logic unused_628_loader_tx_ready_0;
    logic unused_628_loader_rx_valid_1;
    logic [7:0] unused_628_loader_rx_byte_2;
    logic [15:0] unused_628_loader_rx_errors_3;
    logic unused_628_loader_isolated_4;
    logic unused_628_uart_link_reset_5;

    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

    timeunit 1ns;
    timeprecision 1ps;
    localparam int CLK_SCALE = FAST_MEMORY ? 2 : 1;
    logic soc_rst;
    if (UART_MEM_ENABLE) begin : g_bench_observations
        // Bounded cold-link diagnostics: inspect the original byte timing,
        // including bytes presented while synchronized reset is asserted.
        int observation_cycles = 0;
        always @(posedge clk) begin
            if (observation_cycles < 80) begin
                $display("BENCH_LINK cycle=%0d rst=%b soc_rst=%b link_rst=%b mem_ready=%b rx=%b/%02x ep_rx=%b/%02x legacy=%b blocked=%b idle=%b owner=%b start=%b header=%b done=%b tx=%b/%02x ready=%b drained=%b",
                    observation_cycles, rst, soc_rst, u_soc.uart_link_reset,
                    engine_ready_actual, bench_rx_valid, bench_rx_byte,
                    u_soc.g_uart_mem.u_link.rx_valid, u_soc.g_uart_mem.u_link.rx_byte,
                    u_soc.g_uart_mem.legacy_owned, u_soc.bench_block,
                    u_soc.g_uart_mem.u_link.down_idle, u_soc.g_uart_mem.u_link.owner,
                    u_soc.g_uart_mem.frame_start, u_soc.g_uart_mem.header_valid,
                    u_soc.g_uart_mem.response_done, bench_tx_valid, bench_tx_byte,
                    bench_tx_ready, bench_tx_drained);
            end
            observation_cycles <= observation_cycles + 1;
        end
    end
    bit mem_clk, device_clk;
    if (FAST_MEMORY) begin : g_fast_memory_clock
        n2l_reset_sync u_release (.clk(clk), .async_reset(rst), .rst(soc_rst));
        // CPU cocotb Clock starts low: rising edges20+40k ns.
        initial mem_clk = 1;
        always #5ns mem_clk = ~mem_clk;
        initial begin
            device_clk = 0;
            #7ns;
            forever begin
                device_clk = 1; #5ns;
                device_clk = 0; #5ns;
            end
        end
    end else begin : g_legacy_memory_clock
        assign soc_rst = rst;
        assign mem_clk = clk;
        assign device_clk = ~clk;
    end
    logic [12:0] dram_addr;
    logic [1:0] dram_ba;
    logic dram_cas_n, dram_cke, dram_clk, dram_cs_n;
    logic dram_ras_n, dram_we_n;
    logic [3:0] dram_dqm;
    tri [31:0] dram_dq;
    n2l_pkg::t_retire retire;
    logic unused_debug_ack, unused_uart_tx, unused_console_tx_valid;
    logic [7:0] unused_console_tx_byte;
    logic unused_uart_irq, unused_hsync, unused_vsync;
    logic [3:0] unused_r, unused_g, unused_b;
    logic unused_host_ready;
    n2l_pkg::t_host_mem_resp unused_host_resp;
    logic [19:0] unused_bit_clks;
    logic unused_platform_ready;
    logic unused_boot_dma_sdram_idle;
    logic boot_rx_valid, boot_tx_ready, boot_tx_drained, boot_rx_busy, unused_boot_tx_busy;
    logic [7:0] boot_rx_byte, boot_tx_byte;
    logic [19:0] boot_bit_clks;
    logic boot_tx_valid, unused_boot_engine_rx_valid, unused_boot_engine_tx_ready;
    n2l_pkg::t_host_mem_req host_request;
    int unused_model_unwritten, unused_event_count, unused_event_offset;
    logic unused_event_write;

    assign host_request = warm_request ?
        '{cmd:n2l_pkg::MEM_CMD_WRITE,
          address:n2l_pkg::N2L_N2L_WARM_RESET_BASE_ADDR + n2l_pkg::N2L_WARM_RESET_REQUEST_OFFSET,
          wr_data:n2l_pkg::N2L_WARM_RESET_REQUEST_KEY, byte_en:4'hF} : '0;
    assign warm_host_status = unused_host_resp.status;
    assign warm_reset_active = u_soc.warm_rst;
    assign warm_request_accept = u_soc.u_n2l_warm_reset.request_accept;
    assign warm_phase = u_soc.u_n2l_warm_reset.phase_q;
    assign engine_ready_actual = u_soc.sdram_engine_ready;
    assign cpu_request_active = u_soc.sdram_req_valid;

    // Board-equivalent boot UART boundary: the CPU owner holds this PHY and
    // handoff in reset; the supervisor's warm reset must release it at 2M.
    n2l_boot_uart_handoff #(.EXACT_2M_QUARTERS(25*CLK_SCALE)) u_boot_handoff (
        .clk(clk), .rst(rst || cpu_run),
        .rx_valid(boot_rx_valid), .rx_byte(boot_rx_byte),
        .rx_errors(boot_rx_errors), .rx_idle(!boot_rx_busy),
        .tx_ready(boot_tx_ready), .tx_drained(boot_tx_drained),
        .engine_tx_valid(1'b0), .engine_tx_byte('0),
        .engine_tx_ready(unused_boot_engine_tx_ready),
        .engine_rx_valid(unused_boot_engine_rx_valid),
        .phy_bit_clks(boot_bit_clks),
        .phy_tx_valid(boot_tx_valid), .phy_tx_byte(boot_tx_byte),
        .high_rate(boot_link_high_rate), .fault(boot_link_fault)
    );
    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1), .EXACT_2M_QUARTERS(25*CLK_SCALE)) u_boot_phy (
        .clk(clk), .rst(rst || cpu_run), .bit_clks(boot_bit_clks),
        .tx_valid(boot_tx_valid), .tx_byte(boot_tx_byte),
        .tx_ready(boot_tx_ready), .tx_drained(boot_tx_drained),
        .rx_valid(boot_rx_valid), .rx_byte(boot_rx_byte),
        .rx(boot_serial_rx), .tx(boot_serial_tx),
        .tx_busy(unused_boot_tx_busy), .rx_busy(boot_rx_busy),
        .rx_frame_errors(boot_rx_errors)
    );

    // DV-only late-readiness injection after the real supervisor's safe
    // commit. The SDRAM command engine itself remains unmodified.
    always @(posedge stall_engine_ready) force u_soc.sdram_engine_ready = 1'b0;
    always @(negedge stall_engine_ready) release u_soc.sdram_engine_ready;
    always @(posedge stall_producers_stopped) force u_soc.warm_producers_stopped = 1'b0;
    always @(negedge stall_producers_stopped) release u_soc.warm_producers_stopped;

    logic unused_jtag_tdo;
    assign bench_tx_valid = unused_console_tx_valid;
    assign bench_tx_byte = unused_console_tx_byte;
    n2l_soc #(
        .UART_MEM_ENABLE(UART_MEM_ENABLE),
        .UART16550_SIM_FAST_TX(!UART_MEM_ENABLE),
        .SDRAM_FAST(FAST_MEMORY),
        .UART16550_DIVISOR_PRESCALE(CLK_SCALE), .CLINT_MTIME_DIVIDE(CLK_SCALE),
        .BOOT_DMA_ENABLE              (1'b1),
        .BOOT_ROM_ENABLE              (ROM_BOOT),
        .BOOT_ROM_HEX_NAME            ("n2l_boot_rom_fixture.hex"),
        .VGA_ENABLE                   (1'b1),
        .SOC_CLK_HZ                   (12_500_000*CLK_SCALE),
        .SDRAM_REFRESH_INTERVAL_CYCLES(FAST_MEMORY ? n2l_sdram_pkg::SDRAM_FAST_REFRESH_INTERVAL : 62),
        .SDRAM_REFRESH_DEADLINE_CYCLES(FAST_MEMORY ? n2l_sdram_pkg::SDRAM_FAST_REFRESH_DEADLINE : 97),
        .SDRAM_READ_CAPTURE_CYCLES    (FAST_MEMORY ? n2l_sdram_pkg::SDRAM_FAST_READ_CAPTURE : n2l_sdram_pkg::SDRAM_READ_CAPTURE)
    ) u_soc (
        .clk_mem(mem_clk), .clk_sdram(device_clk),
        .clk                (clk),
        .rst                (soc_rst),
        .debug_halt_req     (1'b0),
        .debug_pc_rst       (1'b0),
        .debug_halt_ack     (unused_debug_ack),
        .uart_rx            (1'b1),
        .uart_tx            (unused_uart_tx),
        .ext_irq_sources    ('0),
         .console_tx_ready(!UART_MEM_ENABLE || bench_tx_ready), .console_tx_drained(!UART_MEM_ENABLE || bench_tx_drained), .console_rx_idle(1'b1),
        .loader_tx_valid(1'b0), .loader_tx_byte(8'b0), .loader_tx_ready(unused_628_loader_tx_ready_0),
        .loader_rx_valid(unused_628_loader_rx_valid_1), .loader_rx_byte(unused_628_loader_rx_byte_2), .loader_rx_errors(unused_628_loader_rx_errors_3), .loader_isolated(unused_628_loader_isolated_4), .uart_link_reset(unused_628_uart_link_reset_5),
        .console_tx_valid   (unused_console_tx_valid),
        .console_tx_byte    (unused_console_tx_byte),
        .console_rx_valid   (UART_MEM_ENABLE && bench_rx_valid),
        .console_rx_byte    (bench_rx_byte),
        .console_rx_frame_errors(16'd0),
        .uart_irq           (unused_uart_irq),
        .console_bit_clks   (unused_bit_clks),
        .vga_pix_clk        (UART_MEM_ENABLE ? clk : 1'b0),
        .vga_hsync          (unused_hsync),
        .vga_vsync          (unused_vsync),
        .vga_r              (unused_r),
        .vga_g              (unused_g),
        .vga_b              (unused_b),
        .jtag_tck(1'b0), .jtag_tdi(1'b0), .jtag_tdo(unused_jtag_tdo), .jtag_ir(2'b0),
        .jtag_capture(1'b0), .jtag_shift(1'b0), .jtag_update(1'b0), .jtag_update_ir(1'b0),
        .ps2_clk            (1'b1),
        .ps2_data           (1'b1),
        .host_mem_req       (host_request),
        .host_mem_req_ready (unused_host_ready),
        .host_mem_resp      (unused_host_resp),
        .boot_dma_req_valid (dma_req_valid),
        .boot_dma_req_write (dma_req_write),
        .boot_dma_req_address(dma_req_address),
        .boot_dma_req_data  (dma_req_data),
        .boot_dma_req_mask  (dma_req_mask),
        .boot_dma_req_ready (dma_req_ready),
        .boot_dma_resp_valid(dma_resp_valid),
        .boot_dma_resp_data (dma_resp_data),
        .boot_dma_verified_release(verified_release),
        .boot_dma_drained   (dma_drained),
        .boot_dma_fault     (dma_fault),
        .boot_cpu_run       (cpu_run),
        .boot_dma_sdram_idle(unused_boot_dma_sdram_idle),
        .boot_record_valid (ROM_BOOT && boot_record_valid),
        .boot_record_generation(ROM_BOOT ? boot_record_generation : '0),
        .boot_record_entry (ROM_BOOT ? boot_record_entry : '0),
        .boot_record_dtb   (ROM_BOOT ? boot_record_dtb : '0),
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
        .platform_ready     (unused_platform_ready)
    );
    assign retire_pc = retire.pc;
    assign retire_instruction = retire.instruction;

    n2l_sdram_model #(.ALLOW_UNWRITTEN(1'b1), .CLOCK_HZ(FAST_MEMORY ? n2l_sdram_pkg::SDRAM_FAST_CLOCK_HZ : n2l_sdram_pkg::SDRAM_CLOCK_HZ), .IO_DELAY_PS(FAST_MEMORY ? 12000 : 0)) u_device (
        .rst              (rst),
        .dram_clk         (dram_clk),
        .addr             (dram_addr),
        .bank             (dram_ba),
        .ras_n            (dram_ras_n),
        .cas_n            (dram_cas_n),
        .we_n             (dram_we_n),
        .cke              (dram_cke),
        .cs_n             (dram_cs_n),
        .dqm             (dram_dqm),
        .dq               (dram_dq),
        .refreshes        (model_refreshes),
        .reads            (model_reads),
        .writes           (model_writes),
        .unwritten_reads  (unused_model_unwritten),
        .event_count      (unused_event_count),
        .event_write      (unused_event_write),
        .event_offset     (unused_event_offset)
    );
    // The SDRAM part has no reset pin. For a second cold epoch within one DV
    // run, restart only its protocol model; sparse backing contents survive.
    always @(posedge rst) u_device.reinitialize();
endmodule
