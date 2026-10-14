# nand2playground: claude-cloud

Entrant `claude-cloud` under [#591](https://github.com/amichai-bd/nand2anything/issues/591).
Rules: [shared contract](../../CONTRACT.md); readiness: [project page](../README.md).

Status: **blocked: common baseline not qualified**. Playground has no product
top. [#586](https://github.com/amichai-bd/nand2anything/issues/586) /
[PR #587](https://github.com/amichai-bd/nand2anything/pull/587) own a
`n2p_c2c_link` PoC with a 10 ns study clock that is not a product clock.
An entry needs a baseline issue that chooses one experiment top and freezes
its peer-pin, CDC, reset and IO evaluation contract.

## Readiness inventory

Product facts belong to the [c2c](../../../../src/nand2playground/c2c/HAS.md)
and [DMA](../../../../src/nand2playground/dma/HAS.md) owners.

| Candidate | Memories | Note |
| --- | --- | --- |
| `n2p_c2c_link` / node | `n2a_sync_ram` MEM_WORDS×32 in the node | The registered DV target is a two-node fixture, not a single-link top |
| `n2p_dma` | `n2a_sdp_ram` slots × frame bytes | Board tops only |

## claude-cloud physical-design plan

**Proposal only; nothing is measured.** For the link: small square core at
utilization 0.6, flat, peer pins and their synchronizers on one edge, default
PDN and CTS. Order: adopt the qualified baseline, then floorplan and route.

## Evidence

None yet. Planned per the [result record](../../CONTRACT.md#required-result-record).
