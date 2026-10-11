# Performance history

Every performance-relevant pull request leaves one small, machine-readable
record here, so performance accumulates over the project's history and can be
parsed into graphs or browsed later. Each record ties the PR's numbers to the
exact PR and commits: short-tier simulation IPC, the FPGA fit (utilization,
slack, Fmax) and the board run (donut FPS and IPC, load and boot time), with a
one-to-three-sentence summary of what in the PR may affect performance. The
record is the single committed home of these numbers; PR text and local
evidence link it rather than copy it.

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
(`schema_version` 3 for newly qualified tier runs; versions 1 and 2 remain
valid with their original strict measured-source rule). In short:

| Field | Content |
| --- | --- |
| `schema_version`, `project`, `provenance` | `1`, `"n2l"`, `"pr"` (committed by the measured PR) or `"retroactive"` (an already-merged PR, [retroactive records](n2l/retroactive/README.md)) |
| `pr` | number, title, URL |
| `commits` | `measured` (the measured source: the last PR commit without the record), `base` (the measured base, or null), `merge` (when known, else null) |
| `date` | UTC `YYYY-MM-DD`, the same date as the file name |
| `perf_tldr` | 1-3 sentences on what in the PR may affect performance |
| `tiers[]` | exactly one `fast` entry, optionally followed by one `standard` entry; empty only in a version 2 record that carries `quartus` or `board`, whose `commits.measured` is then that section's commit |
| `tiers[].head` | the run at the measured commit: identity (commit, clean tree, simulator, seed, cache profile, tier, phase table, memory-image hash, workload hash, host label, wall time, passed) and metrics |
| `tiers[].head.metrics` | `weighted` (IPC, CPI, CPI-group shares over the phase weights), `total` (cycles, instret, IPC, CPI, exclusive CPI-stack group and class shares, misses per kilo-instruction) and `phases.<name>` (cycles, instret, IPC, CPI) |
| `tiers[].base`, `tiers[].delta` | the base run's identity, weighted IPC and per-phase cycles/instret/IPC, and the relative base-to-head IPC and cycle differences; null without a base run |
| `quartus` (v2, optional) | the DE2-115 fit: `measured` (the fitted commit), `board`, `version`, `le`, `regs`, `m9k`, `memory_bits`, `slack_ns` (worst setup slack over clocks per corner `slow_1200mv_85c`, `slow_1200mv_0c`, `fast_1200mv_0c`), `fmax_mhz` (Slow 85C restricted Fmax of the 25 MHz system clock, PLL `clk[0]`), `new_warnings` (against the base fit) |
| `board` (v2, optional) | the physical run: `measured` (the commit of the programmed SOF), `sof_sha256`, `load_s` (headless image load plus SDRAM verify), `boot_s` (Linux reset to shell prompt), `donut_fps`, `donut_ipc_milli` (donut IPC x 1000) |

Every metric is copied from the run's `summary.json`
([performance-analysis HAS](../src/nand2linux/perf/HAS.md)); the only
computed values are the relative differences and 4-significant-digit
rounding. Phases with no retired instructions in a window tier are omitted.
`quartus` is parsed from the fit's `output_files/` (fit and timing summaries,
plus M9K and Fmax from the fit and timing reports); `board` values are copied
from the board run's output. A value that was not measured is null, never
estimated. Legacy records remain bounded to 10,000 bytes. Version 3 permits 14,000 bytes
for four compact receipts in a Fast+Standard/base record, without embedding a
per-file manifest, logs or binaries. Detailed input maps remain local evidence.

## The rule (nand2linux PRs)

A nand2linux-labelled PR whose diff changes anything the simulated SoC
executes (`src/nand2linux/rtl/`, `src/common/rtl/`, `src/nand2linux/sw/` or
`src/nand2linux/cfg/`) commits one record. Every other nand2linux PR
(documentation, tools, DV only) commits no record; that is the single skip
rule.

A record names its truthful **measured source**, at a clean tree. Versions 1
and 2 retain the original rule: every later commit may only change
`wiki/perf-history/`. They cannot be upgraded to evidence reuse by adding a
receipt after the run. Active acceptance under those versions is unchanged.

