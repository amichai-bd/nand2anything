# Development and Delivery Best Known Methodology

## Scope

This page owns build-tool shape, configuration boundaries, regression
evidence, CI and generated output. The delivery procedure is the
[agent-flow skill](../../.agents/skills/agent-flow/SKILL.md).

## Tools and configuration

```text
tools/<tool>/                 shared Python source and user entry point
src/<project>/tools/          project-specific helpers and their unit tests
wiki/tools/<tool>/SPEC.md     outcomes, CLI/API contract, design, failures, tests
cfg/                         shared facts and project registry composition
src/<project>/cfg/           declarative project, target, and regression facts
workdir/                      disposable generated output
```

- The issue that creates a tool writes its SPEC; `tools/README.md` only
  indexes entry points.
- Tools take explicit inputs, validate configuration before expensive work,
  print plans, propagate failures and use deterministic paths and exit codes.
- Project names, sources, tops, clocks and regression membership live in
  `cfg/`, not Python conditionals; the builder consumes explicit registry
  paths.
- No wrapper layer until two real consumers share a need.

Prefer one focused compile/test command per block and a bounded end-to-end
smoke per project; caching may not weaken dependency correctness. Quartus
actions stay separate ([FPGA BKM](bkm_fpga.md)). Run
`python3 tools/host/host_check.py check` ([host BKM](bkm_host.md)) on a new
host and whenever a flow fails before reaching the design.

## Regression evidence

Local regression evidence is the author's, recorded at the reviewed head;
the reviewer audits it without rerunning, and missing evidence is a finding.

