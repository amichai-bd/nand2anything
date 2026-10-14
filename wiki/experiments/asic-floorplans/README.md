# Agent ASIC floorplan comparisons

Independent physical-design entries for every project. There is no numerical
optimization target or weighted winner: compare validity, timing, area and
place-and-route runtime under the same evaluation conditions.

This is a documentation scaffold, not a runnable competition. No entry has
been launched or qualified by these placeholders. Start with the
[contract](CONTRACT.md), [inventory manifest](source-manifest.json), and
[handoff prompts](PROMPTS.md). The separately owned
[full-SoC baseline candidate](BASELINE.md) records current n2d/n2l qualification.

| Project | Status and agent directories |
| --- | --- |
| nand2tetris | [Readiness and entries](nand2tetris/README.md) |
| nand2mario | [Readiness and entries](nand2mario/README.md) |
| nand2doom | [Readiness and entries](nand2doom/README.md) |
| nand2linux | [Readiness and entries](nand2linux/README.md) |
| nand2playground | [Readiness and entries](nand2playground/README.md) |
| nand2fabric | [Readiness and entries](nand2fabric/README.md) |

The five destinations retain their [own architecture](../../project/architecture.md).
Playground is an experiment area; fabric is reserved and unimplemented.
Shared RTL in src/common is a dependency, not a seventh product.
The [ASIC flow](../../tools/asic/SPEC.md) and
[separate playground PoC PR](https://github.com/amichai-bd/nand2anything/pull/587)
retain their ownership. The scaffold does not alter either flow.

Planned assignments: [dots #589](https://github.com/amichai-bd/nand2anything/issues/589),
[Grok #590](https://github.com/amichai-bd/nand2anything/issues/590),
[Claude Cloud #591](https://github.com/amichai-bd/nand2anything/issues/591).
