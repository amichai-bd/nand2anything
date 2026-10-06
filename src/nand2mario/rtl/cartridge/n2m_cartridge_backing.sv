`default_nettype none
`include "src/common/rtl/macros.vh"

// On-chip cartridge backing store behind the cartridge backing port: one
// inferred ROM store written by the load port and read by the mapper, and
// one inferred cartridge RAM store read and written by the mapper. Both are
// sized by parameter; address bits above a store's size are ignored. The
// port is always ready and answers every accepted request on the next edge
// (read data from the store's registered output), which is the fixed
// one-edge latency the simulation and the first FPGA composition use. A
// later SDRAM-backed implementation replaces this module behind the same
// port and may stall. Store contents have no reset or power-up value.
module n2m_cartridge_backing #(
  parameter int unsigned ROM_BYTES = 32768,
  parameter int unsigned RAM_BYTES = 8192
) (
  input  logic                                   clk_i,
  input  logic                                   reset_i,
  // Backing port.
  input  n2m_cartridge_pkg::backing_request_t    request_i,
  output logic                                   ready_o,
  output n2m_cartridge_pkg::backing_response_t   response_o,
  // ROM load port: one byte per edge, accepted regardless of reset.
  input  logic                                   load_write_i,
  input  n2m_cartridge_pkg::rom_address_t        load_address_i,
  input  logic [7:0]                             load_data_i
);
  import n2m_cartridge_pkg::*;

  localparam int unsigned ROM_ADDRESS_BITS = $clog2(ROM_BYTES);
  localparam int unsigned RAM_ADDRESS_BITS = $clog2(RAM_BYTES);

  `N2A_ASSERT_PARAM(g_invalid_rom_bytes,
      (ROM_BYTES >= MIN_ROM_BYTES) && (ROM_BYTES <= MAX_ROM_BYTES) &&
      ((ROM_BYTES & (ROM_BYTES - 1)) == 0),
      "n2m_cartridge_backing ROM_BYTES must be a power of two between 32 KiB and 2 MiB")
  `N2A_ASSERT_PARAM(g_invalid_ram_bytes,
      (RAM_BYTES >= MIN_RAM_BYTES) && (RAM_BYTES <= MAX_RAM_BYTES) &&
      ((RAM_BYTES & (RAM_BYTES - 1)) == 0),
      "n2m_cartridge_backing RAM_BYTES must be a power of two between 8 KiB and 32 KiB")

  logic                        accept, rom_read, ram_read, ram_write;
  logic [ROM_ADDRESS_BITS-1:0] rom_offset, load_offset;
  logic [RAM_ADDRESS_BITS-1:0] ram_offset;
  logic [7:0]                  rom_data, ram_data;
  logic                        rom_valid, ram_valid;
  logic                        valid_q, ram_q, read_d, read_q;
  logic                        load_reset, load_read;

  // Always ready: the requester presents at most one request at a time and
  // every store answers on the next edge.
  assign ready_o = 1'b1;
  assign accept = request_i.valid;
  assign rom_read = accept && !request_i.ram && !request_i.write;
  assign ram_read = accept && request_i.ram && !request_i.write;
  assign ram_write = accept && request_i.ram && request_i.write;
  assign rom_offset = request_i.address[ROM_ADDRESS_BITS-1:0];
  assign ram_offset = request_i.address[RAM_ADDRESS_BITS-1:0];
  assign load_offset = load_address_i[ROM_ADDRESS_BITS-1:0];

  // ROM: port A is the load port (never reset, never read), port B the
  // mapper's read port.
  assign load_reset = 1'b0;
  assign load_read = 1'b0;
  /* verilator lint_off PINCONNECTEMPTY */
  n2m_dual_port_ram #(
    .DATA_WIDTH (8),
    .DEPTH      (ROM_BYTES),
    .DUAL_CLOCK (1'b0)
  ) u_rom (
    .clk_a_i         (clk_i),
    .reset_a_i       (load_reset),
    .read_a_i        (load_read),
    .write_a_i       (load_write_i),
    .address_a_i     (load_offset),
    .write_data_a_i  (load_data_i),
    .byte_enable_a_i (1'b1),
    .read_data_a_o   (),
    .read_valid_a_o  (),
    .clk_b_i         (clk_i),
    .reset_b_i       (reset_i),
    .read_b_i        (rom_read),
    .address_b_i     (rom_offset),
    .read_data_b_o   (rom_data),
    .read_valid_b_o  (rom_valid)
  );

  // Cartridge RAM: the mapper reads and writes through port A; port B is
  // reserved.
  n2m_dual_port_ram #(
    .DATA_WIDTH (8),
    .DEPTH      (RAM_BYTES),
    .DUAL_CLOCK (1'b0)
  ) u_ram (
    .clk_a_i         (clk_i),
    .reset_a_i       (reset_i),
    .read_a_i        (ram_read),
    .write_a_i       (ram_write),
    .address_a_i     (ram_offset),
    .write_data_a_i  (request_i.write_data),
    .byte_enable_a_i (1'b1),
    .read_data_a_o   (ram_data),
    .read_valid_a_o  (ram_valid),
    .clk_b_i         (clk_i),
    .reset_b_i       (reset_i),
    .read_b_i        (1'b0),
    .address_b_i     ('0),
    .read_data_b_o   (),
    .read_valid_b_o  ()
  );
  /* verilator lint_on PINCONNECTEMPTY */

  // Response one edge after acceptance; the registered store selection picks
  // the data. Write responses carry no meaningful data.
  assign read_d = !request_i.write;
  `N2A_DFF_RST(valid_q, accept, clk_i, reset_i)
  `N2A_DFF_RST_EN(ram_q, request_i.ram, clk_i, accept, reset_i, 1'b0)
  `N2A_DFF_RST_EN(read_q, read_d, clk_i, accept, reset_i, 1'b0)
  always_comb begin
    response_o.valid = valid_q;
    response_o.read_data = ram_q ? ram_data : rom_data;
  end

  `N2A_ASSERT(request_known, clk_i, reset_i,
      !request_i.valid || !$isunknown(request_i))
  `N2A_ASSERT_NEVER(rom_write_rejected, clk_i, reset_i,
      request_i.valid && !request_i.ram && request_i.write)
  `N2A_ASSERT(request_one_outstanding, clk_i, reset_i,
      !valid_q || !request_i.valid)
  `N2A_ASSERT(read_served, clk_i, reset_i,
      !(valid_q && read_q) || (ram_q ? ram_valid : rom_valid))
  `N2A_ASSERT_KNOWN(load_port_known, clk_i, reset_i, load_write_i)
endmodule
