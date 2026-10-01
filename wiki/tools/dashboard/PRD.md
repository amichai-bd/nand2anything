# Repository observatory requirements

The dashboard helps the owner and firstmate understand repository structure,
delivery progress and observed agent activity without changing GitHub or git.
Its consumers are repository developers; the shared build interface is unchanged.

Tests & Gates additionally offers explicit, previewed automated run controls.
This does not make browsing or refreshing an execution action and does not
change the separate FPGA Linux TUI.

## User outcomes

- Launch a keyboard-driven, dark terminal interface with legible metric cards,
  historical charts, a duration histogram, issue/pull-request (PR) tables and file types.
- Switch between 7, 30 and 90-day UTC windows. Understand sample counts,
  units, collection limits, unavailable values and retained stale data.
- Filter issues and PRs by text, state and creation window, and issues by a
  selectable observed label, opening on open issues; select a row to inspect
  labels, the available description and lifecycle timestamps.
- Explore a committed repository tree and preview bounded, highlighted text.
- Inspect repository-local Codex and Claude session/token observations, including
  worktrees, and distinguish installed skills from observed invocation/read
  evidence and incidental mentions. Analytics do not measure employee time.
- Inspect main and linked local worktrees in a dedicated searchable view, with
  branch/HEAD, dirty path counts, local base/upstream divergence, lock/prune
  state and bounded status details. Unknown or stale observations remain explicit;
  GitHub and session metadata availability do not gate this view.
- Work offline with deterministic synthetic data and recover from unavailable
  authentication, network, repository or local session metadata.
- Find and compare tests and quality gates by project, kind, subject, execution
  medium and build stage. Understand purpose, prerequisites, cheaper alternatives
  and their lost coverage. Distinguish measured historical cost from timeout and
  unknown cost; browsing never launches a test, build or physical action.
- Retain explicitly imported, sanitized measured run history in the repository.
  Inspect failures as well as successes, unknown coverage, sample counts and
  ranges without confusing different revisions or execution profiles.

## Boundaries

The dashboard performs read-only local and GitHub collection. Automated
execution requires Run followed by Start in a complete launch preview. A
separate supervisor owns the selected campaign, so closing the dashboard does
not cancel it. Queued plans are rechecked; changed definitions require renewed
confirmation. The live working tree is used directly, including edits, without
a reproducibility promise when concurrent edits occur. Physical actions require
a separate explicit launch approval of one exact plan.

The dashboard does not store
credentials, fetch git refs, mutate issues/PRs, operate agents, program hardware,
read account-wide usage APIs or send local transcripts externally. File types,
not file modification times, describe repository composition. Metrics describe
observable records within explicit bounds, not a claim of complete organizational
activity or productivity. No speculative issue-to-PR matching is permitted.

The run overview shows jobs with expandable stages and selected-job-only live
logs. It provides both safe owned-process cancellation and stopping further
admissions, plus new-campaign retry previews. Supervisor crashes require manual
recovery, retaining uncertain outcomes and blocking conflicting work rather
than automatically reconciling or replaying actions.

The [specification](SPEC.md) owns launch commands, data definitions, bounded
collection, source limitations and verification. Implementation lives in
[tools/dashboard](../../../tools/dashboard/dashboard.py).

## Hardware report inspection

The HW tab (`8`) lets developers inspect historical Quartus runs across projects
and worktrees without starting a build. Select Project → Build → Stage, newest
runs first, including failed and incomplete runs. Open the latest available
stage in Summary; retain project, added folders, per-view filters and sorting.
Historical revision comes from recorded run evidence, never the current HEAD.

Summary, Hierarchy, RAMs, Timing, Settings and Diagnostics expose recorded
resources, ownership, timing and constraints. Resource bars distinguish usage
from capacity; unavailable values include a reason. Hierarchy totals are
inclusive, with own usage only where reported. RAM rows retain modes, clocks,
width/depth and initialization files. Timing shows clock/check/corner summaries,
TNS, positive and negative sampled paths and full reported delay steps. A path
sample never establishes a global timing or hardware acceptance verdict.

Search, independent clock-pair/check/corner selectors, numeric bounds, strict
violations-only filtering, run date/status filters, any-column sorting and
most-M9Ks/most-logic/worst-slack presets narrow inspection. A selected hierarchy
node can show its RAMs or paths through a removable subtree filter. Details
use a taller pane that scales with terminal height, remain reachable in an
80×24 dashboard and expand into a scrollable view.
Current filtered/sorted rows export as CSV; parsed statistics and provenance
export as JSON.

Entering HW and explicit Refresh collect local reports; periodic dashboard
refresh never recollects HW. Animated loading feedback shows that discovery,
report loading or extraction is still running. Browsing, filtering, reopening and refreshing never
invoke Quartus. **Extract Reports** previews an explicit report-only action on
an existing compiled database. **Start** creates an isolated full staged copy,
then collects panels, constraints, timing summaries and up to 20 worst paths per
supported check and corner. Show progress/logs, support cancellation and timeout,
and terminate owned extraction descendants on dashboard exit. This is separate
from the detached Gates campaign lifecycle. No synthesis, fitting, programming,
remote execution or physical authorization is implied.

Completed normalized snapshots, extracted reports, provenance and exports persist
in the main checkout's `workdir/dashboard/hw`, shared by worktrees. Unchanged
runs reuse saved extraction without invoking Quartus; changed inputs require
explicit regeneration. Original disappearance must not erase saved results.
Failed/cancelled attempts cannot replace completed results, and refresh/exit or
issue-worktree cleanup must not delete user snapshots. Run comparison, power or
routing analysis and RTL navigation are outside this view.
