# nand2mario specifications

nand2mario is the 25 MHz, 1989 Game Boy/LR35902-compatible system path, not
RISC-V, with no CPU caches or OS. Its destination is original Game Boy gameplay
on our FPGA, SDRAM control, game switching, UART and VGA, not a second compiler/OS
project. The local assembler/tools retain their verification-program scope and
attribution. The [showcase](../../showcase/README.md#replacement-ownership) entry is
pending; core/RAM tests do not establish physical gameplay.
The [project comparison](../../project/architecture.md) distinguishes
its target architecture from delivered checkpoints. The
[source lineage](source-lineage.md) pins the reference source evidence,
license/action boundary, destinations, and dependencies.

Current architecture indexes:

- [Core HAS](core/HAS.md) and [Core MAS](core/MAS.md) define the CPU-facing
  behavior and initial decomposition.
- [Memory HAS](memory/HAS.md), [Memory MAS](memory/MAS.md), and [Memory DV](memory/DV.md)
  define the Game Boy system memory map (regions, echo, open-bus defaults, IE,
  the peripheral port and the cartridge port) and the project-local dual-port,
  byte-enabled, optional dual-clock RAM beneath it.
- [Cartridge HAS](cartridge/HAS.md), [Cartridge MAS](cartridge/MAS.md) and
  [Cartridge DV](cartridge/DV.md) define the header-selected ROM-only/MBC1
  mapper, the stall-capable cartridge backing port, the on-chip backing and
  the image load port.
- [Timer HAS](timer/HAS.md), [Timer MAS](timer/MAS.md) and [Timer DV](timer/DV.md)
  define DIV/TIMA/TMA/TAC at machine-cycle granularity, the overflow reload
  and the timer interrupt request.
- [Interrupts HAS](interrupts/HAS.md), [Interrupts MAS](interrupts/MAS.md) and
  [Interrupts DV](interrupts/DV.md) define the IF register, its source,
  write and acknowledge priority and why IE stays in the memory map.
- [Video HAS](video/HAS.md), [Video MAS](video/MAS.md) and
  [Video DV](video/DV.md) define the DMG PPU: LCD timing at the dot rate,
  the LCD registers, VBlank/STAT sources, access blocking, the background,
  window and object layers and the pixel stream.
- [DMA HAS](dma/HAS.md), [DMA MAS](dma/MAS.md) and [DMA DV](dma/DV.md)
  define OAM DMA: the `$FF46` register, the 160-byte transfer at one byte
  per machine cycle and the CPU bus restriction while it runs.
- [Display HAS](display/HAS.md), [Display MAS](display/MAS.md) and
  [Display DV](display/DV.md) define the frame bridge, the three-bank frame
  store, the 3x scaled centered 640x480 VGA scanout on the common raster
  timing, the swap/drop/repeat policy, the palette and the LCD-off blank.
- [Joypad HAS](joypad/HAS.md), [Joypad MAS](joypad/MAS.md) and
  [Joypad DV](joypad/DV.md) define the P1 register, its button input, the
  selected-line fall interrupt and the STOP policy/wake outputs.
- [Serial HAS](serial/HAS.md), [Serial MAS](serial/MAS.md) and
  [Serial DV](serial/DV.md) define SB/SC, the internal-clock transfer, its
  interrupt and the transmit observation port.
- [Storage HAS](storage/HAS.md), [Storage MAS](storage/MAS.md) and
  [Storage DV](storage/DV.md) define the DE10-Lite SDRAM assumptions, the
  adapted MIT controller's contract and the SDRAM cartridge backing behind
  the cartridge backing and load ports.
- [UART HAS](uart/HAS.md), [UART MAS](uart/MAS.md) and [UART DV](uart/DV.md)
  define the cartridge loader protocol over the common byte PHY, the core
  hold/release and the host tool.
- [FPGA HAS](fpga/HAS.md), [FPGA MAS](fpga/MAS.md) and [FPGA DV](fpga/DV.md)
  define the DE10-Lite board top: PLL, reset, the SDRAM backing and UART
  loader on the board pins, host JTAG joypad with the board-control
  fallback, VGA and status pins, and the Quartus fit/timing gate; the
  [board tools](../../tools/n2m-board/SPEC.md) build, program, load images
  and send joypad keys.
- [System HAS](system/HAS.md), [System MAS](system/MAS.md) and
  [System DV](system/DV.md) define the target composed behavior, integration
  boundaries, verification tiers, the `n2m_system` composition and its I/O
  fan-out.

Implemented RTL is the core (`rtl/core/`), the memory map and dual-port RAM
(`rtl/memory/`), the cartridge mapper and on-chip backing (`rtl/cartridge/`),
the timer (`rtl/timer/`), the interrupt flags (`rtl/interrupts/`), the
PPU and the display tier (`rtl/video/`), the OAM DMA (`rtl/dma/`), the
joypad (`rtl/joypad/`), the serial port (`rtl/serial/`), the SDRAM
controller and cartridge backing (`rtl/storage/`), the UART cartridge loader
(`rtl/uart/`) and the system top (`rtl/system/`: timebase, CPU, memory, DMA,
cartridge with the on-chip or SDRAM backing, loader, timer, interrupt
flags, PPU, display, joypad and serial); the DE10-Lite board top and its
clock, JTAG, joypad-decoder, debouncer and digit blocks live in `fpga/`. Each further subsystem gets its own HAS,
MAS, and DV plan with its implementation. Those documents own behavior; the source lineage owns
reference lineage and reuse action.

## Local regression

Preview and run the complete registered nonphysical Mario selection:

```sh
python3 tools/build/regress.py plan --area mario --level all-tests --jobs 2
python3 tools/build/regress.py run --area mario --level all-tests --jobs 2
```

[`cfg/regression.json`](../../../cfg/regression.json) owns the measured level
assignments. `all-tests` refuses pending classifications, includes the CPU image
preparation wrapper and exact expected-fatal RAM checks, and retains per-entry
results and group timing under `workdir/regression/`. Group budget overruns are
reported separately from correctness; entry measurements do not establish a
whole-level wall time. The [build specification](../../tools/build/SPEC.md#execution-and-bounded-calibration)
owns selection and evidence rules. These commands provide local software and
simulation evidence; physical board acceptance remains a separate gate.
