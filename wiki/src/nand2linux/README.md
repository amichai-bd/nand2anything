# nand2linux

The [phone-friendly field guide](../../presentations/n2l-explorer.html) links
architecture, performance evidence, LOC/source files and delivery. Its dated
snapshot is navigation, not live telemetry; [Lavish access](../../tools/lavish/SPEC.md)
owns private serving and optional review feedback.

The destination is our RISC-V FPGA platform booting OpenSBI/Linux and real
software, with MMU/TLBs, caches, memory controller/SDRAM, dedicated text/ASCII-font
VGA, UART, PS/2 keyboard and host GUI/TUI control, debugging and testing.
The [project architecture owner](../../project/architecture.md) distinguishes
this final destination from the implemented checkpoints.

## Canonical implementation and evidence

One `n2l_` implementation provides Sv32 MMU, I/D TLBs, I/D caches, SDRAM,
boot ROM, UART, PLIC/CLINT and VGA. The [platform HAS](platform/HAS.md),
[MAS](platform/MAS.md) and [DV](platform/DV.md) own composition, the 25 MHz
DE2-115 SoC/controller and pixel clocks with the 12.5 MHz-unit software
timebase, and scoped evidence. nand2linux supports the DE2-115 only
([owner decision](../../project/architecture.md#nand2linux-board)).
[RTL layout](rtl-layout.md) and the [diagram](rtl-diagram/README.md) index it.
The [memory clock domain](platform/memory-clock-domain.md) specifies the
approved 100 MHz SDRAM and memory-controller target; the current hardware
stays at 25 MHz until its implementation issues land.
The [hardware performance roadmap](performance-roadmap.md) records selected
measurement and optimization directions without changing the current contract;
the [simulation performance-analysis regression](perf/HAS.md) is their evidence
source. The [simulated IPC history](perf-history.md) tracks core-kernel, donut, store-miss and VIPT IPC per merged PR; explore it in the [interactive n2l performance dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/).

The [exact image003 qualification](../../tools/n2l-linux/SPEC.md#image003-diagnostic-disposition)
records the supervisor FAIL separately from accepted source/artifact
dispositions. Actual destination Linux boot and the
[two character/font-memory captures](../../showcase/nand2linux/README.md) bind
their loaded source/images; memory-derived reconstructions are not photographs
or atomic rasters. Source presence, driver registration and boot alone do not
prove every peripheral, physical input or backing-SDRAM persistence.

## Bring-up images

The [bring-up monitor](monitor/HAS.md) is a bare-metal image the boot
ROM loads in seconds; it runs a table of SoC-level checks (UART, VGA text,
PS/2, mailbox and shared window, SDRAM, CLINT, PLIC, warm-reset registers),
prints one PASS/FAIL line per check with a report digest, then idles as the
host-bridge vehicle. Its [DV](monitor/DV.md) runs the same bytes in
Verilator. Rule: monitor first for fast turnaround and SoC-level debug; the
full Linux image for Linux-specific behaviour and the real end-to-end flow.

## Peripheral and host boundaries

- [UART presentation](../../presentations/uart-tour.html) explains the host
  software, FPGA byte routing, operating modes and Files handoff in browser
  slides; the linked specifications remain authoritative.
- [Input HAS](input/HAS.md), [MAS](input/MAS.md) and [DV](input/DV.md) own the
  receive-only Set2 PS/2 path and single-owner console input. Source/digital
  delivery and image003 driver build are distinct from physical keyboard→VT
  delivery, which remains unproven; no attached-keyboard test is claimed.
- [Console/TUI](../../tools/n2l-console/SPEC.md) owns supported host control.
  Final TUI/Files/concurrent-input acceptance is not established by boot or
  capture evidence. The [console drop box](sw/dropbox.md) is the one
  host directory the console sends files from, as is or compiled with the SDK.
- [Reset HAS](reset/HAS.md) and [DV](reset/DV.md) own integrated reset behavior
  and its scoped simulations; physical reset acceptance is not
  established. A specified or simulated restart is not physical completion.
- The [DE2-115 board](fpga/DE2-115.md) owns the board's pins, clocks, build
  and fit/timing facts.
- Tool owners: [boot ROM](../../tools/n2l-boot/SPEC.md),
  [Quartus](../../tools/n2l-quartus/SPEC.md),
  [Linux software](../../tools/n2l-linux/SPEC.md).
