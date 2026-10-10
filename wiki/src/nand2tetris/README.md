# nand2tetris architecture

The [project architecture owner](../../project/architecture.md) defines the
full-stack Tetris destination: our own Hack-ISA computer with simple FPGA I/O
and dedicated VGA frame display, our own Python toolchain, a minimal Jack OS
and Tetris written in Jack. The ISA is standard Hack and the language is
Jack; no self-hosting or RTOS is planned. The complete computer RTL runs in
simulation and the Jack OS and Tetris run on it and in the emulator; the
DE2-115 board top is synthesized by the project's Quartus flow. The
[showcase](../../showcase/README.md#replacement-ownership) keeps a pending
actual VGA screenshot/GIF slot; existing cards are placeholders.

Implemented specifications:

- [Hack core](core/HAS.md), including the ALU, CPU, and bounded program smoke.
- [Hack computer](system/HAS.md): the complete simulated computer with ROM,
  RAM, screen RAM scanned out as VGA, PS/2 keyboard, UART_TX, FRAME, the
  UART peek/poke debug bridge and the debug stall/data hook.
- [Console](../../tools/n2t-tui/SPEC.md): a small TUI and headless CLI to
  build a program, drive the Quartus flow when that module is present, read
  the UART screen and send PS/2 scan codes. No attached-session protocol.
- [Software tools](../../tools/n2t-sw/SPEC.md): Jack compiler, VM translator,
  Hack assembler, build command and emulator, including the shared system
  memory-map, key-code, FRAME and ROM-image contract, the
  [minimal Jack OS](../../tools/n2t-sw/SPEC.md#jack-os) and
  [Tetris](../../tools/n2t-sw/SPEC.md#tetris).
- [DE2-115 board port](fpga/DE2-115.md): board top, Quartus project and the
  `n2t_quartus.py` build, fast MIF update and program flow, with the first
  synthesis results.

The repository-wide [ownership map](../../ownership.md) and engineering
[BKMs](../../bkm/) remain authoritative for common rules.
