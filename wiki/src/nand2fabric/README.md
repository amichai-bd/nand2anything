# nand2fabric processor mesh

## Destination and ownership

nand2fabric (`n2f`) is multiple RISC-V CPUs connected through a router mesh for
distributed computations. This page owns that project architecture destination;
the [cross-project comparison](../../project/architecture.md) owns its relation
to the other four projects. Shared FPGA blocks under `src/common/` remain
infrastructure, not the definition or implementation of this mesh.

## Unresolved design boundaries

The CPU variant/count, mesh dimensions, routing/flow control, local memory and
coherence policy, workload runtime/OS choice, board partition and external
interfaces require scoped architecture decisions before implementation. Do not
infer a network size, cache-coherent system or multi-board requirement from the
word mesh. The default25MHz and Python/Verilator methodology apply; any clock
exception needs its own explicit interface need and validation.

The scope is unresolved: a bounded mesh architecture/demonstration issue, with
owner direction for choices outside its authorization, precedes product work.
This page is not an instruction to implement unspecified decisions autonomously.

An implementation must define a small distributed computation, independent
result oracle, finite simulation/native/physical gates and the VGA
demonstration content. No router protocol, source tree, workload or display
output is claimed here. Reuse only common contracts with real compatible consumers.

## Current evidence

No processor mesh or distributed-computation result exists. Existing
common reset/UART/VGA/memory work is not mesh evidence. The bounded
common-composition smoke is not this product's acceptance; the
[project architecture](../../project/architecture.md) owns that scope.
The [five-project showcase](../../showcase/README.md#replacement-ownership)
reserves one actual FPGA VGA screenshot and one GIF, both pending. Their
content is defined with the demonstration; do not create synthetic substitute media.
