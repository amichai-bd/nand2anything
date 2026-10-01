`timescale 1ns/1ps
// Explicit board clock and refresh profile; portable model capture remains CL2.
module n2l_warm_consumers_fixture (
    input logic clk, pixel_clk, rst, phy_rx,
    input logic halt, ps2_clk, ps2_data,
    input logic [1:0] host_command,
    input logic [31:0] host_address, host_data,
    input logic [3:0] host_mask,
    output logic halted, pixel_reset, pixel_meta, ps2_enabled, ps2_pending, ps2_response,
    output logic [3:0] ps2_count,
    output logic [4:0] ps2_diagnostics,
    output logic [8:0] pixel_settings_meta, pixel_settings_sync, pixel_settings_active,
    output logic [4:0] uart_rx_count, uart_tx_count, phy_tx_count,
    output logic [31:0] host_read_data, vga_ctrl, vga_color, clint_msip, plic_priority, plic_enable, plic_threshold,
    output logic [31:0] plic_enable_s, plic_threshold_s,
    output logic [63:0] clint_mtime, clint_compare,
    output logic [7:0] host_status, plic_pending, plic_claimed,
    output logic [9:0] pixel_x, pixel_y,
    output logic refresh_wait, producers_stopped, host_inflight,
    output logic dram_clock, dram_cs_n,
    output logic [2:0] dram_command,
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
    output logic phy_tx_busy, phy_rx_busy, phy_rx_valid, phy_enqueue_offer,
    output logic dram_cke_o,
    output logic [3:0] warm_phase,
    output logic warm_request_accept,
    output logic [31:0] warm_accept_count, epoch_retire_count,
    output logic epoch_first_seen, epoch_first_trap,
    output logic [31:0] epoch_first_pc, epoch_first_instruction
);
    n2l_pkg::t_host_mem_req host_request;
    assign host_request = '{cmd:n2l_pkg::t_mem_cmd'(host_command), address:host_address,
                            wr_data:host_data, byte_en:host_mask};
    n2l_loader_fixture #(
        .SOC_CLK_HZ(12_500_000), .REFRESH_INTERVAL(62), .REFRESH_DEADLINE(97),
        .DV_CONSUMER_PORTS(1'b1)
    ) u_loader (
        .clk(clk),
        .pixel_clk(pixel_clk),
        .rst(rst),
        .phy_rx(phy_rx),
        .consumer_halt(halt),
        .consumer_ps2_clk(ps2_clk),
        .consumer_ps2_data(ps2_data),
        .consumer_host_request(host_request),
        .phy_tx(phy_tx),
        .console_bit_clks(console_bit_clks),
        .phy_frame_errors(phy_frame_errors),
        .sdram_initialized(sdram_initialized),
        .model_refreshes(model_refreshes),
        .model_reads(model_reads),
        .model_writes(model_writes),
        .model_unwritten(model_unwritten),
        .retire_valid(retire_valid),
        .retire_mem_valid(retire_mem_valid),
        .retire_mem_write(retire_mem_write),
        .retire_pc(retire_pc),
        .retire_mem_addr(retire_mem_addr),
        .retire_mem_wdata(retire_mem_wdata),
        .retire_instruction(retire_instruction),
        .retire_rf_data(retire_rf_data),
        .retire_mem_rdata(retire_mem_rdata),
        .retire_rf_rd(retire_rf_rd),
        .retire_mem_byte_en(retire_mem_byte_en),
        .retire_rf_write_en(retire_rf_write_en),
        .retire_trap(retire_trap),
        .rst_func(rst_func),
        .warm_busy(warm_busy),
        .warm_failed(warm_failed),
        .platform_ready(platform_ready),
        .phy_tx_busy(phy_tx_busy),
        .phy_rx_busy(phy_rx_busy),
        .phy_rx_valid(phy_rx_valid),
        .dram_cke_o(dram_cke_o),
        .warm_phase(warm_phase),
        .warm_request_accept(warm_request_accept),
        .warm_accept_count(warm_accept_count),
        .epoch_retire_count(epoch_retire_count),
        .epoch_first_seen(epoch_first_seen),
        .epoch_first_trap(epoch_first_trap),
        .epoch_first_pc(epoch_first_pc),
        .epoch_first_instruction(epoch_first_instruction)
    );
    // Passive source-level witnesses only; never drive product state.
    assign phy_enqueue_offer = u_loader.console_tx_valid;
    assign halted = u_loader.unused_debug_halt_ack;
    assign host_status = u_loader.unused_host_resp.status;
    assign host_read_data = u_loader.unused_host_resp.rd_data;
    assign pixel_reset = u_loader.u_n2l_soc.u_n2l_vga.pix_rst;
    assign pixel_meta = u_loader.u_n2l_soc.u_n2l_vga.pix_rst_meta_Q1H;
    assign pixel_x = u_loader.u_n2l_soc.u_n2l_vga.pixel_x;
    assign pixel_y = u_loader.u_n2l_soc.u_n2l_vga.pixel_y;
    assign vga_ctrl = u_loader.u_n2l_soc.u_n2l_vga.ctrl;
    assign vga_color = u_loader.u_n2l_soc.u_n2l_vga.color;
    assign ps2_enabled = u_loader.u_n2l_soc.u_n2l_ps2.q.enable;
    assign ps2_count = u_loader.u_n2l_soc.u_n2l_ps2.q.count;
    assign ps2_diagnostics = {u_loader.u_n2l_soc.u_n2l_ps2.q.activity,
        u_loader.u_n2l_soc.u_n2l_ps2.q.error_seen,u_loader.u_n2l_soc.u_n2l_ps2.q.frame,
        u_loader.u_n2l_soc.u_n2l_ps2.q.parity,u_loader.u_n2l_soc.u_n2l_ps2.q.overflow};
    assign pixel_settings_meta = u_loader.u_n2l_soc.u_n2l_vga.gen_scanout.u_n2l_vga_engine.settings_meta_Q1H;
    assign pixel_settings_sync = u_loader.u_n2l_soc.u_n2l_vga.gen_scanout.u_n2l_vga_engine.settings_sync_Q2H;
    assign pixel_settings_active = u_loader.u_n2l_soc.u_n2l_vga.gen_scanout.u_n2l_vga_engine.active_settings_Q3H;
    assign ps2_pending = u_loader.u_n2l_soc.u_n2l_ps2.data_pending_o;
    assign ps2_response = u_loader.u_n2l_soc.u_n2l_ps2.q.response_valid;
    assign uart_rx_count = u_loader.u_n2l_soc.u_rv_uart16550.rx_count_q;
    assign uart_tx_count = u_loader.u_n2l_soc.u_rv_uart16550.tx_count_q;
    assign phy_tx_count = u_loader.u_n2l_uart_phy.tx_count_Q1H;
    assign clint_msip = u_loader.u_n2l_soc.u_rv_clint.msip;
    assign clint_mtime = u_loader.u_n2l_soc.u_rv_clint.mtime;
    assign clint_compare = u_loader.u_n2l_soc.u_rv_clint.mtimecmp;
    assign plic_priority = 32'(u_loader.u_n2l_soc.u_rv_plic.priority_q[2]);
    assign plic_enable = 32'({u_loader.u_n2l_soc.u_rv_plic.enable_q[0],1'b0});
    assign plic_threshold = 32'(u_loader.u_n2l_soc.u_rv_plic.threshold_q[0]);
    assign plic_enable_s = 32'({u_loader.u_n2l_soc.u_rv_plic.enable_q[1],1'b0});
    assign plic_threshold_s = 32'(u_loader.u_n2l_soc.u_rv_plic.threshold_q[1]);
    assign plic_pending = {u_loader.u_n2l_soc.u_rv_plic.pending,1'b0};
    assign plic_claimed = {u_loader.u_n2l_soc.u_rv_plic.claimed_q,1'b0};
    assign producers_stopped = u_loader.u_n2l_soc.u_n2l_warm_reset.producers_stopped;
    assign host_inflight = u_loader.u_n2l_soc.u_n2l_bus.host_inflight;
    assign dram_clock = u_loader.dram_clk;
    assign dram_cs_n = u_loader.dram_cs_n;
    assign dram_command = {u_loader.dram_ras_n,u_loader.dram_cas_n,u_loader.dram_we_n};
    assign refresh_wait = (u_loader.u_n2l_soc.u_n2l_sdram_ctrl.state_Q1H.phase == n2l_sdram_pkg::SDRAM_WAIT) &&
        (u_loader.u_n2l_soc.u_n2l_sdram_ctrl.state_Q1H.after_wait == n2l_sdram_pkg::SDRAM_IDLE) &&
        u_loader.u_n2l_soc.u_n2l_sdram_ctrl.state_Q1H.ready &&
        !u_loader.u_n2l_soc.u_n2l_sdram_ctrl.state_Q1H.reinit;
endmodule
