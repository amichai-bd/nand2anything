# Repository observatory (dashboard)

A keyboard-driven dark Textual dashboard for the owner and firstmate to
understand repository structure, delivery progress, observed agent activity,
tests and gates and historical hardware reports, without changing GitHub or
git. It stores no credentials, fetches no refs, mutates no issues or PRs,
operates no agents, reads no account-wide usage APIs and sends no transcripts
anywhere. Metrics describe observable records within explicit bounds, never
complete activity, productivity, employee time or spend; no speculative
issue-to-PR matching. Browsing and refreshing never execute anything; Tests &
Gates adds explicit previewed run controls and the [build tool](../build/SPEC.md)
owns execution. Implementation: [tools/dashboard](../../../tools/dashboard/dashboard.py).

<!-- wiki-budget: one owner for eight dashboard views, their data definitions, bounds, run control and HW browser contracts -->

## Outcomes

1. Metric cards, history charts, a duration histogram, issue and PR tables and
   file types in 7, 30 or 90-day UTC windows, with sample counts, units,
   limits, unavailable values and retained stale data explicit.
2. Filter issues and PRs by text, state, creation window and (issues) label;
   inspect labels, description and lifecycle timestamps.
3. Explore a committed tree with bounded highlighted previews.
4. Inspect local Codex and Claude session/token observations, separating
   installed skills from invocation/read evidence and mentions.
5. Inspect main and linked worktrees: branch/HEAD, dirty counts, divergence,
   lock/prune state, bounded status details.
6. Find and compare tests and gates by project, kind, subject, medium and
   stage, with purpose, prerequisites, cheaper alternatives and lost coverage,
   measured history versus timeout or unknown cost; retain sanitized imported
   history including failures; launch explicit previewed campaigns.
7. Inspect historical Quartus runs across projects and worktrees (HW).
8. Work offline with deterministic synthetic data and survive unavailable
   authentication, network, repository or session metadata.

## Setup and launch

Python 3.11+, git, an authenticated `gh` for the GitHub host, Textual 0.89.1
pinned in [requirements.txt](../../../tools/dashboard/requirements.txt):

```sh
python3 -m venv workdir/dashboard/venv
workdir/dashboard/venv/bin/pip install -r tools/dashboard/requirements.txt
./tools/dashboard/dashboard.py
```

`bin/dashbord` and `bin/dashboard` open it without flags
([launchers](../launchers/SPEC.md)). The checkout comes from the script
location; its `origin` gives the HTTPS repository (HTTPS, `ssh://` with port,
and `git@host:owner/repo.git`; path exactly `OWNER/REPO`, trailing `.git`
removed; SSH ports are not web ports). Other remotes need `--project
https://host/owner/repo`; invalid origins give an actionable error without
contents or credentials; discovery is read-only git with a 5 s bound, no fetch.
Without Textual it re-executes once through `workdir/dashboard/venv/bin/python`
of this checkout, then the main checkout, preserving arguments; it installs
nothing; `--help` needs neither Textual nor an origin; a broken dependency in
the selected environment reports its import failure.

| Option | Contract |
| --- | --- |
| `--demo` | Deterministic synthetic data; no origin, authentication or local collection; cannot launch or extract. |
| `--root PATH` | Checkout and local telemetry/worktree scope; omitted `--project` uses its origin. |
| `--project URL` | Bypasses origin discovery. |
| `--ref` | Default `origin/main`; no implicit fetch; the resolved SHA is shown; never silently the author branch; missing refs make committed metrics unavailable and worktree base comparisons N/A. |
| `--days {7,30,90}` | Default 7; `w` cycles. |
| `--pages 1..10`, `--links 1..100` | Defaults 3 and 50. |
| `--refresh SECONDS` | Default 300; 0 disables automatic refresh; else ≥ 30. |

## Presentation

Navy surfaces, cyan metrics, violet borders, green delivery accents;
`NO_COLOR` respected. Keys: `1` Overview, `2` Issues, `3` PRs, `4` Repository,
`5` Agents, `6` Worktrees, `7` Tests & Gates, `8` HW, `w` window, `r` refresh
active tab, `R` refresh all, `/` filter, `q` quit; arrows navigate, Enter opens
a record, Escape closes; Tab leaves inputs; mouse and Tab work on tabs and
controls; the tab bar scrolls. Below 95 columns cards use two columns and
charts stack; overview and details scroll; tables scroll horizontally. Cards
read "Loading…" until a source returns; "unavailable" only after an error. An
open detail keeps its original snapshot through refreshes (issues, PRs, files,
sessions, worktrees, gates).

**Overview.** Six cards: observed issue/PR states, linked delivery median,
reachable commits, regular files, text LOC. Charts label ranges, units and
sample counts (integer counts with thousands separators; only delivery hours
have one decimal). The window line names the bounds and one of eight bucket
spans (21 h for 7 days, 3.75 d for 30, 11.25 d for 90), repeated in bucketed
units; when the earliest root commit is inside the window it says when history
begins and charts note samples before it.

