# nand2mario floorplan entries

Status: **blocked: common baseline not qualified**.

Candidate system RTL exists. Freeze cartridge/memory geometry, clocks/enables, peripheral boundary, legal initialization data and ASIC-compatible memory/IO views. No shared ASIC system configuration is qualified here.

Owning [architecture](../../../src/nand2mario/system/HAS.md); shared [comparison contract](../CONTRACT.md).
The [manifest](../source-manifest.json) records the exact inventory revision
and source hashes. Candidate top: `n2m_system`; selecting it does not qualify a full chip.

## Entries

- [dots-firstmate](dots-firstmate/README.md)
- [grok-bot](grok-bot/README.md)
- [claude-cloud](claude-cloud/README.md)

Each entrant may inventory and propose physical choices in its own entry.
Comparable execution waits for a reviewed common boundary, source closure,
clock/IO/technology lock, correctness evidence and qualified evaluator.
Track baseline qualification in a separately claimed issue before work;
these placeholders contain no results or executable configuration.
