# Performance history

<!-- wiki-budget: this index also owns the record format, the commit rule and the retroactive procedure -->

Every performance-relevant PR leaves one small machine-readable record here,
tying its numbers to the exact PR and commits: short-tier simulation IPC, the
FPGA fit (utilization, slack, Fmax), the board run (donut FPS and IPC, load
and boot time) and a one-to-three-sentence summary of what may affect
performance. The record is the single committed home of these numbers; PR
text and local evidence link it.

```text
wiki/perf-history/
  README.md                      this format and procedure
  <project>/                     one directory per project (n2l today)
    schema/record.schema.json    versioned JSON Schema of one record
    records/<YYYY-MM-DD>-pr<NNNN>.json
```

Another project adds its own `<project>/` with its own schema; nothing at the
top level changes.

## n2l record format

One file per PR, `<YYYY-MM-DD>-pr<NNNN>.json` (UTC record date, zero-padded
PR), so names sort chronologically. No shared index, so concurrent PRs never
conflict; readers list `records/`. The authority is
[`n2l/schema/record.schema.json`](n2l/schema/record.schema.json):
`schema_version` 3 for newly qualified tier runs; versions 1 and 2 stay valid
under their original strict measured-source rule.

| Field | Content |
| --- | --- |
| `schema_version`, `project`, `provenance` | `1`, `"n2l"`, `"pr"` (committed by the measured PR) or `"retroactive"` ([below](#retroactive-records)) |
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

- Metrics are copied from the run's `summary.json`
  ([performance-analysis HAS](../src/nand2linux/perf/HAS.md)); the only
  computed values are relative differences and 4-significant-digit rounding.
  Phases with no retired instructions in a window tier are omitted.
- `quartus` is parsed from the fit's `output_files/` (fit and timing
  summaries, M9K and Fmax from the fit and timing reports); `board` is copied
  from the board run's output. Unmeasured values are null, never estimated.
- Size: legacy records ≤ 10,000 bytes; version 3 ≤ 14,000 bytes, room for four
  compact receipts in a Fast+Standard/base record, never a per-file manifest,
  logs or binaries. Detailed input maps stay local evidence.

## The rule (nand2linux PRs)

A nand2linux-labelled PR whose diff changes anything the simulated SoC
executes (`src/nand2linux/rtl/`, `src/common/rtl/`, `src/nand2linux/sw/` or
`src/nand2linux/cfg/`) commits one record. Every other nand2linux PR
(documentation, tools, DV only) commits none; that is the single skip rule.

A record names its truthful **measured source** at a clean tree.

| Version | Measured-source rule |
| --- | --- |
| 1, 2 | Every later commit may change only `wiki/perf-history/`. A receipt added after the run cannot upgrade them to evidence reuse; their active acceptance is unchanged. |
| 3 | Emitted only from a new run carrying the qualified receipt in the [performance HAS](../src/nand2linux/perf/HAS.md#qualified-evidence-reuse). Both sides of a matched comparison need qualified receipts and strict same-work identities; the base receipt binds its own measured source; the head measured source is an ancestor of the reviewed head. The validator rebuilds the mandatory source closure at both commits and requires it to match the receipt and each other. Changes outside the closure (documentation, host unit tests) need no new identical simulation; a changed dependency does, and no receipt-supplied file list can exclude one. |

Review and local regression still cover the exact head. A changed closure,
incomplete receipt or unknown version needs new evidence, never relabeling.
Qualified and legacy summaries cannot form a matched comparison; new
qualified pairs also bind auxiliary snapshot input bytes and seed.

1. With the code final, run Fast at the measured source, and at the base when
   the PR claims a performance change (for deltas). Standard is optional.
   Fast takes about 6-7 minutes at `--jobs 1` on the WSL host; `--jobs 2` is
   the maximum under a shared host budget:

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
4. After merge, add its frozen-suite row and refresh the dashboard with one
   command ([How to add a new commit](../src/nand2linux/perf-history.md#how-to-add-a-new-commit)).

`record` refuses a dirty tree, a failed run, runs disagreeing on the measured
commit, anything but one Fast run (optionally plus one Standard), a base run
of different work (the `compare` same-work guard: schema, memory image,
workload, tier, windows, phase table, cache profile), a schema violation and
an oversized record. `validate-records --pr <N>` also checks that PR's record
against the reviewed head (default `HEAD`), of which the measured source must
be an ancestor. The author runs the validator and exact-head regression; the
reviewer audits that evidence without rerunning
([agent-flow](../../.agents/skills/agent-flow/SKILL.md)).

### Fit and board numbers

A nand2linux PR whose acceptance includes a DE2-115 Quartus fit or a board
run records those numbers in the same record before merge; this is their only
home, and the PR quotes the headline and links the record.

- **Fit** (whoever runs Quartus, usually the build host), from the project's
  `output_files/`:

  ```text
  python3 src/nand2linux/tools/n2l_perf.py record-hw --pr <N> \
    --quartus <output_files dir> --quartus-measured <fitted commit, 40 hex> [--new-warnings <n>]
  ```

- **Board** (the board-host crewmate, after programming and the donut run):

  ```text
  python3 src/nand2linux/tools/n2l_perf.py record-hw --pr <N> --board-measured <SOF commit, 40 hex> \
    --sof-sha256 <hash> --load-s <s> [--boot-s <s>] --donut-fps <fps> --donut-ipc-milli <ipc x 1000>
  ```

  The board host keeps no local copies: it commits the record-only change on
  the PR branch or sends the exact command to the PR author.

`record-hw` adds or replaces only the `quartus` or `board` section and
upgrades the record to version 2; for a PR without a Fast record (no
simulated-SoC change) it creates one with empty `tiers`, given `--title` and
`--tldr`. Each section names its own measured commit, which may be the PR's
authoritative fit or board build rather than its head (for example a stack tip
with identical RTL); say which in the PR. These `wiki/perf-history/`-only
changes never move the Fast measured source.

## Retroactive records

A retroactive record measures an already-merged PR, in `records/` like any
other:

- `"provenance": "retroactive"`; `commits.measured` is the PR's final head
  (whose squash produced the merge), or for an empty-`tiers` record its fit or
  board commit; `commits.merge` (required) is the merge commit on `main`.
- `date` and file name use the UTC merge date, keeping chronological order.
- Written with
  `n2l_perf.py record --provenance retroactive --measured <PR head> --merge <merge SHA> --date <merge date>`
  from a clean Fast run at that head (`git fetch origin pull/<N>/head`).
- `n2l_perf.py validate-records --pr <N>` checks it against its own PR: the
  merge commit is on `origin/main`, its squash subject ends with `(#<N>)`, the
  measured head is available and an ancestor of the merge.

Fit and board sections of #253, #266, #280, #297, #307, #311 and #328, and a
tier-less record for #224 (no Fast tier then), were backfilled by #345 copying
only numbers stated in those PRs' comments; the rest are null. The worked
example is [`2026-10-06-pr0253.json`](n2l/records/2026-10-06-pr0253.json)
(#240 / PR #253), measured with Fast at PR head 0a9d79b and reproducing the
cited weighted IPC 0.2649. A PR whose tree cannot run the current Fast tier
(before the #221 telemetry or the pinned image) is not backfilled; general
backfill is future work.

## Reading the history

`python3 src/nand2linux/tools/n2l_perf.py history [--format markdown|csv]`
prints one row per record in name order: PR, date, Fast base and head IPC,
Standard head IPC, donut FPS and IPC, load and boot seconds, LE, M9K, Slow
85C setup slack and Fmax; missing values print `-` (empty in CSV).
`validate-records` checks every record: schema, file name against date and
PR, tier and commit identities, one record per PR and per measured commit,
and size. To plot, read `records/*.json` in name order:
`tiers[].head.metrics.weighted.ipc` is the headline series and `tiers[].delta`
each PR's own change. Records with different calibration snapshots or image
compare only through their own deltas; the run identity says which.
