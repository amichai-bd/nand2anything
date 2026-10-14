# Same-RTL physical-design comparison contract

## Readiness and ownership

All entries start **blocked: common baseline not qualified**. The
[source manifest](source-manifest.json) is a frozen availability inventory at
its stated commit, not an elaborated dependency closure or approved ASIC top.
The [project pages](README.md) identify candidates and gaps. New entry work
uses a separately claimed issue under the [agent flow](../../../.agents/skills/agent-flow/SKILL.md)
with a different author and reviewer. Do not take over another agent's issue
or edit its files. Shared baseline changes need their own reviewed issue;
never silently change the baseline in an entry PR.

Before comparable runs, the baseline issue must publish and qualify:

1. The common comparison ID, exact source commit and full elaborated RTL,
   include/header, parameter, define, initialization/ROM and memory-backend
   closure, with hashes and licenses. Select the same top and whole logical
   boundary for all entrants. Block-only and full-system entries are different
   comparisons. No FPGA board top, vendor primitive or simulation fixture is
   automatically an ASIC implementation.
2. The same logical ports, function, architectural state, memory capacities,
   latency, byte enables, read-during-write behavior, reset semantics, CDC
   synchronizer intent and clock relationships. Keep all required IP and
   registers; no tie-offs or black boxes that remove required behavior.
3. A common evaluator and reference constraints: every clock/generated clock,
   uncertainty, latency, relationship and reset check; input/output min/max
   budgets and transition/load; operating modes and path groups; expected
   asynchronous boundaries. Publish units, including ns/ps conversion. Any
   valid CDC/reset exception must be narrowly justified and common to every
   entry. Agent-added false paths, multicycles or disabled timing arcs cannot
   hide failing paths. Report every unconstrained endpoint.
4. A platform-specific technology lock: PDK release/commit and all LEF,
   Liberty, RC/extraction, technology, macro/IO and DRC deck hashes; process,
   voltage, temperature, corners and analysis modes. Use one class per
   technology; do not mix ASAP7 predictive estimates with fabricable-PDK
   claims. [cfg/asic.json](../../../cfg/asic.json) owns the tool pins; its
   frozen blob is in the manifest. Record installed tool/build identities,
   ORFS and plugin commits, and the evaluator revision. No moving tags.
5. A passing baseline elaboration/synthesis and behavioral/equivalence check,
   verified memory mapping, observable-state/port inventory, timing coverage,
   and an evaluator dry run. Missing views or equivalence evidence means
   blocked, not an invented success. Freeze this record before comparing.

The [neutral baseline](BASELINE.md) and [common evaluator](../../../tools/asic/soc_baseline/README.md)
provide bounded admission and timing checks. Their existence does not qualify
the baseline or an entry. Read the existing [flow interface](../../tools/asic/SPEC.md)
before adding configurations; its summary alone does not cover the evidence
required below.

## Full n2d and n2l SoC boundary

For nand2doom and nand2linux, the required outcome is one **full integrated
SoC core floorplan**, including every function in the frozen product
inventory: CPU, load/store subsystem, caches and TLB/MMU where implemented,
all on-chip RAM/ROM/framebuffers, VGA/video, SDRAM controller, peripherals,
and clock/reset/CDC logic. CPU-only or separate block layouts are milestones,
not completed entries. Do not omit memories or replace the system with a
smaller benchmark.

Choose a flat floorplan or multiple physical partitions (for example CPU,
load/store/memory, video and SDRAM control) freely. Hierarchical partitions
must be placed and connected in one integrated top, with cross-partition
setup/hold, clock/reset and connectivity checks. Sum-of-block area/timing is
not an integrated result. On-chip memories need compatible physical/timing
macro views and semantic equivalence, or an explicitly justified and
verified synthesized implementation preserving capacity and behavior.
External SDRAM stays outside the die with its controller and fully constrained
interface inside the boundary; do not pretend the external device is on-chip
RAM. Inventory and document required ASIC adaptations for FPGA PLL, memory
and IO primitives instead of silently removing them.

A complete SoC core layout is distinct from a pad-equipped die, package and
foundry signoff. Report missing padring/package/signoff separately; these
placeholders require no tapeout implementation or claim.

