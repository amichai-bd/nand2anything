# Showcase panels

Renders each product project's showcase panels (also used in its section of
the main [README](../../../README.md)) from repository data only, and fails a
check when a committed panel no longer matches its inputs. Every number is
traceable to a repository file or recorded evidence named on the panel. The
tool runs no simulation, regression or fit and never guesses a fit; no
interactive HTML.

## Outcomes

For nand2tetris, nand2mario, nand2doom and nand2linux:

1. A hierarchy panel: the Verilator-elaborated instance tree of the most
   representative full-system profile, with no invented connections.
2. A replay panel: one real `regress.py run --level level0` at a stated
   commit, every result shown as recorded (failures and skips never hidden).
3. A stats panel: code and files by category, `src/common` files used,
   regression entries per level, Python test functions, elaborated hardware
   size, and the latest recorded FPGA fit with source and date, or "no
   recorded fit".
4. One command re-renders all panels or one project's; one fast check fails a
   stale panel and runs in `ci-gate` when an input changes, without forcing
   unrelated PRs to regenerate.

Panels are static SVG under 200 KiB with no embedded raster, readable in
GitHub light and dark themes (each draws its own background).

## Command line

```text
python3 -B tools/showcase/showcase.py render [--project P ...] [--refresh-counts]
                                             [--counts-root CHECKOUT] [--allow-dirty]
python3 -B tools/showcase/showcase.py check  [--project P ...]
python3 -B tools/showcase/showcase.py inputs [--project P ...]
```

| Command | Behavior |
| --- | --- |
| `render` | Writes `system-hierarchy.svg`, `build-and-tests.svg`, `project-stats.svg` into each project's `output_dir`. Reuses the code-and-tests snapshot embedded in the committed stats SVG unless `--refresh-counts`, which recounts at HEAD of `--counts-root` (default this checkout); that tree must be clean under `src/` and `cfg/` unless `--allow-dirty` stamps `-dirty`. Count at a `main` commit (for example a detached `origin/main` worktree) so the stamp survives a squash merge. |
| `check` | Renders in memory and compares bytes; prints `PASS|FAIL <path>` and a final `PASS|FAIL`; exit 1 on a stale panel, a panel over 200 KiB, an embedded raster or data URI, or a fit value missing from its source. |
| `inputs` | Lists every input file. |

Usage and configuration errors exit 2.

## Configuration

Each `src/<project>/cfg/showcase.json` holds exactly:

| Key | Meaning |
| --- | --- |
| `schema_version` | `1` |
| `project`, `area` | Project directory and `regress.py` area. |
| `accent` | Accent colour. |
| `output_dir` | Holds the three SVGs and `regress-level0-summary.json`. |
| `hierarchy` | `diagram` JSON path, `profile`, `expand` (instances replaced by their children), `lanes`. |
| `replay` | `revision`, `host`, `jobs` of the recorded level0 run. |
| `fits` | Recorded fits; empty renders "no recorded fit". |

A lane has `title`, `color` and either `sources` (globs on the module source
path) or `top_level: true` (any box whose parent is the profile top). First
match wins; an unmatched box is an error, so a new block cannot vanish.

| Fit kind | Fields and verification |
| --- | --- |
| `markdown` | `source`, `section` (a heading), `board`, `device`, optional `revision`, `recorded` (PR and date), strings `le`, `m9k`, `setup_slack_ns`, optional `registers` (absent shows "registers not recorded"); each must appear in that section. `le_total` and `m9k_total` must appear in `totals_section` of `totals_source` (default the fit's own). `device` must appear in the source or totals file, `revision` in the source. Matching is whole-token: `51` does not match `51,509`, `151` or `51.2`. |
| `n2l-perf-record` | `le`, `regs`, `m9k`, `measured` and the minimum `slack_ns` from the record's `quartus` section; device totals from the fitter utilization of the latest row fitted on the same `device` in `totals_source`, the nand2linux [performance history](../../src/nand2linux/perf-history.json). |

A failing fit fails `render` and `check`, naming the config and fit index.

## Panels

| Panel | Content |
| --- | --- |
| Hierarchy | Children of the profile top as boxes in lanes, `expand` instances replaced by their children. Each box lists its direct children; identical `(name, module)` siblings collapse to one `×N` line. LOC is the subtree sum of the diagram's definition-span metric. Long names are truncated with an ellipsis. |
| Replay | Every outcome of the committed summary in ascending duration on a compressed 8-second timeline: PASS green, FAIL red, others amber, with final tally, wall time and exit code. Motion off under `prefers-reduced-motion`. |
| Stats | Code, Tests, Hardware size and FPGA fit sections, each naming its source. Hardware size (instances, modules, depth, packages) is the profile's `stats`. |

### Counting rules

| Count | Rule |
| --- | --- |
| Files | `git ls-files src/<project>/` (no `workdir/`, `worktrees/`, untracked output); any path with a `third_party` component excluded. |
| Code files | Suffixes `.sv .svh .v .vh .py .c .h .S .s .asm .inc .jack .vm .ld .tcl .sdc .qsf .mk .sh .dts`, or `Makefile`; not data, images, JSON, Markdown, hex. |
| LOC | Non-blank lines. |
| Category | Third path component `rtl`, `dv`, `sw`, `tools`; else "Other" (`fpga`, `cfg`, `asic`, top-level). |
| Common usage | `src/common/` code files named in any profile's `sources` of the project's diagram JSON, shown separately. |
| Tests per level | Non-physical entries of the area at `level0`, `level1`, `level2`, `levellong` as `regress.py` loads them. |
| Python tests | `test*` functions in `test_*.py` plus `cocotb.test`-decorated functions in tracked `.py` under `src/<project>/`. |

## Freshness

| Input class | Rule |
| --- | --- |
| Live, checked exactly | Hierarchy, stats hardware and fit, replay: re-rendered by every `check`. Inputs (diagram JSON, fit sources, summaries, configs, SVGs) change deliberately and are named literally in the test module (`SELECTION_ANCHORS`, asserted equal to `inputs`), so [CI path selection](../../bkm/bkm_devops.md#continuous-integration) runs the check when one changes; an RTL change that regenerates its diagram JSON regenerates those panels. |
| Snapshot, stamped | Code and test counts: JSON metadata in the stats SVG stamped "counted at commit X". `check` verifies the panel against the snapshot without failing unrelated PRs or `main` pushes when counts move. Refresh with `render --refresh-counts` from `main`. |
| Replays | Dated real-run snapshots verified against their summary and revision; never re-run. |

## Files

| Path | Role |
| --- | --- |
| [`tools/showcase/showcase.py`](../../../tools/showcase/showcase.py) | `render`, `check`, `inputs`; explicit list of project configs. |
| [`tools/showcase/hierarchy.py`](../../../tools/showcase/hierarchy.py) | Hierarchy SVG from an [RTL diagram](../rtl-diagram/SPEC.md) profile. |
| [`tools/showcase/replay.py`](../../../tools/showcase/replay.py) | Replay SVG. |
| [`tools/showcase/stats.py`](../../../tools/showcase/stats.py) | Counting and stats SVG. |
| [`tools/showcase/tests/test_showcase.py`](../../../tools/showcase/tests/test_showcase.py) | Synthetic diagrams, summaries and a temporary git repository; the repository freshness check; a stale-SVG mutation. |
| `src/<project>/cfg/showcase.json` | Project facts. |
