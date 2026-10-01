# nand2tetris (`n2t`)

This subtree holds the Hack ALU/CPU checkpoint. The
[architecture overview](../../wiki/project/architecture.md) defines the
project's full-stack destination, which is not implemented here.
Reuse project-neutral blocks from `../common/` and keep the default system
clock at 25 MHz. The Hack tests do not validate that destination.

Implemented Hack blocks:

- [`rtl/core/hack_alu.sv`](rtl/core/hack_alu.sv) implements the combinational Hack ALU;
- [`rtl/core/hack_cpu.sv`](rtl/core/hack_cpu.sv) implements architectural A/D/PC state,
  instruction decode, jumps, and the ready-data memory interface;
- [`dv/core/hack_computer_smoke.sv`](dv/core/hack_computer_smoke.sv) composes the CPU
  with the bounded common synchronous RAM smoke integration.

The [architecture specification](../../wiki/src/nand2tetris/core/HAS.md) owns
their observable behavior and integration limits.
