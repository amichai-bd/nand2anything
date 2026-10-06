# Repository observatory specification

## Setup and launch

Requires Python 3.11+, git, an authenticated `gh` for the selected GitHub host,
and Textual 0.89.1 pinned in [requirements.txt](../../../tools/dashboard/requirements.txt).
Run from the active repository worktree:

```sh
python3 -m venv workdir/dashboard/venv
workdir/dashboard/venv/bin/pip install -r tools/dashboard/requirements.txt
./tools/dashboard/dashboard.py
```

The repository-local entrypoints `bin/dashbord` and `bin/dashboard` open the
same dashboard without flags; the [launcher contract](../launchers/SPEC.md)
owns their discovery and cancellation behavior, and the explicit arguments
below are unchanged.

The executable launch command requires no flags. The default checkout is found
from the script location, not the caller's working directory. The selected
checkout's `origin` determines the HTTPS GitHub repository; HTTPS, `ssh://` (including
an SSH transport port), and `git@host:owner/repo.git` forms are supported.
The path must be exactly `OWNER/REPO`; a terminal `.git` is removed. SSH ports are not
web ports; unusual web endpoints, unsupported/local remotes or absent origins
require explicit `--project https://host/owner/repo`. Invalid origins produce
an actionable error without displaying remote contents or credentials. Discovery
uses read-only Git with a five-second command bound, never a fetch.

If the current Python lacks Textual, the launcher tries the existing
`workdir/dashboard/venv/bin/python` in its checkout, then the main checkout for a
linked worktree. It re-executes at most once, preserving arguments; absent/broken
environments fail with setup instructions. It never installs or downloads packages.
`--help` does not require Textual or a valid origin. An already selected environment
with a broken dependency reports its import failure rather than retrying.

Use `--demo` for deterministic synthetic data without origin discovery,
authentication or local session collection. `--root PATH` overrides the checkout
and local telemetry/worktree scope; omitted `--project` then uses that checkout's
origin. Explicit `--project` bypasses origin discovery. `--ref origin/main` is the default. No implicit fetch occurs: the displayed
resolved SHA is the local observation. Never substitute the author branch for
main silently. Missing refs make committed metrics unavailable and worktree base comparisons N/A;
local worktree status remains independently available.

`--days {7,30,90}` defaults to 7; `w` cycles 7, 30, 90 from the current value. `--pages 1..10` defaults to 3;
`--links 1..100` defaults to 50. `--refresh SECONDS` defaults to 300; zero disables
automatic refresh and nonzero intervals must be at least 30 seconds.

## Interaction and presentation

Navy surfaces, cyan metrics, violet borders and green delivery accents distinguish
views. The terminal's `NO_COLOR` preference remains respected. Six metric cards
show observed issue/PR states, linked delivery median, reachable commits, regular
files and text LOC. Charts label ranges, units and sample counts; count ranges
are integers with thousands separators and only delivery hours carry one
decimal. The window line names the window bounds and the span of one of the
eight chart buckets (21 h for 7 days, 3.75 d for 30, 11.25 d for 90); bucketed
chart units repeat that span. When the earliest reachable root commit lies
inside the window, the window line states when committed history begins and
each snapshot chart notes how many samples precede it. The footer
shows navigation: `1` overview, `2` issues, `3` PRs, `4` repository, `5` agents,
`6` worktrees, `7` Tests & Gates, `8` HW, `w` cycles windows, `r` refreshes the active tab,
`R` (Shift+R) refreshes all tabs, `/` focuses the table filter, `q` quits.
Tab titles are Overview, Issues, PRs, Repository, Agents, Worktrees, Gates and HW; the tab bar scrolls when necessary. Issue and PR selectors share one row under
the filter input so the tables keep their height. Until a source has returned
or failed, its cards read "Loading…"; "unavailable" appears only after an error.
Text inputs consume ordinary typing; Tab leaves an input to navigate globally.
Arrow keys navigate tables/tree, Enter opens a selected record, Escape closes
its detail screen. Mouse and Tab navigation work on tab labels and controls.
Below 95 columns cards use two columns and charts stack vertically; overview
and details scroll. Tables scroll horizontally when content exceeds the viewport.

Issue/PR filtering combines case-insensitive number/title/state text (a leading
`#` is ignored), a state selector, and either all dates or creation within the
selected window. Issue states are open and closed; PR states are open, merged
and closed, where merged means a non-null `merged_at` and closed means closed
without merging. Draft PRs remain open and are marked draft in details. The Issues tab
defaults to Open and adds a label selector and a Labels column; the PR tab
defaults to All states. Label options are "All labels" plus every label
observed on the fetched issues, sorted, from the GitHub issue records already
collected; no extra request is made and labels are never edited. Issue text
filtering also matches label names. A selected label survives a refresh that
still observes it and otherwise falls back to All labels. Detail views show
labels, available descriptions and created/updated/closed/merged timestamps. These are
lifecycle timestamp observations, not a complete state-event timeline: reopening
cannot be reconstructed reliably from current closed timestamps.

Repository view provides file-type counts and relative bars plus a directory tree
from the selected commit. Preview resolves the stored blob OID, never a working
file. Text is syntax-highlighted; blobs over 128 KiB, NUL-containing content and
non-UTF-8 blobs receive an explicit unavailable explanation. At most 2,000 lines
are displayed, with truncation labeled. Symlinks and submodules are excluded.

## GitHub metric definitions and coverage

`gh api --hostname HOST` uses existing CLI authentication; the URL must be HTTPS
`https://HOST/OWNER/REPO` without embedded credentials or query/fragment.
Collection makes read-only REST `GET` calls to `repos/OWNER/REPO/issues` and
`repos/OWNER/REPO/pulls`, plus one GraphQL query per checked merged PR reading
`pullRequest.closingIssuesReferences`. List calls use `state=all` and
newest-updated ordering (`sort=updated&direction=desc`). Pagination is explicit
with 100 rows per page; reaching the final full page conservatively marks partial
coverage. The REST issues list also returns pull requests; those rows are
discarded from Issues but still count toward the issue list's page bound. Closing
relationships are checked for the first `--links` merged PRs in that order. Both
lists obey `--pages`; each closing query reads at most 100 references and marks
partial coverage when GitHub reports more.

Collectors normalize GitHub records to `number`, `id` (GraphQL node ID),
`repo`, `title`, `state`, `draft`, `created_at`, `updated_at`, `closed_at`,
`merged_at`, `url`, `body` and label-name `labels`. Issues and PRs share one
`#N` number space per repository; the repository is identified by its
`OWNER/REPO` name. GitHub reports merged PRs as closed with `merged_at` set, so
the dashboard derives the merged state. An explicit closing relationship is a
`closingIssuesReferences` entry: an issue GitHub closes when the PR merges, from
closing keywords or manual linking. The dashboard does not collect CI checks,
Actions runs or PR reviews; delivery metrics need only issue, PR and closing data.

State counts describe fetched records, never estimated project totals. Issue
created and PR merged charts count observed timestamps in eight equal-duration
buckets within the inclusive UTC window. Closed/reopened backlog is not inferred.

