# nand2tetris architecture

The [project architecture owner](../../project/architecture.md) defines the
full-stack Tetris destination: our own simple hardware, software tools/compiler,
minimal RTOS and game software, with simple FPGA I/O and dedicated VGA frame
display. The complete stack is not delivered by existing Hack source/tests.
ISA, compiler language, RTOS services/scheduling and self-hosting remain
unresolved; simplicity does not implicitly select RV32I or an elaborate OS.

The destination scope awaits owner-aligned definition under the
[project architecture](../../project/architecture.md); no UART/text demo is the
destination or authority to choose an ISA. The
[showcase](../../showcase/README.md#replacement-ownership) keeps a pending
actual VGA screenshot/GIF slot; existing cards are placeholders.

Implemented Hack specifications:

- [Hack core](core/HAS.md), including the ALU, CPU, and bounded program smoke;
  these remain Hack contracts, not RV32I or the project's future ISA.
- [Hack computer](system/HAS.md): the complete simulated computer with ROM,
  RAM, screen RAM scanned out as VGA, PS/2 keyboard, UART_TX, FRAME and the
  debug stall/data hook.

The repository-wide [ownership map](../../ownership.md) and engineering
[BKMs](../../bkm/) remain authoritative for common rules.