**Issues and PRs.** Case-insensitive number/title/state text (leading `#`
ignored; issue text also matches labels), a state selector, and all dates or
creation within the window; selectors share one row under the filter. Issue
states open and closed (default Open); PR states open, merged (non-null
`merged_at`) and closed (without merge), default All, drafts open and marked.
The Issues tab adds a Labels column and a label selector ("All labels" plus
every observed label, sorted, from collected records; no extra request; a
selection survives refresh while observed). Details show labels, descriptions
and created/updated/closed/merged timestamps (observations, not a state
timeline; reopening is not reconstructed).

**Repository.** File-type counts and bars plus the directory tree of the
selected commit; previews read the stored blob (never a working file),
syntax-highlighted, at most 2,000 lines with labelled truncation; blobs over
128 KiB, NUL-containing or non-UTF-8 get an explanation; symlinks and
submodules excluded.

## GitHub metrics

`gh api --hostname HOST` with existing authentication; URL HTTPS
`https://HOST/OWNER/REPO` without credentials, query or fragment. Read-only
REST `GET` `repos/OWNER/REPO/issues` and `repos/OWNER/REPO/pulls`
(`state=all&sort=updated&direction=desc`, 100 rows per page, `--pages` pages; a
final full page marks partial coverage; PR rows in the issues list are dropped
but count toward its bound), plus one GraphQL query per checked merged PR
reading `pullRequest.closingIssuesReferences` (the first `--links` merged PRs;
≤ 100 references, more marks partial). Records normalize to `number`, `id`
(node ID), `repo`, `title`, `state`, `draft`, `created_at`, `updated_at`,
`closed_at`, `merged_at`, `url`, `body`, label-name `labels`; issues and PRs
share one `#N` space per `OWNER/REPO`; merged is derived. No CI checks, Actions
runs or reviews.

State counts describe fetched records. Created and merged charts count
timestamps in eight equal buckets in the inclusive UTC window; closed/reopened
backlog is not inferred. A delivery sample is `PR.merged_at -
issue.created_at` in hours from an explicit closing relationship (merged PRs
with valid timezone-aware timestamps, nonnegative); each issue node ID keeps
its earliest observed linked merge (cross-repository included; partial link
coverage may miss the true earliest). Median and histogram use samples merged
in the window, with sample size; empty is N/A; the sparkline is chronological
samples, never zero-filled. Bins: <6h, 6–24h, 1–3d, 3–7d, ≥7d.

## Committed git metrics

Commits: all reachable from the resolved ref. Files: regular blobs (binaries
included; symlinks and submodules excluded; each path counted). Type: lowercase
last suffix or `(no extension)`. LOC: Python `splitlines()` of strict UTF-8
without NUL (blanks and comments included; empty 0; final unterminated line
counts); binary or non-UTF-8 files add no LOC; LFS pointers are text. Working
changes never count. Eight UTC snapshot boundaries span the window; at each
`git rev-list --first-parent --before` picks the commit whose tree and
reachable commits form the sample; before the first commit of a full history
the repository is empty. Full clones report the earliest root-commit time as
the history start (the demo uses a synthetic one); shallow clones are labelled
incomplete (no history-begins line), with pre-history samples unknown and
omitted. Each snapshot reads ≤ 64 MiB of unique blobs, else the source is
unavailable or stale.

## Local worktrees

[Collector](../../../tools/dashboard/worktrees.py)
`collect_worktrees(root, ref="origin/main") -> dict` uses `git worktree list
--porcelain -z` (also from a linked checkout). Each existing path must resolve
to that exact root and the common Git directory before status is read; reused
directories, missing metadata and inaccessible paths are unknown, never clean;
missing registered paths stay visible; bare entries have no status;
NUL-delimited parsing keeps spaces, newlines and rename boundaries; invalid
UTF-8 is replaced for display; paths passed to git keep byte identity.

| Item | Contract |
| --- | --- |
| View | `6` focuses the table; `/` searches branch, location, path, status and flags. Branch, status, counts, location lead the table (scrollable at 120×40 and 80×24). Location relative to the main checkout (`.` itself; absolute outside). Detached shows `detached @` and 12-hex HEAD. A checkout strictly inside another worktree (for example a review snapshot under `workdir/`) is `nested`; a dot marks `--root`. Enter shows path, location, HEAD, upstream, comparisons, lock/prune reasons, failures and bounded changed paths. Filter and selection survive refresh; independent of the window. |
| Counts | Path entries, not lines: staged and unstaged are porcelain v1 index and worktree columns (a path in both counts twice); untracked individually (ignored excluded); conflicts only as conflicts; a rename is one entry; submodules per porcelain. Conflicted beats dirty; clean needs a complete successful status with all counts zero; failure or overflow makes all counts N/A. Detached and unborn explicit; locked and prunable independent, reasons from git. |
| Divergence | Ahead/behind against `--ref` and a configured upstream, both resolved to commits, local objects only; missing upstream is N/A; an unavailable target, missing base or failure is N/A with reason and partial coverage; unborn has none; no fetch (remote refs may be old). |
| Bounds | Independent background source; optional index locks, fsmonitor and untracked cache disabled; no network, mutation, diff or content loading (git may read files for status); stderr discarded. 30 s source budget, 5 s per worktree, 2 s and 1 MiB stdout per command (over-budget killed and reaped; overflow fails that observation; discovery overflow fails the source keeping the prior snapshot stale); ≤ 128 entries inspected, ≤ 100 changed paths retained per row (shown/total labelled, counts complete); per-worktree failures isolated; budget exhaustion leaves the rest unknown. Non-atomic snapshot. |