A delivery sample is `PR.merged_at - issue.created_at`, in hours, from an explicit
GitHub closing relationship. Only merged PRs with valid timezone-aware timestamps
and nonnegative durations qualify. Each global issue node ID contributes its earliest
valid observed linked merge, including cross-repository issues. Multiple-PR handling
is therefore deterministic but partial link coverage may miss the true earliest
merge. The overview median and histogram include samples whose merge is within
the window and show sample size. Empty timing is N/A. The delivery sparkline is
chronological observed issue samples, not uniformly spaced time; missing samples
are never filled with zero. Histogram bins are <6h, 6–24h, 1–3d, 3–7d and ≥7d.

## Committed git metrics

Current commits count all commits reachable from the resolved ref. Files count
regular git blobs, including binaries and excluding symlinks/submodules. Each
path counts even if several paths share one blob. File type is the lowercase
last suffix, or `(no extension)`. Physical text lines use Python `splitlines()`
on strict UTF-8 content without NULs, including blanks/comments. Empty files
have zero lines; a final unterminated line counts. Binary/non-UTF-8 files count
as files but contribute no text LOC. Git LFS pointers are committed text, not
downloaded payloads. Working modifications never affect these metrics.

Eight evenly spaced UTC snapshot boundaries span the selected window. At each,
`git rev-list --first-parent --before` selects the available first-parent commit;
tree files/LOC and all commits reachable from that selected commit form the
sample. Before the first commit of a full history the repository is empty.
The collector also reports the earliest root-commit committer time as the start
of committed history for full clones; the demo uses a synthetic start before
its window. A shallow clone reports no history start, because its parentless
commits are graft boundaries, so the Overview shows only the SHALLOW note and
never a history-begins line or pre-history snapshot count.
Commit timestamps may not reflect wall-clock publication order. Shallow histories
are explicitly labeled incomplete; pre-available-history samples are unknown
and omitted from charts rather than plotted as empty repositories. Each snapshot reads at most 64 MiB of unique
blob content; crossing that limit makes the git source unavailable or stale.

## Local worktrees

The [collector](../../../tools/dashboard/worktrees.py) exposes
`collect_worktrees(root, ref="origin/main") -> dict`. It discovers the main and
linked checkouts using `git worktree list --porcelain -z`, including when launched
inside a linked checkout. Each existing path must resolve to that exact checkout
root and the selected repository's common Git directory before status is read.
Reused directories, missing Git metadata and inaccessible paths are unknown,
never inferred clean. Registered missing paths remain visible. Bare entries have
no working-file status. NUL-delimited worktree and status records preserve spaces,
newlines and rename source/destination boundaries; invalid UTF-8 in displayed
metadata is replaced. Paths passed to Git retain filesystem byte identity.

`6` opens Worktrees and focuses its table; `/` focuses case-insensitive search
across branch, location, path, status and flags, as its hint text says. Branch, status, counts and
location lead the horizontally scrollable table at both 120×40 and 80×24. The
location is the registered path relative to the main checkout (`.` for the main
checkout itself; an absolute path when outside it). A detached checkout shows
`detached @` and its 12-hex HEAD. A checkout registered strictly inside another
registered worktree's path, such as a review snapshot under an issue worktree's
`workdir/`, carries the `nested` flag. A dot marks the selected `--root`
checkout. Enter shows full path, location, observed HEAD, upstream, comparisons,
lock/prune reasons, individual collection failures and bounded changed-path metadata;
Escape closes details. An open detail retains its original snapshot while timer
refreshes and source completions update the underlying dashboard; this also
applies to issue/PR, file and session details. Filter text and the selected path survive refresh when
still present. Empty, unavailable and retained stale results have explicit labels
and snapshot timestamps. This view is independent of the 7/30/90-day window.

Status counts are path entries, not changed lines. Staged and unstaged count the
index and working-tree columns of Git porcelain v1 respectively; a path changed
in both contributes to both. Untracked files count individually, excluding
ignored files. Conflicted entries count only as conflicts, not staged/unstaged.
A rename is one entry; details show its old and new paths. Submodule changes use
Git's porcelain status semantics. Conflicted takes precedence over dirty; clean
requires a successful complete status command with every count zero. Failure or
output overflow leaves all status counts N/A rather than showing partial totals.
Detached and unborn HEADs are explicit. Locked and prunable flags are independent
of cleanliness; Git supplies their reasons.

Ahead/behind are commit counts unique to HEAD/the comparison commit, using local
objects only, against both `--ref` and a configured upstream. Both references are
resolved to commit IDs before counting. Missing upstream is ordinary N/A; a
configured but unavailable target, missing base or command failure is N/A with a
reason and partial coverage. Unborn HEAD has no comparison. No fetch occurs and
remote-tracking refs may be old. Collection is a non-atomic snapshot: concurrent
edits, commits or worktree operations can change observations between commands.

Worktrees are a separate background source, independent of GitHub, committed
metrics and session telemetry. Read-only commands disable optional index locks,
fsmonitor and untracked-cache use; collection performs no network operation,
mutation, diff/content preview or changed-file content loading by the dashboard.
Git itself may inspect working files to compute status. Raw stderr is discarded.
The collector enforces a 30-second source budget, 5 seconds per worktree, 2 seconds
per subprocess and 1 MiB stdout per command. An over-budget subprocess is killed
and reaped; output overflow fails that observation. Discovery overflow fails the
source, retaining any prior snapshot as stale. At most 128 registered entries are
inspected and 100 changed-path entries per row retained for details. Worktree
truncation labels partial coverage; detail truncation labels shown/total while
preserving complete counts from the bounded status output. Per-worktree failures
leave other rows available; budget exhaustion leaves remaining rows unknown.

[Temporary repository and headless tests](../../../tools/dashboard/test_worktrees.py)
cover discovery, location and nesting (main, linked outside the checkout, nested
snapshot, spaces), detached labels, rename/space parsing, status categories, conflict counting,
divergence, detached/unborn HEAD, missing upstream/base, lock/prune/missing and
replaced worktrees, unchanged index metadata, subprocess timeout/output limits,
status failure, detail truncation, keyboard/filter/detail/resize behavior,
selection retention and independent unavailable/stale/empty states. Synthetic
demo worktrees never run Git or consult local paths.

## Tests and quality gates

