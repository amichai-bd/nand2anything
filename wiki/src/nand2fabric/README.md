# nand2fabric processor mesh

nand2fabric (`n2f`) is multiple RISC-V CPUs connected through a router mesh for
distributed computation. The [project architecture](../../project/architecture.md)
owns its relation to the other projects. Common `src/common/` blocks are
infrastructure, not this mesh.

## Open choices

CPU variant and count, mesh dimensions, routing and flow control, local memory
and coherence, workload runtime or OS, board partition and external interfaces
all need scoped decisions, with owner direction outside an issue's
authorization, before product work. Do not infer a network size, coherence or
multi-board requirement from the word mesh. The 25 MHz default and
Python/Verilator methodology apply. An implementation defines a small
computation, an independent oracle, finite simulation, native and physical
gates, and the VGA demonstration.

## Evidence

No mesh or distributed-computation result exists; common reset, UART, VGA and
memory work and the common-composition smoke are not mesh evidence. The
[showcase](../../showcase/README.md#replacement-ownership) reserves one actual
FPGA VGA screenshot and one GIF, both pending; do not create synthetic media.