## Tests and gates

The `7` catalog is passive: command text is never executed by display.

**Sources.** The background [collector](../../../tools/dashboard/catalog.py)
reads the checkout's working files (not `--ref`):

| Source | Contract |
| --- | --- |
| `cfg/targets.json` and ≤ 32 explicit non-recursive `project_registries` | Native/cocotb test and compile entries; registry descriptions, sources, modules and timeouts authoritative; expected-failure targets labelled; a command is not a PASS promise or authorization. ≤ 2,000 targets per registry. |
| Static `test_*.py` under `tools/` and `src/*/tools/` | Suite candidates with docstring purpose and a suggested discovery command; never imported; fixtures, hidden directories, workdir, symlinks and pycache excluded; ad-hoc scripts, project DV suites, pytest discovery and individual cases not claimed. ≤ 32 project directories, 512 visited directories, 2,048 entries each, 8 MiB parsed content. |
| [Gate guidance](../../../cfg/dashboard-gates.json) | ≤ 128 curated family exemplars (lint, integration/full Linux boot, software/image build, Quartus elaboration/map/fit/timing, physical boot/TUI) linking owners, prerequisites and cheaper checks with lost coverage; deliberately partial. |
| [Observations](../../../cfg/dashboard-observations.json) | Imported history, below. |
| Local run records | `workdir/dashboard/runs/*.json` and the build tool's SQLite history, below. |

Inputs are regular UTF-8 files ≤ 1 MiB (symlinks, special files and escaping
paths refused); missing or malformed inputs label partial coverage without
hiding other sources; no workdir evidence scans; a bounded read-only git
command finds the shared database; snapshots are non-atomic. The shared
membership pass also discovers direct unittest DV oracle modules (not imported;
512 directories, 2,048 entries each, 1 MiB per source, 8 MiB total; exceeding a
budget marks membership unavailable).

**Table.** Columns: Name (capped, ellipsis), Latest (HH:MM:SS), Result, Command
(exact display-only command or "not standalone", long commands keep their end
behind a leading ellipsis), Stage, Medium, Kind, Project, History, Local,
Profile (latest target/tool profile); the first four fit 120 columns; details
hold full values. Regression columns: owning area, configured exclusive level,
budget status, debt issues/owner from the runner's validated catalog
(searchable; area, level, owner, budget sortable). Search combines terms across
name, project, kind, purpose, occasion and subject tags (software, hardware,
FPGA). Selectors: project/area and level (all seven areas and five levels even
when empty; pending measurements, physical authorization and aliases are
separate choices, never invented levels), stage (default "No compile", which
hides compile rows and says how many; "All stages" and "compile" selectable),
medium (host, simulator, FPGA; Quartus compilation is host), result, sort
(name, project, kind, duration, purpose, latest result, debt issue, median,
range; header clicks for Name, Latest, Kind, Project; missing values last both
ways; `N/A` is not zero). Selections survive refresh; changing a filter runs
nothing. Below 32 rows or on narrow terminals secondary filters collapse
behind Filters (a wide short pane keeps data visible; wide tall restores);
controls work at 120×40 and 80×24; the command strip is one row with both full
commands on hover. Enter or click opens scrollable details.

**Regression commands.** The selected area/level shows explicit plan and run
commands (all levels: `all-tests`); search, stage, medium and result filters
affect only the table. Pending, physical and alias views show the inventory
command and say they are not runnable; an alias says `alias (not scheduled)`.
Per-entry time cannot prove a whole-level budget: the local recorder supplies
campaign cost only when a campaign selected exactly one area/level and its
membership digest matches the current group; correctness and `within budget`
/ `OVER BUDGET` are reported separately (an overrun can PASS); incomplete,
failed, mixed, subset or changed-membership records leave `whole-level evidence
pending`; read bound 1,000 campaigns in 90 days. Without regression metadata,
source-owned rows keep known areas for browsing, shared registry ownership
stays unassigned, nothing is inferred, the tab shows DEGRADED with the
validation reason (also a tooltip) and run previews are disabled until a
successful refresh restores them (filters kept). Empty selections say no gates
match.

**Durations** use `HH:MM:SS` everywhere (hours never wrap; round half up: 0.1 s
→ 00:00:00, 0.5 → 00:00:01, 90061 → 25:01:01); details keep exact seconds;
stored values, sorting and statistics keep the original numbers; unknown is
N/A.

### Observations and history

