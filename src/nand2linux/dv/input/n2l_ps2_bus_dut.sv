`include "src/common/rtl/macros.vh"

// DV composition behind the public fixture; input/DV.md owns this boundary.
module n2l_ps2_bus_dut #(
  parameter int unsigned CLOCK_HZ = 12500000
) (
  input  logic        clk_i,
  input  logic        reset_i,
  // PS/2 pins (idle high)
  input  logic        ps2_clk_i,
  input  logic        ps2_data_i,
  // Q102H platform check of the core's next data access
  input  logic [31:0] data_addr_Q102H_i,
  input  logic        data_write_Q102H_i,
  input  logic        data_word_Q102H_i,
  input  logic [31:0] data_wr_data_Q102H_i,
  input  logic        data_atomic_Q102H_i,
  input  logic        data_pte_Q102H_i,
  output logic        data_access_fault_Q102H_o,
  input  logic [31:0] fetch_addr_Q100H_i,
  output logic        fetch_access_fault_Q101H_o,
  // Q103H core request and the Q105H response advance enable
  input  logic        req_valid_Q103H_i,
  input  logic [1:0]  req_cmd_Q103H_i,
  input  logic [31:0] req_address_Q103H_i,
  input  logic [31:0] req_wr_data_Q103H_i,
  input  logic [3:0]  req_byte_en_Q103H_i,
  input  logic        req_is_signed_Q103H_i,
  input  logic        ready_Q103H_i,
  output logic        resp_valid_Q105H_o,
  output logic        resp_error_Q105H_o,
  output logic [31:0] resp_rd_data_Q105H_o,
  // Host / image-load port
  input  logic [1:0]  host_cmd_i,
  input  logic [31:0] host_address_i,
  input  logic [31:0] host_data_i,
  input  logic [3:0]  host_mask_i,
  output logic        host_ready_o,
  output logic [7:0]  host_status_o,
  output logic [31:0] host_rd_data_o,
  // PLIC: the 16550's source 1 as a level stimulus, the PS/2 source 2 from
  // the peripheral, the two context lines
  input  logic        uart_irq_i,
  output logic        ps2_irq_o,
  output logic [1:0]  ctx_eip_o,
  // The one-shot local request the bus presents (read-only observation)
  output logic        ps2_req_valid_o,
  // Silence witnesses: the other windows' request bundles
  output n2l_pkg::t_mem_word_req ram_req_o,
  output n2l_pkg::t_mem_word_req clint_req_o,
  output n2l_pkg::t_mem_word_req uart_req_o,
  output n2l_pkg::t_mem_word_req vga_req_o,
  output n2l_pkg::t_mem_word_req host_ram_req_o,
  output n2l_pkg::t_mem_word_req host_clint_req_o,
  output n2l_pkg::t_mem_word_req host_uart_req_o,
  output n2l_pkg::t_mem_word_req host_vga_req_o,
  output n2l_pkg::t_mem_word_req warm_reset_req_o,
  output n2l_pkg::t_mem_word_req host_warm_reset_req_o,
  output logic host_inflight_o,
  output logic [31:0] configured_clock_hz_o
);
  import n2l_pkg::*;

  localparam logic [31:0] RAM_WORD   = 32'h5a5a_0001;
  localparam logic [31:0] CLINT_WORD = 32'h5a5a_0002;
  localparam logic [31:0] UART_WORD  = 32'h5a5a_0003;
  localparam logic [31:0] VGA_WORD   = 32'h5a5a_0004;

  t_core2mem_req  mem_req_Q103H;
  t_core2mem_resp mem_resp_Q105H;
  t_host_mem_req  host_mem_req;
  t_host_mem_resp host_mem_resp;
  t_mem_word_req  plic_req_Q103H;
  t_mem_word_req  host_plic_req;
  t_ps2_req       ps2_req_Q103H;
  logic [31:0]    plic_rd_word_Q104H;
  logic [31:0]    host_plic_rd_word;
  logic [31:0]    ps2_rd_word_Q104H;
  logic           ps2_rd_error_Q104H;
  logic           ps2_request_ready;
  logic           ps2_response_valid;
  logic [PLIC_SOURCE_COUNT:0] plic_sources;

  assign configured_clock_hz_o = CLOCK_HZ;
  assign mem_req_Q103H = '{cmd: t_mem_cmd'(req_cmd_Q103H_i), address: req_address_Q103H_i,
                           wr_data: req_wr_data_Q103H_i, byte_en: req_byte_en_Q103H_i,
                           is_signed: req_is_signed_Q103H_i};
  assign host_mem_req  = '{cmd: t_mem_cmd'(host_cmd_i), address: host_address_i,
                           wr_data: host_data_i, byte_en: host_mask_i};
  assign resp_valid_Q105H_o   = mem_resp_Q105H.valid;
  assign resp_error_Q105H_o   = mem_resp_Q105H.error;
  assign resp_rd_data_Q105H_o = mem_resp_Q105H.rd_data;
  assign host_status_o        = host_mem_resp.status;
  assign host_rd_data_o       = host_mem_resp.rd_data;
  assign ps2_req_valid_o      = ps2_req_Q103H.valid;
  // Source 0 is ignored, 1 is the UART stimulus, 2 the PS/2 level, 3.. idle
  assign plic_sources = {{(PLIC_SOURCE_COUNT - 2){1'b0}}, ps2_irq_o, uart_irq_i, 1'b0};

  // The shared window and mailbox arms are tied off: decode sentinels only
  t_mem_word_req hostwin_req_unused, mailbox_req_unused, host_hostwin_req_unused, host_mailbox_req_unused;
  logic unused_hostwin_arms;
  logic unused_pte_fault;
  logic [3:0] ram_read_byte_en_unused;
  assign unused_hostwin_arms = ^{ram_read_byte_en_unused, hostwin_req_unused, mailbox_req_unused, host_hostwin_req_unused, host_mailbox_req_unused};

  n2l_bus u_n2l_bus (
    .clk                 (clk_i),
    .rst                 (reset_i),
    .fetch_addr_Q100H    (fetch_addr_Q100H_i),
    .data_addr_Q102H     (data_addr_Q102H_i),
    .data_write_Q102H    (data_write_Q102H_i),
    .data_word_Q102H     (data_word_Q102H_i),
    .data_wr_data_Q102H  (data_wr_data_Q102H_i),
    .data_atomic_Q102H   (data_atomic_Q102H_i),
    .data_pte_Q102H      (data_pte_Q102H_i),
    .fetch_access_fault_Q101H (fetch_access_fault_Q101H_o),
    .data_access_fault_Q102H  (data_access_fault_Q102H_o),
    .pte_addr_Q102H           (data_addr_Q102H_i),
    .pte_access_fault_Q102H   (unused_pte_fault),
    .ready_Q103H         (ready_Q103H_i),
    .mem_req_Q103H       (mem_req_Q103H),
    .mem_req_valid_Q103H (req_valid_Q103H_i),
    .device_wait_Q103H   (1'b0),
    .ram_rd_word_Q105H   (RAM_WORD),
    .clint_rd_word_Q104H (CLINT_WORD),
    .plic_rd_word_Q104H  (plic_rd_word_Q104H),
    .uart_rd_word_Q104H  (UART_WORD),
    .vga_rd_word_Q104H   (VGA_WORD),
    .warm_reset_rd_word_Q104H ('0),
    .ps2_rd_word_Q104H   (ps2_rd_word_Q104H),
    .ps2_rd_error_Q104H  (ps2_rd_error_Q104H),
    .ps2_req_Q103H       (ps2_req_Q103H),
    .ram_req_Q103H       (ram_req_o),
    .ram_read_byte_en_Q103H (ram_read_byte_en_unused),
    .clint_req_Q103H     (clint_req_o),
    .plic_req_Q103H      (plic_req_Q103H),
    .uart_req_Q103H      (uart_req_o),
    .vga_req_Q103H       (vga_req_o),
    .warm_reset_req_Q103H (warm_reset_req_o),
    .hostwin_rd_word_Q104H ('0),
    .mailbox_rd_word_Q104H ('0),
    .hostwin_req_Q103H   (hostwin_req_unused),
    .mailbox_req_Q103H   (mailbox_req_unused),
    .host_hostwin_rd_word ('0),
    .host_mailbox_rd_word ('0),
    .host_hostwin_req    (host_hostwin_req_unused),
    .host_mailbox_req    (host_mailbox_req_unused),
    .quiesce             (1'b0),
    .host_inflight       (host_inflight_o),
    .mem_resp_Q105H      (mem_resp_Q105H),
    .host_mem_req        (host_mem_req),
    .host_ram_rd_word    (RAM_WORD),
    .host_ram_rd_done    (1'b0),
    .host_clint_rd_word  (CLINT_WORD),
    .host_plic_rd_word   (host_plic_rd_word),
    .host_uart_rd_word   (UART_WORD),
    .host_vga_rd_word    (VGA_WORD),
    .host_warm_reset_rd_word ('0),
    .host_ram_req        (host_ram_req_o),
    .host_clint_req      (host_clint_req_o),
    .host_plic_req       (host_plic_req),
    .host_uart_req       (host_uart_req_o),
    .host_vga_req        (host_vga_req_o),
    .host_warm_reset_req (host_warm_reset_req_o),
    .host_mem_req_ready  (host_ready_o),
    .host_mem_resp       (host_mem_resp)
  );

  n2l_plic u_n2l_plic (
    .clk           (clk_i),
    .rst           (reset_i),
    .ready_Q103H   (ready_Q103H_i),
    .req_Q103H     (plic_req_Q103H),
    .host_req      (host_plic_req),
    .rd_word_Q104H (plic_rd_word_Q104H),
    .host_rd_word  (host_plic_rd_word),
    .irq_sources   (plic_sources),
    .ctx_eip       (ctx_eip_o)
  );

  // The same instance shape and connections as n2l_soc (wiki/src/nand2linux/input/HAS.md)
  n2l_ps2 #(.CLOCK_HZ (CLOCK_HZ)) u_n2l_ps2 (
    .clk_i              (clk_i),
    .reset_i            (reset_i),
    .ps2_clk_i          (ps2_clk_i),
    .ps2_data_i         (ps2_data_i),
    .request_valid_i    (ps2_req_Q103H.valid),
    .request_write_i    (ps2_req_Q103H.write),
    .request_register_i (ps2_req_Q103H.register_sel),
    .request_data_i     (ps2_req_Q103H.wr_data),
    .request_strobe_i   (ps2_req_Q103H.strobe),
    .request_ready_o    (ps2_request_ready),
    .response_valid_o   (ps2_response_valid),
    .response_error_o   (ps2_rd_error_Q104H),
    .response_data_o    (ps2_rd_word_Q104H),
    .response_ready_i   (ready_Q103H_i),
    .data_pending_o     (ps2_irq_o),
    .inject_valid_i     (1'b0),
    .inject_byte_i      (8'h00),
    .inject_ready_o     (inject_ready_unused)
  );
  logic inject_ready_unused;   // no host bridge in this fixture

  // The SoC's one-shot handshake invariants, restated at this boundary
  `N2A_ASSERT_ERROR(ps2_bus_fixture_request_accepted_when_presented, clk_i, reset_i,
               ps2_req_Q103H.valid |-> ps2_request_ready)
  `N2A_ASSERT_ERROR(ps2_bus_fixture_response_tracks_bus_slot, clk_i, reset_i,
               ps2_response_valid == u_n2l_bus.core_ps2_Q104H)
endmodule
