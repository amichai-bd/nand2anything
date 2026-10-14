# nand2tetris architecture

The [project architecture](../../project/architecture.md) defines the Tetris
destination: our own standard-Hack computer with simple FPGA I/O and VGA, our
own Python toolchain, a minimal Jack OS and Tetris in Jack; no self-hosting or
RTOS. The computer RTL runs in simulation with the OS and Tetris, and the
DE2-115 top is synthesized. The [showcase](../../showcase/README.md#replacement-ownership)
keeps a pending VGA screenshot/GIF slot.

| Owner | Scope |
| --- | --- |
| [Hack core](core/HAS.md) | ALU, CPU, bounded program smoke, hack_cpu ASIC estimates |
| [Hack computer](system/HAS.md) | ROM, RAM, VGA screen, PS/2, UART_TX, FRAME, UART debug bridge, debug hook, [DE2-115 board port](system/HAS.md#de2-115-board-port) and its Quartus flow |
| [ASIC chip](chip/HAS.md) | IHP SG13G2 full-chip proof of concept: pad ring, SRAM macros, external program memory, three-target estimates |
| [Console](../../tools/n2t-tui/SPEC.md) | TUI and headless CLI: build, Quartus flow, UART screen, PS/2 scan codes |
| [Software tools](../../tools/n2t-sw/SPEC.md) | Jack compiler, VM translator, assembler, build and emulator; shared system contract, [Jack OS](../../tools/n2t-sw/SPEC.md#jack-os), [Tetris](../../tools/n2t-sw/SPEC.md#tetris) |
| [RTL diagram](rtl-diagram/README.md) | Instance viewer |
