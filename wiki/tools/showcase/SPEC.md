# Showcase Panels Specification

The [PRD](PRD.md) owns the outcomes. This page owns the command line,
configuration, counting rules and freshness design.

## Ownership and files

| Path | Role |
| --- | --- |
| [`tools/showcase/showcase.py`](../../../tools/showcase/showcase.py) | Entry point: `render`, `check`, `inputs`; the explicit list of project configs. |
| [`tools/showcase/hierarchy.py`](../../../tools/showcase/hierarchy.py) | Hierarchy SVG from an [RTL diagram](../rtl-diagram/SPEC.md) JSON profile. |
| [`tools/showcase/replay.py`](../../../tools/showcase/replay.py) | Animated replay SVG of one `regress.py run` summary. |
| [`tools/showcase/stats.py`](../../../tools/showcase/stats.py) | Counting and the stats SVG. |
| [`tools/showcase/tests/test_showcase.py`](../../../tools/showcase/tests/test_showcase.py) | Unit tests on synthetic diagrams, summaries and a temporary git repository, plus the repository freshness check and a stale-SVG mutation. |
| `src/<project>/cfg/showcase.json` | Project facts, one per product project. |

## Command-line contract

```text
python3 -B tools/showcase/showcase.py render [--project P ...] [--refresh-counts]
                                             [--counts-root CHECKOUT] [--allow-dirty]
python3 -B tools/showcase/showcase.py check  [--project P ...]
python3 -B tools/showcase/showcase.py inputs [--project P ...]
```

`render` writes `system-hierarchy.svg`, `build-and-tests.svg` and
`project-stats.svg` into each selected project's `output_dir`. Without
`--refresh-counts` it reuses the code-and-tests snapshot embedded in the
committed stats SVG and re-renders everything else. With it, the snapshot is
recounted at the HEAD commit of `--counts-root` (default: this checkout),
which must have no uncommitted changes under `src/` or `cfg/` unless
`--allow-dirty` stamps the revision `-dirty`. Count at a `main` commit, for
example a detached worktree of `origin/main`, so the stamp survives a squash
merge.

`check` renders every panel in memory and compares bytes with the committed
file. It prints `PASS|FAIL <path>` and a final `PASS|FAIL`, and exits 1 on any
stale panel, a panel over 200 KiB, an embedded raster or data URI, or a fit
value missing from its named source. `inputs` lists every file the panels
are rendered from. Usage and configuration errors exit 2.

## Configuration

Each `src/<project>/cfg/showcase.json` holds exactly:

| Key | Meaning |
| --- | --- |
| `schema_version` | `1`. |
| `project`, `area` | Project directory name and its `regress.py` area. |
| `accent` | Panel accent colour. |
| `output_dir` | Showcase directory holding the three SVGs and `regress-level0-summary.json`. |
| `hierarchy` | `diagram` JSON path, `profile`, `expand` (instance names replaced by their children) and `lanes`. |
| `replay` | `revision`, `host` and `jobs` of the recorded level0 run. |
| `fits` | Recorded fits; empty renders "no recorded fit". |

A lane has a `title`, a `color` and either `sources` (globs on the module
source path) or `top_level: true` (any box whose parent is the profile top).
The first matching lane wins; an unmatched box is an error, so a new top-level
block cannot silently disappear.

A `markdown` fit names `source`, `section` (a heading), `board`, `device`,
optional `revision`, `recorded` (the PR and date that recorded it) and the
strings `le`, `m9k`, `setup_slack_ns` and optional `registers` (absent shows
"registers not recorded"); each must appear in that section. The device
capacity strings `le_total` and `m9k_total` must appear in `totals_section` of
`totals_source` (both default to the fit's own), so a study that records only
used resources can cite the project's own fitted-results capacity. `device`
must appear in the source or totals file, and `revision` in the source.
Matching is whole-token: a value never matches inside a longer number, so
`51` does not match `51,509`, `151` or `51.2`.

An `n2l-perf-record` fit reads `le`, `regs`, `m9k`, `measured` and the minimum
of `slack_ns` from the record's `quartus` section. Its device totals come from
the fitter-report utilization of the latest row fitted on the same `device` in
`totals_source`, the nand2linux
[performance history](../../src/nand2linux/perf-history.json).

A fit that fails verification fails `render` and `check` with a message
naming the project config and fit index to edit.

## Panels

The hierarchy panel draws the children of the profile top as boxes in lanes,
replacing each `expand` instance by its children. A box lists its direct
children; identical `(name, module)` siblings collapse to one `×N` line. LOC
is the subtree sum of the diagram's definition-span metric. Long names are
truncated with an ellipsis, never overlapped.

The replay panel lists every outcome of the committed summary in ascending
recorded duration, on a compressed 8-second timeline: PASS green, FAIL red,
any other result amber, with the final tally, wall time and exit code. Motion
is disabled under `prefers-reduced-motion`.

The stats panel has four sections: Code, Tests, Hardware size and FPGA fit.
Each names its source.

### Counting rules

Code and tests are a snapshot counted at a stated commit:

- Files are the git-tracked files under `src/<project>/` (`git ls-files`), so
  `workdir/`, `worktrees/` and untracked output never count. Any path with a
  `third_party` component is vendored and excluded.
- Code files have one of the suffixes `.sv .svh .v .vh .py .c .h .S .s .asm
  .inc .jack .vm .ld .tcl .sdc .qsf .mk .sh .dts` or are named `Makefile`.
  Data, images, JSON, Markdown and hex images are not code.
- LOC counts non-blank lines.
- The category is the third path component: `rtl`, `dv`, `sw`, `tools`;
  anything else (`fpga`, `cfg`, `asic`, top-level files) is "Other".
- Common usage is the `src/common/` code files named in the `sources` of any
  profile of the project's RTL diagram JSON, counted by the same rules and
  shown separately from the project total.
- Tests per level are the non-physical entries of the project's area at
  `level0`, `level1`, `level2` and `levellong`, as `regress.py` loads them from
  `cfg/regression.json`.
- Python test functions are functions named `test*` in files named
  `test_*.py`, plus functions decorated with `cocotb.test`, in tracked `.py`
  files under `src/<project>/`.

Hardware size (instances, modules, depth, packages) is the configured
profile's `stats`. The FPGA fit is read from its named recorded evidence; the
tool never runs a fit.

## Freshness design

The panels split their inputs by how often they change:

- **Live, checked exactly.** The hierarchy panel, the stats panel's hardware
  and fit sections, and the replay panel are re-rendered from the current tree
  by every `check`. Their inputs (the diagram JSON, fit sources, committed
  summaries, project configs and SVGs) change only deliberately, and the test
  module names each one literally (`SELECTION_ANCHORS`, asserted equal to
  `inputs`), so [CI path selection](../../bkm/bkm_devops.md#continuous-integration)
  runs the check in the `ci-gate` pool whenever one changes. An RTL change that
  regenerates its diagram JSON therefore also regenerates that project's
  hierarchy and stats panels.
- **Snapshot, stamped.** Code and test counts change with almost every PR.
  They are a snapshot embedded as JSON metadata in the stats SVG and stamped
  "counted at commit X" on the panel; `check` verifies the panel against that
  snapshot, so it cannot drift from its stated data, but it does not fail
  unrelated PRs (or `main` pushes, which run the whole pool) when counts move.
  Refresh with `render --refresh-counts` from a `main` checkout.

Replays are dated real-run snapshots: `check` verifies each against its
committed summary and configured revision; it never re-runs a regression.
