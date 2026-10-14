# nand2fabric floorplan entries

Status: **reserved, no implementation**.

Reserved only. No src/nand2fabric implementation exists at the inventory revision. CPU/router mesh, size, memory/coherence, logical interfaces and clocks must first be specified and implemented. Do not fabricate a runnable target or substitute src/common.

Owning [architecture](../../../src/nand2fabric/README.md); shared [comparison contract](../CONTRACT.md).
The [manifest](../source-manifest.json) records the exact inventory revision
and source hashes. No top, source closure or runnable configuration is claimed.

## Entries

- [dots-firstmate](dots-firstmate/README.md)
- [grok-bot](grok-bot/README.md)
- [claude-cloud](claude-cloud/README.md)

Each entrant may inventory and propose physical choices in its own entry.
Comparable execution waits for a reviewed common boundary, source closure,
clock/IO/technology lock, correctness evidence and qualified evaluator.
Track baseline qualification in a separately claimed issue before work;
these placeholders contain no results or executable configuration.