Version 3 is emitted only from a new run carrying the qualified measurement
receipt described in the [performance HAS](../src/nand2linux/perf/HAS.md#qualified-evidence-reuse).
Both sides of a matched comparison require qualified receipts and strict same-work identities. The base receipt is independently bound to its own measured source. The head measured source must still be an ancestor of the reviewed head. The
validator reconstructs the mandatory source closure at both commits and requires
it to match both the receipt and each other. Documentation or host-unit-test
changes outside that closure do not require another identical simulation.
Changing a dependency requires a new run. No receipt-supplied file list can
exclude a dependency. Review and local regression still cover the exact head.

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

4. After the PR merges, add its frozen-suite row and refresh the dashboard with
   one command, as in
   [How to add a new commit](../src/nand2linux/perf-history.md#how-to-add-a-new-commit).

`record` refuses a run from a dirty tree, a failed run, runs that disagree on
the measured commit, anything but one Fast run (optionally followed by one
Standard run), a base run of different work (the `compare` same-work guard:
schema, memory image, workload, tier, windows, phase table, plus the cache
profile), a schema violation and an oversized record. `validate-records`
checks every committed record; with `--pr <N>` it also checks that PR's record
against the reviewed head (default `HEAD`). A retroactive record is checked
against its own PR's merge commit and head instead. The measured source must be an ancestor of it. Versions 1/2 permit only
`wiki/perf-history/` changes after measurement; version 3 proves unchanged
measurement closure as specified above. The author runs the validator and
exact-head scoped regression; the independent reviewer audits that evidence
without rerunning tests ([agent-flow](../../.agents/skills/agent-flow/SKILL.md)).
A changed closure, incomplete receipt or unknown version requires new evidence,
never relabeling the old run. Qualified and legacy run summaries cannot be
combined into a matched comparison; new qualified pairs also bind auxiliary
snapshot input bytes and seed.

### Fit and board numbers

A nand2linux PR whose acceptance includes a DE2-115 Quartus fit or a board
run records those numbers in the same record before it merges. This is the
only place they are kept; the PR text quotes the headline and links the record.

- **Fit** (whoever runs Quartus, usually the build host): after a successful
  fit, from the project's `output_files/`:

  ```text
  python3 src/nand2linux/tools/n2l_perf.py record-hw --pr <N> \
    --quartus <output_files dir> --quartus-measured <fitted commit, 40 hex> [--new-warnings <n>]
  ```

- **Board** (the board-host crewmate, after programming and the donut run):

  ```text
  python3 src/nand2linux/tools/n2l_perf.py record-hw --pr <N> --board-measured <SOF commit, 40 hex> \
    --sof-sha256 <hash> --load-s <s> [--boot-s <s>] --donut-fps <fps> --donut-ipc-milli <ipc x 1000>
  ```

  The board host does not keep these numbers in local files. It commits the
  record change on the PR branch (a record-only commit), or sends the exact
  command line to the PR author, who runs it.

`record-hw` adds or replaces only the `quartus` or `board` section and
upgrades the record to version 2; for a PR without a Fast record (no
simulated-SoC change) it creates a record with empty `tiers`, given `--title`
and `--tldr`. Each section names its own measured commit, which may be the
PR's authoritative fit or board build rather than its head (for example a
stack tip with identical RTL); say which in the PR. These are
`wiki/perf-history/`-only changes, so they never move the Fast measured
source.

## Reading the history

`python3 src/nand2linux/tools/n2l_perf.py history [--format markdown|csv]`
prints one row per record in name order: PR, date, Fast base and head IPC,
Standard head IPC, donut FPS and IPC, load and boot seconds, LE, M9K, Slow
85C setup slack and Fmax. Missing values print `-` (or an empty CSV cell).



`python3 src/nand2linux/tools/n2l_perf.py validate-records` checks every
committed record: the schema, the file name against the record's date and PR,
the tier and commit identities, one record per PR, one record per measured
commit and the size bound. To plot or
browse, read `records/*.json` in name order: `tiers[].head.metrics.weighted.ipc`
is the headline series, and `tiers[].delta` gives each PR's own measured
change. Records measured with different calibration snapshots or a different
image are compared only through their own deltas; the run identity says which.