## Clocks and freedom of design

Product baseline clocks stay at their specified values: normally 25 MHz /
40 ns, with all additional domains and ratios preserved (notably Linux's
100 MHz SDRAM domain). See the [clock owner](../../project/architecture.md#clocks-and-board-profiles).
The separately authored [playground PoC](https://github.com/amichai-bd/nand2anything/blob/87a91c2a87fd9ba68f8d70a2aef11c63fb03dac4/src/nand2playground/tools/asic_poc/README.md)
is a 10 ns study-clock reference. That result neither changes product clocks
nor qualifies this comparison's IO/CDC/hold conditions. Do not silently
rewrite its baseline. Further period sweeps remain proposals until their
common specification fixes the periods, clock relationships and whether IO
budgets stay absolute or scale; every entrant uses the same evaluator at
those points. Record failed points as well as successful ones. No frequency
chasing or required optimization target is introduced here.

Entrants independently choose die/core dimensions and aspect ratio,
utilization, hierarchy and physical partitioning, macro arrangement,
placement/routing strategy, pin/pad location, power grid, cell sizing,
buffering, CTS, seeds and implementation constraints. Explain choices and
tradeoffs without a prescribed solution. Pin placement is free; logical IO
behavior, electrical loads and external timing budgets are fixed. Internal
optimization constraints may be tighter but final evaluation always uses the
common reference conditions. Compare pad-equipped full chips separately
from padless blocks.

Technology mapping may select compatible cells and physical memory/IP
implementations from the frozen eligible views. Every choice must preserve
semantics and pass the same equivalence and interface checks. Do not replace
memories with reduced arrays, ignore initialization, change capacity or
latency, remove required state, or substitute a functionally different IP.
Architecture, RTL, alternative logical IP, feature, cache-size or pipelining
changes belong to a separately labeled architecture/IP experiment with its
own contract; they cannot win a same-RTL floorplan comparison. Legitimate
synthesis transformations require equivalence evidence, not hand-edited
source simplification.

## Paths and isolation

Agent-owned design rationale, plan and evidence summaries live at:
`wiki/experiments/asic-floorplans/<project>/<agent>/README.md`.

Future physical inputs follow the existing layout without new runner flags:
`src/<project>/asic/openroad/<platform>/<top>__<agent_key>/`.
Only `.mk`, `.sdc` and `.tcl` inputs belong there; the shared design include
is `src/<project>/asic/openroad/<top>__<agent_key>.mk`. Keep the frozen logical
`DESIGN_NAME`; use a unique nickname. Link the baseline source list rather
than independently redefining its logical contents.

| Agent directory | agent_key in physical design names |
| --- | --- |
| dots-firstmate | dots_firstmate |
| grok-bot | grok_bot |
| claude-cloud | claude_cloud |

Example reserved Grok n2d variant: `n2d_system__grok_bot` under each selected
platform, not a shared `n2d_system/config.mk`. These inputs do not exist yet.
The current CLI accepts an explicit `<project>/<design>` configuration name;
it does not discover these wiki directories or understand the manifest.
Qualify any new variant through a separate issue before declaring it runnable.

Run in a dedicated issue worktree. Existing flow output for that variant is
`workdir/asic/<project>/<top>__<agent_key>/<platform>/<tag>/`; other entry
scratch output uses `workdir/asic-competition/<project>/<agent>/<run-id>/`.
Both are ignored. Archive evidence before rerunning a tag because the current
runner recreates its work directory. Never share writable run directories,
edit another entrant, commit PDKs/netlists/GDS/databases/logs, or change shared
flow code as part of an entry without a separately owned issue.

## Common placed-stage evaluation

[Issue #601](https://github.com/amichai-bd/nand2anything/issues/601) supports
`placed_ideal_clocks_no_parasitics` and the separately selected
`placed_propagated_clocks_placement_rc` in the common 15-section evaluator. The
producer independently admits the prepared source/helper/view closure, exact
mapped artifact, binding contract, ODB, tools and finite scripts. Fresh no-opt
mapped readback must preserve exact JSON bit identity and reproduce the complete
strict binding result and Tcl. Both fresh reference and ODB processes start
without retained exceptions and load the sole common SDC. Their expanded SDC
and actual port/pin roles must agree.

Schema 2 requires byte-identical signal exports and used-master signatures.
Schema 3 instead recomputes a bounded preservation proof from that verified
original graph and a fresh no-opt readback of the actual ODB export. It allows
identity buffers/ties, same-instance function-equivalent combinational resizing
or pin swaps, and dead combinational removal. Exact ports, state/macro instances
and masters, clock/reset connectivity, protected witnesses and bindings remain
mandatory. Unsupported transformations fail closed. Candidate-used master pin
and geometry signatures must match a fresh process using pinned LEFs. No caller
endpoint map, claimed PASS, or schema relabelling substitutes for these proofs.

Actual ODB/STA observations must show placed standard cells, fixed macros,
placed signal IO and no ordinary or special signal routing. The default ideal
stage requires ideal clocks and absent parasitics. PG special wires are allowed;
they do not prove full-grid connectivity. Missing/contradictory evidence blocks. Valid negative timing fails;
report occurrences are not unique physical violations. Synthesis reports keep
their separate synthesis-only label.

Schema 4 uses the same bounded graph proof and independently pinned LEFs. Its
fresh physical process loads the unchanged common SDC, records complete native
PI-driver inventories before and after propagation/full placement estimation,
and requires all admitted clocks propagated. Every connected signal net has
one exact STA-to-ODB driver and all four finite nonnegative rise/fall/min/max PI
triples. The before inventory has no retained PI; identities match after and
the driver count agrees with the unchanged physical-facts observer. ODB
extracted-RC storage remains empty. The native extracted-annotation counter is
not evidence of placement PI coverage. Common SDC snapshots are byte-identical;
only exactly one native propagation command per admitted clock may differ in
the final physical SDC. Schema/stage/lock cross-labels fail closed.

Schema 4 observes propagated clocks and placement RC; it does not establish
CTS topology. Global-route estimates, extracted RC and routing remain
unsupported. Do not relabel an estimated-RC repair result as absent-RC.
Baseline qualification, full-grid PG connectivity, deck DRC, LVS, IR/EM,
pads/package and signoff remain
separate gates. Every product candidate requires its exact prepared/producer/
evaluator closure; tiny protocol fixtures alone cannot establish it. Invocation
and test ownership are in the linked helper README.

## Required result record

Each entry README links its issue/PR, frozen baseline and reviewed input
commit. Record all attempts, failures and limitations, not just the best run:

| Evidence | Required fields |
| --- | --- |
| Provenance | Baseline/source/constraint/view hashes, top, parameters/defines, exact commands, tool/evaluator versions, platform and every PVT/RC mode |
| Correctness | Elaboration/synthesis and equivalence results; required IP/state/port and memory-semantic checks; black-box inventory |
| Completion | Requested and completed stage; exit/failure/timeout reason; timestamps; final route/finish artifact hashes and available evidence links |
| Timing | Setup and hold worst slack, WNS/TNS and violating endpoints per clock/path group/corner; unconstrained paths; exceptions; clock/IO coverage; extraction stage; transition/capacitance/fanout violations |
| Area | Standard-cell area, macro area, core and die area in um², pad/IO contribution and utilization denominator; never substitute synthesis cell area for die area |
| Physical checks | Route DRC and separate deck DRC counts by rule; connectivity/opens/shorts and LVS or equivalent check status; explicitly mark unrun checks |
| Runtime/resources | Synthesis, floorplan, place, CTS, route, finish and total elapsed seconds; P&R-only boundary; peak RAM; CPU model/allocated cores/threads, available RAM, host load, seed, timeout, cache/warm-start conditions |
| Tradeoffs | Design choices, all trial points/seeds, comparable-condition exceptions and limitations; no composite score or target inferred |

Measure P&R from floorplan start through detailed-route completion, including
place and CTS; report extraction/finish separately and total end-to-end time.
Runtime comparisons need equivalent hardware/resource/caching conditions or
an explicit non-comparable label. Missing metrics are null/unmeasured, not
zero. A routed result is not timing closure; setup alone is not hold closure;
DRC alone is not connectivity/equivalence; none is tapeout signoff. These
experiments make no fabrication, foundry signoff or silicon-performance claim.
