# Performance history

Every performance-relevant pull request leaves one small, machine-readable
record here, so performance accumulates over the project's history and can be
parsed into graphs or browsed later. Each record ties short-tier simulation
results to the exact PR and commits, with a one-to-three-sentence summary of
what in the PR may affect performance.

```text
wiki/perf-history/
  README.md                      this format and procedure
  <project>/                     one directory per project (n2l today)
    schema/record.schema.json    versioned JSON Schema of one record
    records/<YYYY-MM-DD>-pr<NNNN>.json
    retroactive/README.md        how historical PRs will be backfilled
```

Only `n2l/` exists. Another project adds its own `<project>/` directory with
its own schema; nothing at the top level changes.

## n2l record format

One JSON file per PR, named `<YYYY-MM-DD>-pr<NNNN>.json`: the UTC date the
record was made and the zero-padded PR number. Names therefore sort
chronologically. There is no shared index file, so concurrent PRs never
conflict; readers list `records/`. The authoritative format is
[`n2l/schema/record.schema.json`](n2l/schema/record.schema.json)
(`schema_version` 1). In short:

| Field | Content |
| --- | --- |
| `schema_version`, `project`, `provenance` | `1`, `"n2l"`, `"pr"` (committed by the measured PR) or `"retroactive"` (an already-merged PR, [retroactive records](n2l/retroactive/README.md)) |
| `pr` | number, title, URL |
| `commits` | `measured` (the measured source: the last PR commit without the record), `base` (the measured base, or null), `merge` (when known, else null) |
| `date` | UTC `YYYY-MM-DD`, the same date as the file name |
| `perf_tldr` | 1-3 sentences on what in the PR may affect performance |
| `tiers[]` | exactly one `fast` entry, optionally followed by one `standard` entry |
| `tiers[].head` | the run at the measured commit: identity (commit, clean tree, simulator, seed, cache profile, tier, phase table, memory-image hash, workload hash, host label, wall time, passed) and metrics |
| `tiers[].head.metrics` | `weighted` (IPC, CPI, CPI-group shares over the phase weights), `total` (cycles, instret, IPC, CPI, exclusive CPI-stack group and class shares, misses per kilo-instruction) and `phases.<name>` (cycles, instret, IPC, CPI) |
| `tiers[].base`, `tiers[].delta` | the base run's identity, weighted IPC and per-phase cycles/instret/IPC, and the relative base-to-head IPC and cycle differences; null without a base run |

Every metric is copied from the run's `summary.json`
([performance-analysis HAS](../src/nand2linux/perf/HAS.md)); the only
computed values are the relative differences and 4-significant-digit
rounding. Phases with no retired instructions in a window tier are omitted. A
record is under 10 KB and holds no logs or binaries.

## The rule (nand2linux PRs)

A nand2linux-labelled PR whose diff changes anything the simulated SoC
executes (`src/nand2linux/rtl/`, `src/common/rtl/`, `src/nand2linux/sw/` or
`src/nand2linux/cfg/`) commits one record. Every other nand2linux PR
(documentation, tools, DV only) commits no record; that is the single skip
rule.

A record cannot name the commit that contains it, so it names its **measured
source**: the last commit of the PR without the record, at a clean tree. Every
commit after the measured source may only add or change files under
`wiki/perf-history/`.

1. With the code final, run the Fast tier at the measured source, and at the
   base commit when the PR claims a performance change (that gives the
   deltas). Standard is optional. Fast takes about 6-7 minutes at `--jobs 1`
   on the WSL host; `--jobs 2` is the maximum under a shared host budget:

   ```text
   python3 src/nand2linux/tools/n2l_perf.py run --tier fast --profile 16k --jobs 1 \
     --snapshots <current calibration snapshots> --out workdir/perf/fast-head
   ```

2. Write the record and commit it alone:

   ```text
   python3 src/nand2linux/tools/n2l_perf.py record --pr <N> --title '<title>' \
     --tldr '<what may affect performance>' --fast workdir/perf/fast-head \
     [--fast-base <dir>] [--standard <dir> --standard-base <dir>] --measured <measured SHA>
   python3 src/nand2linux/tools/n2l_perf.py validate-records --pr <N>
   ```

3. Put `perf_tldr` and the headline weighted-IPC delta in the PR body.

`record` refuses a run from a dirty tree, a failed run, runs that disagree on
the measured commit, anything but one Fast run (optionally followed by one
Standard run), a base run of different work (the `compare` same-work guard:
schema, memory image, workload, tier, windows, phase table, plus the cache
profile), a schema violation and an oversized record. `validate-records`
checks every committed record; with `--pr <N>` it also checks that PR's record
against the reviewed head (default `HEAD`). A retroactive record is checked
against its own PR's merge commit and head instead. The measured source must be an
ancestor of it, and `git diff <measured> <head>` may touch only
`wiki/perf-history/`. The reviewer reviews and regresses the exact head as
always ([agent-flow](../../.agents/skills/agent-flow/SKILL.md)) and runs that
check. A later push that changes anything else moves the measured source, so
the PR re-runs Fast and replaces its record.

## Reading the history

`python3 src/nand2linux/tools/n2l_perf.py validate-records` checks every
committed record: the schema, the file name against the record's date and PR,
the tier and commit identities, one record per PR, one record per measured
commit and the size bound. To plot or
browse, read `records/*.json` in name order: `tiers[].head.metrics.weighted.ipc`
is the headline series, and `tiers[].delta` gives each PR's own measured
change. Records measured with different calibration snapshots or a different
image are compared only through their own deltas; the run identity says which.