| Source | Contract |
| --- | --- |
| Committed `cfg/dashboard-observations.json` | ≤ 4,096 records, ≤ 32 per gate, within 1 MiB (provenance never truncated). Fields: catalog `id`, unique per-gate `run_id`, 40-hex `revision`, UTC `recorded_at` (import), UTC `observed_at` (run, or null), command, evidence reference and its 64-hex SHA-256, scope/limitations, `result` PASS/FAIL/TIMEOUT/incomplete/unknown, `cache` cold/warm/unknown, `tool_profile`, ≤ 16 nonnegative numeric `metrics`, `total_s`, `build_s`, `execution_s` (finite nonnegative or null; components ≤ total; never derived by subtraction). Latest is import order (recorded UTC then run ID, parsed not lexical). Invalid input makes all durations N/A with an explanation. Every record must resolve to a catalog row on a clean checkout (tested). |
| Local JSON `workdir/dashboard/runs/*.json` | ≤ 512 files ≤ 64 KiB in name order, exactly the importer record shape with `result` and `total_s`; invalid, oversize or symlinked files counted in a note and skipped; a committed gate/run ID wins; an absent gate is noted; `source: local`; Result `PASS (local)`; details label LOCAL UNPUBLISHED RUN RECORD versus HISTORICAL OBSERVATION; never written, moved or deleted (demo uses one synthetic record). |
| SQLite run history | The [build tool](../build/SPEC.md#run-records) records executions (`runrecord.py unittest -s DIR -p MODULE`, `campaign --plan PLAN.json`; `N2A_RUN_DB`; `--runs-dir` rejected; campaigns stop at the first non-PASS). Opened read-only (never created, pruned or repaired); completed records of the last 90 days match exact gate IDs (`source: sqlite`, counted in Local; running entries shown in the live view). `regression:` records map to their gate; direct and orchestration records stay visible with the latest completed outcome taking precedence; timing scope is part of every group (outer and inner never pooled; counts are timing records). Local history wins for matching gates; curated observations are kept and labelled. Schema-2 qualification annotations project the audited profile, clean-build state and preparation-inclusive duration onto the same run identity with `original_observation`, digest and a label, in their own scope; schema 1 stays readable (only the recorder migrates). 2 s query budget, 20,000 runs, 100,000 steps (exceeding shows no partial statistics). Completed named steps appear under each run with result, return code and duration (missing stays N/A); check and build stages are selectable. Raw logs are not loaded. |

Details group history and count/minimum/maximum/median only by exact revision,
tool profile, cache and result (unknown profile/cache records are singletons);
local latest means completion order; median/range columns use the latest
group. Free-text search projects rows onto matching observations (clear search
for full history). Raw evidence is never fetched or reverified; historical
revisions may be unmerged; observations are not current-main claims (the Linux
ROM-to-shell record is a candidate observation, not a qualification of main or
bulk transfer). Historical candidate targets absent from the registry use named
historical gate identities (MMU epoch, MC reset; loader W, late-R, PS2 bus,
atomic-boundary inventory, with W failure and late-R success kept separate;
atomic `INVENTORY_ONLY_NOT_LINT_PASS` is FAIL for the strict command with rc 1
and its warning count, labelled inventory-only); full Quartus compile and
standalone STA costs are separate from native acceptance; an original
acceptance FAIL and later offline replay are separate records; retired modules'
records move to named retired identities (`host-clock-backends`,
`host-display-arithmetic`) with other fields unchanged. Expected-negative tests
keep PASS only with explicit oracle semantics; mixed-profile tests keep both
witness counts. Simulation campaigns use per-case records (no overlapping
total); shared executable hashes show build reuse, not cache state (`cache`
unknown, reuse in `tool_profile`); compiler preparation is its own gate.
Bounded host-module campaigns record post-poll exit-observed elapsed (10 ms
polling, ms rounding, Python startup included, ownership settle excluded) as
`total_s`, `metrics.supervised_elapsed_s` including settle and cleanup, and
`metrics.unittest_reported_body_s`, never pooled with whole-supervisor
durations; skips, zero tests or bad summaries are incomplete; first
FAIL/TIMEOUT and unrun counts are kept; never rerun to refresh the table.

**Importer** ([observations.py](../../../tools/dashboard/observations.py),
stdlib only, separate from collection):

```sh
python3 -B tools/dashboard/observations.py --record workdir/run-metadata.json --evidence workdir/result.json --import-result
# After inspecting the dry-run plan and metadata:
python3 -B tools/dashboard/observations.py --record workdir/run-metadata.json --evidence workdir/result.json --import-result --write
```

Sanitized metadata with the fields above (`evidence_sha256` computed or an exact
pin; `metrics` may be empty; unknown times null; import UTC explicit, never file
mtime). `--import-result` accepts only supervisor JSON PASS/FAIL, boolean
`timed_out` (TIMEOUT) and finite `elapsed_s`; otherwise the result and costs are
attested manually; components are never inferred and nothing is executed.
Metadata and history ≤ 1 MiB, evidence ≤ 16 MiB, symlinks and special files
refused; identical imports are no-ops; conflicts and overflow fail without
eviction; writes are atomic with a pre-write change check (callers serialize);
no git commit, CI collection, raw-log copy, device access or scan; common
private path/credential markers are rejected (authors still review free text);
seeded FAIL records keep original verdicts. Per delivery: inspect terminal
evidence and identity, prepare metadata, import, review and commit the JSON diff
with the delivery.

## Agents and skills

`collect_telemetry(repo: Path, *, codex_home=None, claude_home=None, ...) ->
dict` reads repository-attributed local metadata (worktrees included) from
`$CODEX_HOME/sessions` (or `~/.codex/sessions`) and
`$CLAUDE_CONFIG_DIR/projects` (or `~/.claude/projects`); attribution resolves
the main checkout with `git worktree list` (sibling worktrees in, sibling repos
out). Bounds: 64 MiB per file, 1 GiB aggregate, 5,000 files; missing homes,
malformed records and truncation appear in coverage. The tab shows coverage,
session counts, token categories, UTC daily trends, session metadata (filtered
by start in the window; unknown starts visible) and skill evidence; top totals
cover all history and say so. Total tokens = uncached input + cache read +
cache write + output (reasoning is a subset of output); missing usage is N/A.
Skill inventory is availability, not use; invocations and skill-file reads are
separate from mentions (Codex has no native invocation tool: reads are the
signal; Codex cache-write counters are zero in observed data). Codex response
IDs and Claude message IDs deduplicate; Codex cumulative fallbacks use deltas
with reset detection; continuation rollouts sharing a session ID are one
session; response IDs dedupe across files including inherited fork responses.
A day with sessions but no counters has null categories and is omitted from the
token chart (a measured zero stays); the session chart includes it. Tokens are
provider counters, not billable spend; no dollar cost is inferred. No
transcript body is shown or exported.

## Refresh and failure

Each of the seven backing tabs owns its snapshot, collection window, in-flight
attempt, last-attempt duration and last success. `r` and the Refresh button
target the active tab; `R` all; mount and each `--refresh` interval request all
seven (0 disables only automatic refresh). Running tabs are skipped, not
cancelled or queued; tabs refresh concurrently. A fixed three-line bar shows
REFRESHING with elapsed time, last duration (HH:MM:SS), last success in UTC with
age (rollback clamps to zero), or never-refreshed; repainted every 250 ms
without collecting. Failures show STALE/FAILED with duration and error (also a
tooltip) keeping the prior snapshot. Partial coverage stays partial; successful
empty lists are valid.

| Tab | Sources |
| --- | --- |
| Overview | GitHub and committed git, published only when both succeed (first-load failure shows unavailable, never a partial aggregate). |
| Issues, PRs | GitHub (each tab separate: refreshing Issues never changes PRs or Overview). |
| Repository | git. |
| Agents | telemetry. |
| Worktrees | local worktree status. |
| Gates | catalog and local records; opening it (`7` or click) also requests its local refresh outside demo. |

Identical in-flight collector inputs may be shared, each tab publishing its own
snapshot. Tab switches do not collect. `w` requests the active tab; every
attempt captures window, ref and time first; tabs collected for another window
show STALE until refreshed. Each git/GitHub subprocess has 15 s within a 120 s
source budget, no retries, stderr never displayed. Failure never turns unknown
into zero.

## Automated run control

Gates adds Run checked, Run regression, Runs / queue and Clear selection.
Space checks a row's stable identity (checked rows survive filters; hidden
ones are counted and listed in preview). Run regression uses the area/level
controls, not text or stage filters. Aliases, unsupported or non-standalone
entries and physical gates are rejected with actionable errors; catalog command
strings are never executed.

