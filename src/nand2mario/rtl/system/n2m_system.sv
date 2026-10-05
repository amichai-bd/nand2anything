`default_nettype none
`include "src/common/rtl/macros.vh"

// nand2mario system composition in the 25 MHz domain: the machine-cycle
// timebase, the LR35902 CPU, the Game Boy memory map and, on the memory's
// peripheral port, the timer and the interrupt-flag register. A small I/O
// fan-out answers each forwarded $FF00-$FF7F request from the block that
// claims its address and returns open-bus $FF for unclaimed addresses. The
// timer is the only interrupt source today; no joypad or wake source exists.
// This is the single growing full-system simulation top; later subsystems
// attach here.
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
  logic [4:0]                          interrupt_ack;
  logic [4:0]                          interrupt_sources;
  logic                                divider_reset;
  logic                                timer_interrupt;
  logic                                timer_selected, interrupts_selected;
  logic                                joyp_selected_active, wake;
  n2m_interfaces_pkg::bus_request_t    request;
  n2m_interfaces_pkg::bus_response_t   response;
  n2m_interfaces_pkg::bus_request_t    io_request;
  n2m_interfaces_pkg::bus_response_t   io_response;
  n2m_interfaces_pkg::bus_response_t   timer_response, interrupts_response;

  n2m_timebase u_timebase (
    .clk_i                  (clk_i),
    .reset_i                (reset_i),
    .machine_cycle_enable_o (machine_cycle_enable)
  );

  // No joypad or wake request exists in this composition.
  assign joyp_selected_active = 1'b0;
  assign wake = 1'b0;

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
    .interrupt_ack_o        (interrupt_ack),
    .halted_o               (halted_o),
    .stopped_o              (stopped_o),
    .locked_o               (locked_o),
    .fault_o                (fault_o),
    .divider_reset_o        (divider_reset)
  );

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

  n2m_timer u_timer (
    .clk_i                  (clk_i),
    .reset_i                (reset_i),
    .machine_cycle_enable_i (machine_cycle_enable),
    .divider_reset_i        (divider_reset),
    .io_request_i           (io_request),
    .io_response_o          (timer_response),
    .io_selected_o          (timer_selected),
    .interrupt_o            (timer_interrupt)
  );

  // Interrupt sources in IF bit order: VBlank, STAT, timer, serial, joypad.
  // Only the timer exists; the others arrive with their subsystems.
  assign interrupt_sources = {1'b0, 1'b0, timer_interrupt, 1'b0, 1'b0};

  n2m_interrupts u_interrupts (
    .clk_i             (clk_i),
    .reset_i           (reset_i),
    .io_request_i      (io_request),
    .io_response_o     (interrupts_response),
    .io_selected_o     (interrupts_selected),
    .source_set_i      (interrupt_sources),
    .interrupt_ack_i   (interrupt_ack),
    .interrupt_flags_o (interrupt_flags)
  );

  // I/O fan-out: the block that claims the forwarded address answers in the
  // same cycle; an unclaimed address reads open-bus $FF and ignores writes.
  // A later block joins by adding its selected/response pair here.
  always_comb begin
    io_response.valid = io_request.valid;
    io_response.fault = 1'b0;
    io_response.read_data = n2m_memory_pkg::OPEN_BUS_DATA;
    if (timer_selected) io_response = timer_response;
    else if (interrupts_selected) io_response = interrupts_response;
  end

  `N2A_ASSERT(system_io_claim_exclusive, clk_i, reset_i,
      $onehot0({timer_selected, interrupts_selected}))
endmodule
