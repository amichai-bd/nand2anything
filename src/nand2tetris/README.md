# nand2tetris (`n2t`)

This subtree holds the Hack checkpoint (ALU, CPU and the complete simulated
Hack computer), the project's software toolchain, the minimal Jack OS and
Tetris. The [architecture overview](../../wiki/project/architecture.md)
defines the full-stack destination (Hack computer, Jack toolchain, minimal
Jack OS, Tetris); the computer runs in simulation only.
Reuse project-neutral blocks from `../common/` and keep the default system
clock at 25 MHz.

Implemented Hack blocks:

- [`rtl/core/hack_alu.sv`](rtl/core/hack_alu.sv) implements the combinational Hack ALU;
- [`rtl/core/hack_cpu.sv`](rtl/core/hack_cpu.sv) implements architectural A/D/PC state,
  instruction decode, jumps, and the ready-data memory interface;
- [`dv/core/hack_computer_smoke.sv`](dv/core/hack_computer_smoke.sv) composes the CPU
  with the bounded common synchronous RAM smoke integration;
- [`rtl/system/hack_computer.sv`](rtl/system/hack_computer.sv) is the complete
  computer (two clocks per instruction, memory map, debug stall/data hook) over
  [`hack_vga.sv`](rtl/system/hack_vga.sv), [`hack_ps2_keys.sv`](rtl/system/hack_ps2_keys.sv),
  [`hack_uart_mmio.sv`](rtl/system/hack_uart_mmio.sv) and the UART peek/poke
  [`hack_uart_bridge.sv`](rtl/system/hack_uart_bridge.sv) plus common ROM, RAM,
  VGA timing, PS/2 and UART blocks; their state types live in the type-only
  [`hack_system_pkg.sv`](rtl/system/hack_system_pkg.sv);
- [`dv/system/`](dv/system/) holds the system, bridge, VGA, PS/2 and UART
  tests, the simulation fixtures and the tracked smoke ROM image;
- [`tools/hack_uart.py`](tools/hack_uart.py) is the host side of the bridge:
  peek, poke, print streaming and the screen as a PNG (`frame`, a block read
  of the 8K screen words in about 1.5 s; `read_frame` returns it as pixel
  rows) over a serial port.

The [core](../../wiki/src/nand2tetris/core/HAS.md) and
[system](../../wiki/src/nand2tetris/system/HAS.md) architecture specifications
own their observable behavior and integration limits.

Software tools in [`tools/`](tools/), specified by the
[n2t-sw PRD](../../wiki/tools/n2t-sw/PRD.md) and [SPEC](../../wiki/tools/n2t-sw/SPEC.md):

- [`hack_asm.py`](tools/hack_asm.py), [`hack_vm.py`](tools/hack_vm.py) and
  [`jack_compiler.py`](tools/jack_compiler.py) are the assembler, VM
  translator and Jack compiler libraries;
- [`n2t_build.py`](tools/n2t_build.py) builds a directory of `.jack`/`.vm`/`.asm`
  sources into a ROM image under `workdir/`;
- [`n2t_console.py`](tools/n2t_console.py) and
  [`n2t_console_tui.py`](tools/n2t_console_tui.py) are the minimal console
  (build, Quartus when `n2t_quartus` is importable, UART screen, peek/poke
  and PS/2 keyboard codes). See the
  [n2t console specification](../../wiki/tools/n2t-tui/SPEC.md);
- [`hack_emu.py`](tools/hack_emu.py) runs ROM images with the n2t memory map
  (keyboard, UART transmit, FRAME counter, screen to PNG) and is the Python API
  for emulator-first software development.

Software in [`sw/`](sw/), specified by the same SPEC
([Jack OS](../../wiki/tools/n2t-sw/SPEC.md#jack-os),
[Tetris](../../wiki/tools/n2t-sw/SPEC.md#tetris)):

- [`sw/os/`](sw/os/) is the minimal Jack OS (Sys, Memory, Math, Array,
  String, Screen, Keyboard, Output) with UART printing and a small
  whole-word font;
- [`sw/tetris/`](sw/tetris/) is Tetris in Jack with a word-level renderer,
  a score/lines/next-piece HUD, FRAME-paced gravity and a seedable piece sequence;
- [`tools/tests/test_tetris_emulator.py`](tools/tests/test_tetris_emulator.py)
  plays it in the emulator and writes screens to `workdir/n2t/tetris/png/`;
- [`tools/tetris_sim.py`](tools/tetris_sim.py) builds the ROM and runs
  [`dv/system/test_hack_tetris.py`](dv/system/test_hack_tetris.py) on the
  simulated computer through
  [`hack_tetris_fixture.sv`](dv/system/hack_tetris_fixture.sv), which captures
  VGA frames to files (target `hack_tetris`).

```sh
python3 src/nand2tetris/tools/n2t_build.py src/nand2tetris/sw/tetris src/nand2tetris/sw/os \
  -o workdir/n2t/tetris
python3 src/nand2tetris/tools/hack_emu.py workdir/n2t/tetris/rom.hex --frames 60 --key 133 \
  --png workdir/n2t/tetris/screen.png
python3 -m unittest discover -s src/nand2tetris/tools/tests
python3 -m src.nand2tetris.tools.tetris_sim --target hack_tetris \
  --output workdir/n2t/hack_tetris/prepare --workdir workdir/n2t/hack_tetris/sim
```

DE2-115 preparation: [`fpga/`](fpga/) holds the board top, PLL and Quartus
project for a later synthesis run; only Verilator lint and pin provenance are
checked ([board page](../../wiki/src/nand2tetris/system/HAS.md#de2-115-board-port)).
