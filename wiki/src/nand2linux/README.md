# nand2linux

The destination is our RISC-V FPGA platform booting OpenSBI/Linux and real
software, with MMU/TLBs, caches, memory controller/SDRAM, dedicated text/ASCII-font
VGA, UART, PS/2 keyboard and host GUI/TUI control, debugging and testing.
The [project architecture owner](../../project/architecture.md) distinguishes
this final destination from historical intermediate boot profiles.

## Canonical implementation and evidence

One `n2l_` implementation provides Sv32 MMU, I/D TLBs, I/D caches, SDRAM,
boot ROM, UART, PLIC/CLINT and VGA. The [platform HAS](platform/HAS.md),
[MAS](platform/MAS.md) and [DV](platform/DV.md) own composition, the approved
12.5MHz DE10-Lite SoC/controller clock and25MHz pixel clock, and scoped evidence.
[RTL layout](rtl-layout.md) and the [diagram](rtl-diagram/README.md) index it.
The [hardware performance roadmap](performance-roadmap.md) records selected
measurement and optimization directions without changing the current contract.

The [exact image003 qualification](../../tools/n2l-linux/IMAGE003_QUALIFICATION.md)
preserves the original supervisor FAIL separately from accepted source/artifact
dispositions. Actual destination Linux boot and the
[two character/font-memory captures](../../showcase/nand2linux/README.md) bind
their loaded source/images; memory-derived reconstructions are not photographs
or atomic rasters. Source presence, driver registration and boot alone do not
prove every peripheral, physical input or backing-SDRAM persistence.

## Bring-up images

The [bring-up monitor](monitor/HAS.md) (#171) is a bare-metal image the boot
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
  Final TUI/Files/concurrent-input acceptance under #108 is not established by
  boot or capture evidence. The [console drop box](sw/dropbox.md) is the one
  host directory the console sends files from, as is or compiled with the SDK.
- [Reset HAS](reset/HAS.md) and [DV](reset/DV.md) own integrated reset behavior
  and its scoped simulations; physical reset acceptance remains separate under
  #88. A specified or simulated restart is not physical completion.
- Tool owners: [boot ROM](../../tools/n2l-boot/SPEC.md),
  [Quartus](../../tools/n2l-quartus/SPEC.md),
  [Linux software](../../tools/n2l-linux/SPEC.md).

## Historical evidence

The former cacheless implementation was retired; the
[retirement record](../../../src/nand2linux/dv/retained/README.md) links exact
removed-source hashes and obligation dispositions. Historical
[platform](history/platform/HAS.md), [display](history/display/HAS.md),
[migration](history/migration.md), [diagnostics](history/WARNINGS.md) and
[transfer provenance](history/PROVENANCE.md) remain records, not selectable
product architectures. Native and full-boot evidence retains its executed
source and conditional reuse boundaries; no new final-head build is inferred.
