# nand2tetris (`n2t`)

This subtree retains the legacy Hack checkpoint. The
[architecture overview](../../wiki/project/architecture.md) defines its new
minimal RV32I destination; implementation belongs to
[#71](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/71).
Reuse project-neutral blocks from `../common/` and keep the default system
clock at 25 MHz. Existing Hack tests do not validate the planned RV32I system.

Implemented legacy blocks:

- [`rtl/core/hack_alu.sv`](rtl/core/hack_alu.sv) implements the combinational Hack ALU;
- [`rtl/core/hack_cpu.sv`](rtl/core/hack_cpu.sv) implements architectural A/D/PC state,
  instruction decode, jumps, and the ready-data memory interface;
- [`dv/core/hack_computer_smoke.sv`](dv/core/hack_computer_smoke.sv) composes the CPU
  with the bounded common synchronous RAM smoke integration.

The [architecture specification](../../wiki/src/nand2tetris/core/HAS.md) owns
their observable behavior and integration limits.
