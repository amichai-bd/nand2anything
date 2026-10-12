# Development and Delivery Best Known Methodology

## Scope

This page owns repository-wide build-tool shape, configuration boundaries,
generated output, and delivery principles. The executable issue-to-merge
procedure is the [agent-flow skill](../../.agents/skills/agent-flow/SKILL.md);
this page does not duplicate it.

All tracked changes use a GitHub issue, isolated branch and worktree, focused
implementation/test loop, draft pull request, independent crewmate review,
independent `REVIEW-VERDICT` approval, squash merge by the firstmate or the
delegated approving reviewer, and verified
cleanup. Tests or reviews that fail return to implementation and are rerun at
the new commit.

## Tools and configuration

Each developer tool has this shape:

```text
tools/<tool>/                 shared Python source and user entry point
src/<project>/tools/          project-specific helpers and their unit tests
wiki/tools/<tool>/PRD.md      user problem, use cases, requirements, exclusions
wiki/tools/<tool>/SPEC.md     CLI/API contract, design, failure behavior, tests
cfg/                         shared facts and project registry composition
src/<project>/cfg/           declarative project, target, and regression facts
workdir/                      disposable generated output
```

The PRD answers why and what; the SPEC answers how the tool behaves. Both are
mandatory in the issue that first creates a tool. `tools/README.md` indexes
public entry points but does not repeat their specifications.

Tools are small Python programs with a small composable command surface. They
accept explicit inputs, validate configuration before expensive work, print
useful plans, propagate failures, and produce deterministic paths and exit
codes. Project names, source lists, top modules, clocks, and regression
membership belong in the owning shared or project `cfg/`, not hidden in Python
conditionals. The shared builder consumes explicit project registry paths;
it does not duplicate project facts. Avoid wrapper
layers until two real consumers demonstrate a shared need.

## Simulation and synthesis actions

Verilator is the sole simulator and Python is the default orchestration and DV
language. Prefer one focused compile/test command per block and a bounded
end-to-end smoke command per project. Cacheable compilation may be introduced
only without weakening dependency correctness or reproducibility.

Quartus commands are separate synthesis, timing, assembly, or programming
actions. They never silently invoke or require Questa. The default timing
contract is 25 MHz. See the [FPGA BKM](bkm_fpga.md).

## Host setup

The [host setup BKM](bkm_host.md) owns the toolchain inventory and install
procedures for the WSL2 desktop and the native Arch/Omarchy laptop, including
the canonical native Quartus at `~/intelFPGA_lite/25.1/quartus`. A host is
ready when `python3 tools/host/host_check.py check` prints `READY`. Run it on a
new host and whenever a flow fails before it reaches the design.

## Regression evidence

