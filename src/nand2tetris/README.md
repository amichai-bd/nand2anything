# nand2tetris (`n2t`)

This subtree holds the Hack checkpoint: ALU, CPU and the complete simulated
Hack computer. The
[architecture overview](../../wiki/project/architecture.md) defines the
project's full-stack destination, which is not implemented here.
Reuse project-neutral blocks from `../common/` and keep the default system
clock at 25 MHz. The Hack tests do not validate that destination.

Implemented Hack blocks:

- [`rtl/core/hack_alu.sv`](rtl/core/hack_alu.sv) implements the combinational Hack ALU;
- [`rtl/core/hack_cpu.sv`](rtl/core/hack_cpu.sv) implements architectural A/D/PC state,
  instruction decode, jumps, and the ready-data memory interface;
- [`dv/core/hack_computer_smoke.sv`](dv/core/hack_computer_smoke.sv) composes the CPU
  with the bounded common synchronous RAM smoke integration;
- [`rtl/system/hack_computer.sv`](rtl/system/hack_computer.sv) is the complete
  computer (two clocks per instruction, memory map, debug stall/data hook) over
  [`hack_vga.sv`](rtl/system/hack_vga.sv), [`hack_ps2_keys.sv`](rtl/system/hack_ps2_keys.sv)
  and [`hack_uart_mmio.sv`](rtl/system/hack_uart_mmio.sv) plus common ROM, RAM,
  VGA timing, PS/2 and UART blocks;
- [`dv/system/`](dv/system/) holds the system, VGA, PS/2 and UART tests, the
  simulation fixtures and the tracked smoke ROM image.

The [core](../../wiki/src/nand2tetris/core/HAS.md) and
[system](../../wiki/src/nand2tetris/system/HAS.md) architecture specifications
own their observable behavior and integration limits.
