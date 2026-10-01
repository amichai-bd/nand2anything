`include "src/common/rtl/macros.vh"

module n2m_dual_port_ram #(
  parameter int unsigned DATA_WIDTH = 32,
  parameter int unsigned DEPTH = 256,
  parameter int unsigned ADDR_WIDTH = $clog2(DEPTH),
  parameter int unsigned BYTE_LANES = DATA_WIDTH / 8,
  parameter bit DUAL_CLOCK = 1'b0
) (
  input  logic                   clk_a_i,
  input  logic                   reset_a_i,
  input  logic                   read_a_i,
  input  logic                   write_a_i,
  input  logic [ADDR_WIDTH-1:0]  address_a_i,
  input  logic [DATA_WIDTH-1:0]  write_data_a_i,
  input  logic [BYTE_LANES-1:0]  byte_enable_a_i,
  output logic [DATA_WIDTH-1:0]  read_data_a_o,
  output logic                   read_valid_a_o,

  input  logic                   clk_b_i,
  input  logic                   reset_b_i,
  input  logic                   read_b_i,
  input  logic [ADDR_WIDTH-1:0]  address_b_i,
  output logic [DATA_WIDTH-1:0]  read_data_b_o,
  output logic                   read_valid_b_o
);
  localparam int unsigned IMPLEMENTATION_DATA_WIDTH =
      (DATA_WIDTH < 8) ? 8 : DATA_WIDTH;
  localparam int unsigned IMPLEMENTATION_DEPTH = (DEPTH < 2) ? 2 : DEPTH;
  localparam int unsigned REQUIRED_ADDR_WIDTH =
      (DEPTH < 2) ? 1 : $clog2(DEPTH);
  localparam bit DEPTH_IS_POWER_OF_TWO =
      (DEPTH >= 2) && ((DEPTH & (DEPTH - 1)) == 0);

  logic [IMPLEMENTATION_DATA_WIDTH-1:0] memory [0:IMPLEMENTATION_DEPTH-1];
  logic write_a;
  logic read_a;
  logic read_b;

  // Reset suppresses the port's request: no write, no data update, valid low.
  assign write_a = write_a_i && !reset_a_i;
  assign read_a = read_a_i && !reset_a_i;
  assign read_b = read_b_i && !reset_b_i;

  // Port A: byte-lane write port plus a registered read that forwards the
  // full input word on a same-port read/write (all lanes enabled by contract).
  `N2A_DFF_RST(read_valid_a_o, read_a_i, clk_a_i, reset_a_i)
  `N2A_MEM_WRITE_LANES(memory, clk_a_i, write_a, address_a_i, write_data_a_i,
      byte_enable_a_i, 8)
  logic [DATA_WIDTH-1:0] read_data_a_next;
  assign read_data_a_next = (write_a_i ? write_data_a_i : memory[address_a_i]);
  `N2A_DFF_EN(read_data_a_o, read_data_a_next, clk_a_i, read_a)

  // Port B: read-only valid register and read port on its own clock.
  generate
    if (DUAL_CLOCK) begin : g_dual_clock_b
      `N2A_DFF_RST(read_valid_b_o, read_b_i, clk_b_i, reset_b_i)
      `N2A_MEM_READ_EN(read_data_b_o, memory, clk_b_i, read_b, address_b_i)

      // A dual-clock access to the word being written is outside the contract.
      // Checking both observation edges catches an overlapping request window;
      // owners must arbitrate or transfer ownership before that window exists.
      `N2A_ASSERT(dual_clock_collision_a, clk_a_i,
          (reset_a_i || reset_b_i),
          !(write_a_i && read_b_i && (address_a_i == address_b_i)))
      `N2A_ASSERT(dual_clock_collision_b, clk_b_i,
          (reset_a_i || reset_b_i),
          !(write_a_i && read_b_i && (address_a_i == address_b_i)))
      `N2A_ASSERT_KNOWN(b_control_known, clk_b_i, reset_b_i,
          {read_b_i, address_b_i})
    end else begin : g_single_clock_b
      // The A write port and this read port both use nonblocking assignments
      // on clk_a_i, so a coincident same-address B read returns the pre-write
      // word (read-first).
      `N2A_DFF_RST(read_valid_b_o, read_b_i, clk_a_i, reset_b_i)
      `N2A_MEM_READ_EN(read_data_b_o, memory, clk_a_i, read_b, address_b_i)

      `N2A_ASSERT_KNOWN(b_control_known, clk_a_i, reset_b_i,
          {read_b_i, address_b_i})
    end
  endgenerate

  `N2A_ASSERT_PARAM(g_invalid_data_width,
      (DATA_WIDTH >= 8) && ((DATA_WIDTH % 8) == 0),
      "n2m_dual_port_ram DATA_WIDTH must be a positive byte multiple")
  `N2A_ASSERT_PARAM(g_invalid_depth, DEPTH_IS_POWER_OF_TWO,
      "n2m_dual_port_ram DEPTH must be a power of two and at least 2")
  `N2A_ASSERT_PARAM(g_invalid_addr_width, ADDR_WIDTH == REQUIRED_ADDR_WIDTH,
      "n2m_dual_port_ram ADDR_WIDTH must equal $clog2(DEPTH)")
  `N2A_ASSERT_PARAM(g_invalid_byte_lanes, BYTE_LANES == (DATA_WIDTH / 8),
      "n2m_dual_port_ram BYTE_LANES must equal DATA_WIDTH/8")

  `N2A_ASSERT_KNOWN(a_control_known, clk_a_i, reset_a_i,
      {read_a_i, write_a_i, address_a_i, byte_enable_a_i})
  `N2A_ASSERT(a_write_data_known, clk_a_i, reset_a_i,
      !write_a_i || !$isunknown(write_data_a_i))
  `N2A_ASSERT(a_read_write_all_lanes, clk_a_i, reset_a_i,
      !(read_a_i && write_a_i) || (&byte_enable_a_i))
endmodule
