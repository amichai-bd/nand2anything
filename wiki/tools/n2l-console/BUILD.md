# Console Build workflow

Build tab, guided Copy and Run and Build actions of the [console](SPEC.md); the [SDK page](SDK.md) owns the HOST build backend and compiler profile.

<!-- wiki-budget: one Build workflow (tab, guided Copy/Run handoff, its actions and their tests) whose receipts and checks reference each other line by line -->

## Build tab

One full-width `SourceBrowser` with **Sources / Ready to copy** shortcuts
(identical navigation): Sources opens `src/nand2linux/sw/demos`, Ready the
checkout's `workdir/ready`; either browses anywhere. The full directory path
wraps above it; Up goes to the parent; Browse shows an inline
absolute-directory input (Q stays text; success hides it); Enter opens a
directory or selects a regular `.c` or compatible static ELF (any filename);
Previous/Next page. Listings ≤ 4096 entries, 100 per page. Below, across the
width: description, controls, selected-source identity and full selected path,
then compact Source/Details (read-only previews, 64 KiB bounded with explicit
truncation, closing with Q/Esc/Close), Build/Cancel/Copy, and arguments/Run.
The browser takes available height (ten-row minimum); everything else keeps
natural height, buttons natural width and three rows; below 64 columns
arguments and Run stack; the pane scrolls on short terminals. Build focus lands
on the browser, or the Sources button while the list is disabled. CLI
selection reveals the parent, page and row in the same browser. Files
selection is independent.