| Rule | Contract |
| --- | --- |
| Preview | Exact jobs, effective commands, dependencies, prerequisites, interpreter, timeouts, resource limits and estimated or unknown cost; Back does nothing; only Start submits, with an idempotency key (double clicks cannot duplicate); validation may reject an incomplete all-tests selection; the demo cannot launch. Dirty trees are allowed and marked LIVE WORKING TREE (revision and input identities are evidence, not a snapshot). |
| Queue | One campaign at a time, the shared runner's 4 jobs / 8 CPU workers / 1 heavy inside it. Queued IDs are re-resolved; changed commands, configuration or prerequisites pause for Review changes and renewed confirmation. Missing prerequisites and dependency failures stay explicit incomplete coverage; independent jobs continue; pending entries with finite timeouts may launch without level publication. |
| Runs view | Campaign rows, a job table (status, active stage, elapsed HH:MM:SS, typical duration), Space or Stages expands recorded stages (uninstrumented stages say unavailable; counts are completed/total, never invented percent). One selected job's log pane (maximizable) with Follow/pause, case-insensitive search of the retained tail and Copy (terminal clipboard; else the recorded path); UI retains ≤ 256 KiB and 2000 lines while the runner keeps the full log under workdir; control sequences stripped (no markup or command injection); no stdin; missing logs reported. |
| Stop, cancel, retry | Stop after active jobs blocks admissions; Cancel now requests bounded cleanup of verified owned processes (survivors stay explicit and keep resources); Retry failed opens a fresh preview keeping original records; interrupted or unknown outcomes are never replayed. |
| Detachment | Closing a view or the dashboard disconnects presentation; the detached supervisor continues and a new dashboard attaches by campaign identity. Supervisor death or reboot shows INTERRUPTED/unknown with evidence and needs manual recovery (no reconciliation or replay); uncertain ownership blocks conflicting work. Recording errors are shown apart from tool outcomes. |