`python3 tools/build/regress.py` is the entry point; the
[build SPEC](../tools/build/SPEC.md#execution-and-bounded-calibration) and
`cfg/regression.json` own its exclusive levels. Preview with `plan`, then
`python3 tools/build/regress.py run --level level0 [--area <area>]`.

| Option | Behavior |
| --- | --- |
| default | up to four entries at once |
| `--jobs N` (1..4) or `N2A_REGRESS_JOBS` | lower that bound on a shared host |
| `--entry ID` (repeatable) | exactly the named entries; with `--level`/`--area`, each must be in that selection or the command exits with a usage error |

| Change | Levels |
| --- | --- |
| Documentation, configuration, tool-only | `level0` |
| RTL, DV or integration behavior | `level0` plus `level1` for affected areas |
| Issue or owning DV plan requires it | `level2` or longer |

Record the exact command, results summary path and every non-PASS entry with
its diagnosis. n2l full Linux-shell simulation is explicit diagnostic or
calibration work, not routine level0/1; an issue needing guest behavior still
runs it. New performance evidence may skip an identical simulation only
through the versioned [history rule](../perf-history/README.md#the-rule-nand2linux-prs),
which never waives exact-head regression or changes legacy acceptance.

The gate is **no new failures against the base commit**: every non-PASS
entry at the head also fails at the base and is reported with its tracking
issue. Pre-existing failures are never hidden or claimed as passes; a level
need not be fully green to merge.

## Continuous integration

AGENTS.md sets the triggers and the required, admin-enforced status of the
[`ci.yml`](../../.github/workflows/ci.yml) job `ci-gate`
([runners](bkm_host.md#ci-runners)). The job always reports and passes when
every selected item passes, even if only the always-on whitespace check is
selected. Superseded PR runs are cancelled; each push to `main` keeps its run.

**What runs:** only deterministic, offline, seconds-fast work needing no
Verilator, cocotb, Quartus, board or network.

- Every `python:` unittest suite `regress.py` discovers under `src/` and
  `tools/` (`level0`, `level1` or unclassified), minus exclusions, with its
  registry command; zero or skipped tests do not pass.
- Static checks: `git diff --check` over the change; `py_compile`-equivalent
  compilation of changed Python (no bytecode); the
  [RTL style gate](../tools/style/SPEC.md) per affected project; the registry
  check (tracked `cfg` JSON parses, `regress.py` loads `cfg/regression.json`,
  `build.py list` loads the target registries).

[`cfg/ci.json`](../../cfg/ci.json) lists each exclusion with its reason:
needs a local tool (host compiler, Verilator, Textual, LFS objects), fails on
`main` regardless, flaky, or slower than 20 s. The [CI SPEC](../tools/ci/SPEC.md)
owns counts and timings. Markdown links are checked by the non-required
`pages` workflow's strict [site build](../tools/wiki-site/SPEC.md#pages-workflow).

**Selection.** [`tools/ci/ci.py`](../../tools/ci/ci.py) diffs the PR merge
commit against its base parent:

| Change | Selected |
| --- | --- |
| CI itself (`.github/**`, `tools/ci/**`, `cfg/ci.json`), a push to `main`, a dispatch | everything |
| Python file | `py-compile`, plus every suite that imports or loads it by path, directly or transitively, in the static `ast` graph of head and base trees (so deletes and renames keep importers); if none, its area's suites |
| Markdown anywhere, `.agents/**`, `.claude/**` | only suites that name the file; otherwise just the whitespace check |
| `src/common/**` (non-Python) | everything |
| Project RTL (`*.sv`, `*.svh`, `*.vh`, `*.v`) | that project's RTL style check, its area suites and the style checker's tests |
| Project `cfg/**` | the registry check and area suites; Doom also selects Mario |
| Other project files | that area's suites |
| `cfg/regression.json` | the registry check and shared-tool (`infra`) suites |
| Any unmatched path (for example `cfg/targets.json`, `bin/`, `docs/`) | everything |

Any suite whose import closure literally names a changed path (documentation
included) is also selected. Rules in `cfg/ci.json` are ordered, first match
wins; the log gives one reason per selected item.

**Rerun:** `gh run rerun <run-id> --repo amichai-bd/nand2anything`; full run
`gh workflow run ci --repo amichai-bd/nand2anything --ref <branch>`; locally
`python3 tools/ci/ci.py select|run --diff <base> <head> [--all]`.
**Extend:** new `test_*.py` suites join automatically; a new check, exclusion
or path rule goes in `cfg/ci.json` with its reason and a selector test in
`tools/ci/tests/test_ci.py`.

## Output and evidence

Generated content goes below the worktree's `workdir/` at a path naming
project, target and action, and is never committed except the allowances
below. Every published capture is rendered under `workdir/` first, reviewed,
and carries sanitized provenance and its notices. Anything else needs a
change to this table; no allowance grants device access or wider publication.

| Allowance | Exact files | Limits and conditions | Owner page |
| --- | --- | --- | --- |
| Placeholders | `wiki/showcase/nand2{tetris,mario,doom,linux}-placeholder.{png,gif}` (8 files), derived from the four hand-authored SVGs | source, rendering, frame and size rules | [showcase recipe](../showcase/README.md#reproducing-placeholder-formats) |
| Doom memory readback | `wiki/showcase/doom/frame-{005,009,013}.png`, `doom/sampled.gif`; `doom/2026-10-08/frame-{041,081,126}.png`, `doom/2026-10-08/sampled.gif` | two sets of three lossless physical-framebuffer stills plus sampled GIF (Freedoom notice); each set ≤ 256 KiB, both ≤ 384 KiB (currently 324,257 bytes). A finite exception for these eight files, not for further dated galleries | [Doom](../showcase/doom/README.md), [fresh set](../showcase/doom/2026-10-08/README.md) |
| Doom webcam | `wiki/showcase/doom/webcam-vga.png` with `webcam-provenance.json` | owner-authorized 640x360 single frame, unchanged, < 256 KiB | [Doom webcam](../showcase/doom/README.md#webcam-photograph) |
| Linux DE10-Lite webcam and UART replay | `wiki/showcase/nand2linux/linux-vga-camera-004.png` (unchanged 640x360 still, 194,439 bytes), `nand2linux-uart-replay.gif` (640x360, 12 frames, 37,500 ms loop, 106,473 bytes) | DejaVu notice | [Linux](../showcase/nand2linux/README.md) |
| Linux text-memory reconstructions | `wiki/showcase/nand2linux/linux-vga-text.png`, `linux-vga-text-sampled.gif`, `linux-vga-text-provenance.json`, font source/license notices | [capture publication](../tools/n2l-capture/SPEC.md#publication) checks: final-image control, text and font reads, target exit, independent exact-pixel checks, two distinct frames, privacy and redistribution review. Sequential memory-derived digital reconstructions, not photographs or atomic raster captures | [Linux](../showcase/nand2linux/README.md) |
| Linux DE2-115 readouts | `wiki/showcase/nand2linux/de2-115-{boot,donut,shell}.gif` (640x480 renderings of live FRAME readouts by the [readout recorder](../tools/n2l-capture/SPEC.md#live-readout-recording)), `de2-115-uart-boot.gif` (640x480 terminal rendering of a passive console UART capture, captioned UART not VGA); stills `de2-115-webcam-{boot,donut,shell}.jpg` (unchanged 1280x720 DV20 USB, each ≤ 256 KiB); `de2-115-vga-manifest.json` | four GIFs together ≤ 4 MiB; matching board font check, zero lost readouts in the published range, caption states any speed-up or editorial hold | [Linux](../showcase/nand2linux/README.md) |
| Mario board | `wiki/showcase/nand2mario/board/{max-pirate,square-fall,unstoppable-knight,stackdrop,springtrail}.gif`, `webcam-square-fall.jpg` (unchanged 1280x720 DV20 USB), `provenance.json` | together ≤ 256 KiB (currently 91,437 bytes of media); each GIF is four raw 160x144 DE2-115 frame-store snapshots read over UART at editorial 1000 ms, matching its raw records exactly; labelled **BOARD** | [board page](../showcase/nand2mario/board/README.md) |
| Super Mario Land board (private) | `media/sml-board-de2-115.gif`, `media/sml-board-de2-115-webcam.jpg`, `media/sml-board-de2-115-provenance.json` in the private ROM directory | under its notice | [private notice](../../src/nand2mario/sw/roms/private/README.md) |
| Tetris simulation | `wiki/showcase/tetris/frame-{001,002,003}.png`, `tetris/sampled.gif`, `provenance.json` | three lossless 512x256 1-bpp Hack-emulator stills plus sampled GIF; total ≤ 256 KiB; **simulation** media, not VGA readback or a photograph | [Tetris](../showcase/tetris/README.md) |
| Tetris historical webcam | `wiki/showcase/tetris/webcam-vga.jpg` (unmodified 1280x720 DV20 USB still, 63,694 bytes), `webcam-provenance.json` | from the first DE2-115 Tetris run | [Tetris photograph](../showcase/tetris/README.md#historical-webcam-photograph) |
| Tetris ASIC layouts | `wiki/showcase/tetris/asic-hack_chip-ihp-sg13g2.png`, `asic-hack_chip-ihp-sg13g2-corner.png`, `asic-hack_computer_core-{sky130hd,ihp-sg13g2,asap7}.png`, `asic-provenance.json` | deterministic `asic.py render` palette PNGs of post-route GDS, together ≤ 384 KiB; labelled **post-route layout, not fabricated**; provenance names commit, GDS and image SHA-256 | [Tetris ASIC layouts](../showcase/tetris/README.md#asic-layouts) |
| Mario ASIC layouts | `wiki/showcase/nand2mario/asic-n2m_chip-ihp-sg13g2.png`, `asic-n2m_chip-ihp-sg13g2-corner.png`, `asic-n2m_chip_core-{sky130hd,asap7}.png`, `asic-provenance.json` | deterministic `asic.py render` palette PNGs of post-route GDS, together ≤ 384 KiB; labelled **post-route layout, not fabricated**; provenance names commit, GDS and image SHA-256 | [Mario ASIC layouts](../showcase/nand2mario/README.md#asic-layouts) |
| Full-SoC ASIC baseline qualification | `wiki/experiments/asic-floorplans/baseline-qualification.json` | one sanitized record ≤ 96 KiB: published source anchor, ordered source/helper/view hashes, effective settings, compact stage outcomes and external review/CI gates; no raw logs, PDK content, netlists, databases or absolute host paths | [neutral baseline](../experiments/asic-floorplans/BASELINE.md) |
| Showcase panels | `system-hierarchy.svg`, `build-and-tests.svg`, `project-stats.svg` and the raw `regress-level0-summary.json` in each of `wiki/showcase/{tetris,nand2mario,doom,nand2linux}/` | each SVG < 200 KiB, no embedded raster; [showcase tool](../tools/showcase/SPEC.md) `check` keeps it equal to a fresh render; simulation, tooling and synthesis data, never board evidence | showcase tool |
| RTL diagrams | `wiki/src/<project>/rtl-diagram/<project>-rtl-diagram.{html,json}` for `nand2tetris`, `nand2mario`, `nand2doom`, `nand2linux` | reviewed, reproducible, source-hash-bound models and offline viewers naming source, profile and tool, distinguishing opaque vendor instances, unreachable definitions and failed elaborations; not lint, timing or physical proof | [diagram SPEC](../tools/rtl-diagram/SPEC.md) |
| Third-party inputs | each project's `sw/third_party/` | owner-authorized public software with exact manifests and notices; large archives in Git LFS; permits the licensed Freedoom distribution, not commercial Doom assets or generated firmware/build databases. Verbatim upstream notices keep their whitespace and line endings; these paths and the wiki-site vendor row below are the only ones exempt from Git whitespace checks | project manifests |
| Wiki-site vendor | `tools/wiki_site/theme/vendor/` (Mermaid bundle and license) | unmodified pinned upstream, version, integrity and SHA-256 in the [wiki-site SPEC](../tools/wiki-site/SPEC.md#pages); plain Git (the Pages checkout uses `lfs: false`), exempt from Git whitespace checks; each file ≤ 3 MiB | wiki-site SPEC |

Raw dumps, WADs, logs, transcripts, run directories, other images, ASTs,
machine paths and build databases stay ignored.

Local state outside the repository:

- The [run-history database](../tools/build/SPEC.md#local-run-history-storage)
  lives under the main checkout's sibling `sql-db/`, never committed. It keeps
  detailed records 90 days and daily summaries thereafter; worktree cleanup
  must not delete it. Logs, executables and recovery receipts stay
  disposable `workdir/` artifacts, not database blobs.
- Owner-authorized HW inspection snapshots live in the main checkout's
  `workdir/dashboard/hw/`, shared by worktrees, under the
  [dashboard HW storage contract](../tools/dashboard/SPEC.md#persistent-hw-outputs).
  Cleanup preserves them; temporary extraction copies stay disposable.

PR evidence records command, version, seed, result and limitation, never
logs. Cleanup follows
[agent-flow](../../.agents/skills/agent-flow/SKILL.md#7-verify-and-clean-up-after-merge)
and preserves unfinished work and the run-history store.

### Retained evidence budget

A nand2linux PR's IPC, FPGA utilization, slack and board results live in its
committed [performance-history record](../perf-history/README.md#fit-and-board-numbers);
proof text lives in the PR or issue. Copies under the main checkout's
`workdir/evidence/<dir>/` are only an index, capped at **50 KB per PR or
issue** (50 KiB of file content, summed over every directory naming it).

- Keep: one `evidence.json` in the [`n2a-evidence/1` schema](evidence-schema.md)
  (identity, checks with exact commands, seeds and results, links), plus at
  most one small summary file.
- Do not keep: logs of any size, traces, waves, copied run/build/regression
  directories, snapshots, fit reports or databases, run summaries whose
  numbers belong in the record, or any other generated tree.

Before removing worktrees, run `python3 tools/evidence/evidence.py check <dir>`
([evidence tool](../tools/evidence/SPEC.md)): schema, file count and budget of
every directory naming the same PR or issue. An over-budget artifact still
needed for unfinished work is named in the PR or issue with owner, reason and
removal condition, and deleted when that condition is met.
