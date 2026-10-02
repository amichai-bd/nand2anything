# nand2tetris (`n2t`)

This subtree holds the Hack checkpoint (ALU, CPU and the complete simulated
Hack computer) and the project's software toolchain. The
[architecture overview](../../wiki/project/architecture.md) defines the
full-stack destination (Hack computer, Jack toolchain, minimal Jack OS,
Tetris); the OS and game are not implemented here, and the computer runs in
simulation only.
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
  VGA timing, PS/2 and UART blocks;
- [`dv/system/`](dv/system/) holds the system, bridge, VGA, PS/2 and UART
  tests, the simulation fixtures and the tracked smoke ROM image;
- [`tools/hack_uart.py`](tools/hack_uart.py) is the host side of the bridge:
  peek, poke and print streaming over a serial port.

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
- [`hack_emu.py`](tools/hack_emu.py) runs ROM images with the n2t memory map
  (keyboard, UART transmit, FRAME counter, screen to PNG) and is the Python API
  for emulator-first software development.

```sh
python3 src/nand2tetris/tools/n2t_build.py src/nand2tetris/tools/tests/fixtures/demo \
  src/nand2tetris/tools/tests/fixtures/os_stub -o workdir/n2t/demo
python3 src/nand2tetris/tools/hack_emu.py workdir/n2t/demo/rom.hex --png workdir/n2t/demo/screen.png
python3 -m unittest discover -s src/nand2tetris/tools/tests
```

DE2-115 preparation: [`fpga/`](fpga/) holds the board top, PLL and Quartus
project for a later synthesis run; only Verilator lint and pin provenance are
checked ([board page](../../wiki/src/nand2tetris/fpga/DE2-115.md)).