## Physical actions

A separate Physical Actions catalog that never enters automated selections,
levels, all-tests or Retry. Selecting an action and a local binding file only
previews; **Approve physical actions** confirms one exact plan at campaign
launch; opening, refreshing or closing grants nothing; the run view is reused
(no second device controller). The shared programming adapter in `tools/build`
serves this dashboard and the Linux console; the
[build contract](../build/SPEC.md) owns execution, ownership, receipts,
history and safe-boundary cancellation; no generic recipe or self-hashed
approval substitutes a registered action. Flash programming, power cycling,
synthesis, file transfer and Linux reload are not implied; unsupported actions
are disabled with a reason; availability is not device access, freedom or
qualification; fake-device tests are not physical safety; nothing here
authorizes a live action.

| Action | Owner, resources | Effects | Required evidence | Cancellation |
| --- | --- | --- | --- | --- |
| Program approved SRAM image | Shared adapter; exact JTAG cable and associated UART | Replaces the running image; loses the Linux session and volatile files | Exact device and ordered chain, pinned SOF/tools/helper, exclusive native ownership, qualified adapter | Finish the active operation; stop later actions; deadline keeps UNKNOWN ownership |
| Warm reset | Project reset adapter, not yet registered | Defined by the project's reset contract | Unavailable until a qualified action is registered | Unavailable |

The local binding holds exactly `programmer` (the adapter's pinned
specification) and a canonical `uart` COM identity. Preview reads and hashes
bounded regular files without JTAG discovery or UART access (device and
ownership stay explicitly unobserved; a missing cooperative record is not
proof of freedom) and binds the fresh campaign output identity, ordered argv,
tools, image, helper, binding bytes, resource identities, deadlines and
disruptive effects (including possible serial-driver line-setting restoration
on open/close; no UART data or modem commands). Execution rechecks actual
ownership, device identity and bytes; a mismatch needs a new preview and
approval, never retry. An unobserved resource permits conditional approval for
bounded exclusive acquisition and identity checks before programming; busy,
unresolved or quarantined ownership rejects the launch (not revived later).
JTAG policy: a declared exclusive bench session (no other JTAG tools running or
started), plus shared dashboard/TUI ownership and an exclusive native UART
handle, bound by its policy digest; an unrelated client may make Quartus wait
and its deadline leaves UNKNOWN ownership instead of killing the programmer.
A busy resource rejects the launch (never waits or takes over the TUI).
Cancellation requests the adapter's safe boundary. Acquisition records its
supervisor PID/start/boot identity while PREPARING; a dead owner records
INTERRUPTED/UNKNOWN keeping all claims (no probe, release or replay);
cancellation during preparation does not claim closure; once queued it
dispatches close-only cleanup of the exact reservation. Terminal history is
committed before native closure and final guard release; unproven cleanup keeps
UNKNOWN and blocks conflicting work (not independent CPU work); generic POSIX
recovery cannot release physical ownership. Live output drains all final native
log bytes before a terminal result; drain failure, replaced/truncated or
non-regular logs are recording failures.

## HW browser

[hw_data.py](../../../tools/dashboard/hw_data.py) owns discovery, parsing,
filtering and atomic JSON storage; [hw_ui.py](../../../tools/dashboard/hw_ui.py)
presentation. `8` selects HW. Collection happens only on entry, its Refresh,
active `r` or `R` (never the periodic refresh); browsing, filtering, reopening
and refreshing never invoke Quartus. `/` reveals Filters before search. The demo
has deterministic rows and cannot extract. An animated indicator shows
discovery, report loading and extraction (cleared on finish, failure or cancel;
the newest selection keeps feedback). The details pane grows 4–16 rows with
the terminal while keeping ≥ 3 table rows at 80×24 (compact one-line summary,
Expand for full).

**Discovery** reads main and registered worktrees' workdirs plus added
folders, excluding tool environments, compilation internals and HW's own
output; recognizes Quartus project/map/fit/sta report folders and manual report
folders (coalescing `output_files` with its run); ≤ 50,000 directories, ≤ 64 MiB
per report. Project → Build → Stage selectors open the newest run, latest stage
and Summary (reopen deliberately selects Summary and newest; `last_view` is
metadata only). Run labels show status and UTC report/input modification time
(not compilation start); date and status filter runs; missing revision is
explicitly unavailable (recorded run/manifest metadata supplies it, never live
HEAD). Successful compilation is not hardware acceptance.

