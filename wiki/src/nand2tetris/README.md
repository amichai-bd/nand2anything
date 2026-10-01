# nand2tetris architecture

The [project architecture owner](../../project/architecture.md) defines the
full-stack Tetris destination: our own simple hardware, software tools/compiler,
minimal RTOS and game software, with simple FPGA I/O and dedicated VGA frame
display. The complete stack is not delivered by existing Hack source/tests.
ISA, compiler language, RTOS services/scheduling and self-hosting remain
unresolved; simplicity does not implicitly select RV32I or an elaborate OS.

[#71](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/71)
is on hold for owner-aligned re-scoping under the
[scope reconciliation](../../project/architecture.md#scope-reconciliation-before-further-implementation).
Its old UART/text demo is not the destination or authority to choose an ISA.
The [showcase](../../showcase/README.md#replacement-ownership) retains #77's
pending actual VGA screenshot/GIF; existing cards are placeholders.

Retained legacy implementation specifications:

- [Hack core](core/HAS.md), including the ALU, CPU, and bounded program smoke;
  these remain Hack contracts, not RV32I or the project's future ISA.

The repository-wide [ownership map](../../ownership.md) and engineering
[BKMs](../../bkm/) remain authoritative for common rules.
