// Board-rate ROM/OpenSBI UART boundary after DMA-owned SDRAM loading.
module n2l_boot_dma_rom_uart_fixture (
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
    output logic         runtime_serial_tx,
    output logic         runtime_tx_drained,
    output logic         serial_tx,
    output logic [19:0]  runtime_bit_clks,
    output logic         runtime_uart_irq,
    input  logic [1:0]   host_cmd,
    input  logic [31:0]  host_address,
    input  logic [31:0]  host_data,
    input  logic [3:0]   host_mask,
    output logic         host_ready,
    output logic [7:0]   host_status,
    output logic [31:0]  host_read_data,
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

    logic [12:0] dram_addr;
    logic [1:0] dram_ba;
    logic dram_cas_n, dram_cke, dram_clk, dram_cs_n;
    logic dram_ras_n, dram_we_n;
    logic [3:0] dram_dqm;
    tri [31:0] dram_dq;
    n2l_pkg::t_retire retire;
    logic unused_debug_ack, unused_uart_tx, console_tx_valid;
    logic [7:0] console_tx_byte;
    logic console_rx_valid;
    logic [7:0] console_rx_byte;
    logic [15:0] console_rx_frame_errors;
    logic unused_phy_tx_ready, unused_phy_tx_busy, unused_phy_rx_busy;
    logic unused_hsync, unused_vsync;
    logic [3:0] unused_r, unused_g, unused_b;
    n2l_pkg::t_host_mem_resp host_resp;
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
          wr_data:n2l_pkg::N2L_WARM_RESET_REQUEST_KEY, byte_en:4'hF} :
        '{cmd:n2l_pkg::t_mem_cmd'(host_cmd), address:host_address,
          wr_data:host_data, byte_en:host_mask};
    assign warm_host_status = host_resp.status;
    assign host_status = host_resp.status;
    assign host_read_data = host_resp.rd_data;
    assign serial_tx = cpu_run ? runtime_serial_tx : boot_serial_tx;
    assign warm_reset_active = u_soc.warm_rst;
    assign warm_request_accept = u_soc.u_n2l_warm_reset.request_accept;
    assign warm_phase = u_soc.u_n2l_warm_reset.phase_q;
    assign engine_ready_actual = u_soc.sdram_engine_ready;
    assign cpu_request_active = u_soc.sdram_req_valid;

    // The board has separate boot and runtime PHYs on the same UART pins.
    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1)) u_runtime_phy (
        .clk(clk), .rst(rst_func), .bit_clks(runtime_bit_clks),
        .tx_valid(console_tx_valid), .tx_byte(console_tx_byte),
        .tx_ready(unused_phy_tx_ready), .tx_drained(runtime_tx_drained),
        .rx_valid(console_rx_valid), .rx_byte(console_rx_byte),
        .rx(boot_serial_rx), .tx(runtime_serial_tx),
        .tx_busy(unused_phy_tx_busy), .rx_busy(unused_phy_rx_busy),
        .rx_frame_errors(console_rx_frame_errors)
    );
    n2l_boot_uart_handoff u_boot_handoff (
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
    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1)) u_boot_phy (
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
    n2l_soc #(
        .BOOT_DMA_ENABLE              (1'b1),
        .BOOT_ROM_ENABLE              (1'b1),
        .BOOT_ROM_HEX_NAME            ("n2l_boot_dma_rom_uart.hex"),
        .UART16550_SIM_FAST_TX        (1'b0),
        .UART16550_DIVISOR_PRESCALE   (1),
        .UART_EXACT_2M_DIVISOR6       (1'b1),
        .VGA_ENABLE                   (1'b1),
        .SOC_CLK_HZ                   (12_500_000),
        .SDRAM_REFRESH_INTERVAL_CYCLES(62),
        .SDRAM_REFRESH_DEADLINE_CYCLES(97),
        .SDRAM_READ_CAPTURE_CYCLES    (n2l_sdram_pkg::SDRAM_READ_CAPTURE)
    ) u_soc (
        .clk_mem(clk), .clk_sdram(1'b0),
        .clk                (clk),
        .rst                (rst),
        .debug_halt_req     (1'b0),
        .debug_pc_rst       (1'b0),
        .debug_halt_ack     (unused_debug_ack),
        .uart_rx            (1'b1),
        .uart_tx            (unused_uart_tx),
        .ext_irq_sources    ('0),
         .console_tx_ready(1'b1), .console_tx_drained(1'b1), .console_rx_idle(1'b1),
        .loader_tx_valid(1'b0), .loader_tx_byte(8'b0), .loader_tx_ready(unused_628_loader_tx_ready_0),
        .loader_rx_valid(unused_628_loader_rx_valid_1), .loader_rx_byte(unused_628_loader_rx_byte_2), .loader_rx_errors(unused_628_loader_rx_errors_3), .loader_isolated(unused_628_loader_isolated_4), .uart_link_reset(unused_628_uart_link_reset_5),
        .console_tx_valid   (console_tx_valid),
        .console_tx_byte    (console_tx_byte),
        .console_rx_valid   (console_rx_valid),
        .console_rx_byte    (console_rx_byte),
        .console_rx_frame_errors(console_rx_frame_errors),
        .uart_irq           (runtime_uart_irq),
        .console_bit_clks   (runtime_bit_clks),
        .vga_pix_clk        (1'b0),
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
        .host_mem_req_ready (host_ready),
        .host_mem_resp      (host_resp),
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
        .boot_record_valid (boot_record_valid),
        .boot_record_generation(boot_record_generation),
        .boot_record_entry (boot_record_entry),
        .boot_record_dtb   (boot_record_dtb),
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

    n2l_sdram_model #(.ALLOW_UNWRITTEN(1'b1)) u_device (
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