**Parsing.** Quartus ASCII semicolon tables, key-value stage summaries and
`Type/Slack/TNS` blocks; counts, capacities, hierarchy names, RAM dimensions
and slack are normalized with original fields and source hashes kept. Resource
ratios need resource labels and numeric usage (version/date text never becomes
utilization); synthesis estimates may lack capacity; Map uses synthesis reports,
fit/sta hierarchy and RAM use fitted evidence; repeated exported rows dedupe by
full hierarchy identity without summing parents and children; parenthesized own
usage kept, missing own null; RAM hierarchy may omit the top entity and matches
by component boundaries only. Corners normalize display and filename names
(`Slow 1200mV 85C Model`, `slow_85`); clock/check/corner/slack observations
dedupe; TNS sums available summary rows (not unique endpoints; missing stays
unavailable); minimum pulse-width summaries included; paths (setup, hold,
recovery, removal) include positive slack, sort by ascending slack, keep
launch/latch clocks, endpoints and full delay tables; historical sample panels
add no paths to new 20-path samples; global timing or hardware acceptance stays
unavailable unless reported, never derived from samples.

**Views.** Summary, Hierarchy (inclusive totals, own usage where reported, tree
plus ranked table), RAMs (modes, clocks, width/depth, init files), Timing
(clock/check/corner summaries, TNS, sampled paths with delay steps), Settings
(device, family, version, entity and searchable recorded settings with
provenance), Diagnostics (warnings, errors, unconstrained paths, ignored
constraints, check-timing, kept apart from timing acceptance). Resource bars
separate usage from capacity; unavailable values give a reason. Filters: text
over retained fields; check, corner, launch and latch clock, row kind; numeric
min/max on a chosen column; **Violations only** = strictly `slack < 0`; any
column sorts numerically or lexically both ways, missing last; presets most
M9Ks, most logic, worst slack; Show RAMs / Show Paths for a selected subtree and
Clear subtree (paths match either endpoint; incoming, outgoing, internal
directions). Per-view filters and sort, project, added folders, run filters and
subtree persist. CSV exports filtered/sorted rows; JSON exports parsed run
statistics and provenance; default `exports/`.

### Explicit extraction and process ownership

**Extract Reports** previews a report-only action on an existing compiled
database; **Start** runs it.
[hw_extract.py](../../../tools/dashboard/hw_extract.py) requires exactly one
`.qpf` and compiled `db/`; complete repository stages (`inputs.json`, `src/`)
keep relative RTL/SDC/ROM references; a standalone project with parent-relative
references is refused. Preview names tool version/hash, recipe, compiled/staged
input identity, scope, command, timeout, temporary output and destination; its
version probe is explicit (no passive probing). Tool: `HW_QUARTUS_STA`, else the
first existing `quartus_sta` in `QUARTUS_BIN`, `PATH`,
`~/intelFPGA_lite/25.1/quartus/bin`, then WSL Windows
`/mnt/c/altera_lite/25.1std/quartus/bin64/quartus_sta.exe` (the
[host BKM](../../bkm/bkm_host.md) order); native tools run through
`hw_posix.py`, a Windows `.exe` through `hw_native.py` (`HW_NATIVE_PYTHON`
selects the native Python).

| Step | Contract |
| --- | --- |
| Admission | One shared extraction lock; re-enumerate the complete input set and tool hash before cache reuse or copying; the preview pins a per-file SHA-256 manifest by stage-relative path. Early validation, lock or guard failures record a visible failed state; cancel before reuse or copy records cancelled. |
| Copy | Full stage into `workdir/dashboard/hw-extraction/extract-<id>/` of the launching worktree; cancellation and a 600 s bound checked between files; the copied manifest must equal the preview's (and originals are rechecked) before the Tcl is added or Quartus starts. |
| Run | Generated report-only Tcl, `quartus_sta -t hw_extract.tcl` (never map, fit, assembly or programming), 600 s, cancellation checked before launch. Exports resource and settings panels, clocks, clock transfers, applied and ignored SDC, unconstrained and check-timing diagnostics, per-clock summaries and up to 20 worst full paths per setup/hold/recovery/removal at every available corner; unsupported commands are diagnostics, never zero. |
| Publish | Re-enumeration rejects added, removed or modified inputs and changed tools; a missing completion marker or nonzero exit prevents publication; provenance stores the pinned manifest. Failed or cancelled attempts keep prior results; identical run/input/recipe/tool reuses the completed extraction (repeat Start invokes nothing). |
| Ownership | [hw_native.py](../../../tools/dashboard/hw_native.py) creates the tool suspended, assigns a non-breakaway kill-on-close Job Object, resumes, inherits explicit log handles, waits for zero active processes; cancel or timeout terminates the job and its Windows descendants. [hw_posix.py](../../../tools/dashboard/hw_posix.py) reuses [process_worker.py](../../../tools/build/process_worker.py) in a separate process for subreaper/pidfd ownership. Logs display bounded and sanitized, full bytes in the attempt directory. Closing the dashboard cancels and waits. A persistent `extraction-owner.json` blocks new work until terminal descendant ownership is proven by manual verification (never auto-recovered). |

### Persistent HW outputs

