# Neutral full-SoC baseline

[Issue #593](https://github.com/amichai-bd/nand2anything/issues/593) owns the
common logical boundaries, memory qualification and reference timing inputs
for the [independent entrants](README.md). Status: **candidate, not yet frozen**.
The [comparison contract](CONTRACT.md) remains the acceptance owner. Physical
placement choices belong to each entrant after this baseline is qualified.

## Full function and state

| Project | Boundary and source owner | Preserved product |
| --- | --- | --- |
| nand2doom | `n2d_asic_soc`; [profile](../../../src/nand2doom/cfg/asic_soc.json), [architecture](../../src/nand2doom/platform/HAS.md#padless-asic-core) | RV32IM, full caches/predictor, debug UART/stream loading, double framebuffer/palette, physical PS/2 and live scan keyboard, complete SDRAM controller |
| nand2linux | `n2l_asic_core`; [profile](../../../src/nand2linux/cfg/asic_core.json), [boundary](../../src/nand2linux/platform/ASIC.md) | RV32IMA/Sv32, I/D caches and TLBs, boot ROM/DMA, UART handoff, host window, CLINT/PLIC, PS/2/scan, video, complete SDRAM controller/crossing |

Each profile retains the larger DE2-115 product configuration. External SDRAM
is 64 MiB per system and stays off die. Clock generation/PLL, physical TAP,
pads, DAC and package are external providers with explicit logical interfaces;
reset/CDC logic and the live scan mailbox remain inside. This is a full
padless digital core, not a pad-equipped tapeout implementation.

Doom's portable elaboration has 29 memories totaling 2,628,176 bits, including
its full 256 KiB physical framebuffer copies. Its initial macro-mapped coarse
inventory has 327 actual IHP two-port instances; the small keyboard FIFO and
constant lookup logic remain synthesized. These are readiness observations,
not final timing or physical results. The initial complete mapped result has
323 macros: four unused palette B-writer copies disappear because that port
never writes; both live read copies and full palette capacity remain. Linux's complete storage organizations
are listed in its boundary document, including both 16-entry TLBs and 4 KiB
initialized boot ROM.

## Memory implementation

The [common memory contract](../../src/common/memory/HAS.md#ihp-rising-edge-backend-options)
owns the separately qualified rising-edge IHP backends. Same-clock 1RW/1R1W
use a pending write, collision suppression and registered bypass to preserve
read-first latency and disabled-read hold without sampling inputs early.
True 2RW uses four SDP copies plus full live-value ownership state; reset
cannot discard an accepted pending write. No capacity is shrunk or mocked.

Linux's 64 KiB host window consequently uses 256 macros plus 65,536 owner
bits. Its eight 1024 x 8 pixel replicas retain the original portable
independent-clock RTL and all 65,536 data bits in standard-cell storage.
This deliberate area tradeoff avoids relying on undocumented silicon
storage-integrity behavior during a same-word dual-clock macro overlap.
The direct IHP DC backend is an unqualified candidate and is excluded from
the eligible physical source closure. A colliding pixel read remains
unspecified; later stored data must remain correct.

Linux boot bytes come from the existing validated producer, not a placeholder
ROM. The pinned slang frontend drops `$readmemh` initialization; the neutral
flow must bind and exhaustively check all 32,768 ROM INIT bits before any
optimization. An all-X ROM blocks qualification even if simulation passes.
The subsequent [mapped ROM cut-boundary proof](../../src/nand2linux/platform/ASIC.md#mapped-rom-contents)
must check the exact final netlist, independent image, clock behavior and
negative controls; the pre-optimization INIT check alone does not establish
survival through technology mapping.

## Technology and evidence

[`cfg/asic_soc_baseline.json`](../../../cfg/asic_soc_baseline.json) locks the
IHP 1.20 V, 25 C typical comparison views. Standard cells, technology LEF,
RC/extraction, DRC and supporting platform files are byte-pinned to the
recorded ORFS revision. The two-port SRAM's independent IHP upstream commit,
LEF/Liberty/GDS/CDL/doc hashes and Apache-2.0 license are recorded separately.
No PDK content is vendored. Existing [tool pins](../../../cfg/asic.json) remain
the single toolchain owner; the baseline pins that file's hash.

```sh
python3 -B tools/asic/soc_inputs.py --orfs "$N2A_ASIC_HOME/orfs" \
  --sram "$N2A_IHP_SRAM" > workdir/<run>/views.json
```

The checker rejects modified/missing views, escaping paths, changed tool pins
or a different ORFS commit. It also compares every tracked flow entrypoint,
script, utility and common mapping file to its pinned Git blob, including
executable mode, and rejects added execution files. An unchanged HEAD alone
is insufficient. Its receipt proves input identity only. Slow/fast
corners remain unqualified; in particular, the available fast SRAM is -55 C
while bundled fast standard cells are -40 C. Sky130 full-memory qualification
is pending; ASAP7 remains predictive only. No cross-platform result is implied.

Final qualification requires clean-head behavioral/compatibility tests,
initialized-ROM proof, exact mapped memory/state/clock inventories, all-port
reference timing coverage and the independent review/CI gate. Real synthesis,
floorplan, placement or route failures are retained as failures. Setup/hold
closure, route/DRC/LVS and pad/package/signoff remain separately reported
stages, never inferred from an elaboration or a screenshot.

## Reproducible ORFS integration

`tools/asic/soc_baseline/prepare.py n2d|n2l --output workdir/<tag>/inputs
--sram <pinned-cache> [--boot <validated-producer-output>]` prepares a fresh
input bundle. It checks the technology lock, retains the complete source
closure, emits the Linux ROM binding when needed, derives exact timing
selectors from their source types, and preserves those wire aliases before
optimization. `prepared.json` records generated/helper/source hashes and source
identity; it does not itself qualify a baseline. Existing output directories
are rejected so a later trial cannot overwrite evidence.

An entrant's configuration includes the generated `inputs.mk` and supplies its
own unique `DESIGN_NICKNAME` and physical choices. The neutral synthesis wrapper
sources the pinned original ORFS synthesis script without editing it, then
exports the final mapped graph with only source-location attributes removed.
The strict binder consumes that graph, final Verilog and exact Liberty views;
its receipt records their hashes. Binding failure stops synthesis before
OpenROAD loads the reference SDC. The SDC sources the exact generated pin list
and then the shared reference conditions, not entrant-created exceptions.

Execution re-admits the actual bytes before and after canonicalization and
mapped synthesis, and whenever the reference SDC is loaded. This checks the
complete source/header/profile closure, generated hooks (including the ROM
hook), conservative Python helper closure, current-source boot producer,
technology views, and actual pinned ORFS script bytes. During synthesis it
also rejects different flow/script roots, sources, defines, include paths,
parameters, frontend/options, canonicalization hooks, Liberty input lists,
top, platform, the admitted reference-SDC path, blackboxing or mocked-memory
settings. Synthesis admission rejects an overridden `SDC_FILE`. This does not protect a
separate physical invocation that reuses an existing netlist: that invocation
must independently load and admit the common reference, verify the reused
artifact hashes, and reject retained entrant-added exceptions. Physical SDC loading
rechecks bytes without requiring synthesis-only environment variables that
ORFS legitimately removes after that stage. A changed input fails closed and
requires a new prepared bundle;
the old receipt is never silently updated. This guards ordinary input drift,
not hostile modification of the verifier and its receipt together.

Readiness-only runs using an incomplete SDC are never comparable physical
results. The [common placed-stage producer](../../../tools/asic/soc_baseline/README.md#physical-report-producer)
provides independent reference admission, exact mapped readback/rebinding,
actual ODB coverage and stage observations. Schema 2 requires unchanged signal
graphs; schemas 3 and 4 recompute the separately bounded transform proof and
check candidate-used pinned-LEF geometry. Schema 3 retains ideal clocks/no RC;
schema 4 separately observes propagated clocks and complete native placement PI.
Neither replaces this baseline's logical qualification. See the [physical-stage contract](CONTRACT.md#common-placed-stage-evaluation)
for supported transformations and unqualified later stages. Historical corrected
Doom placed evidence has valid negative timing. Exact current-source
prepared/producer/evaluator composition remains required for each new candidate.


## Recorded qualification evidence

[PR #596](https://github.com/amichai-bd/nand2anything/pull/596) carries the
exact-head review, CI, commands and artifact receipts. These are complementary
pieces of evidence, not a claimed end-to-end run of a later prepared bundle:

- Final local selected CI at `aed678fdd6991305e75ee5af161f937625ac3297`:
  319/319 checks and suites passed, with zero skipped or timed-out items.
  All 104 ASIC helper tests passed, including source/view/flow/elaboration
  drift, reference-SDC override and full timing-report negative cases.
- Both portable and IHP Doom full-top integration passed; the actual ASIC scan
  endpoint and both retained board simulations passed. Linux full-top smoke
  passed with portable and IHP memories, and the IHP boot-DMA SoC campaign
  reached first retirement. Split-DQ, UART handoff, boot/reset and warning
  inventories retain the existing consumer oracles. Quartus is unavailable;
  no Quartus front-end, fit or board-hardware pass is claimed.
- The [qualified Fast record](../../perf-history/n2l/records/2026-10-14-pr0596.json)
  compares clean canonical measured source `6f5c475` with real base `020e1b3`:
  all 11 windows pass, and every raw counter file is identical. Weighted IPC
  is 0.5309062037515201 on both, a 0.0% difference. Later source reuse follows
  the record's version-3 unchanged-measurement-closure rule.
- Doom's final Verilog readback preserves all 27 timing-binding groups
  (244 distinct selected pins), eight synchronizer chains and five checked
  asynchronous-input fanouts. Full reference coverage accounts for 30 input
  and 60 output bits and four clocks; only the two documented forwarded-clock
  data-role exclusions remain.
- The fail-closed evaluator accepts that Doom report's execution and coverage
  but rejects timing: ideal pre-layout max/min WNS is -154.42/-0.37 ns,
  including recovery/removal. It records 69,538 violation report occurrences,
  not distinct physical failures, with none unclassified. Electrical counts
  include 41,805 slew, 1,236 fanout and 145 capacitance occurrences. The worst
  recovery path exposes excessive reset fanout; physical buffering and repair
  remain required, without relaxed exceptions.

The readiness mappings use the same ordered RTL, includes, defines,
parameters, verified ROM INIT, preserve transformations, actual mapping
settings and pinned views as the admitted prepared path. A separate
composition receipt explains the remaining guard/output-location differences;
actual Make and post-Yosys-preamble admission pass, and an overridden SDC path
is rejected. This is not a claim that the readiness netlist was originally
produced through the final admission wrapper. Linux's final mapped inventory
and full reference evaluation remain pending until their receipts are
recorded. Physical images and placed/CTS/routed qualification belong to the
entrants after independent baseline qualification.
