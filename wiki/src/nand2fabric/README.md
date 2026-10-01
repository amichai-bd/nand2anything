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

[#89](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/89)
records this unresolved scope: the firstmate must open and assign a bounded
mesh architecture/demonstration issue before product work, obtaining owner
direction for choices outside that issue's authorization. This page is not
an instruction to implement unspecified decisions autonomously.

A future implementation issue must define a small distributed computation,
independent result oracle, finite simulation/native/physical gates and the VGA
demonstration content. No router protocol, source tree, workload or display
output is claimed here. Reuse only common contracts with real compatible consumers.

## Current evidence and follow-up

No processor mesh or distributed-computation result is delivered. Existing
common reset/UART/VGA/memory work is not mesh evidence.
[#18](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/18)
retains a bounded common-composition smoke, not this product's acceptance;
its wording must follow the [scope reconciliation](../../project/architecture.md#scope-reconciliation-before-further-implementation).
The [five-project showcase](../../showcase/README.md#replacement-ownership)
reserves one actual FPGA VGA screenshot and one GIF, both pending. Define their
content with the future demonstration; do not create synthetic substitute media.
