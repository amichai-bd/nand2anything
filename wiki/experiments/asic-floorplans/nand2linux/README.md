# nand2linux floorplan entries

Status: **blocked: common baseline not qualified**.

Candidate SoC RTL exists. Freeze product parameters rather than simulation shortcuts: cache/MMU/TLB geometry, ROM image, UART/timebase, SDRAM and pixel clocks, reset/CDC and memory/IO views. Preserve the canonical cached Linux platform; a cacheless or reduced SoC is a different class. No shared ASIC system configuration is qualified here.

Owning [architecture](../../../src/nand2linux/platform/HAS.md); shared [comparison contract](../CONTRACT.md).
The [manifest](../source-manifest.json) records the exact inventory revision
and source hashes. Candidate top: `n2l_soc`; selecting it alone does not qualify the required full integrated SoC core.

The required outcome is one full integrated SoC core floorplan, including CPU, load/store, all caches and TLB/MMU where present, on-chip RAM/ROM/framebuffers, VGA/video, SDRAM controller, peripherals and clock/reset/CDC. Flat or hierarchical partitions are free choices, but all blocks must reconnect in one top with cross-boundary timing and connectivity checked. CPU-only and isolated-block layouts are milestones, not completion. External SDRAM remains external; on-chip memories need compatible macro views or a verified, explicitly justified synthesized equivalent. FPGA PLL/memory/IO adaptations must be inventoried. Padring, package and signoff are separate from core completeness.

## Entries

- [dots-firstmate](dots-firstmate/README.md)
- [grok-bot](grok-bot/README.md)
- [claude-cloud](claude-cloud/README.md)

Each entrant may inventory and propose physical choices in its own entry.
Comparable execution waits for a reviewed common boundary, source closure,
clock/IO/technology lock, correctness evidence and qualified evaluator.
Track baseline qualification in a separately claimed issue before work;
these placeholders contain no results or executable configuration.