The merge gate is the independent reviewer verdict, the required
[`ci-gate`](#continuous-integration) check on the exact head, and local
regression evidence executed and recorded in the PR by the author at the
reviewed head. `ci-gate` runs only seconds-fast Python suites and static
checks, so it never replaces that local evidence.
The reviewer audits the code, test selection and author evidence, and does not
rerun regression, simulations or other tests. Missing or insufficient evidence
is a review finding for the author to resolve, not a request for reviewer execution.

The shared entry point is `python3 tools/build/regress.py`, whose exclusive
levels are owned by the [build SPEC](../tools/build/SPEC.md#execution-and-bounded-calibration)
and `cfg/regression.json`. Preview with `plan`, then run, for example
`python3 tools/build/regress.py run --level level0 [--area <area>]`. A run admits
up to four entries at once; `--jobs N` (1..4), or the host-wide default
`N2A_REGRESS_JOBS`, lowers that bound on a shared host. `--entry ID`
(repeatable) runs exactly the named entries; given with `--level`/`--area`,
each named entry must lie in that selection or the command exits with a usage
error instead of running the whole campaign. The agent
chooses levels proportionate to the change and its affected consumers: `level0`
for documentation, configuration and tool-only changes; `level0` plus `level1`
for the affected areas when RTL, DV or integration behavior changes; and
`level2` or longer levels when the issue or owning DV plan requires them.
Record the exact command, results summary path and any non-PASS entries with
their diagnosis. n2l full Linux-shell simulation is explicit diagnostic/calibration
work, not part of routine level0/1; an issue requiring actual guest behavior
still runs that behavior. New performance evidence may avoid an identical
simulation only through the versioned [history rule](../perf-history/README.md#the-rule-nand2linux-prs);
this never waives exact-head regression or changes legacy/active acceptance.

The gate is no new failures relative to the base commit: every non-PASS entry
at the head also fails on the base commit and is reported in the PR with its
tracking issue. Such pre-existing failures are never hidden or claimed as a
pass, and a level does not have to be fully green to merge.

## Continuous integration

Every pull request to `main`, every push to `main` and every manual dispatch
runs the `ci` workflow ([`.github/workflows/ci.yml`](../../.github/workflows/ci.yml))
on the self-hosted WSL runners described in the
[host BKM](bkm_host.md#ci-runners). Its single job, `ci-gate`, is a required
status check on `main`, enforced for administrators too because every agent
shares the owner's GitHub identity. The job always runs and always reports.
It passes when every selected item passes, including when only the
always-on whitespace check is selected, so path selection never leaves the
required check pending. Superseded runs of a PR are cancelled; each push to
`main` keeps its own run.

**What runs.** Only deterministic, offline, seconds-fast work that needs no
Verilator, cocotb, Quartus, board or network:

- every `python:` unittest suite that `tools/build/regress.py` discovers
  under `src/` and `tools/`, whether it is `level0`, `level1` or not yet
  classified in `cfg/regression.json`, apart from the listed exclusions. Each
  runs with its registry command and the regression runner's rule that zero
  tests or skipped tests do not pass;
- static checks: `git diff --check` over the change, `py_compile`-equivalent
  compilation of changed Python files (no bytecode written), the
  [RTL style gate](../tools/style/SPEC.md) per affected project, and the
  registry check (tracked `cfg` JSON parses, `regress.py` loads
  `cfg/regression.json`, `build.py list` loads the target registries).

The [CI configuration](../../cfg/ci.json) lists the checks, and each excluded
suite or check with its reason. Suites are excluded when they need a host
compiler, Verilator, Textual, Git LFS objects or other local tools; when they
fail on `main` regardless of CI; when they are flaky; or when they take more
than 20 s. Markdown links are not checked in `ci-gate`; the separate
`pages` workflow ([`.github/workflows/pages.yml`](../../.github/workflows/pages.yml))
builds the [wiki site](../tools/wiki-site/SPEC.md#pages-workflow) with a strict
link, anchor and nav check on every PR that touches the wiki, `README.md`,
`docs/` or the site tool, and deploys the site to GitHub Pages from `main`.
It is not a required check. A full-tree
whitespace check is excluded because `main` still carries blank-line-at-EOF
debt. The [CI SPEC](../tools/ci/SPEC.md) owns the counts and measured
timings. A full run of 285 suites and 9 checks takes about 2.5 minutes at
`--jobs 2` under `nice` on a lightly loaded host, and about 5 minutes while
parallel simulations load it. Most PRs select a small fraction of that.

**Selection.** For a PR, [`tools/ci/ci.py`](../../tools/ci/ci.py) diffs the
merge commit against its base parent and selects the following:

| Change | Selected |
| --- | --- |
| CI itself (`.github/**`, `tools/ci/**`, `cfg/ci.json`), a push to `main`, a dispatch | everything |
| Python file | `py-compile`, plus every suite that imports or loads it by path, directly or transitively, in the static `ast` graph of the head and base trees (so deletes and renames keep their importers); if none does, its area's suites |
| Markdown anywhere, `.agents/**`, `.claude/**` | only suites that name the file (below); otherwise just the whitespace check |
| `src/common/**` (non-Python) | everything |
| Project RTL (`*.sv`, `*.svh`, `*.vh`, `*.v`) | that project's RTL style check, its area suites and the style checker's tests |
| Project `cfg/**` | the registry check and the area suites; Doom also selects Mario |
| Other project files | that area's suites |
| `cfg/regression.json` | the registry check and the shared-tool (`infra`) suites |
| Any path no rule matches (for example `cfg/targets.json`, `bin/`, `docs/`) | everything |

In addition, any suite whose import closure contains a changed path
literally is selected, documentation included: some tests assert on skills
and MAS tables. The
ordered rules in `cfg/ci.json` are the declared part of this map; the first
matching rule wins. The gate log and the job summary print one reason for
every selected item: the rule, the import chain, the path reference or the
safe default that selected it.

**Rerun and inspect.** Rerun a run from the PR's Checks tab or with
`gh run rerun <run-id> --repo amichai-bd/nand2anything`; start a full run with
`gh workflow run ci --repo amichai-bd/nand2anything --ref <branch>`.
Reproduce locally with
`python3 tools/ci/ci.py select --diff <base> <head>` (selection only) or
`python3 tools/ci/ci.py run --diff <base> <head> [--all]`.

**Add a suite or check.** A new `test_*.py` unittest module under `src/` or
`tools/` joins CI automatically once `regress.py` discovers it. CI keeps no
separate test list. If the module is slow, flaky or needs a tool, add it to
`excluded` in `cfg/ci.json` with the reason. A new static check, exclusion or path rule goes into `cfg/ci.json`, with
its reason and a selector test in `tools/ci/tests/test_ci.py`. Exclude
anything slow, flaky or tool-dependent, and record why.

## Output and evidence

Generated content goes below the active worktree's `workdir/`, using a path
that identifies project, target, and action. Generated output is disposable and
not committed except for these narrowly scoped documentation assets:
the eight reviewed `wiki/showcase/nand2{tetris,mario,doom,linux}-placeholder.{png,gif}`
derivatives of the four hand-authored SVG placeholders may be checked in.

Owner-approved run metadata is a separate local-state exception:
the [run-history database](../tools/build/SPEC.md#local-run-history-storage)
lives outside the repository and disposable workdirs, under the main checkout's
sibling `sql-db/`. It is never committed. Retain detailed records for 90 days
and daily summaries thereafter; worktree cleanup must not delete that store.
Raw logs, executables and recovery receipts remain disposable `workdir/`
artifacts, not database blobs or new publication exceptions.
The [showcase recipe](../showcase/README.md#reproducing-placeholder-formats)
owns their source, rendering, frame and size constraints. Render under
`workdir/` first and promote only those reviewed files.

The Doom showcase permits exactly two memory-readback sets:
`wiki/showcase/doom/frame-{005,009,013}.png` and
`wiki/showcase/doom/sampled.gif`, plus
`wiki/showcase/doom/2026-10-08/frame-{041,081,126}.png` and
`wiki/showcase/doom/2026-10-08/sampled.gif`. Each set contains three lossless
physical-framebuffer stills and their sampled animation, with sanitized
provenance and the Freedoom redistribution notice. Each set must remain at or
below 256 KiB; their combined memory-readback media must remain at or below
384 KiB (currently 324,257 bytes). Retaining both sets preserves reviewed
historical README references and captions while attributing the fresh samples
to their actual source revision. This is a finite exception for these eight
files, not permission for additional dated galleries or generated assets.
The [Doom capture entry](../showcase/doom/README.md) owns decoding, ordering,
durations and hashes, including the [fresh set](../showcase/doom/2026-10-08/README.md).
It also permits exactly `wiki/showcase/doom/webcam-vga.png`, the
owner-authorized 640x360, single-frame photograph, unchanged and below
256 KiB, with `webcam-provenance.json` and the separate qualitative caption in
the [Doom webcam entry](../showcase/doom/README.md#webcam-photograph).
Raw framebuffer/palette dumps, proprietary WADs, logs, other camera images and build databases
remain ignored output. Other real captures or generated assets require an
explicit change to this policy; none of these exceptions grants
device access or publication authority for additional material.

Owner-authorized public software inputs may be committed under each project's
`sw/third_party/`, with exact manifests and required notices. Large original
source/data archives use this project's Git LFS, not an external private
checkout. This exception permits the licensed Freedoom distribution, not
commercial Doom assets or generated firmware/build databases.
Verbatim upstream notices retain their original whitespace and line endings;
only those notice paths are exempt from Git whitespace diagnostics. Project
source, specifications and manifest files retain normal whitespace checks.

The Linux showcase permits exactly `wiki/showcase/nand2linux/linux-vga-camera-004.png`
(unchanged 640x360 webcam still,194439 bytes) and
`wiki/showcase/nand2linux/nand2linux-uart-replay.gif` (640x360,12 frames,
37500ms loop,106473 bytes), with sanitized provenance and the applicable DejaVu
notice. The [Linux showcase](../showcase/nand2linux/README.md) distinguishes the
physical photograph, time-compressed UART rendering and the digital
text-memory reconstructions below. This exception permits no additional captures, raw logs or local machine paths in tracked publication.

It additionally permits exactly
`wiki/showcase/nand2linux/linux-vga-text.png` and
`wiki/showcase/nand2linux/linux-vga-text-sampled.gif`, with sanitized
`linux-vga-text-provenance.json` and the applicable font source/license notices.
The [capture specification](../tools/n2l-capture/SPEC.md#publication) requires
actual final-image control, text and font reads, successful target exit,
independent exact-pixel checks, two distinct sampled frames, and privacy and
redistribution review before promotion. These images are sequential
memory-derived digital reconstructions, not photographs or atomic raster
captures. Raw captures and build/run logs remain ignored. The webcam and
UART-replay records retain their original evidence attribution.

For the DE2-115 it additionally permits exactly
`wiki/showcase/nand2linux/de2-115-boot.gif`,
`wiki/showcase/nand2linux/de2-115-donut.gif` and
`wiki/showcase/nand2linux/de2-115-shell.gif`. These are 640x480 renderings of
live FRAME readouts made by the
[readout recorder](../tools/n2l-capture/SPEC.md#live-readout-recording). It
also permits `wiki/showcase/nand2linux/de2-115-uart-boot.gif`, the recorder's
640x480 terminal rendering of a passive board console UART capture, which its
caption labels as a UART capture, not VGA. The four together must stay at or
below 4 MiB. It also permits the unchanged
1280x720 DV20 USB stills `de2-115-webcam-boot.jpg`,
`de2-115-webcam-donut.jpg` and `de2-115-webcam-shell.jpg`, each at or below 256 KiB, which compare the monitor
with a recorded readout, and the sanitized `de2-115-vga-manifest.json`.
Publication requires a matching board font check, zero lost readouts in
the published range, and a caption that states any speed-up or editorial hold. Frame logs,
console transcripts and run directories remain ignored.

The Mario board showcase permits exactly
`wiki/showcase/nand2mario/board/{max-pirate,square-fall,unstoppable-knight,stackdrop,springtrail}.gif`,
the unchanged 1280x720 DV20 USB still `webcam-square-fall.jpg` and the
sanitized `provenance.json` in that directory, together at or below 256 KiB
(currently 91,437 bytes of media). Each GIF holds four raw 160x144 DE2-115
frame-store snapshots read over the UART, at editorial 1000 ms spacing, and
must match its raw records exactly. The [board page](../showcase/nand2mario/board/README.md)
labels them **BOARD**, separately from the Verilator simulation media. The
private Super Mario Land directory additionally holds exactly
`media/sml-board-de2-115.gif`, `media/sml-board-de2-115-webcam.jpg` and
`media/sml-board-de2-115-provenance.json` under its
[private notice](../../src/nand2mario/sw/roms/private/README.md). Raw records,
logs and other webcam stills remain ignored.

The Tetris showcase permits exactly `wiki/showcase/tetris/frame-{001,002,003}.png`
and `wiki/showcase/tetris/sampled.gif`: three lossless Hack-emulator screen stills
(512x256, 1 bpp) and their sampled animation, accompanied by sanitized
`provenance.json`. The [Tetris capture entry](../showcase/tetris/README.md)
owns decoding, ordering, durations, hashes and the total size limit of 256 KiB.
These images are **simulation** media from the software emulator screen memory,
not physical VGA readback or a webcam photograph. Raw emulator build trees,
ROMs, logs and other captures remain ignored. It separately permits exactly
`wiki/showcase/tetris/webcam-vga.jpg`, an unmodified 1280x720 DV20 USB still
retained from the first DE2-115 Tetris board run (63694 bytes), with sanitized
`webcam-provenance.json`. The [physical entry](../showcase/tetris/README.md#historical-webcam-photograph)
distinguishes that historical photograph from simulation and current software.
No other raw captures or vendor output are allowed.

Each product project's showcase directory (`wiki/showcase/{tetris,nand2mario,doom,nand2linux}/`)
additionally permits exactly the generated panels `system-hierarchy.svg`,
`build-and-tests.svg` and `project-stats.svg` and the raw level0
`regress-level0-summary.json` they replay. Each SVG stays below 200 KiB with
no embedded raster, and the [showcase tool](../tools/showcase/SPEC.md) `check`
keeps it equal to a fresh render of its named inputs. They are
simulation, tooling and synthesis data, never board evidence.

Durable evidence in a PR records the exact command, version,
seed where relevant, pass/fail result, and concise limitation; it does not
commit logs or build databases.
After verified integration, remove obsolete generated builds/logs and completed
worktrees under [agent-flow cleanup](../../.agents/skills/agent-flow/SKILL.md#7-verify-and-clean-up-after-merge).
Keep needed evidence outside removed worktrees, in the PR or issue, and
preserve unfinished work and the run-history store.

### Retained evidence budget

Numbers come first. A nand2linux PR's IPC, FPGA utilization, slack and board
results live in its committed
[performance-history record](../perf-history/README.md#fit-and-board-numbers);
the proof text lives in the PR or issue. Local copies under the main
checkout's `workdir/evidence/<dir>/` are only an index, capped at **50 KB per
PR or issue** in total (50 KiB of file content, summed over every directory
naming that PR or issue).

- Keep: one `evidence.json` in the [`n2a-evidence/1` schema](evidence-schema.md)
  (identity, checks with exact commands, seeds and results, links), plus at
  most one small summary file.
- Do not keep: logs of any size; traces and waves; copied run, build or
  regression directories; snapshots; fit reports or databases; run summaries
  whose numbers belong in the record; or any other generated tree.

Before removing worktrees, run `python3 tools/evidence/evidence.py check <dir>`;
it checks the schema, the file count and the budget of every directory naming
the same PR or issue ([evidence tool](../tools/evidence/SPEC.md)).

An artifact that exceeds the budget and is still needed for unfinished work
is named in the PR or issue with its owner, reason and removal condition, and
deleted when that condition is met.

The owner-requested interactive RTL documentation is permitted at exactly
`wiki/src/<project>/rtl-diagram/<project>-rtl-diagram.{html,json}`, for
`nand2tetris`, `nand2mario`, `nand2doom`, and `nand2linux`. Generate under
`workdir/` first; publish only reviewed, reproducible, source-hash-bound
models and their offline viewers. The [diagram specification](../tools/rtl-diagram/SPEC.md)
owns profiles, metrics and freshness checks. Publication must identify its
actual source/profile/tool and distinguish opaque vendor instances, unreachable
definitions and failed elaborations; it is not lint, timing or physical proof.
Raw compiler ASTs, logs, machine paths and build databases remain ignored.

Credentials, private machine details, proprietary ROMs, commercial assets, and
unredistributable tool output must not enter source, issues, PRs, prompts, or
terminal panes.

Owner-authorized HW inspection snapshots are retained in the main checkout's
`workdir/dashboard/hw/`, shared by linked worktrees. The
[dashboard HW storage contract](../tools/dashboard/SPEC.md#persistent-hw-outputs)
owns normalized reports, extraction provenance, exports and persistence. Issue
worktree cleanup must preserve these user snapshots; temporary extraction copies
remain disposable after evidence retention.
