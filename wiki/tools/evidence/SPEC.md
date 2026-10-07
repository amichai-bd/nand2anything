# Retained Evidence Tool Specification

## Ownership and files

| Path | Role |
| --- | --- |
| [`tools/evidence/evidence.py`](../../../tools/evidence/evidence.py) | Standard-library entry point: `check` and `history`. |
| [`tools/evidence/tests/test_evidence.py`](../../../tools/evidence/tests/test_evidence.py) | Unit tests on temporary directories: schema rejections (including any `metrics` beside `links.perf_history`), budget grouping, the one-summary file limit, group widening of named directories, history ordering and record lookup (IPC, fit and board). |
| [Evidence schema](../../bkm/evidence-schema.md) | The `n2a-evidence/1` fields. |
| [Retained evidence budget](../../bkm/bkm_devops.md#retained-evidence-budget) | The 50 KB rule and the keep/do-not-keep lists. |

## Command-line contract

```text
python3 tools/evidence/evidence.py check   [DIR ...] [--root ROOT] [--budget-kib N]
python3 tools/evidence/evidence.py history [DIR ...] [--root ROOT] [--column PATH ...]
                                           [--project P] [--format markdown|csv]
```

Without `DIR`, both commands use every child directory of `--root`, whose
default is the main checkout's `workdir/evidence/` (resolved through a linked
worktree's `.git` file, so it is the same from any worktree). A missing path
is a usage error (exit 2).

`check` loads each directory's `evidence.json`, validates it against the
schema and measures the directory as the sum of regular-file sizes (apparent
bytes, symlinks not followed; `du -s --apparent-size`). The budget applies to
a group: all directories naming the same PR, else the same issue, else the
directory alone. Explicit `DIR` arguments are widened to their whole groups:
every sibling directory in the same store that names the same PR or issue is
checked and reported too, so naming one directory of a split group (for
example `issue316` beside `pr-330`) never passes an over-budget group. The
default budget is 50 KiB (51 200 bytes). A directory holding more than one
file besides `evidence.json` (the one allowed summary) is a violation. It prints
`PASS|FAIL <dir>: <size> KiB` per directory, `ERROR <message>` on stderr per
violation, and a final `PASS|FAIL` summary; it exits 1 on any violation and 0
otherwise. A missing or unparsable `evidence.json` is a violation.

`history` prints one row per directory with a valid `evidence.json`, sorted by
date, PR, issue and directory name; invalid directories are skipped (`check`
reports them). Columns are `date, project, pr, issue, title` and one per
`--column`, a dotted path into `metrics` (default `perf.fast.base_ipc` and
`perf.fast.head_ipc`). When `links.perf_history` names an existing record,
`metrics` is filled from that record: `perf` from each tier's `head`/`base`
weighted IPC, `quartus.<board>` from its `quartus` section and `board`
(`boot_s`, `donut_fps`, `donut_ipc` = `donut_ipc_milli` / 1000) from its
`board` section. A missing value prints `-` (Markdown) or an empty cell (CSV). Markdown
truncates titles to 60 characters.

Neither command writes anything.
