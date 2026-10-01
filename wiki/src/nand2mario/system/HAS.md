# nand2mario system high-level architecture

## Purpose

The nand2mario system composes the verified core with memory, timer/interrupt,
DMA, Game Boy PPU, cartridge loading, input, UART host control, storage, audio,
frame snapshot, and VGA output. The default and FPGA target clock is 25 MHz.
The destination is original Game Boy games on our LR35902-compatible FPGA,
including game switching and SDRAM control. It is not RISC-V and requires no
CPU caches or operating system. Project test-program tools are useful local
engineering tools, not a mandate for a new complete compiler/OS stack.

## Required behavior

- Project address maps, interrupt assignment, packet commands, pixel policy,
  cartridge policy, and board pins remain nand2mario-owned.
- Common #7 reset/CDC/assertions, #8 UART byte PHY, #9 VGA raster timing, and
  #20 narrow synchronous RAM are reused only at their documented boundaries.
- PPU adaptation preserves its GPL-3.0-or-later obligations; SDRAM adaptation
  preserves its MIT notice. Other source evidence has no reuse grant and is
  independently rewritten as listed in the migration manifest.
- Simulation uses only Verilator with deterministic Python drivers, models,
  and scoreboards. Intel IP and commercial ROM/assets are not committed.
- The integrated test uses an owned generated image, reaches an exact memory
  signature, and exposes bounded CPU, input, frame, UART, and audio activity.

## Acceptance tiers

Subsystem acceptance precedes the CPU/program smoke, the composed system smoke
in #54, and the structural/Quartus board work in #56. Quartus evidence does not
replace Verilator behavior, and physical behavior is not claimed without
separate authorization.

The complete subsystem order and file lineage are in the
[migration manifest](../migration.md).
