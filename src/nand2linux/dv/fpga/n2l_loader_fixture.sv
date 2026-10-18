`timescale 1ns/1ps
`include "src/common/rtl/macros.vh"
// Issue85 public-port composition adapted from donor45c boot-loader-smoke.
// Canonical SDRAM composition; model CL2 is NOT physical CL1 proof.
module n2l_loader_fixture #(
    parameter int SOC_CLK_HZ = 25_000_000,
    parameter int REFRESH_INTERVAL = 160,
    parameter int REFRESH_DEADLINE = 195,
    parameter bit DV_CONSUMER_PORTS = 1'b0
) (
    input logic clk, pixel_clk, rst, phy_rx,
    input logic consumer_halt, consumer_ps2_clk, consumer_ps2_data,
    input n2l_pkg::t_host_mem_req consumer_host_request,
    output logic phy_tx,
    output logic [19:0] console_bit_clks,
    output logic [15:0] phy_frame_errors,
    output logic sdram_initialized,
    output int model_refreshes, model_reads, model_writes, model_unwritten,
    output logic retire_valid, retire_mem_valid, retire_mem_write,
    output logic [31:0] retire_pc, retire_mem_addr, retire_mem_wdata,
    output logic [31:0] retire_instruction, retire_rf_data, retire_mem_rdata,
    output logic [4:0] retire_rf_rd,
    output logic [3:0] retire_mem_byte_en,
    output logic retire_rf_write_en, retire_trap,
    output logic rst_func, warm_busy, warm_failed, platform_ready,
    output logic phy_tx_busy, phy_rx_busy, phy_rx_valid,
    output logic dram_cke_o,
    output logic [3:0] warm_phase,
    output logic warm_request_accept,
    output logic [31:0] warm_accept_count, epoch_retire_count,
    output logic epoch_first_seen, epoch_first_trap,
    output logic [31:0] epoch_first_pc, epoch_first_instruction
);
    logic unused_628_loader_tx_ready_0;
    logic unused_628_loader_rx_valid_1;
    logic [7:0] unused_628_loader_rx_byte_2;
    logic [15:0] unused_628_loader_rx_errors_3;
    logic unused_628_loader_isolated_4;
    logic unused_628_uart_link_reset_5;

    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

    import n2l_pkg::*;
    logic unused_hsync, unused_vsync;
    logic [3:0] unused_r, unused_g, unused_b;
    logic [12:0] dram_addr;
    logic [1:0]  dram_ba;
    logic        dram_cas_n, dram_cke, dram_clk, dram_cs_n, dram_ras_n, dram_we_n;
    logic [3:0] dram_dqm;
    tri   [31:0] dram_dq;
    logic        console_tx_valid, console_rx_valid, unused_uart_irq, unused_debug_halt_ack, unused_uart_tx, unused_host_ready;
    logic        unused_boot_dma_ready, unused_boot_dma_valid;
    logic        unused_boot_dma_drained, unused_boot_dma_fault, unused_boot_cpu_run;
    logic        unused_boot_dma_sdram_idle;
    logic [127:0] unused_boot_dma_data;
    logic [7:0]  console_tx_byte, console_rx_byte;
    t_host_mem_resp unused_host_resp;
    int          unused_event_count, unused_event_offset;
    logic        unused_event_write;
    t_retire     retire_Q105H;
    logic        retire_valid_Q105H;

    logic unused_jtag_tdo;
    n2l_soc #(
        .UART16550_SIM_FAST_TX      (1'b0),
        .UART16550_DIVISOR_PRESCALE (1),
        .BOOT_ROM_ENABLE            (1'b1),
        .CACHES_ENABLE              (1'b1),
        .SDRAM_READ_CAPTURE_CYCLES   (n2l_sdram_pkg::SDRAM_READ_CAPTURE),
        .SDRAM_REFRESH_INTERVAL_CYCLES (REFRESH_INTERVAL),
        .SDRAM_REFRESH_DEADLINE_CYCLES (REFRESH_DEADLINE),
        .SOC_CLK_HZ                 (SOC_CLK_HZ)
    ) u_n2l_soc (
        .clk                (clk),
        .clk_mem(clk), .clk_sdram(1'b0),
        .rst                (rst),
        .vga_pix_clk        (pixel_clk),
        .vga_hsync          (unused_hsync),
        .vga_vsync          (unused_vsync),
        .vga_r              (unused_r),
        .vga_g              (unused_g),
        .vga_b              (unused_b),
        .jtag_tck(1'b0), .jtag_tdi(1'b0), .jtag_tdo(unused_jtag_tdo), .jtag_ir(2'b0),
        .jtag_capture(1'b0), .jtag_shift(1'b0), .jtag_update(1'b0), .jtag_update_ir(1'b0),
        .ps2_clk            (DV_CONSUMER_PORTS ? consumer_ps2_clk : 1'b1),
        .ps2_data           (DV_CONSUMER_PORTS ? consumer_ps2_data : 1'b1),
        .debug_halt_req     (DV_CONSUMER_PORTS ? consumer_halt : 1'b0),
        .debug_pc_rst       (1'b0),
        .debug_halt_ack     (unused_debug_halt_ack),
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
        .console_rx_frame_errors(16'd0),
        .uart_irq           (unused_uart_irq),
        .console_bit_clks   (console_bit_clks),
        .host_mem_req       (DV_CONSUMER_PORTS ? consumer_host_request : '0),
        .host_mem_req_ready (unused_host_ready),
        .host_mem_resp      (unused_host_resp),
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
        .retire_Q105H       (retire_Q105H),
        .retire_valid_Q105H (retire_valid_Q105H),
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

    n2l_sdram_model #(.ALLOW_UNWRITTEN (1'b1)) u_n2l_sdram_model (
        .rst (rst), .dram_clk (dram_clk), .addr (dram_addr), .bank (dram_ba),
        .ras_n (dram_ras_n), .cas_n (dram_cas_n), .we_n (dram_we_n), .cke (dram_cke), .cs_n (dram_cs_n),
        .dqm (dram_dqm), .dq (dram_dq),
        .refreshes (model_refreshes), .reads (model_reads), .writes (model_writes), .unwritten_reads (model_unwritten),
        .event_count (unused_event_count), .event_write (unused_event_write), .event_offset (unused_event_offset)
    );

    logic unused_phy_tx_ready, unused_phy_tx_drained;
    n2l_uart_phy u_n2l_uart_phy (
        .clk (clk), .rst (rst_func), .bit_clks (console_bit_clks),
        .tx_valid (console_tx_valid), .tx_byte (console_tx_byte),
        .tx_ready (unused_phy_tx_ready), .tx_drained (unused_phy_tx_drained),
        .rx_valid (console_rx_valid), .rx_byte (console_rx_byte),
        .rx (phy_rx), .tx (phy_tx), .tx_busy (phy_tx_busy), .rx_busy (phy_rx_busy),
        .rx_frame_errors (phy_frame_errors)
    );

    assign retire_valid = retire_valid_Q105H;
    assign retire_pc = retire_Q105H.pc;
    assign retire_mem_valid = retire_Q105H.mem_valid;
    assign retire_mem_write = retire_Q105H.mem_write;
    assign retire_mem_addr = retire_Q105H.mem_addr;
    assign retire_mem_wdata = retire_Q105H.mem_wdata;
    assign retire_instruction = retire_Q105H.instruction;
    assign retire_rf_data = retire_Q105H.rf_data;
    assign retire_rf_rd = retire_Q105H.rf_rd;
    assign retire_rf_write_en = retire_Q105H.rf_write_en;
    assign retire_mem_rdata = retire_Q105H.mem_rdata;
    assign retire_mem_byte_en = retire_Q105H.mem_byte_en;
    assign retire_trap = retire_Q105H.trap;
    assign phy_rx_valid = console_rx_valid;
    assign dram_cke_o = dram_cke;
    assign warm_phase = u_n2l_soc.u_n2l_warm_reset.phase_q;
    // Passive DV witnesses. The supervisor acceptance and architectural Q104
    // offer are sampled at their real consuming edge, never inferred from PC.
    assign warm_request_accept = u_n2l_soc.u_n2l_warm_reset.request_accept;
    logic [31:0] warm_accept_count_next;
    assign warm_accept_count_next = warm_accept_count + 32'(warm_request_accept);
    `N2A_DFF_RST(warm_accept_count, warm_accept_count_next, clk, rst)
    logic [31:0] epoch_retire_count_next;
    assign epoch_retire_count_next = epoch_retire_count + 32'(retire_valid_Q105H);
    `N2A_DFF_RST(epoch_retire_count, epoch_retire_count_next, clk, rst_func)
    logic epoch_first_seen_next;
    assign epoch_first_seen_next = epoch_first_seen || retire_valid_Q105H;
    `N2A_DFF_RST(epoch_first_seen, epoch_first_seen_next, clk, rst_func)
    logic [31:0] epoch_first_pc_next;
    assign epoch_first_pc_next = retire_Q105H.pc;
    logic epoch_first_capture;
    assign epoch_first_capture = !epoch_first_seen && retire_valid_Q105H;
    `N2A_DFF_RST_EN(epoch_first_pc, epoch_first_pc_next, clk, epoch_first_capture, rst_func, '0)
    logic [31:0] epoch_first_instruction_next;
    assign epoch_first_instruction_next = retire_Q105H.instruction;
    `N2A_DFF_RST_EN(epoch_first_instruction, epoch_first_instruction_next, clk, epoch_first_capture, rst_func, '0)
    logic epoch_first_trap_next;
    assign epoch_first_trap_next = retire_Q105H.trap;
    `N2A_DFF_RST_EN(epoch_first_trap, epoch_first_trap_next, clk, epoch_first_capture, rst_func, 1'b0)
    // The model's command record is the halt fixture's witness, unused by this smoke
    logic unused_event_record;
    assign unused_event_record = ^{unused_event_count, unused_event_write, unused_event_offset};
endmodule