Regression columns show owning area, configured exclusive level, budget status
and debt issues/owner using the runner's validated catalog. Search includes these
fields; area, level, owner and budget status support ascending/descending sorts.
Dedicated project/area and regression-level selectors intersect with search,
stage, medium and result filters. All seven areas and five exclusive levels are
selectable even when empty. Pending measurements, physical authorization and
aliases are separate choices, not invented level assignments. These selections
survive snapshot refresh; changing a filter does not execute any command.
The selected area/level displays explicit plan and run commands; selecting all
levels uses `all-tests`. Search, stage, medium and result filters affect only
the table, not that regression command's membership. Pending/physical/alias
views instead display the inventory command and state that they are not runnable
levels. Command text remains display-only; the explicit Run controls below open
a separate launch preview. Preview validation can reject an incomplete
all-tests selection rather than claiming full coverage.
The command strip occupies one row to preserve the table on 80×24 terminals;
hovering it exposes both complete commands and their selection scope.
Pending measurements are not levels. A compatibility alias explicitly says
`alias (not scheduled)` rather than claiming additional execution coverage.
Physical gates stay separately authorized. Per-entry elapsed time cannot prove
a whole-level budget. The local recorder supplies completed campaign cost only
when a campaign selected exactly one area/level and its membership digest matches
the entire current configured group. The column reports correctness separately
from `within budget` or `OVER BUDGET`; an overrun can still PASS. Incomplete or
failed campaigns do not establish a passing budget. Mixed-group, subset or changed
membership records leave `whole-level evidence pending`. These are historical
observations, not a claim of current source/tool performance; details retain the
measured revision. The read is bounded to 1,000 campaigns in the last 90 days.
The shared membership pass also discovers direct unittest DV oracle modules,
without importing them or duplicating cocotb test targets. It has its own
512-directory, 2,048-entries-per-directory, 1 MiB-per-source and 8 MiB-total
Python-source bounds; exceeding a membership budget marks membership unavailable,
not silently complete. The ordinary catalog remains available independently.
When regression metadata is unavailable, source-owned project and tool rows
retain their independently known areas for passive browsing. Shared registry
ownership that needs validated target metadata remains unassigned. No regression
level, budget or runnable recipe is inferred from this fallback. The tab reports
DEGRADED, disables regression run previews, and shows a visible warning with the
validation reason (also retained in its tooltip) above the table, including on
compact terminals. A successful refresh restores validated membership and run
previews without resetting the user's filters. Empty selections explicitly say
that no gates match and suggest changing filters or clearing search.
Gates uses compact spacing and collapses the secondary filters below 32 terminal
rows as well as on narrow terminals. The Filters button exposes those controls;
a wide but short pane must retain visible data, not just the table header and
scrollbar. Resizing to a wide, tall pane restores the default expanded filters.

The `7` Tests & Gates catalog is passive. Displaying command text never executes
it; automated execution uses the explicit preview/Start workflow described below.
Search combines whitespace-separated terms across name, project,
kind, purpose, run occasion and overlapping subject tags (software, hardware,
FPGA). Separate selectors filter stage and execution medium (host, simulator,
FPGA); FPGA tool compilation is host execution, not a physical FPGA run. The
stage selector opens on "No compile" (one line in the 80-column control, where
a longer label wrapped or truncated into "All stages"), which hides every
compile-stage row: the registry compile rows that mirror every test target and
the curated compile-stage guidance rows; the table title then states how
many compile stages the default view hides under the current search, medium
and result filters. "All stages" and "compile" remain selectable and compile
rows keep their identities, commands and details.
Table columns are Name (capped width, clipped with an ellipsis), Latest (the
latest observed duration as HH:MM:SS), Result, Command (the exact display-only
command that triggers the gate, or "not standalone"; a long command keeps its
end, the action and target, behind a leading ellipsis), Stage, Medium,
Kind, Project, History, Local and Profile (latest observed target/tool profile,
capped); the first four fit 120 columns and details always hold the full name,
command and profile. Clicking the Name, Latest, Kind or Project header sorts.
Name/project/kind/historical-duration sorting is available in the keyboard/Tab
selector and by clicking column headers. Ascending and descending numeric
duration sorts both put missing values last. `N/A` is not zero. Enter or a row
click opens scrollable details; Escape closes. Controls and the horizontally
scrollable table remain usable at 120×40 and 80×24. Selection/filter/sort survive
refresh if the selected row remains. Modal details retain their original snapshot.

The independent background [collector](../../../tools/dashboard/catalog.py)
reads the selected checkout's working files, not `--ref` committed metrics:

- `cfg/targets.json` and at most 32 explicit, non-recursive `project_registries`
  contribute native/cocotb test and compile entries. Registry descriptions,
  sources, test modules and timeout values remain authoritative. Expected-failure
  targets remain labeled by their owning descriptions; a displayed command is
  not a promise of PASS or a launch authorization.
- Static `test_*.py` modules below `tools/` and `src/*/tools/` contribute Python
  suite candidates with module docstring purpose and a suggested unittest
  discovery command. The collector never imports these modules. Fixtures,
  hidden directories, workdir, symlinks and pycache are excluded. Ad-hoc scripts,
  project DV Python suites, pytest-specific discovery and every individual test
  case are not claimed. Suggested commands still require owning dependencies.
- [Gate guidance](../../../cfg/dashboard-gates.json) supplies source-owned family
  exemplars for lint, integration/full Linux boot, software/image build,
  Quartus elaboration/map/fit/timing and physical boot/TUI acceptance. It links
  owners instead of duplicating product closures. A stage without a standalone
  command says so. Each explains prerequisites and cheaper checks with explicit
  non-equivalence/lost coverage. This small guidance map is deliberately partial,
  not an exhaustive inventory or replacement for owning specs and approvals.

Inputs are regular UTF-8 files limited to 1 MiB each; symlinks/special files and
escaping relative paths are refused. Registries are limited to 2,000 targets
each; Python discovery to 32 project directories, 512 visited directories,
2,048 entries per directory and 8 MiB parsed content (plus at most one bounded
file at the limit). Curated entries are capped at 128. Missing/malformed inputs
label partial coverage rather than making the other sources disappear. There
are no workdir evidence scans. Local-history path discovery uses a bounded
read-only Git command to find the shared main-checkout database. Observations
are non-atomic; source edits during refresh may produce a mixed snapshot.

The optional [explicit observations](../../../cfg/dashboard-observations.json)
file is a list of at most 4,096 historical records, at most 32 per gate, still
subject to the explicit 1 MiB file bound (whichever limit is reached first). A
representative record for every current catalog gate fits that byte bound;
maximum-size provenance text can exhaust it sooner and is never truncated. Each
identifies a catalog `id`, unique per-gate `run_id`, exact 40-hex `revision`,
UTC `recorded_at` import timestamp, UTC `observed_at` run timestamp (null when
unknown), command, evidence reference and its 64-hex SHA256, and scope/limitations.
`result` is PASS, FAIL, TIMEOUT, incomplete or unknown; `cache` is cold, warm or
unknown; `tool_profile` names the actual target/tool/seed configuration when
known. Up to 16 bounded nonnegative numeric `metrics` retain useful witnesses.
`total_s`, `build_s` and `execution_s` are finite nonnegative measured seconds or
null. Missing costs are N/A; subtraction never fabricates compile cost. Component
costs may not exceed total. The result filter selects the latest imported result;
duration sorting uses its total, not an estimate or an average. Details show all
matching history: free-text search projects each row onto matching observations,
so its displayed latest target/profile, duration and result filter all refer to
the same record. Clear search to recover the full history; no data is mutated.
The table explicitly names the latest observed target/tool profile, not just its
broad gate family. Details show
history and sample count/minimum/maximum/median grouped only by exact revision,
tool profile, cache state and result. Unknown profile/cache records are singleton
groups, never assumed comparable. Latest means import order by recorded UTC then
run ID, not run chronology; UTC timestamps are parsed before ordering, not
lexically sorted. Coverage reports measured-wall-time gates and unknown
gates. Legacy records remain readable with unknown result/profile/cache: prose
does not retroactively certify PASS. Invalid observation input yields N/A
for all durations with an explanation. Raw evidence is not fetched or reverified
by the UI; its availability and original source mismatch are explicit provenance,
never current-main performance claims. Historical source revisions may be
unmerged or absent from this checkout. The supplied Linux ROM-to-shell record
is such a candidate observation, not a qualification of current main or physical
bulk transfer. Replacing source does not silently refresh that historical cost.

