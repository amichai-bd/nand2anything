# Development and Delivery Best Known Methodology

## Scope

This page owns build-tool shape, configuration boundaries, generated output
and delivery principles. The issue-to-merge procedure is the
[agent-flow skill](../../.agents/skills/agent-flow/SKILL.md): issue, isolated
branch and worktree, implement/test loop, draft PR, independent
`REVIEW-VERDICT`, squash merge and verified cleanup. A failed test or review
returns to implementation and reruns at the new commit.

## Tools and configuration

```text
tools/<tool>/                 shared Python source and user entry point
src/<project>/tools/          project-specific helpers and their unit tests
wiki/tools/<tool>/SPEC.md     outcomes, CLI/API contract, design, failures, tests
cfg/                         shared facts and project registry composition
src/<project>/cfg/           declarative project, target, and regression facts
workdir/                      disposable generated output
```

- The SPEC is mandatory in the issue that creates a tool; the
  [wiki BKM](bkm_wiki.md#page-set) owns its page set. `tools/README.md`
  indexes entry points without repeating SPECs.
- Tools are small Python programs with a small composable command surface:
  explicit inputs, configuration validated before expensive work, useful
  plans, propagated failures, deterministic paths and exit codes.
- Project names, source lists, top modules, clocks and regression membership
  live in shared or project `cfg/`, not Python conditionals. The shared
  builder consumes explicit registry paths and duplicates no project facts.
- No wrapper layer until two real consumers share a need.

## Simulation and synthesis actions

Verilator is the sole simulator; Python is the default orchestration and DV
language. Prefer one focused compile/test command per block and a bounded
end-to-end smoke per project. Caching may not weaken dependency correctness
or reproducibility. Quartus synthesis, timing, assembly and programming are
separate actions that never invoke or require Questa. Default timing is
25 MHz ([FPGA BKM](bkm_fpga.md)).

## Host setup

The [host setup BKM](bkm_host.md) owns toolchains and installs. A host is
ready when `python3 tools/host/host_check.py check` prints `READY`; run it on
a new host and whenever a flow fails before reaching the design.

## Regression evidence

The merge gate is the independent verdict, a green
[`ci-gate`](#continuous-integration) on the exact head, and local regression
evidence the author ran and recorded at the reviewed head. `ci-gate` runs
only fast Python suites and static checks and never replaces that evidence.
The reviewer audits code, test selection and evidence without rerunning
tests; missing evidence is a finding for the author.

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

The `ci` workflow ([`.github/workflows/ci.yml`](../../.github/workflows/ci.yml))
runs on every PR to `main`, every push to `main` and every manual dispatch, on
the [self-hosted WSL runners](bkm_host.md#ci-runners). Its single job,
`ci-gate`, is a required check on `main`, enforced for administrators because
all agents share the owner's identity. It always runs and reports, and passes
when every selected item passes (including when only the always-on whitespace
check is selected), so it is never left pending. Superseded PR runs are
cancelled; each push to `main` keeps its run.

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

[`cfg/ci.json`](../../cfg/ci.json) lists checks and each exclusion with its
reason: needs a host compiler, Verilator, Textual, LFS objects or other local
tool; fails on `main` regardless; flaky; or slower than 20 s. A full-tree
whitespace check is excluded while `main` carries blank-line-at-EOF debt.
Markdown links are checked not here but by the `pages` workflow
([`.github/workflows/pages.yml`](../../.github/workflows/pages.yml)), which
builds the [wiki site](../tools/wiki-site/SPEC.md#pages-workflow) with strict
link, anchor and nav checks on PRs touching the wiki, `README.md`, `docs/` or
the site tool, and deploys from `main`; it is not required. The
[CI SPEC](../tools/ci/SPEC.md) owns counts and timings: a full run of 285
suites and 9 checks takes about 2.5 minutes at `--jobs 2` under `nice` on a
light host, about 5 minutes beside parallel simulations.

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

Any suite whose import closure literally names a changed path is also
selected, documentation included (some tests assert on skills and spec
tables). The ordered rules in `cfg/ci.json` are the declared part of this
map; the first match wins. The log and job summary give one reason per
selected item: rule, import chain, path reference or safe default.

**Rerun and reproduce.** Rerun from the PR Checks tab or
`gh run rerun <run-id> --repo amichai-bd/nand2anything`; full run:
`gh workflow run ci --repo amichai-bd/nand2anything --ref <branch>`. Locally:
`python3 tools/ci/ci.py select --diff <base> <head>` (selection only) or
`python3 tools/ci/ci.py run --diff <base> <head> [--all]`.

**Add a suite or check.** A new `test_*.py` under `src/` or `tools/` joins
automatically once `regress.py` discovers it; CI keeps no test list. Add a
slow, flaky or tool-dependent module to `excluded` in `cfg/ci.json` with its
reason. A new static check, exclusion or path rule goes in `cfg/ci.json` with
its reason and a selector test in `tools/ci/tests/test_ci.py`.

## Output and evidence

Generated content goes below the active worktree's `workdir/`, at a path
naming project, target and action. It is disposable and never committed,
except the exact publication allowances below. Render under `workdir/` first
and promote only reviewed files. Any other real capture or generated asset
needs a change to this policy; no allowance grants device access or wider
publication authority.

| Allowance | Exact files | Limits and conditions | Owner page |
| --- | --- | --- | --- |
| Placeholders | `wiki/showcase/nand2{tetris,mario,doom,linux}-placeholder.{png,gif}` (8 files), derived from the four hand-authored SVGs | source, rendering, frame and size rules | [showcase recipe](../showcase/README.md#reproducing-placeholder-formats) |
| Doom memory readback | `wiki/showcase/doom/frame-{005,009,013}.png`, `doom/sampled.gif`; `doom/2026-10-08/frame-{041,081,126}.png`, `doom/2026-10-08/sampled.gif` | two sets of three lossless physical-framebuffer stills plus sampled GIF, with sanitized provenance and the Freedoom notice; each set ≤ 256 KiB, both ≤ 384 KiB (currently 324,257 bytes). A finite exception for these eight files, not for further dated galleries | [Doom](../showcase/doom/README.md), [fresh set](../showcase/doom/2026-10-08/README.md) |
| Doom webcam | `wiki/showcase/doom/webcam-vga.png` with `webcam-provenance.json` | owner-authorized 640x360 single frame, unchanged, < 256 KiB | [Doom webcam](../showcase/doom/README.md#webcam-photograph) |
| Linux DE10-Lite webcam and UART replay | `wiki/showcase/nand2linux/linux-vga-camera-004.png` (unchanged 640x360 still, 194,439 bytes), `nand2linux-uart-replay.gif` (640x360, 12 frames, 37,500 ms loop, 106,473 bytes) | sanitized provenance and DejaVu notice; no further captures, raw logs or local paths | [Linux](../showcase/nand2linux/README.md) |
| Linux text-memory reconstructions | `wiki/showcase/nand2linux/linux-vga-text.png`, `linux-vga-text-sampled.gif`, `linux-vga-text-provenance.json`, font source/license notices | [capture publication](../tools/n2l-capture/SPEC.md#publication) checks: final-image control, text and font reads, target exit, independent exact-pixel checks, two distinct frames, privacy and redistribution review. Sequential memory-derived digital reconstructions, not photographs or atomic raster captures | [Linux](../showcase/nand2linux/README.md) |
| Linux DE2-115 readouts | `wiki/showcase/nand2linux/de2-115-{boot,donut,shell}.gif` (640x480 renderings of live FRAME readouts by the [readout recorder](../tools/n2l-capture/SPEC.md#live-readout-recording)), `de2-115-uart-boot.gif` (640x480 terminal rendering of a passive console UART capture, captioned UART not VGA); stills `de2-115-webcam-{boot,donut,shell}.jpg` (unchanged 1280x720 DV20 USB, each ≤ 256 KiB); `de2-115-vga-manifest.json` | four GIFs together ≤ 4 MiB; matching board font check, zero lost readouts in the published range, caption states any speed-up or editorial hold | [Linux](../showcase/nand2linux/README.md) |
| Mario board | `wiki/showcase/nand2mario/board/{max-pirate,square-fall,unstoppable-knight,stackdrop,springtrail}.gif`, `webcam-square-fall.jpg` (unchanged 1280x720 DV20 USB), `provenance.json` | together ≤ 256 KiB (currently 91,437 bytes of media); each GIF is four raw 160x144 DE2-115 frame-store snapshots read over UART at editorial 1000 ms, matching its raw records exactly; labelled **BOARD** | [board page](../showcase/nand2mario/board/README.md) |
| Super Mario Land board (private) | `media/sml-board-de2-115.gif`, `media/sml-board-de2-115-webcam.jpg`, `media/sml-board-de2-115-provenance.json` in the private ROM directory | under its notice | [private notice](../../src/nand2mario/sw/roms/private/README.md) |
| Tetris simulation | `wiki/showcase/tetris/frame-{001,002,003}.png`, `tetris/sampled.gif`, `provenance.json` | three lossless 512x256 1-bpp Hack-emulator stills plus sampled GIF; total ≤ 256 KiB; **simulation** media, not VGA readback or a photograph | [Tetris](../showcase/tetris/README.md) |
| Tetris historical webcam | `wiki/showcase/tetris/webcam-vga.jpg` (unmodified 1280x720 DV20 USB still, 63,694 bytes), `webcam-provenance.json` | from the first DE2-115 Tetris run | [Tetris photograph](../showcase/tetris/README.md#historical-webcam-photograph) |
| Showcase panels | `system-hierarchy.svg`, `build-and-tests.svg`, `project-stats.svg` and the raw `regress-level0-summary.json` in each of `wiki/showcase/{tetris,nand2mario,doom,nand2linux}/` | each SVG < 200 KiB, no embedded raster; [showcase tool](../tools/showcase/SPEC.md) `check` keeps it equal to a fresh render; simulation, tooling and synthesis data, never board evidence | showcase tool |
| RTL diagrams | `wiki/src/<project>/rtl-diagram/<project>-rtl-diagram.{html,json}` for `nand2tetris`, `nand2mario`, `nand2doom`, `nand2linux` | reviewed, reproducible, source-hash-bound models and offline viewers naming source, profile and tool, distinguishing opaque vendor instances, unreachable definitions and failed elaborations; not lint, timing or physical proof | [diagram SPEC](../tools/rtl-diagram/SPEC.md) |
| Third-party inputs | each project's `sw/third_party/` | owner-authorized public software with exact manifests and notices; large archives in Git LFS; permits the licensed Freedoom distribution, not commercial Doom assets or generated firmware/build databases. Verbatim upstream notices keep their whitespace and line endings and only those paths are exempt from Git whitespace checks | project manifests |

Raw dumps, palettes, proprietary WADs, logs, transcripts, run directories,
other camera images, compiler ASTs, machine paths and build databases always
stay ignored.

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

Durable PR evidence records the exact command, version, seed where relevant,
result and limitation, never logs or build databases. After verified
integration, remove obsolete builds, logs and worktrees under
[agent-flow cleanup](../../.agents/skills/agent-flow/SKILL.md#7-verify-and-clean-up-after-merge),
keeping needed evidence in the PR or issue and preserving unfinished work and
the run-history store.

Credentials, private machine details, proprietary ROMs, commercial assets and
unredistributable tool output never enter source, issues, PRs, prompts or
terminal panes.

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
