# Retained Evidence Tool Product Requirements

## Purpose

Agents keep a local copy of PR and issue evidence under the main checkout's
`workdir/evidence/`. Without a check it grows into copied logs, run trees
and fit databases, and each directory has its own ad-hoc layout, so nobody can
compare results across PRs. The [retained evidence budget](../../bkm/bkm_devops.md#retained-evidence-budget)
caps the size and the [`n2a-evidence/1` schema](../../bkm/evidence-schema.md)
fixes one machine-readable index per directory. This tool enforces both and
turns the indexes into history tables.

## User outcomes

The user can:

1. before removing worktrees, run one read-only command that reports each
   evidence directory's size and schema status and exits nonzero on any
   budget or schema violation;
2. print a table of chosen metrics (for example Fast IPC, LE count, worst
   slack) by PR over time, as Markdown or CSV, with performance numbers read
   from the committed performance-history records.

## Exclusions

The tool never deletes, moves or writes evidence; trimming is the agent's
cleanup step. It does not run tests, query GitHub or replace the PR text as
proof. Performance-history records keep their own schema and validator.
