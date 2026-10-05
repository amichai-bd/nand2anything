`default_nettype none

// First nand2mario system composition in the 25 MHz domain: the machine-cycle
// timebase, the LR35902 CPU and the Game Boy memory map. The peripheral port
// is tied to a default responder (reads $FF, writes ignored), interrupt flags
// are zero and no joypad or wake source exists yet. This is the single
// growing full-system simulation top; later subsystems attach here.
module n2m_system (
  input  logic                               clk_i,
  input  logic                               reset_i,
  // ROM image load port, forwarded to the memory map.
  input  logic                               rom_load_write_i,
  input  logic [14:0]                        rom_load_address_i,
  input  logic [7:0]                         rom_load_data_i,
  // Architectural observation and execution status from the CPU.
  output n2m_interfaces_pkg::retirement_t    retirement_o,
  output logic                               halted_o,
  output logic                               stopped_o,
  output logic                               locked_o,
  output logic                               fault_o
);
  logic                                machine_cycle_enable;
  logic [4:0]                          interrupt_enable;
  logic [4:0]                          interrupt_flags;
  logic                                joyp_selected_active, wake;
  n2m_interfaces_pkg::bus_request_t    request;
  n2m_interfaces_pkg::bus_response_t   response;
  n2m_interfaces_pkg::bus_response_t   io_response;
  /* verilator lint_off UNUSEDSIGNAL */
  // Only valid is consumed until a peripheral attaches to the port.
  n2m_interfaces_pkg::bus_request_t    io_request;
  /* verilator lint_on UNUSEDSIGNAL */

  n2m_timebase u_timebase (
    .clk_i                  (clk_i),
    .reset_i                (reset_i),
    .machine_cycle_enable_o (machine_cycle_enable)
  );

  // No interrupt sources, joypad or wake request exist in this composition.
  assign interrupt_flags = 5'd0;
  assign joyp_selected_active = 1'b0;
  assign wake = 1'b0;

  // Interrupt acknowledge and divider reset are consumed by the interrupt
  // controller and timer once those subsystems attach.
  /* verilator lint_off PINCONNECTEMPTY */
  n2m_cpu u_cpu (
    .clk_i                  (clk_i),
    .reset_i                (reset_i),
    .machine_cycle_enable_i (machine_cycle_enable),
    .interrupt_enable_i     (interrupt_enable),
    .interrupt_flags_i      (interrupt_flags),
    .joyp_selected_active_i (joyp_selected_active),
    .wake_i                 (wake),
    .response_i             (response),
    .request_o              (request),
    .retirement_o           (retirement_o),
    .interrupt_ack_o        (),
    .halted_o               (halted_o),
    .stopped_o              (stopped_o),
    .locked_o               (locked_o),
    .fault_o                (fault_o),
    .divider_reset_o        ()
  );
  /* verilator lint_on PINCONNECTEMPTY */

  n2m_memory u_memory (
    .clk_i              (clk_i),
    .reset_i            (reset_i),
    .request_i          (request),
    .response_o         (response),
    .io_request_o       (io_request),
    .io_response_i      (io_response),
    .interrupt_enable_o (interrupt_enable),
    .rom_load_write_i   (rom_load_write_i),
    .rom_load_address_i (rom_load_address_i),
    .rom_load_data_i    (rom_load_data_i)
  );

  // Default peripheral responder: answers every forwarded request in the
  // same cycle with open-bus $FF and ignores writes.
  always_comb begin
    io_response.valid = io_request.valid;
    io_response.fault = 1'b0;
    io_response.read_data = n2m_memory_pkg::OPEN_BUS_DATA;
  end
endmodule
