# nand2linux: dots-firstmate

Partial source delivery under [#603](https://github.com/amichai-bd/nand2anything/issues/603)
and [#589](https://github.com/amichai-bd/nand2anything/issues/589).
The [contract](../../CONTRACT.md) and [candidate baseline](../../BASELINE.md)
own acceptance. No qualified Linux floorplan, standard-cell placement, power-grid
connectivity, timing closure, routing or signoff is claimed.

## Physical source

The [configuration](../../../../../src/nand2linux/asic/openroad/ihp-sg13g2/n2l_asic_core__dots_firstmate/config.mk)
consumes the full neutral prepared bundle without replacement SDCs.
`n2l_asic_core` includes CPU/MMU/TLBs, complete caches, initialized boot ROM/DMA,
host window, UART/interrupt/PS2/scan/video functions, SDRAM controller and
reset/CDC. External SDRAM, clock providers, TAP, pads and DAC remain outside.
Preserve the specified 25 MHz core/video, related 100 MHz SDRAM and all other
reference clock relationships, IO budgets and exceptions.

- Die: 10200 µm square; core: `(100.32,102.06)–(10100.16,10100.16)` µm.
- 328 exact SRAM names: 20×20 slots, 480×480.06 µm pitch, 72 vacant.
- Four host-copy islands flank logic corridors; boot south, video north.
- 223 exact digital pins include constant/aliased outputs. SDRAM east,
  VGA north, JTAG west, controls/status south.
- Master/grid/core/die/macro-halo checks precede placement; 12/15 µm halos,
  row cuts and explicit SRAM VDD!/VDDARRAY!/VSS! connections are supplied.
- No density is selected. `N2L_PLACE_DENSITY` must be finite within `(0,1]`
  and match the effective override; this does not prove capacity.

[Offline Tcl/Make tests](../../../../../src/nand2linux/tools/tests/test_n2l_asic_floorplan.py)
prove finite source geometry and guards, not actual placement or preservation.

## Retained readiness

A 739,306,419-byte OpenDB checkpoint loaded at 15:31:04 UTC on 2026-10-14
contains 1,379,639 cells, 328 SRAMs, 175,892 sequential cells and 223 IO.
ODB SHA256:
`5c87a34100a8812b6996f5cbf6f95d472571472588a8d746ea2ecdd6d6d77f66`.
Loaded-checkpoint receipt SHA256:
`a21598d8898a29c52cd34733903998fbbf7cc90727cac867552731ce8cb22295`.
Loading is not qualification. Geometry/images remain separate readiness work;
this source-only record asserts no completed Linux image. Raw artifacts remain
outside GitHub.

## Unfinished gates

- #593: final mapping/state/capacity/clock inventory, artifact correspondence,
  full mapped-ROM preservation, strict binding and reference evaluation.
- Apply [#601's framework](https://github.com/amichai-bd/nand2anything/pull/607)
  to Linux with complete reused-artifact/changed-graph admission.
- Measure area/rows; select density; establish capacity, congestion and timing.
- Execute canonical inputs with independently admitted `N2A_SOC_INPUTS`;
  verify macro/IO/PG connectivity and publish real images (#603).
- Placement, CTS, route, extracted timing, electrical, deck DRC/LVS and IR/EM (#589).

Owner-deferred closure does not establish these results. The canonical recipe
remains unexecuted; future runs require the named design, IHP platform,
explicit density and [pinned environment](../../../../tools/asic/SPEC.md).
The runner recreates output directories; never target retained evidence.
