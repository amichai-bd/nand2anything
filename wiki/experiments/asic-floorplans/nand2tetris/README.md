# nand2tetris floorplan entries

Status: **blocked: common baseline not qualified**.

Existing block-only ORFS inputs cover hack_cpu and hack_alu, with no on-chip memory. A full Hack computer is a separate boundary; ROM, RAM, screen, peripherals and pads must be inventoried.

Owning [architecture](../../../src/nand2tetris/core/HAS.md); shared [comparison contract](../CONTRACT.md).
The [manifest](../source-manifest.json) records the exact inventory revision
and source hashes. Candidate top: `hack_cpu`; selecting it does not qualify a full chip.

## Entries

- [dots-firstmate](dots-firstmate/README.md)
- [grok-bot](grok-bot/README.md)
- [claude-cloud](claude-cloud/README.md)

Each entrant may inventory and propose physical choices in its own entry.
Comparable execution waits for a reviewed common boundary, source closure,
clock/IO/technology lock, correctness evidence and qualified evaluator.
Track baseline qualification in a separately claimed issue before work;
these placeholders contain no results or executable configuration.
