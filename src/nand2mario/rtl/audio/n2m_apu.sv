`default_nettype none
`include "src/common/rtl/macros.vh"

// Powered-off DMG APU register gateway on the peripheral port
// (wiki/src/nand2mario/audio/HAS.md). There is no channel, frame sequencer,
// DAC or mixer: power stays off, so every write to $FF10-$FF2F is ignored
// and each read returns its documented read-back mask (unimplemented and
// unused bits read one; with every stored bit zero the mask is the value).
// The masks restate the SameBoy Core/apu.c read_mask table (MIT). Wave RAM
// $FF30-$FF3F is plain byte storage, cleared by reset. Accesses answer in
// the same cycle; a write lands on the edge that samples the response.
module n2m_apu (
  input  logic                               clk_i,
  input  logic                               reset_i,
  // Peripheral port from the memory map; kind is not consulted.
  /* verilator lint_off UNUSEDSIGNAL */
  input  n2m_interfaces_pkg::bus_request_t   io_request_i,
  /* verilator lint_on UNUSEDSIGNAL */
  output n2m_interfaces_pkg::bus_response_t  io_response_o,
  output logic                               io_selected_o
);
  localparam logic [15:0] REGISTER_START = 16'hFF10;
  localparam logic [15:0] WAVE_START     = 16'hFF30;
  localparam logic [15:0] WAVE_END       = 16'hFF3F;

  logic [7:0] wave_q [0:15];
  logic [7:0] wave_d [0:15];
  logic       wave_selected, wave_write;
  logic [3:0] wave_index;
  logic [7:0] mask;

  assign io_selected_o = io_request_i.address >= REGISTER_START &&
                         io_request_i.address <= WAVE_END;
  assign wave_selected = io_request_i.address >= WAVE_START &&
                         io_request_i.address <= WAVE_END;
  assign wave_index = io_request_i.address[3:0];
  assign wave_write = io_request_i.valid && io_request_i.write && wave_selected;

  // Read-back masks with the APU powered off; NR52 reports power off and
  // no active channel. Unlisted addresses (FF15, FF1F, FF27-FF2F) read $FF.
  always_comb begin
    case (io_request_i.address)
      16'hFF10: mask = 8'h80;  // NR10
      16'hFF11: mask = 8'h3F;  // NR11
      16'hFF12: mask = 8'h00;  // NR12
      16'hFF14: mask = 8'hBF;  // NR14
      16'hFF16: mask = 8'h3F;  // NR21
      16'hFF17: mask = 8'h00;  // NR22
      16'hFF19: mask = 8'hBF;  // NR24
      16'hFF1A: mask = 8'h7F;  // NR30
      16'hFF1C: mask = 8'h9F;  // NR32
      16'hFF1E: mask = 8'hBF;  // NR34
      16'hFF21: mask = 8'h00;  // NR42
      16'hFF22: mask = 8'h00;  // NR43
      16'hFF23: mask = 8'hBF;  // NR44
      16'hFF24: mask = 8'h00;  // NR50
      16'hFF25: mask = 8'h00;  // NR51
      16'hFF26: mask = 8'h70;  // NR52
      default:  mask = 8'hFF;
    endcase
  end

  always_comb begin
    for (int i = 0; i < 16; i++) wave_d[i] = wave_q[i];
    wave_d[wave_index] = io_request_i.write_data;
  end
  `N2A_DFF_ARRAY_RST_EN(wave_q, wave_d, clk_i, wave_write, reset_i)

  always_comb begin
    io_response_o.valid = io_request_i.valid && io_selected_o;
    io_response_o.fault = 1'b0;
    io_response_o.read_data = wave_selected ? wave_q[wave_index] : mask;
  end
endmodule
