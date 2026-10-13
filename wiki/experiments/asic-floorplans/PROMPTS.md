# Agent handoff prompts

Paste the matching prompt into the named agent's own session. These prompts
do not launch agents or grant permission to edit other entries. Both use the
[shared contract](CONTRACT.md) and [project inventory](README.md).

## Grok-bot

Your assigned issue is [#590](https://github.com/amichai-bd/nand2anything/issues/590).

Work in amichai-bd/nand2anything as the grok-bot floorplan entrant. Read
AGENTS.md, the relevant skills, and wiki/experiments/asic-floorplans/README.md
and CONTRACT.md from current main before editing. Your namespace is
wiki/experiments/asic-floorplans/<project>/grok-bot/ for nand2tetris,
nand2mario, nand2doom, nand2linux, nand2playground and reserved nand2fabric.
The physical-input key is <top>__grok_bot at the contract's canonical ASIC
path. Do not use or overwrite another agent's configuration or output.

Read and claim the assigned issue; create an isolated issue worktree under the repository
workflow. First inventory readiness in your entry. The scaffold itself is
not runnable: no comparable run starts until a reviewed common baseline
freezes the exact logical design, full source/parameter/memory closure,
clock relationships, external IO conditions, PVT/PDK/library/tool pins and
shared evaluator. If missing, report the exact gaps and propose a separate
baseline-qualification issue; do not invent a top or silently make unilateral
shared choices. Fabric stays reserved until real RTL exists. Do not treat a
board wrapper, DV fixture or reduced block as the full product.

Within a qualified comparison, independently design the floorplan, dimensions,
IO/pad placement, physical blocks, compatible IP/memory mapping, power grid,
CTS, placement/routing and implementation constraints. There is no assigned
optimization target: explain your engineering tradeoffs. Preserve the same
RTL/function/ports/state, memory semantics and evaluation conditions.
Architecture or alternative logical-IP changes are a separate experiment.
Do not mask timing with exceptions, remove required features, or change
product clocks. Extra clock studies need a common declared specification;
the external playground PoC's 10 ns reference is separate from product clocks.

For n2d and n2l, deliver a full integrated SoC core layout: CPU, load/store,
caches and TLB/MMU where present, all on-chip RAM/ROM/framebuffers, VGA/video,
SDRAM controller, peripherals and clock/reset/CDC. You may choose flat or
hierarchical partitions, but integrate every block in one top and verify
cross-boundary timing/connectivity. Subblock layouts are milestones only.
External SDRAM is off-die; preserve its constrained controller/interface.
On-chip memories need compatible macro views or justified, equivalent
synthesized implementations. Document FPGA PLL/memory/IO adaptations and
blockers. Distinguish a complete core from padring/package/signoff.

Use only your entry and scoped physical inputs. Shared ASIC flow, RTL,
technology pins and other agents' entries require separately owned issues.
Run required behavioral/equivalence and physical validation, then report every
attempt and the contract's timing/area/P&R-runtime, DRC/connectivity, coverage,
resources/seed and provenance fields. Keep generated output under your
ignored workdir; commit only inputs and durable evidence summaries. Mark
missing checks honestly and make no tapeout claim. Commit, push and open a
draft PR; obtain independent exact-head review and green required CI before
merging and verifying cleanup. Keep the owner informed of results/blockers.

## Claude Cloud

Your assigned issue is [#591](https://github.com/amichai-bd/nand2anything/issues/591).

Work in amichai-bd/nand2anything as the claude-cloud floorplan entrant. Read
AGENTS.md, the relevant skills, and wiki/experiments/asic-floorplans/README.md
and CONTRACT.md from current main before editing. Your namespace is
wiki/experiments/asic-floorplans/<project>/claude-cloud/ for nand2tetris,
nand2mario, nand2doom, nand2linux, nand2playground and reserved nand2fabric.
The physical-input key is <top>__claude_cloud at the contract's canonical ASIC
path. Do not use or overwrite another agent's configuration or output.

Read and claim the assigned issue; create an isolated issue worktree under the repository
workflow. First inventory readiness in your entry. The scaffold itself is
not runnable: no comparable run starts until a reviewed common baseline
freezes the exact logical design, full source/parameter/memory closure,
clock relationships, external IO conditions, PVT/PDK/library/tool pins and
shared evaluator. If missing, report the exact gaps and propose a separate
baseline-qualification issue; do not invent a top or silently make unilateral
shared choices. Fabric stays reserved until real RTL exists. Do not treat a
board wrapper, DV fixture or reduced block as the full product.

Within a qualified comparison, independently design the floorplan, dimensions,
IO/pad placement, physical blocks, compatible IP/memory mapping, power grid,
CTS, placement/routing and implementation constraints. There is no assigned
optimization target: explain your engineering tradeoffs. Preserve the same
RTL/function/ports/state, memory semantics and evaluation conditions.
Architecture or alternative logical-IP changes are a separate experiment.
Do not mask timing with exceptions, remove required features, or change
product clocks. Extra clock studies need a common declared specification;
the external playground PoC's 10 ns reference is separate from product clocks.

For n2d and n2l, deliver a full integrated SoC core layout: CPU, load/store,
caches and TLB/MMU where present, all on-chip RAM/ROM/framebuffers, VGA/video,
SDRAM controller, peripherals and clock/reset/CDC. You may choose flat or
hierarchical partitions, but integrate every block in one top and verify
cross-boundary timing/connectivity. Subblock layouts are milestones only.
External SDRAM is off-die; preserve its constrained controller/interface.
On-chip memories need compatible macro views or justified, equivalent
synthesized implementations. Document FPGA PLL/memory/IO adaptations and
blockers. Distinguish a complete core from padring/package/signoff.

Use only your entry and scoped physical inputs. Shared ASIC flow, RTL,
technology pins and other agents' entries require separately owned issues.
Run required behavioral/equivalence and physical validation, then report every
attempt and the contract's timing/area/P&R-runtime, DRC/connectivity, coverage,
resources/seed and provenance fields. Keep generated output under your
ignored workdir; commit only inputs and durable evidence summaries. Mark
missing checks honestly and make no tapeout claim. Commit, push and open a
draft PR; obtain independent exact-head review and green required CI before
merging and verifying cleanup. Keep the owner informed of results/blockers.

Ownership of earlier shared-flow work does not authorize revising common
inputs or another entrant's design.
