# Retained evidence tool

Checks the main checkout's `workdir/evidence/` against the
[retained evidence budget](../../bkm/bkm_devops.md#retained-evidence-budget)
(50 KB, keep/do-not-keep lists) and the
[`n2a-evidence/1` schema](../../bkm/evidence-schema.md), and turns the
per-directory indexes into history tables. It never deletes, moves or writes
evidence (trimming is the agent's cleanup step), runs no tests, queries no
GitHub and does not replace PR text as proof. Performance-history records
keep their own schema and validator.

## Outcomes

1. Before removing worktrees, one read-only command reports each evidence
   directory's size and schema status and exits nonzero on any violation.
2. A Markdown or CSV table of chosen metrics (Fast IPC, LE count, worst slack)
   by PR over time, with performance numbers from the committed
   performance-history records.

## Command line

```text
python3 tools/evidence/evidence.py check   [DIR ...] [--root ROOT] [--budget-kib N]
python3 tools/evidence/evidence.py history [DIR ...] [--root ROOT] [--column PATH ...]
                                           [--project P] [--format markdown|csv]
```

Without `DIR`, both use every child of `--root`, default the main checkout's
`workdir/evidence/` (resolved through a linked worktree's `.git` file, so the
same from any worktree). A missing path exits 2. Neither command writes.

## Behavior

**`check`** validates each directory's `evidence.json` and measures the
directory as the sum of regular-file sizes (apparent bytes, symlinks not
followed; `du -s --apparent-size`). The budget (default 50 KiB = 51 200 bytes)
applies to a group: all directories naming the same PR, else the same issue,
else the directory alone. Explicit `DIR`s widen to their whole groups, so
naming one directory of a split group (`issue316` beside `pr-330`) never
passes an over-budget group. Violations: a missing or unparsable
`evidence.json`, a schema error, an over-budget group, or more than one file
besides `evidence.json` (the one allowed summary). Output: `PASS|FAIL <dir>:
<size> KiB` per directory, `ERROR <message>` on stderr per violation, a final
`PASS|FAIL`; exit 1 on any violation.

**`history`** prints one row per valid directory (invalid ones are skipped;
`check` reports them), sorted by date, PR, issue and name. Columns: `date,
project, pr, issue, title`, plus one per `--column` dotted path into
`metrics` (default `perf.fast.base_ipc`, `perf.fast.head_ipc`). When
`links.perf_history` names an existing record, `metrics` comes from it: `perf`
from each tier's `head`/`base` weighted IPC, `quartus.<board>` from its
`quartus` section, `board` (`boot_s`, `donut_fps`, `donut_ipc` =
`donut_ipc_milli` / 1000) from its `board` section. Missing values print `-`
(Markdown) or empty (CSV); Markdown truncates titles to 60 characters.

## Files

| Path | Role |
| --- | --- |
| [`tools/evidence/evidence.py`](../../../tools/evidence/evidence.py) | Standard-library entry point. |
| [`tools/evidence/tests/test_evidence.py`](../../../tools/evidence/tests/test_evidence.py) | Unit tests. |

## Tests

`test_evidence.py` on temporary directories: schema rejections (including any
`metrics` beside `links.perf_history`), budget grouping, the one-summary
limit, group widening of named directories, history ordering and record
lookup (IPC, fit, board).