| Rule | Contract |
| --- | --- |
| Catalog | [`console_programs.json`](../../../src/nand2linux/cfg/console_programs.json) supplies descriptions, controls and recommended argv for the [demos](../../../src/nand2linux/sw/demos/README.md) (Aquarium, Donut, Matrix, Snake, Tetris); only an actual catalog path inherits them, a custom namesake stays custom. Recommended animations use one-second frames; Snake uses 0.2 s ticks and 1500 frames (about five minutes). Controls and arguments show before execution. |
| Source reads | ≤ 1 MiB; components opened descriptor-relative without following symlinks; identity, size and timestamps checked around each snapshot; no Files depth limit. |
| Selection | Preflights the parent listing and source snapshot (or ELF validation) in a background job before replacing the selection; refusal or cancel keeps the previous selection, arguments, browser and receipt and says so. Success increments the revision and clears guest receipts; changed bytes invalidate eligibility; unrelated source edits do not invalidate a selected executable. |
| Build | Requires C and an SDK. One cancellable host job plans and compiles (also after same-path edits); no automatic copy or run. Diagnostics and progress persist across Files browsing. Details and `build.inspect` show plan, output and artifact; an immutable plan summary (source/SDK identities, argv, output) is kept apart from the consumable legacy plan and cleared by new selection. Selection, replan and failure invalidate plan/result/copy eligibility. CLI actions: [build program actions](#build-program-actions). |
| Ready | Every successful build publishes an independent snapshot named sanitized program name plus the first eight hex of the ELF SHA-256 (`donut-ee59becc.elf`), written and fsynced privately then linked without replacement; identical rebuilds reuse it; a different file with that name keeps its bytes and the new one takes a numeric suffix (`donut-ee59becc-1.elf`). `workdir/host-builds/<id>/result.json` stays the provenance owner. Browser and selection commit together on the UI thread; cancel or failure keeps the previous browser. Discovery scans ≤ 4096 legacy build directories (metadata reads ≤ 16 KiB, ELF ≤ 256 KiB), exposing every intact validated ELF and skipping malformed or moved records without deleting. Legacy `build.select-saved` keeps its stricter freshness contract. |
| External ELF | No build record or SDK: no-follow regular read and the static RV32 ILP32/ISA, load-memory, entry, stack, SHA-256 and length checks. Copy admission, collision confirmation, upload admission and Run offer and confirmation repeat exact-byte validation; continuations bind result, revision, control generation and Session/remote identity. Authorized Copy keeps its inputs across takeover; unconfirmed actions expire. |
| Copy | Needs a validated ELF and a guided handoff opportunity; feeds the unchanged ELF to the Files Copy engine with exact collision review and names the Inbox destination. Its one-file SHA-256 publication receipt enables Run on that Session. |
| Run | Needs its exact verified guest receipt, checked shell and command confirmation. |
| Progress | Build, Copy/load, Run startup and pipeline jobs share one progress object: measured `current`/`total` bytes, else null counters and a phase with an indeterminate bar; never a percentage from time. A compact global row appears during jobs; Build keeps its latest outcome. Outcomes come from consumed receipts; transfer completion proves neither publication nor exit. |
| Estimate | The last 16 successful upload payload measurements in memory, keyed by transport type, port and baud (never converted to speed): acknowledged bytes between first and last acknowledged progress, excluding setup, approval, SEAL, handback; admitted only after matching size/SHA receipts and a complete Host-to-FPGA copy (failed, cancelled, uncertain, empty and single-progress transfers excluded; helpers, other traffic and VGA never count). Comparable samples are within half to twice the payload size; the label reads **About … transfer only (measured copies)**, else **Transfer estimate unavailable**; restart resets. |

<a id="donut-performance-measurements"></a>
**Donut arithmetic and measurements.** The Donut demo keeps its 80x30 layout,
torus geometry, operands, rounding, lookup table, 32,768 surface samples per
frame, rotation increments and post-frame delay, using 32-bit Q12
multiplication, positive unsigned reciprocal division and signed projection
products (the compiler must give 32-bit `int` and arithmetic signed right
shifts, checked at compile time). Bounds rely only on table magnitudes ≤
4096: |x0|,|z0| ≤ 13516, |y0| ≤ 3686; |y1|,|z1| ≤ 17202; |x2|,|y2| ≤ 30718;
depth ≥ 9422, inverse depth ≤ 1780; column scale product ≤ 189562880, after
the Q12 shift times x2 ≤ 1421629040 < INT32_MAX; row scale half; largest Q12
input product 70459392; normals bounded by 1, 2, 3 Q12 units. Numerator
16777216 over positive depth makes unsigned division equal the signed 64-bit
quotient. Timing accumulators and counters stay 64-bit. All 256 reachable
orientations keep the original renderer's raw cell arrays before the HUD.

Rows 1, 2, 29 and 30 show frame/limit, completed count, average
wall/render/output ms, requested and measured average sleep ms, and hardware
render IPC (`CLOCK_MONOTONIC`; cumulative averages over completed frames,
truncated to 0.1 ms; IPC to two decimals). Frame N reports samples 1..N-1
(frame 1 `N/A`); zero frames keeps the empty stream. Wall spans counter
sampling, render, HUD, output and the full requested sleep; render brackets the
renderer; output brackets home/row writes through `fflush`; measured sleep runs
from that flush to the post-sleep read (scheduler delay included); components
may sum below wall. `period_ms` is an added sleep, not a deadline; 0 removes
it. A clock failure makes all timing `N/A` for the run.

IPC is retired instructions over cycles in coherent perf groups around
completed renders: Donut embeds the byte-identical
[perf helper](../../../src/nand2linux/sw/pmon/perf.h), opens one pinned
exclusive cycles/instructions group with `perf_event_open(pid=-1,cpu=0)`,
RESET/ENABLE before and DISABLE/read after each render. The HUD says `CPU0
perf; U+S+M`: hart-wide (other userspace, kernel, interrupts, firmware), no
privilege filter; renderer clock reads and perf boundaries are inside, health
reads, HUD, output and sleep outside. The
[PMON software contract](../../src/nand2linux/pmon/HAS.md#linux-software) owns
capability, permission, group and read validation; only complete unscaled
samples (`time_running > 0` and equal to `time_enabled`) with nonzero cycles
count. Missing capability, permission denial, contention,
start/stop/read/health failure, malformed or incomplete data or zero cycles
latch IPC `N/A` and close the descriptors; animation continues. Zero frames
opens none; normal and output-error exits close the group. No raw-CSR fallback
or sysctl, counter-enable, firmware, geometry or RTL change; hosts or older
guests show `N/A`. Program measurements do not measure mirror polling or
scanout. Native regressions verify frame bounds, all 256 poses against the
frozen original-renderer hash, UBSan ranges, zero/nonzero delay, known-clock
averages, cumulative IPC and denied-counter recovery.

## Guided Copy and Run

Copy and Run each offer one guided confirmation from a healthy Linux or
unknown shell, an active hardware bridge or an idle mailbox Files interval;
relay intervals, disconnected/passive/faulted/quarantined sessions, conflicting
workers or missing artifacts/receipts are unavailable with a reason. Approval
binds source revision, validated file identity, Session, controls, Files
interval and control generation, and permits `pause VGA → check Linux shell →
copy/Run → restore VGA` (Build Copy also does checked Files closure; Run closes
an idle Files interval first; actual collisions keep separate review). Copy's
preview shows host path, size, hash and Inbox destination; Run's the copied
path, hash and quoted command. Decline changes nothing; unconfirmed previews
expire on takeover; accepted jobs continue and the new owner may cancel
preparation; Run delivery cannot be cancelled or replayed. A later
Host→FPGA Copy or admitted guest Delete (legacy delete path included)
invalidates the copied candidate. Guided Copy supports the mailbox backend;
legacy relay keeps its separate workflow and explicit finish before Run.

After bridge pause, a fresh release result must match Session, operation,
controls, start time and claim token before one bounded shell sync. Old VGA
rows never prove no foreground program; approval permits the shell check even
when release leaves mode unknown (it may reach a running program); only the
exact echo/status/prompt contract establishes readiness. No synthetic mode,
Ctrl-C, retry or termination: unproven release or check stops before copy or
input, keeps fault/quarantine and tells the operator to finish the program and
re-establish the shell. Keyboard input and conflicting operations cannot race
preparation; queued input is discarded by release. Restoration uses ordinary
checked-shell bridge admission after Copy, and the approved Run observation
receipt after input; only fresh controls, readiness token and a new VGA frame
from the matching Session complete it. No frame within the startup wait is a
restoration failure followed by one release request, no retry. Copy and
command-sent receipts survive restoration failure; a job reports success only
after required restoration. `build.inspect.handoff` exposes action, phase and
whether mirroring must be restored. Build Cancel works through preparation and
Copy, and reports why it is unavailable once Run delivery starts.

**Already-present check.** With no Files interval active, Copy first sends one
short checked `Session.exec` after the shell check, before the Files preflight;
it never probes the guest to choose the check.

| Condition | Check typed |
| --- | --- |
| Session holds a v4 Files proof and file ≤ 1 MiB | `n2l-hostd --check NAME SIZE </dev/null;:` (the space before `<` is required: BusyBox ash reads `SIZE<` as a redirect of fd SIZE). Proves presence when its one line is `N2LCHECK:xxh32=` plus the xxHash32 of the validated ELF (host re-checks it against SHA-256 first), then inode, `ls` mode, link count 1, SIZE and the exact path ([Linux](../../src/nand2linux/hostbridge/LINUX.md#inbox-check-mode)). |
| Otherwise (v2, v3 or no proof), file ≤ 256 KiB | Legacy `d=/tmp/n2l-inbox;p="$d"/NAME;test -d "$d" -a ! -L "$d" -a ! -L "$p" -a -f "$p"&&test $(wc -c<"$p") -eq SIZE&&sha256sum<"$p"&&ls -ldni "$p";:` (always exits 0); presence when the output is exactly `<sha256>  -` equal to the ELF then one single-link regular-file line of that size and path. 256 KiB because the 12.5 MHz guest hashes at about 56 µs per byte within 30 s. |
| Larger | Ordinary Copy. |

The Files proof is recorded at every checked mailbox Files close (CLOSE OK and
bridge release verified), bound to the Session, transport and a guest
generation that DMA load, reset and loader operations advance; a reconnect is
another Session; a bridge claim keeps it; a new Files interval clears it until
its own checked close. So the first Copy of a Session, or after a load, uses
the legacy check. No probe: grepping `/usr/bin/n2l-hostd` overran the exec
budget because BusyBox `grep` (`EXTRA_COMPAT` unset) ends lines at every NUL
(v3-009's hostd has 16,052 such lines before the literal; stripping NULs still
took 12 s), and a read-only mailbox HELLO needs the roughly 7 s readiness
preflight and would quarantine on failure. Present: no transfer or interval;
the result reports `already_present` with `files_copied` 0 and progress
**Already present**; the receipt (marked `already_present`) enables Run like a
publication receipt and records the host SHA-256 plus `check` and `verified_by`
(`guest-xxh32` or `guest-sha256`). Anything else, including a different digest
or `N2LCHECK:absent`, keeps the ordinary Copy.

**Run full check.** One checked `Session.exec` of `n2l-run-check NAME
SHA256;:` calling [`/usr/bin/n2l-run-check`](../../../src/nand2linux/sw/linux/buildroot/rootfs_overlay/usr/bin/n2l-run-check),
which tests in order, stopping at the first failure: Inbox is a non-symlink
directory (`inbox`), file not a symlink (`link`), regular file (`file`),
`sha256sum` on stdin prints the receipt digest (`sha`), then `chmod 0700`
(`chmod`); it prints the digest and one `N2LRUN:<reason>` line and exits 0, and
reports `N2LRUN:usage` without touching files unless given one Inbox name
component and 64 lowercase hex digits. If the reply is exactly the shell's
`<shell>: n2l-run-check: not found` (older image), the host types the same
checks once as one inline program. Success requires exact echo, zero status,
prompt and exactly `<sha256>  -` then `N2LRUN:ok`, with the digest equal to the
receipt; anything else stops Run naming the condition, with no retry.

**Run receipt path.** A Build Copy receipt records the file's inode, `ls` mode
and size (from one hostd stat after publication or checked replace, or the
present check's `ls -ldni` line) and the Session's `guest_operations` count,
which every admitted non-passive operation increments (sync, exec, input,
bridge/VGA, Files, DMA, loader, reset, qualification; not passive listen or a
refused admission). Run uses it only when the receipt has an identity, belongs
to the current Session, the count is unchanged, no confirmed-Run output is
pending, the Session is healthy Linux, no Files interval is active and the
controller is idle: then it sends no Sync and types
`p=/tmp/n2l-inbox/NAME;ls -ldni "$p"&&chmod 700 "$p";:`, requiring exactly one
line with the recorded inode, mode and size, one link and regular type, else
stopping with "copied file is not the regular, non-symlink file with the inode,
mode and size of the Copy receipt" (never falling back after typing; `chmod`
may precede the comparison, launch never). Any failed condition takes Sync and
the full check. Accepted trade-off: it trusts no guest process rewrites the
file in place keeping inode and size (deletes, renames and hostd replacement
are caught). The result reports `check: receipt` or `check: full`. A Run's own
input breaks the receipt; a Copy started from the bridge restores VGA, so the
next Run takes the full check.

**Run delivery.** Each check command is printable ASCII ≤ 720 characters
before the status wrapper (the helper call is 81 characters plus the quoted
name). Arguments keep the 512-character input and 16-argument bounds; the final
quoted line plus Enter ≤ 1024 bytes and contains only executable and arguments
(so Up recalls it). It goes through checked `Session.input` (the `/key HEX`
writer), allowing 20 ms pacing plus 10 ms native overhead per byte and 3 s
margin, five-second minimum, 60 s ceiling (echo credit at 2 Mbaud). Success
means the exact byte count returned and mode becomes unknown; anything else is
unresolved and never retried. No shell command follows launch (including during
VGA restoration); exit is observed by the operator, who runs `/sync`. The next
shell command on that Session first drains program output passively (no bytes
sent) until 2 s of quiet within 10 s and 1 MiB, recording `run-output-drain`;
if output is still arriving it fails with "program output still arriving",
types nothing and leaves the Session healthy. A confirmed Run may grant only
foreground bridge observation, never relay, Files, shell commands or an exit
receipt.

**Build+Copy+Run** (`build.build-copy-run {"arguments":"..."}`) is one job
under one confirmation listing every effect (the Build of the exact source, the
destination pattern `<program>-<SHA-256 prefix>.elf` with Copy's guided steps,
Run's check and quoted invocation). It runs the three ordinary steps exactly as
their buttons would without further confirmation (collision review stays
separate); the one difference is that Copy pauses VGA without restoring and
Run restores once ("VGA stays stopped until Run restores it"), so Run takes the
receipt path. It stops at the first failed or cancelled phase with no retry;
each phase leaves its own button's state (a stop after Copy leaves VGA
stopped). The result, `build.inspect.flow` and the Build tab report each phase
`pending`, `running`, `succeeded`, `failed` or `cancelled` (Copy may report
`already present`). Other Build mutations are unavailable meanwhile; Cancel
applies until Run delivery starts.

## Build program actions

All `build.*` activity follows the Build tab. Inspection and navigation need no
control; selection, Build, Copy and Run do. Source selection and its revision
participate in confirmation invalidation; a rejected source or listing
preflight preserves source, revision, arguments, browser, artifact and receipt.
Browser clicks, row selections and path submissions record their widget
identity once before the shared action. `state.build` holds program metadata,
selected path, plan, artifact, output directory, copy receipt, progress
message and bounded diagnostics; saved-build inspection adds `view`,
`saved_id`, `validation_pending`, `copy_estimate`.

| Action | Arguments | Authority | Effect |
| --- | --- | --- | --- |
| `build.sources` | `{}` | Inspect | Open the demos directory in the browser. |
| `build.ready` | `{}` | Inspect | Populate Ready off-thread (job) and open it. |
| `build.saved-refresh` | `{}` | Inspect | Bounded off-thread saved discovery and validation (job). |
| `build.saved-list` | `{offset, limit}` | Inspect | Cached rows (limit 1..100), total, pending flag. |
| `build.saved-page` | `{offset}` | Inspect | Legacy cached page ≤ 100 rows (filesystem paging is `build.browse-page`). |
| `build.select-saved` | `{id}` | Control | Off-thread validation then atomic selection (job); never compiles or restores guest receipts; failure preserves state; success clears Run eligibility. |
| `build.catalog` | `{}` | Inspect | Five programs with descriptions, controls, paths, recommended arguments. |
| `build.select-program` | `{id}` | Control | Select a catalog program, reveal its row, set arguments, invalidate build/copy state. |
| `build.select-file` | `{path}` | Control | Bounded regular `.c`, or a compatible static ELF validated off-thread (job); symlinks refused at every component; catalog paths keep metadata. |
| `build.browse`, `browse-path {path}`, `browse-enter {name}`, `browse-up`, `browse-page {offset}`, `browse-state` | | Inspect | Inline directory input; absolute navigation independent of Files; open a child; parent; page ≤ 100 of ≤ 4096; current directory, page, kinds, sizes. |
| `build.preview`, `build.details` | `{}` | Inspect | Read-only source / build-information popups sharing `view.preview*`. |
| `build.inspect` | `{}` | Inspect | Metadata, plan, artifact, output, receipt, job progress (`build.inspect.progress`), `handoff`, `flow`, last 16000 diagnostic characters. |
| `build.build` | `{}` | Control | One cancellable job: fresh plan (even if unchanged or a legacy plan exists), compile, digest-named publication; Ready selects the result; never Copy or Run. |
| `build.copy-to-fpga` | `{}` | Control | Guided confirmation: pause/check/copy/close/restore for the exact ELF; collisions separate; no Run. |
| `build.run` | `{arguments}` | Control | Guided confirmation: pause/check/Run/restore with exact quoted arguments; reports command sent, `check` and restoration, never exit. |
| `build.build-copy-run` | `{arguments}` | Control | One confirmation chaining Build, Copy, Run; `result.phases` and `build.inspect.flow`. |
| `build.plan` | `{}` | Control | Legacy inert one-use plan; no compile. |
| `build.select-source` | `{}` | Control | Legacy selection of the checked root-level Host `.c`. |
| `build.cancel` | `{}` | Control | Cooperatively cancel the host worker. |

The immutable inspection summary (source/SDK digests, argv, output) survives
consumption of the execution plan and is cleared by new selection or planning;
a compile failure may keep its plan for diagnosis without granting Copy.
Copy/Run entry and confirmation recheck exact bytes and ELF compatibility
off-thread (no per-frame hashing). Guided jobs expose pause, shell check, copy,
preparation/start, Files closure and VGA restore phases; `vga_restored` and
`phase` report restoration; `build.inspect.handoff` exposes `action`, `phase`,
`restore_vga`. Build Cancel, `files.cancel` and `/cancel` route to
`app.cancel-job`.

Copy progress adds `phase`, `rate_bps`, `eta_seconds`, `basis` and `payload:
{current, total, sent, staged, percent}` (null before a payload exists).
Top-level counters measure active transfer (`basis: staged` during mailbox
Sending, else `acknowledged`); awaiting acknowledgement and
Verifying/Finishing have null counters and no ETA but keep payload counts.
`payload.current`/`percent` are guest-acknowledged bytes, `sent` complete
written requests, `staged` mailbox-accepted payload (null otherwise); none
means completion. `files.copy.progress`, job progress and
`build.inspect.progress` share this view.

```sh
python -m src.nand2linux.tools.n2l_console_cli action build.select-program '{"id":"donut"}'
python -m src.nand2linux.tools.n2l_console_cli action build.preview
python -m src.nand2linux.tools.n2l_console_cli action view.preview-close
python -m src.nand2linux.tools.n2l_console_cli action build.build
```

## Build and Run tests

| Test | Coverage |
| --- | --- |
| [`test_n2l_saved_builds.py`](../../../src/nand2linux/tools/tests/test_n2l_saved_builds.py), [`_ui.py`](../../../src/nand2linux/tools/tests/test_n2l_saved_builds_ui.py) | Restart discovery, changed source/SDK/ELF/snapshot, symlinks and stale paths, failed-selection preservation, off-thread verification, cancel, Sources/Ready at 110×25 and 48×24, measured-only estimates. Host build acceptance also runs a real SDK with output in `workdir/`. |
| [`test_n2l_build_browser.py`](../../../src/nand2linux/tools/tests/test_n2l_build_browser.py) | Multi-version/collision publication, external validation, stale-byte Copy/Run refusal, selected-result reveal, measured/unknown and terminal progress, newest-first activity. |
| `test_n2l_console_programs.py`, `_ui.py` | Real/deep paths, bounded reads, symlink/FIFO refusal, same-path replan, cancel, stale Copy/Run rejection, CLI job completion, Files independence, layouts 110×40 and 48×24 with reachable controls, directory/row selection, CLI page and selection parity, popup exits, text-entry isolation; taller terminals grow only the browser. |
| `test_n2l_guided_build` | Mounted TUI and attached CLI against fake UART/bridge and the native mailbox worker: post-keyboard unknown state, exact publication, one command delivery, no-frame restoration failure, preserved receipts, stale approvals, cancel and takeover, Build+Copy+Run success and stops after failed Build or Copy with per-phase status; already-present via exactly one typed `sha256sum` and no `n2l-hostd` without or with a v2/v3 proof (`guest-sha256`), and exactly one `n2l-hostd --check`, no digest or `grep`, with v4 (`guest-xxh32`); receipt path typing no Sync or digest (`check: receipt`), the second Run taking the full check, and each break (missing identity, other Session, changed count, pending output, non-Linux or unhealthy, Files interval, busy, intervening sync, failed Copy touching the guest, bridge-started Copy) forcing it; a replaced file stopping before launch; Build+Copy+Run syncing once with `check: receipt` and VGA restored. Bounded with `try/finally finish(pilot)`; a mutant dropping any condition fails. |
| `test_n2l_build_run` | Real shell: legacy present check (identical, changed, longer, missing, directory, symlink, symlinked Inbox); the v4 hostd check with natively built `n2l-hostd` (also shorter, set-uid, hard-linked, nine malformed argument lists printing only usage); receipt line (same, replaced, longer, mode-changed, symlinked, two links, missing, extra line); installed helper and inline check giving identical output, status and modes for success and each failure (Inbox symlink, file symlink, missing or non-regular, changed hash, failed chmod), quoting, exact arguments, chmod only after a matching hash, `usage` refusals, exact not-found detection. `BusyboxProbeTests` builds BusyBox 1.37.0 `grep`, `tr` and ash from the pinned tarball (`EXTRA_COMPAT` unset) and counts allocator calls: the old probe over hostd must exceed 4 × 5,000 (made 53,554); neither typed check may read hostd and each stays under 5,000 (both 0). In ash on a PTY with soft `RLIMIT_NOFILE` 1,024, the v4 line for sizes 1, 33,632 and 1 MiB must give an argv recorder exactly `--check NAME SIZE` with `[ -t 0 ]` false; controls: the no-space line fails (sizes ≥ the fd limit print exactly `ash: dup2(N,SIZE): Bad file descriptor`, small sizes name an open fd) and without the redirect the stand-in sees the terminal. Skips when the tarball is unavailable. |
| `test_n2l_mailbox_host` | Proof recorded at checked close with the negotiated version, kept by a bridge operation, ended by another native owner, a guest-replacing operation (real DMA-load, warm-reset, loader entry) or another Session; failed intervals leave none. |
| `test_n2l_console` | Post-Run drain reaching quiet and refusing at its bound without typing or faulting; every admitted non-passive operation counting (including `preserve_foreground` and `invalidate_bridge`), passive listen and refused admissions not; native per-byte latency at the maximum line with excessive-delay rejection; 2 Mbaud echo-credit windows (≤ 8 unechoed bytes, no per-byte sleep), mismatch faulting with no further write, unchanged 115200/500000 pacing. |
| Attached CLI | Exact Run preview and confirmation, no bytes before approval, the single check, plain history line, chmod and changed-hash failures, stale selection/controls, unknown mode after send, short-write uncertainty, inline fallback typed once. |