### Local run records

Besides committed history, every catalog collection reads the checkout's
`workdir/dashboard/runs/*.json` as read-only local run records: one JSON object
per file in exactly the validated importer record shape with `result` and
`total_s` already filled, so publishing a record later is a plain importer call.
At most 512 files of at most 64 KiB each are read in name order; symlinks,
oversize, unparseable or invalid files are counted in a note and skipped, never
shown as measurements. A local record whose gate and run ID are already
committed is ignored in favor of the committed record; one whose gate is absent
is noted. Local observations merge into the row history in recorded-UTC order
with `source: local`, committed ones carry `source: committed`. The table's
Result cell reads `PASS (local)` when the latest observation is local, a Local
column counts local records per gate, the status line counts unpublished
records, and details label a local record LOCAL UNPUBLISHED RUN RECORD and a
committed one HISTORICAL OBSERVATION. The dashboard never writes, moves or
deletes these files; the demo uses one synthetic local record and reads no
directory. These JSON files are read-only local observations, not the automatic
execution store. The [build tool](../build/SPEC.md#run-records) and
`runrecord.py unittest -s DIR -p MODULE` / `campaign --plan PLAN.json` record
executions in mandatory external SQLite, with named stages and owned process
supervision. Campaigns stop at the first non-PASS without retries. Execution rejects
`--runs-dir`; `N2A_RUN_DB` selects the database.
SQLite observations carry `source: sqlite`; both SQLite and workdir JSON local records
count in the table's Local column, while details distinguish their provenance.
SQLite history takes precedence for matching gate rows. Committed-history rules,
including the guard that every committed record resolves to a catalog row,
apply only to `cfg/dashboard-observations.json`.

### Explicit history import

Automatic run history is machine-local, not committed: the database location,
mandatory recording and retention contract are owned by the
[build specification](../build/SPEC.md). History collection opens it read-only
and does not create it, prune it, execute commands or repair recording. Confirmed
run admission separately uses the writable runner API. Completed records from
the last 90 days match exact gate IDs; running entries are omitted from historical
statistics and displayed separately in the live run view.
The recorder's `regression:` namespace maps explicitly to its gate ID for
orchestration timings. Both direct and orchestration records remain visible;
the latest completed outcome takes precedence, so a later outer timeout cannot
be hidden by an older tool PASS. Timing scope is part of every statistics group:
outer supervision and inner tool costs are never pooled. Details label each
scope; record counts are timing records, not counts of distinct test executions.
For a matching gate, local history is the displayed source and prior curated
observations remain separately retained in the snapshot. Without local history,
curated observations remain available and are labeled as such. Missing or invalid
databases produce an explicit note, not zero-duration measurements.

Schema-2 reviewed qualification annotations project the audited comparison
profile, clean-build state and preparation-inclusive duration onto the same run
identity, without adding another observation. The snapshot retains the original
profile/cache/duration under `original_observation`, the evidence digest and an
explicit qualification label. Qualified orchestration timing has its own scope,
so it does not pool with unqualified orchestration cost. The dashboard does not
create annotations or decide whether an audit is valid. Schema-1 databases
remain readable without migration; only the recorder's write-open migrates.

Local latest means completion order, not import order. The 90-day median/range
columns describe only the latest exact revision/profile/cache/result group,
with sample count; unknown profiles stay singleton. Sorting by median or range
uses this same group, with unavailable durations last in either direction.
Range sorting uses the numeric maximum-minus-minimum spread. Purpose, latest
result and debt issue are also selectable sort keys. SQL collection has a
two-second query budget, 20,000-run and 100,000-step snapshot limits. Completed
named steps appear beneath each run with their own result, return code and
HH:MM:SS duration (exact seconds retained); unavailable step duration remains
N/A rather than being inferred from the overall run. Check and build stages
are selectable alongside test/compile stages. Exceeding a snapshot bound
shows no partial statistics. Raw logs are not loaded; their availability is not
implied by retained metadata. Curated imports below remain readable
but are not the storage path for automatic run logging.

Duration presentation uses `HH:MM:SS` consistently for the table, configured
timeout, observation costs and comparable-group ranges/median. Hours never
wrap at 24; values round to nearest whole second with exact halves upward.
Thus 0.1 seconds displays 00:00:00, 0.5 displays 00:00:01 and 90061 displays 25:01:01.
Details retain the exact numeric seconds beside the formatted value; stored
JSON, sorting and statistics retain the original numeric values. Unknown is
N/A, never zero. Display rounding does not change evidence or comparability.

Historical candidate targets absent from the current registry use explicitly
named curated historical gate identities, not unrelated registry targets.
The MMU epoch and MC reset rows identify their actual candidate target/profile;
their recorded PASS does not establish current-main or whole-SoC acceptance.
Full Quartus compile and standalone STA tool-stage costs are distinct from
overall native acceptance. An original acceptance FAIL and later offline
replay remain separate records, with unknown replay/overall duration left null.
The explicit import UTC is not represented as an unrecorded run UTC.

Retained loader W, late-R, PS2 bus and atomic-boundary inventory observations
also use explicit historical gate IDs while their targets are absent from main.
The W failure and late-R success remain separate target histories. Atomic
`INVENTORY_ONLY_NOT_LINT_PASS` is represented as FAIL for the original strict
command with rc 1 and its warning count, prominently labelled inventory-only;
it is neither a failed behavior simulation nor qualified lint. Subsequent
warning disposition cannot relabel that original record. Their whole-supervisor
elapsed times include polling/ownership settling and any build/test stages;
unmeasured components, run UTC and cache remain unknown. No new execution is
implied by importing preserved results.

When a later change retires a measured module, its existing records are
re-attributed to an explicitly named retired-module historical identity with
every other field unchanged; the `host-clock-backends` and
`host-display-arithmetic` records are such records. The committed observation file must resolve
every record to a catalog row on a clean checkout; a test enforces this.

For each delivery, inspect terminal evidence and its source/manifest identity,
prepare sanitized metadata, run the importer below, review the resulting JSON
diff and commit it with the owning delivery. A fresh checkout reads these
versioned records without raw logs or a workdir. Never rerun expensive work
solely to refresh the table, auto-commit history, or infer component timings.

An expected-negative testcase may retain terminal PASS only
with explicit outcome semantics: the oracle detected the deliberately invalid
result, not that the invalid DUT configuration succeeded or rejected a request.
Mixed matching/mismatching profile tests retain both witness counts and distinct
profile identities.

Retained simulation campaigns use individual case records, not an additional overlapping
campaign-total gate. A shared executable's before/after hashes can establish
build reuse but do not establish OS cache state: keep `cache` unknown and state
reuse in `tool_profile`. Different cases are not a same-test speedup comparison.
Compiler preparation is a distinct gate, not a simulation component inferred
by subtraction. Unmeasured component times remain null.

For bounded host-module campaigns, record command wall time separately from
supervision overhead and the test runner's own reported body time. The initial
host campaign uses post-poll exit-observed elapsed (10ms polling, rounded to
milliseconds) as `total_s`; this includes Python startup but excludes the fixed
ownership-settle interval. `metrics.supervised_elapsed_s` includes that interval
and any cleanup, while `metrics.unittest_reported_body_s` is the suite's reported
time, not an inferred build/execution component. These profiles must not be
pooled with whole-supervisor durations. Skips, zero tests, missing or duplicate
terminal summaries are incomplete, never successful coverage. Preserve the
first FAIL/TIMEOUT and unrun count; do not retry merely to improve the table.

The stdlib-only [importer](../../../tools/dashboard/observations.py) is separate
from read-only dashboard collection. Prepare one sanitized JSON metadata object
with the fields above; omit `evidence_sha256` to calculate it, or supply it as an
exact pin (a mismatch fails). `metrics` may be empty. Use null for unknown times;
record import UTC explicitly, never substitute file mtime for run UTC.

```sh
python3 -B tools/dashboard/observations.py --record workdir/run-metadata.json --evidence workdir/result.json --import-result
# After inspecting the dry-run plan and metadata:
python3 -B tools/dashboard/observations.py --record workdir/run-metadata.json --evidence workdir/result.json --import-result --write
```

`--import-result` accepts only explicit supervisor JSON PASS/FAIL, boolean
`timed_out`, and finite `elapsed_s`; timeout becomes TIMEOUT. Without it, manually
attest the result and measured costs in the metadata. It never infers component
costs or executes the displayed command. Metadata/history are bounded to 1 MiB,
raw evidence to 16 MiB; symlinks/special files are refused. Identical gate/run
imports are no-ops; conflicting identities and capacity overflow fail without
eviction. Writes use atomic replacement and a pre-write change check; callers
must serialize imports (this is not a concurrent database). No automatic git
commit, CI collection, raw-log copying, device access or evidence scan occurs.
Review the resulting tracked diff through the normal issue/PR flow. Common
private path/credential markers are rejected, but authors must still review all
free text for secrets and machine details. Normalized sanitized observations are
source-owned curated data; raw logs remain untracked under workdir. Seeded FAIL
records preserve original verdicts even where later oracle corrections exist.

The snapshot status labels coverage and notes. Demo uses only synthetic rows,
including synthetic measurements visibly marked DEMO. GitHub credentials and
availability do not gate the catalog. The owning
[tests](../../../tools/dashboard/test_catalog.py) cover bounded malformed/missing
sources, provenance refusal, numeric/N/A sorting, filtering, refresh, modal
snapshot retention and both terminal sizes. No HDL or board run is needed to
verify the catalog UI.

## Local agents and skills

The telemetry collector reads local repository-attributed metadata, including
worktrees, without account APIs. Its public API is
`collect_telemetry(repo: Path, *, codex_home=None, claude_home=None, ...) -> dict`.
The Agents tab displays collector coverage, source session counts, token
categories, observed UTC daily token trends, selectable session metadata and
skill evidence. Session rows filter by start within the chosen window; unknown
start dates remain visible. Top totals cover all collected history, independently
of the selected trend window, and are labeled accordingly.

Total tokens sum uncached input, cache-read, cache-write and output. Reasoning
is a subset of output and is not added again. Missing usage is N/A rather than
observed zero. Skill inventory is availability, never proof of use. Explicit
invocation and observed skill-file reads are separate from mention-only sessions.
No transcript body is displayed or exported by the screenshot/smoke helper.

## Refresh, failure and resource bounds

Each of the seven tabs owns its snapshot, selected collection window, in-flight
attempt, last-attempt duration, and last-successful completion time. The visible
Refresh button and lowercase `r` target only the active backing-dashboard tab;
uppercase `R` targets every tab. The footer distinguishes both shortcuts. Initial
mount and each configured `--refresh` interval request all seven tabs. Already
running tabs are skipped without cancellation or a queued duplicate; other tabs
can refresh concurrently. Zero disables only automatic refresh, not first load.

The active tab's fixed three-line refresh bar reports REFRESHING with ongoing
elapsed time, last-attempt duration in HH:MM:SS, last-success timestamp in UTC
and age, or explicit never-refreshed state. Durations use a monotonic clock;
timestamps use the wall clock and displayed age clamps clock rollback to zero.
Elapsed time and age repaint every 250 ms without collecting data. Failed attempts
show STALE/FAILED, their duration and error while preserving the complete prior
snapshot and success timestamp. Error details are also available as a tooltip.
Collector-reported partial coverage remains explicitly partial, not a claim of
complete project coverage. Successful empty lists are valid snapshots.

Overview requires both GitHub and committed-git collectors; Issues and PRs each
require GitHub, Repository requires git, Agents requires telemetry, Worktrees
requires local worktree status, and Gates requires catalog/local run records.
Simultaneous requests may share identical in-flight collector inputs, but each
requesting tab publishes a separate snapshot. Refreshing Issues never changes
PR or Overview data, filters, row-detail backing records, or timestamps. An
Overview attempt publishes only after both sources succeed; on first-load failure
it has no snapshot and shows unavailable data rather than a partial aggregate.
Failure never replaces unknown metrics with zero.

Tab switches retain snapshots and do not normally collect. Opening Gates (`7`
or a click) additionally requests its local-only refresh outside demo mode,
independent of unrelated running tabs. The UI and modal/run controls remain
responsive; completions and timers render the backing dashboard, never replace
an open detail modal's original snapshot, and never launch runs. `w` changes the
requested window and requests only the active tab. Every attempt captures its
window/reference/time before collection. A busy tab finishes its captured window;
tabs with a different collected window show STALE until explicitly refreshed or
the next timer, without silently changing their charts or success metadata.

Each committed-git/GitHub subprocess has a 15-second timeout within a
120-second source budget. No retries amplify a failing request. Raw subprocess
stderr is not displayed because it may contain credentials. Successful empty
lists show zero counts and empty tables, while absent timing remains N/A.

## Automated run control

Tests & Gates retains passive browsing and gains four explicit actions:
Run checked, Run regression, Runs / queue, and Clear selection. Space on a
catalog row checks/unchecks its stable identity. Checked identities survive
filters; hidden checked entries remain counted and are listed in preview.
Run regression uses the area/level controls, not text/stage filters. The
backend rejects aliases, unsupported/non-standalone entries and physical gates
with actionable errors instead of executing catalog command strings.

Every launch opens a preview with exact jobs, effective commands, dependencies,
prerequisites, interpreter, timeouts, resource limits and estimated/unknown cost.
Back does nothing. Start alone submits the reviewed plan with an idempotency
key; double clicks cannot create duplicates. The synthetic demo cannot launch
real work. Dirty worktrees are allowed and prominently marked LIVE WORKING TREE:
the starting revision and input identities are evidence, not a frozen snapshot.

Runs / queue opens an overview-first view: campaign rows, a large job table,
and a selected-job log pane below. Job rows show status, actual active stage,
elapsed HH:MM:SS and typical historical duration when available. Space or the
Stages button expands recorded stage rows. Uninstrumented stages explicitly
remain unavailable; counts are completed/total jobs, never invented percent
complete for synthesis or compilation. Quiet jobs still show elapsed time.

The output pane can be maximized/restored. It displays one selected job only,
with Follow/pause, case-insensitive search of the retained tail, and Copy.
The UI retains at most 256 KiB and 2000 display lines, while the runner retains
the full log under workdir. Search filters the bounded displayed tail, not the
entire disk log. Copy requests terminal clipboard support; environments that
do not support it can open the recorded log path externally. Logs are rendered
as literal text, stripping terminal control sequences; they cannot inject Rich
markup or terminal commands. No stdin input is provided. Missing/disposable
logs are reported rather than presented as an empty successful run.

At narrow widths the additional stage/medium/sort/result filters collapse
behind Filters so the area/level selectors, launch buttons and table remain
usable at 80x24. Controls are keyboard-focusable and mouse-clickable.

One campaign executes at a time, with a visible queue and the shared runner's
4-job/8-CPU-worker/1-heavy limits inside it. Queued selected IDs are resolved
again before execution; changed commands/configuration/prerequisites pause
for Review changes and a renewed confirmation. Missing prerequisites and
dependency failures remain explicit incomplete coverage; independent jobs
continue. Pending entries with finite configured timeouts can be launched,
without automatic level publication. Existing all-tests incompleteness and
soft whole-level budget behavior remain unchanged.

Stop after active jobs prevents new admissions without killing current jobs.
Cancel now requests bounded cleanup of verified owned processes; survivors
remain explicit and retain conflicting resource ownership. Retry failed opens
a fresh preview, with dependency resolution, and preserves original records;
interrupted/unknown outcomes are not automatically replayed.

Closing a run view or dashboard disconnects presentation only. The detached
supervisor continues and a new dashboard attaches by stable campaign identity.
Supervisor death or host reboot is different: show INTERRUPTED/unknown and
retained evidence, require manual recovery, never automatically reconcile
results/processes or replay jobs. Uncertain ownership blocks conflicting work
until manually verified clear. The build specification owns durable queue,
process identity, manual recovery and mandatory SQLite recording details.
Recording errors are prominently separate from actual tool outcomes.

## Physical actions

Tests & Gates exposes a separate Physical Actions catalog. These identities
cannot enter automated selections, regression levels, all-tests or automatic
Retry Failed. Selecting an action and a local binding file only previews it;
the explicit **Approve physical actions** control confirms a single exact plan.
Opening, refreshing or closing a view never grants permission to access a device.
The existing campaign overview, selected-job logs and reconnect behavior remain
the run view; the dashboard does not introduce a second device controller.

The shared programming adapter in `tools/build` is consumed by both this
dashboard and the separately owned Linux console TUI. Their UI sources stay separate.
The [build contract](../build/SPEC.md) owns execution, native ownership, receipts,
mandatory history and safe-boundary cancellation. Neither a generic command
recipe nor a user-supplied self-hashed approval can substitute a registered action.

| Catalog action | Owner/resources | Effects | Required evidence | Cancellation |
| --- | --- | --- | --- | --- |
| Program approved SRAM image | Shared adapter; exact JTAG cable and associated UART | Replaces running image; loses current Linux session and volatile files | Exact device/ordered chain, pinned SOF/tools/helper, exclusive native ownership and qualified adapter | Finish active operation; stop later actions; deadline retains UNKNOWN ownership |
| Warm reset | Project-owned reset adapter, not yet registered | Must be defined by the project's reset contract | Unavailable until a qualified action is registered | Unavailable |

Flash programming, power cycling, automatic synthesis, file transfer and Linux
reload are not implied by SRAM programming. Unsupported actions stay visible but
disabled with a reason. SRAM launch requires a valid pinned native binding and
the explicit plan-specific approval below. Availability means the registered
adapter can accept a preview, not that a device has been accessed, is free or
has passed qualification. Fake-device tests do not establish physical safety.

The local binding contains exactly `programmer` (the shared adapter's pinned
specification) and a canonical `uart` COM identity. Preview reads bounded regular
files and hashes their bytes without running JTAG discovery or opening UART.
Device and ownership observations therefore remain explicitly unobserved at
this stage; absence of a cooperative record is not proof that hardware is free.
The preview binds its fresh campaign output identity, ordered fixed argv, tools,
image, helper, binding bytes, resource identities, deadlines and disruptive
effects. Later execution must check actual ownership/device identities and the
same bytes; a mismatch requires a new preview and launch approval, never retry.
Immutable approval intent and ownership observations are separate:
an unobserved resource permits conditional launch approval for bounded exclusive
acquisition and identity checks, not programming before those checks pass.
Already busy or unresolved/quarantined ownership rejects that launch, even if
the device later becomes free. A failed acquisition is not revived or replayed.
The approved effects include possible serial-driver line-setting restoration
when opening/closing the native handle; no explicit UART data or modem-control
commands are part of the programming adapter.

The owner-approved JTAG policy is a declared exclusive bench session, not
software exclusion of arbitrary JTAG clients. Launch approval declares that no
other JTAG tools are running or will be started during the campaign, in addition
to shared dashboard/TUI ownership and an exclusive native UART handle. The
preview states this assumption and binds its policy digest. Quartus may wait if
an unrelated client violates the assumption; its deadline still leaves UNKNOWN
ownership instead of killing a programmer. This policy choice does not approve
any particular image/device operation or waive physical qualification.

Physical approval is requested at campaign launch only. A busy resource rejects
the physical launch instead of waiting or taking over the Linux TUI. During an
active operation, cancellation requests the adapter's safe boundary, not generic
process termination. Manual recovery must establish native ownership release;
an uncertain physical operation blocks conflicting work but not demonstrably
independent CPU work. No statement in this specification itself authorizes a
live programming, reset or UART action.

Acquisition records its supervisor PID/start/boot identity while PREPARING.
Observing a dead or missing acquisition owner records INTERRUPTED/UNKNOWN and
retains every resource claim; it performs no device probe, release or replay.
Cancellation during preparation requests cancellation without claiming the
native handle is closed. Once queued, cancellation dispatches close-only cleanup
of the exact existing reservation: no identification or programming command is
permitted. Terminal history is committed before native closure and final guard
release. Unproven cleanup retains UNKNOWN and blocks conflicting work. Generic
POSIX campaign recovery cannot release physical ownership.

Live job output drains all available final native log bytes before a safe
terminal result. A bounded drain failure, replaced/truncated log, symlink or
non-regular log is a recording failure, not a successful truncated transcript.

## Verification and evidence

[Refresh tests](../../../tools/dashboard/test_refresh.py) use controlled events,
fake collectors and clocks to cover independent snapshots, shared GitHub
transport, active/all shortcuts, atomic Overview failure, elapsed and failed
attempt durations, clock rollback, window drift, cancellation, Gates click entry
and 80×24 controls. No network, run execution or device access is required.

[Tests](../../../tools/dashboard/test_dashboard.py) cover timestamp and duration
boundaries, bucket spans, the 7-day default, integer/decimal range formatting,
the history-begins label, the Open default and label selector (options from
observed labels, combined filters, retention and fallback across refresh),
multiple-PR deduplication, GitHub record normalization and closing-link bounds,
repository URL validation, pagination limits, empty and invalid
responses, sanitized subprocess errors, committed content/binary handling,
early empty history, filtering, selection, resize, window switching, refresh,
quit and stale-source retention. Telemetry's synthetic tests cover attribution,
deduplication, partial records and skill evidence without real logs.
[Launcher tests](../../../tools/dashboard/test_launcher.py) cover script-location
defaults, remote conversion and refusal, overrides/demo, bounded discovery and
existing-environment fallback without recursion or installation.

Component-only Gates rendering tests mount `GatesView` with its real stylesheet;
full-dashboard tests own tab navigation, refresh, modal retention and resizing.
A real-checkout catalog test also requires validated regression membership and
Linux-area rows, catching qualification drift that synthetic filter fixtures
cannot expose.
Failure/recovery tests cover source-owned area retention without qualification,
disabled run controls, visible validation diagnostics, and empty-result feedback
at 120×40, 80×24 and 108×25.
Unittest's asyncio debug messages about callbacks taking over 100 ms are retained
as scheduling diagnostics: concurrent headless rendering may exceed that debug
threshold without violating a dashboard deadline or behavior assertion. They do
not fail these functional checks or qualify UI performance; exceptions, failed
assertions and other warnings still require resolution.
Run interaction sequences once and resize the existing app for layout checks
instead of replaying the sequence for each terminal size. Reuse one app for
modal-type checks while preserving a fresh snapshot and assertions for each type.
Wait for collector events and button readiness where possible; timer tests
still exercise the interval installed by the application.

Historical observation tests share one read-only repository catalog per class
and copy it for each test. They retain exact imported revision/evidence hashes,
result and cost boundaries, and catalog identity checks. Synthetic malformed
inputs and mutable temporary repositories continue through fresh collection.
The refresh suite owns initial loading/failure/retry, atomic stale retention,
and live Gates re-entry suppression, including visible changed records.

```sh
PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python -m unittest discover -s tools/dashboard -v
env -u NO_COLOR PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python tools/dashboard/capture.py --demo --refresh 0
env -u NO_COLOR PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python tools/dashboard/capture.py --project https://github.com/OWNER/REPO --refresh 0
```

The [capture helper](../../../tools/dashboard/capture.py) runs a 120×40 headless
UI, writes `workdir/dashboard/{demo,live}.svg` and a summary JSON without issue
bodies or raw telemetry records, and exits nonzero for source errors. Dependency
installation, generated screenshots, logs and environment stay under workdir.

Token totals describe locally observed provider counters, not billable spend.
Pricing, negotiated rates, subscription allowances and invoice reconciliation
are outside this tool; no dollar cost is inferred from tokens. Observed work
speed is represented by linked delivery durations and activity timestamps, not
individual performance scores.

Local collection defaults to `$CODEX_HOME/sessions` (or `~/.codex/sessions`)
and `$CLAUDE_CONFIG_DIR/projects` (or `~/.claude/projects`). Attribution resolves
the main checkout using `git worktree list`, so launching from an issue worktree
still includes root and sibling worktree sessions while excluding sibling repos.
The collector caps each file at 64 MiB, aggregate content at 1 GiB and discovery
at 5,000 files. Missing homes, malformed records and truncation appear in coverage.
Codex response IDs and Claude message IDs deduplicate usage; Codex cumulative
fallback counters use deltas with reset detection. The collector's
[synthetic tests](../../../tools/dashboard/test_telemetry.py) own these contracts.
Codex has no observed native skill invocation tool: file-read evidence is the
available signal. Codex cache-write counters are zero in observed supported data;
provider schema limitations remain distinct from invoice evidence.

Continuation rollouts sharing a Codex session ID form one session. Response IDs
are deduplicated across all attributed Codex files, including inherited fork
responses; repeated cumulative prefixes are replay-safe. A daily usage record
contains `usage_observed`; a day with sessions but no usage counters has null
usage categories and is omitted from the token chart, while a measured zero
remains zero. The session-start chart still includes those sessions. Missing
session directories and unidentifiable headers mark coverage partial.

## HW browser

[hw_data.py](../../../tools/dashboard/hw_data.py) owns passive discovery, parsing,
filtering and atomic JSON storage; [hw_ui.py](../../../tools/dashboard/hw_ui.py)
owns presentation. Shortcut `8` selects HW. Its collection is independent of
`TabRefresh`: entry, its Refresh button, active-tab `r`, or explicit `R` request
collection. The periodic `refresh_all` callback does not include HW. `/` reveals
Filters before focusing search. Demo provides deterministic synthetic HW rows
and cannot extract reports.

An animated indicator accompanies the status while discovering runs, reading
selected-run reports or extracting reports. It clears when work finishes, fails
or is cancelled; replacing a selection keeps feedback for the newest load.
The bottom detail pane grows with the available terminal height (4–16 rows, including its border),
while retaining at least three table rows in an 80×24 dashboard. Compact mode
uses a one-line scrollable summary; full details remain available through Expand.

Discovery reads main and registered worktrees' workdirs plus explicitly added
folders, excluding tool environments, compilation internals and HW's own output.
It recognizes Quartus project/map/fit/sta report folders and manually added
report folders, coalescing `output_files` with its containing run. Discovery
visits at most 50,000 directories; each parsed report is limited to 64 MiB.
Project → Build → Stage selectors open the newest matching run, latest stage,
and Summary. Run labels include observed status and UTC report/input modification
time (not a claim of historical compilation start time). The recorded date and
status can filter runs. Missing historical Git revision is explicitly unavailable;
recognized historical run/manifest metadata supplies revision, never live HEAD.
Successful compilation status is not hardware acceptance.

The parser reads Quartus ASCII semicolon tables, key-value stage summaries and
`Type/Slack/TNS` timing-summary blocks. It normalizes resource counts/capacities,
hierarchy names, RAM dimensions and timing slack while preserving original row
fields and source hashes. Resource ratios require resource labels and numeric
usage syntax; version/date text cannot become utilization. Synthesis estimates
may have usage with unavailable capacity. Map-stage display uses synthesis
reports; fit/sta hierarchy and RAM ownership use fitted evidence. Repeated
exported resource rows deduplicate by full reported hierarchy identity, without
summing parents and children. Parenthesized own logic/register usage is retained;
missing own counts remain null. RAM hierarchy may omit the top entity; matching
uses hierarchy component boundaries, never arbitrary name substrings.

Timing summaries normalize display and filename corner names (for example,
`Slow 1200mV 85C Model` and `slow_85`). They deduplicate clock/check/corner/slack
observations. TNS is the sum of available summary rows across clock/check/corner,
explicitly not a count of unique endpoints; missing TNS stays unavailable.
Per-clock rows remain available in Timing, with a compact summary in the
scrollable Summary card. Timing paths include positive slack, sort by ascending
slack initially, retain launch/latch clocks, either endpoint and complete
reported delay tables. Exported historical sample panels do not add extra paths
to the newly extracted 20-path samples. The view states sample coverage and keeps
global timing/hardware acceptance unavailable unless explicitly reported; it
never derives acceptance from sampled paths or changes the owning acceptance
parsers. Minimum pulse-width clock summaries are included when reported;
detailed path extraction supports setup, hold, recovery and removal.

Text search covers retained row fields. Independent selectors filter check,
corner, launch clock, latch clock and row kind. Numeric minimum/maximum target a
selected column; **Violations only** means strictly `slack < 0`, excluding zero
and missing values. Header clicks or the sort selector sort every displayed
column numerically when numeric, lexically otherwise, both directions; missing
values sort last. Presets choose most M9Ks, most logic or worst slack. Show RAMs /
Show Paths use the selected hierarchy subtree; Clear subtree removes it. Paths
match either endpoint by default; incoming/outgoing mean external-to-subtree /
subtree-to-external, and internal requires both. Per-view filters and sort,
project, added folders, run filters and subtree persist; reopen deliberately
selects Summary and newest matching run. `last_view` is recorded as preference
metadata but does not override the Summary-on-reopen rule.

The hierarchy tree accompanies a ranked table. The bottom details pane scrolls;
Expand opens full fields/delay steps. Controls use a horizontally scrollable
row. At small available widget heights, Summary/status/details compact and the
filter region scrolls, preserving at least three table lines in an 80×24 full
dashboard. Settings summarizes recorded device/family/version/entity information
and exposes searchable complete recorded settings with provenance. Warnings,
errors, unconstrained paths, ignored constraints and check-timing diagnostics
remain separate from timing acceptance. CSV writes filtered/sorted row fields;
JSON writes selected parsed run statistics and provenance. Export defaults to
the persistent store's `exports/` directory.

### Explicit extraction and process ownership

[hw_extract.py](../../../tools/dashboard/hw_extract.py) requires exactly one
recorded `.qpf` and compiled `db/`. Complete repository stages are identified by
`inputs.json` and `src/`, preserving relative RTL/SDC/ROM references. A standalone
project using parent-relative references is refused without that complete stage.
Preview identifies tool version/hash, report recipe, compiled/staged input
identity, scope, command, timeout, temporary output and persistent destination.
`HW_QUARTUS_STA` overrides tool discovery. Otherwise discovery takes the first
existing `quartus_sta` from `QUARTUS_BIN`, then `PATH`, then the canonical native
install `~/intelFPGA_lite/25.1/quartus/bin`, then the Windows Quartus 25.1std seen
from WSL2 (`/mnt/c/altera_lite/25.1std/quartus/bin64/quartus_sta.exe`). This is the
order of the [host setup BKM](../../bkm/bkm_host.md). A native tool runs through
`hw_posix.py`. Only a Windows `.exe` uses `hw_native.py`, and
`HW_NATIVE_PYTHON` overrides the installed native Windows Python it uses for
ownership. Preview's version probe is explicit; no
passive path probes or invokes Quartus.

Start holds one shared extraction lock and re-enumerates the complete compiled
input set, validating membership and content plus the tool hash before either
completed-cache reuse or copying. Preview pins a per-file SHA-256 manifest keyed
by stage-relative paths. After copying, the complete isolated manifest must equal
the preview manifest before the generated extraction Tcl is added or any Quartus
process starts; original inputs are rechecked at that boundary too. Before
publication, re-enumeration again rejects added, removed or modified original
inputs and changed tools. Rejection retains prior completed snapshots. Every early validation/lock/guard
failure records a visible failed state and reason; cancellation before reuse or
copy records cancelled. New
extraction provenance stores the pinned relative manifest alongside its identity. It
copies the full stage under the launching worktree's
`workdir/dashboard/hw-extraction/extract-<id>/`, writes its report-only Tcl there,
and runs `quartus_sta -t hw_extract.tcl`. It never runs map, fit, assembly or
programming. Copy checks cancellation and a 600-second bound between files;
tool execution has a separate 600-second bound. Cancellation after copying is
checked before launch. The recipe exports resource/settings panels, clocks,
clock transfers, applied/ignored SDC, unconstrained/check-timing diagnostics,
per-clock summaries and up to 20 worst full paths per setup/hold/recovery/removal
at every available operating corner. Unsupported report commands are retained
as diagnostics, never converted to zero. Missing completion marker or a nonzero
exit prevents publication.

[hw_native.py](../../../tools/dashboard/hw_native.py) is a separate Windows report
guardian. It creates the tool suspended, assigns a non-breakaway kill-on-close
Job Object before resuming, inherits explicit log handles, and waits for the
job's active-process count to reach zero. Cancel/timeout terminates this owned
job, including Windows descendants, rather than only the WSL launcher. Guardian
exit closes the job. [hw_posix.py](../../../tools/dashboard/hw_posix.py) reuses
[process_worker.py](../../../tools/build/process_worker.py) in a separate Linux
process for subreaper/pidfd descendant ownership. No physical-programming helper
is invoked. Logs are bounded in display, literal/sanitized, and available live
through Logs; full bytes remain in the attempt directory. Closing the dashboard
requests extraction cancellation and waits for its worker to finish.

A persistent `extraction-owner.json` blocks new work if terminal descendant
ownership is not proven, even after the advisory lock is released. Such a record
requires manual verification that its exact attempt processes are terminal
before removal; it is not automatically recovered or replayed. Failed or
cancelled attempts preserve existing completed results. Completed extraction
with the same run/input/recipe/tool version is reused; repeated Start cannot
create another tool invocation.

### Persistent HW outputs

The canonical directory is **main checkout** `workdir/dashboard/hw/`, resolved
through read-only `git worktree list`, shared by all issue worktrees. This is the
owner-authorized HW snapshot exception to disposable generated outputs; it is
local, ignored, and never committed. `snapshots/` holds normalized statistics,
`reports/` completed extraction bytes, `exports/` user exports, and
`preferences.json` presentation preferences. Writes use temporary files plus
atomic replacement; completed raw reports are published by directory rename.
Nothing here is automatically deleted on exit, refresh or worktree cleanup.

Snapshot keys include run path identity, content identity, selected stage,
recipe and tool version; extraction identity includes the full staged compiled
inputs and database. Discovery hashes recorded reports plus staged inputs, so a
changed database with byte-identical reports invalidates reuse. Changes retain
older extraction and display an explicit regeneration requirement. Reopening an
unchanged run uses normalized stored data without Quartus; absent originals use
saved statistics and persistent extracted reports. Stage identity prevents a
stored timing extraction from replacing a synthesis estimate. Reparse of retained
raw reports is sufficient after parser corrections; it need not rerun Quartus.

### HW verification

[Data/extraction tests](../../../tools/dashboard/test_hw.py) cover reported
resource ratios, inclusive/own hierarchy, RAM properties, positive and negative
timing, full delay text, corner normalization, subtree boundaries/direction,
filters/sort, stage separation, duplicate panels, changed compiled input,
CSV/JSON persistence, added/removed/modified inputs in cached and noncached
preview paths, changed tool bytes, copy membership/content validation,
post-execution input additions with no publication, isolated copies, cancellation
during copy, actual Linux worker/log behavior, duplicate-start reuse, failed
publication and unresolved ownership. [UI tests](../../../tools/dashboard/test_hw_ui.py)
cover selection, filters, subtree actions, exports, details, deterministic demo,
actual Dashboard navigation at 80×24, `/`, strict violations and manual-only
refresh. [Native fixture](../../../tools/dashboard/test_hw_native.py) is opt-in:
set `HW_NATIVE_TEST_PYTHON` to a local WSL path to Windows Python. It launches only
a harmless parent/child heartbeat fixture, checks inherited logs, cancels the
owned job and proves zero active descendants. It does not access hardware.

```sh
PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python -m unittest discover -s tools/dashboard -p 'test_hw*.py' -v
PYTHONDONTWRITEBYTECODE=1 workdir/dashboard/venv/bin/python -m unittest discover -s tools/dashboard -v
```

Real native report extraction is separately qualified against a copied compiled
Quartus database, comparing source input/report identities before and after,
parsed resource/timing facts against original reports, and saved reuse with no
Quartus invocation. Native/simulation/report evidence is never physical evidence.
