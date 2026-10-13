# nand2playground floorplan entries

Status: **blocked: common baseline not qualified**.

The link RTL exists, with UP_DELAY=16 and common synchronizers. The registered test target uses a two-node DV fixture; that fixture is not the single-link ASIC top. Freeze the asynchronous peer-pin/CDC, reset and external IO evaluation contract before comparison.

Owning [architecture](../../../src/nand2playground/c2c/HAS.md); shared [comparison contract](../CONTRACT.md).
The [manifest](../source-manifest.json) records the exact inventory revision
and source hashes. Candidate top: `n2p_c2c_link`; selecting it does not qualify a full chip.

## Entries

- [dots-firstmate](dots-firstmate/README.md)
- [grok-bot](grok-bot/README.md)
- [claude-cloud](claude-cloud/README.md)

Each entrant may inventory and propose physical choices in its own entry.
Comparable execution waits for a reviewed common boundary, source closure,
clock/IO/technology lock, correctness evidence and qualified evaluator.
Track baseline qualification in a separately claimed issue before work;
these placeholders contain no results or executable configuration.
