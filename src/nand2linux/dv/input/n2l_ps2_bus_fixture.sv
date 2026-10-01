`include "src/common/rtl/macros.vh"

// Canonical PS/2 window contract fixture (issue #74, input/DV.md "Canonical
// bus contract"): the unchanged product n2l_bus, n2l_plic and n2l_ps2 composed
// under a public-port top that plays the core's Q102H check / Q103H request /
// Q105H response protocol and the host port, at the board's 12.5 MHz by
// default. No DUT internal is forced or read: the test drives only these
// ports and observes the responses, the fault line, the PLIC context lines and
// the one-shot request the bus presents to the peripheral (a fixture-level
// wire exposed read-only). The other device windows' read words are distinct
// constants so a mis-routed response is visible; their request bundles are
// exposed so the test can require silence on them.
//
// The pass-through top preserves all 46 public observation/stimulus ports.
// The inner module permits internal PLIC bundles to split under public-depth 1.
// Public packed silence-witness outputs remain unsplittable: their wr_en to
// lane_wr_en field dependency is acyclic but reported as UNOPTFLAT. Exact
// observed subjects and field-DAG proof are owned by input/DV.md; the wrapper
// does not remove those public-alias diagnostics or change their semantics.
// Public top: identical ports, no logic of its own (see the composition note).
module n2l_ps2_bus_fixture #(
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
  n2l_ps2_bus_dut #(.CLOCK_HZ (CLOCK_HZ)) u_dut (
    .clk_i (clk_i),
    .reset_i (reset_i),
    .ps2_clk_i (ps2_clk_i),
    .ps2_data_i (ps2_data_i),
    .data_addr_Q102H_i (data_addr_Q102H_i),
    .data_write_Q102H_i (data_write_Q102H_i),
    .data_word_Q102H_i (data_word_Q102H_i),
    .data_wr_data_Q102H_i (data_wr_data_Q102H_i),
    .data_atomic_Q102H_i (data_atomic_Q102H_i),
    .data_pte_Q102H_i (data_pte_Q102H_i),
    .data_access_fault_Q102H_o (data_access_fault_Q102H_o),
    .fetch_addr_Q100H_i (fetch_addr_Q100H_i),
    .fetch_access_fault_Q101H_o (fetch_access_fault_Q101H_o),
    .req_valid_Q103H_i (req_valid_Q103H_i),
    .req_cmd_Q103H_i (req_cmd_Q103H_i),
    .req_address_Q103H_i (req_address_Q103H_i),
    .req_wr_data_Q103H_i (req_wr_data_Q103H_i),
    .req_byte_en_Q103H_i (req_byte_en_Q103H_i),
    .req_is_signed_Q103H_i (req_is_signed_Q103H_i),
    .ready_Q103H_i (ready_Q103H_i),
    .resp_valid_Q105H_o (resp_valid_Q105H_o),
    .resp_error_Q105H_o (resp_error_Q105H_o),
    .resp_rd_data_Q105H_o (resp_rd_data_Q105H_o),
    .host_cmd_i (host_cmd_i),
    .host_address_i (host_address_i),
    .host_data_i (host_data_i),
    .host_mask_i (host_mask_i),
    .host_ready_o (host_ready_o),
    .host_status_o (host_status_o),
    .host_rd_data_o (host_rd_data_o),
    .uart_irq_i (uart_irq_i),
    .ps2_irq_o (ps2_irq_o),
    .ctx_eip_o (ctx_eip_o),
    .ps2_req_valid_o (ps2_req_valid_o),
    .ram_req_o (ram_req_o),
    .clint_req_o (clint_req_o),
    .uart_req_o (uart_req_o),
    .vga_req_o (vga_req_o),
    .host_ram_req_o (host_ram_req_o),
    .host_clint_req_o (host_clint_req_o),
    .host_uart_req_o (host_uart_req_o),
    .host_vga_req_o (host_vga_req_o),
    .warm_reset_req_o (warm_reset_req_o),
    .host_warm_reset_req_o (host_warm_reset_req_o),
    .host_inflight_o (host_inflight_o),
    .configured_clock_hz_o (configured_clock_hz_o)
  );
endmodule
