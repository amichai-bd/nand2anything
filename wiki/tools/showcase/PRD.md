# Showcase Panels Product Requirements

## Purpose

Each product project's showcase page and its section of the main
[README](../../../README.md) show what the project is made of, how it is
tested and how large it is, next to the board and simulation media. Hand-drawn
diagrams and hand-typed numbers go stale silently. This tool renders those
panels from repository data only and fails a check when a committed panel no
longer matches its inputs.

## User outcomes

For each of nand2tetris, nand2mario, nand2doom and nand2linux, a reader sees:

1. the Verilator-elaborated instance hierarchy of the project's most
   representative full-system profile, with no invented connections;
2. an animated replay of one real `regress.py run --level level0`, at a stated
   commit, with every recorded result shown as recorded (a failure or skip is
   never hidden);
3. a stats panel: lines of code and files by category, the `src/common` files
   the project uses, regression entries per level, Python test functions,
   elaborated hardware size, and the latest recorded FPGA fit with its source
   and date, or "no recorded fit".

A maintainer can:

1. re-render every panel, or one project's, with one command;
2. run one fast, deterministic check that fails when a hierarchy, replay or
   stats panel is stale, and that runs in the `ci-gate` pool whenever one of
   its inputs changes, without forcing unrelated PRs to regenerate panels.

## Requirements

- Every number on a panel is traceable to a repository file or recorded
  evidence named on the panel.
- Panels are static SVG under 200 KiB with no embedded raster, readable on
  GitHub in light and dark themes (each panel draws its own background).
- Project facts (profile, lanes, colours, showcase directory, replay commit,
  fit sources) live in each project's `cfg/showcase.json`; the tool holds only
  the shared rendering.

## Exclusions

The tool runs no simulation, regression or Quartus fit, and never guesses a fit.
Replays are dated real-run snapshots: the check verifies them against their
committed summary, it does not re-run them. No interactive HTML.