Main checkout `workdir/dashboard/hw/` (via read-only `git worktree list`), shared
by worktrees: the owner-authorized exception to disposable output (local,
ignored, never committed): `snapshots/` (normalized statistics), `reports/`
(completed extraction bytes, published by directory rename), `exports/`,
`preferences.json`; atomic writes; nothing deleted on exit, refresh or worktree
cleanup. Snapshot keys include run path and content identity, stage, recipe and
tool version; extraction identity includes the full staged inputs and database
(a changed database with identical reports invalidates reuse; older extraction
is kept with a regeneration notice). Unchanged runs reuse stored data without
Quartus; vanished originals use saved statistics and reports; stage identity
keeps timing extraction from replacing a synthesis estimate; parser fixes
reparse retained reports without Quartus.

## Tests

```sh
PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python -m unittest discover -s tools/dashboard -v
PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python -m unittest discover -s tools/dashboard -p 'test_hw*.py' -v
env -u NO_COLOR PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python tools/dashboard/capture.py --demo --refresh 0
env -u NO_COLOR PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python tools/dashboard/capture.py --project https://github.com/OWNER/REPO --refresh 0
```

| Test | Coverage |
| --- | --- |
| [test_dashboard.py](../../../tools/dashboard/test_dashboard.py) | Timestamp and duration boundaries, bucket spans, 7-day default, range formatting, history-begins label, Open default and label selector (observed options, combined filters, retention and fallback), multiple-PR dedupe, normalization and closing-link bounds, URL validation, pagination limits, empty and invalid responses, sanitized errors, committed content and binary handling, early empty history, filtering, selection, resize, window switching, refresh, quit, stale retention. |
| [test_refresh.py](../../../tools/dashboard/test_refresh.py) | Controlled events, fake collectors and clocks: independent snapshots, shared GitHub transport, active/all shortcuts, atomic Overview failure, elapsed and failed durations, clock rollback, window drift, cancellation, Gates click entry and re-entry suppression, initial loading/failure/retry, 80×24 controls. |
| [test_launcher.py](../../../tools/dashboard/test_launcher.py) | Script-location defaults, remote conversion and refusal, overrides, demo, bounded discovery, environment fallback without recursion or installation. |
| [test_worktrees.py](../../../tools/dashboard/test_worktrees.py) | Temporary repositories and headless UI: discovery, location and nesting (main, outside, nested snapshot, spaces), detached labels, rename/space parsing, status categories, conflicts, divergence, detached/unborn, missing upstream/base, lock/prune/missing/replaced worktrees, unchanged index metadata, timeout and output limits, status failure, detail truncation, keyboard/filter/detail/resize, selection retention, unavailable/stale/empty states; demo runs no git. |
| [test_catalog.py](../../../tools/dashboard/test_catalog.py) | Bounded malformed or missing sources, provenance refusal, numeric/N/A sorting, filtering, refresh, modal retention, both sizes; `GatesView` mounted with its real stylesheet; a real-checkout test requiring validated membership and Linux rows; failure/recovery (area retention, disabled run controls, diagnostics, empty feedback) at 120×40, 80×24 and 108×25; historical observation tests sharing one read-only catalog per class (exact revision/evidence hashes, result and cost bounds, identity checks). |
| [test_telemetry.py](../../../tools/dashboard/test_telemetry.py) | Synthetic attribution, deduplication, partial records, skill evidence, continuation and replay safety. |
| [test_hw.py](../../../tools/dashboard/test_hw.py) | Resource ratios, inclusive/own hierarchy, RAM properties, positive and negative timing, delay text, corner normalization, subtree boundaries and direction, filters and sort, stage separation, duplicate panels, changed compiled input, CSV/JSON persistence, added/removed/modified inputs in cached and uncached preview, changed tool bytes, copy validation, post-execution input additions without publication, isolated copies, cancel during copy, Linux worker and logs, duplicate-start reuse, failed publication, unresolved ownership. |
| [test_hw_ui.py](../../../tools/dashboard/test_hw_ui.py) | Selection, filters, subtree actions, exports, details, demo, Dashboard navigation at 80×24, `/`, strict violations, manual-only refresh. |
| [test_hw_native.py](../../../tools/dashboard/test_hw_native.py) | Opt-in (`HW_NATIVE_TEST_PYTHON`): a harmless parent/child heartbeat, inherited logs, cancelled job, zero descendants; no hardware. |

Tests run interaction sequences once and resize the same app for layouts,
reuse one app across modal types with fresh snapshots, wait on collector events
and readiness, and keep the application's real timer interval. Asyncio debug
messages about callbacks over 100 ms are retained scheduling diagnostics, not
failures or performance qualification; exceptions, failed assertions and other
warnings still fail. The [capture helper](../../../tools/dashboard/capture.py)
runs a 120×40 headless UI writing `workdir/dashboard/{demo,live}.svg` and a
summary JSON without issue bodies or raw telemetry, exiting nonzero on source
errors. Real native extraction is qualified separately against a copied
compiled database (inputs and reports unchanged, parsed facts equal to the
originals, saved reuse without Quartus); none of this is physical evidence.
