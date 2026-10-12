# nand2linux console Files workspace

The Files workspace and transfer semantics are shared by TUI and attached
CLI; the [mailbox service contract](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service)
owns the shared-memory transport, backend selection, guarded ownership and
checked close.


Part of the [console specification](SPEC.md), which owns the application,
device lifecycle and [attached control](CONTROL.md#shared-tui-and-attached-cli-control).

## Visible model

| Element | Contract |
| --- | --- |
| Panes | **Host · Drop box** (left) starts at `src/nand2linux/sw/dropbox` and may descend into real directories below it; **FPGA · Linux** (right) browses any readable canonical absolute directory the guest service permits, its header showing offline, loading or live. |
| Activation | Opening the tab has no device effect. **Browse FPGA** starts the Files service, pauses a running VGA bridge and lists `/`; a busy or unverified shell refuses with a recovery instruction; checking a host item never starts it. The default 2 Mbaud connection (500 kbaud is an explicit legacy choice) uses the same workspace after checked sync and the bridge claim; rate changes no ACK, hash, confirmation, timeout or uncertainty rule. |
| Rows | Name, type and size when known, checkbox. Checking in one pane clears the other; changing a path clears that pane. |
| Actions | **Copy to FPGA →** and **← Copy to Host**, only the one matching the source enabled; no hidden destination picker, no compile controls, never called "Sync". |
| Destinations | FPGA: `/tmp/n2l-inbox` (RAM filesystem, lost on board reset); host: the drop-box root. A file lands at `DEST/name`, a folder at `DEST/name/...` with its bounded subtree. Bootstrap refuses a symlinked Inbox and checks root ownership and mode 0700 with BusyBox `ls -ldn`; unexpected results block activation. `/host` stays internal staging. |
| Progress panel | Always visible: source, destination, acknowledged bytes, file count, exact result, last failure; lists stay visible at 120×40 and 134×36. |
| Navigation | Compact buttons; the shell command box stays on Terminal; `/` and `:` reveal it within Files without leaving the service (hidden on the next visit). Closing a dialog reapplies the current tab's layout. Helper uploads are labelled preparation. |
| Concurrency | Browsing continues during a copy; a second copy is refused until the first ends. Leaving Files lets the copy finish, then checked handback restores VGA. Uncertain worker or serial outcomes show UNKNOWN and block reuse until recovery; no write is inferred from a packet send. |

Build selects its source independently of Files (only the legacy
`build.select-source` needs a checked drop-box root source). Build's Copy to
FPGA feeds its validated ELF as a one-file source of this engine under its
Ready name (for example `/tmp/n2l-inbox/donut-ee59becc.elf`), after the
[already-present check](BUILD.md#guided-copy-and-run); only the confirmed
Build+Copy+Run chains copy and run.

## Planning, collisions and approval

| Limit | Value |
| --- | --- |
| Components | Regular files and real directories only: links, special files, noncanonical paths, `.`/`..`, reserved basenames and paths escaping the drop box are refused. |
| Copy | ≤ 64 files, 8 directory levels, 1 MiB payload. |
| Per file | 1 MiB only when a mailbox session negotiated v3 and its HELLO names that `limit`, else 256 KiB (relay, mailbox v2); never assumed from version or image. A host selection is frozen with a 1 MiB read bound before the session exists; the session limit then applies to the whole selection before the first transfer; over-limit is refused before any mutation, naming the limit ([`n2l_files_workspace.file_limit`](../../../src/nand2linux/tools/n2l_files_workspace.py)). |
| Listings | 256 names per guest directory, 4096 per host directory; truncation explicit. |
| Preview | 64 KiB, escaped text or hex. |

FPGA-to-Host planning reads each guest file into a verified local snapshot
before review; approval copies those frozen bytes (a changed or missing
snapshot is refused); temporaries are removed after any outcome.

**Single regular host file** (including Build Copy): preflight inspects only
its exact Inbox destination with optional STAT. Only this job's matching
acknowledged COMMIT with FAILED/ENOENT at the open phase, no cleanup and empty
result may start automatic CANCEL; the job stays open until CANCEL is
acknowledged CANCELLED with complete cleanup, and only then is a typed,
path-bound absent result available. BEGIN/PATH errors, other errors, UNKNOWN,
stale or mismatched receipts never establish absence; failed cleanup refuses
copying; owner cancellation stops the Copy; no new job before the terminal
acknowledgement ([worker contract](../../../src/nand2linux/sw/workbench/README.md)).
Directories and special files are refused as destinations; Rename checks the
new name with STAT first; a name appearing later is protected by atomic
no-replace PUBLISH; a vanished parent is not recreated. Directory and
multi-file selections keep bounded complete listings.

**Collisions**: one review list names source, target and current destination
identity for every conflicting file (nested ones included), each with
**Replace**, **Rename** (valid available basename) or **Skip**; existing real
folders merge after bounded preflight; folder-vs-file collisions offer Rename
or Skip only; a destination above the per-file bound can be skipped or renamed
around, never replaced. Nothing is written while review is pending.
Confirmation binds source content and metadata, destination identity, session
and control generation; any change restarts planning. No-conflict plans start
on Copy. Rename affects only its row. Replace is staged and verified before
atomic publication; failure keeps the old file; a changed destination is
refused. Batches are not transactional: completed files keep per-file receipts,
a failed or cancelled job reports verified file count and bytes, and an
uncertain publication is never counted.

The host rechecks each parent before publishing and advances its reviewed
identity only after the exact expected name change and device/inode; other
changes stop the batch; a new child directory is rechecked after directory
sync; traversal is no-follow. FPGA replacement reviews and rereads the current
digest before the replace command; cancelling waits for its result (unproved
is uncertain). A host directory-sync failure after a mutation is uncertain and
blocks Files mutations until a console restart and drop-box inspection; the CLI
reports an unresolved job with the affected Inbox and staged paths, and further
Copy and Delete are refused in that TUI.

**Delete** is a separate exact-confirmed action on either side: it lists every
affected path, refuses links and special files, rechecks identities at
execution and reports each deletion; nonempty directories need a complete
bounded manifest and an explicit recursive choice; no stale confirmation
deletes a later selection. Host Delete streams a digest for review without
holding contents, refuses a file above 4 MiB before reading, and caps the whole
manifest at 16 MiB before hashing.

## Backend and authority

Settings (and the finite settings action) select `files_backend` `mailbox` or
`relay`: fresh settings default to mailbox; imported nonempty settings without
the field keep relay. A missing mailbox capability is reported before
mutation, with no fallback. Mailbox pauses VGA while Files owns the bridge and
keeps the ordinary shell. A legacy relay interval compiles the relay from this
tree, verifies and activates that exact build (never an older relay); a
mailbox interval needs the qualified image, versioned HELLO and matched
OPEN/READY and compiles nothing. Both use the same upload route (fixed Inbox
and staging only, no-follow parent creation, no-replace or checked replace from
a sealed digest-verified temporary); host writes are descriptor-relative
no-follow under the drop-box root with verified temporary publication;
downloads install in the drop box only after receipt and collision decision.

**Preflight.** Before any mailbox claim, a checked-shell preflight verifies the
daemon's [readiness record](../../src/nand2linux/hostbridge/HAS.md#readiness-before-mailbox-ownership), live
process birth identity and the Inbox's real directory/root/0700 metadata
(guest startup provisions a missing Inbox; the host never creates it). The host
types `n2l-files-preflight;:`, calling the read-only
[`/usr/bin/n2l-files-preflight`](../../../src/nand2linux/sw/linux/buildroot/rootfs_overlay/usr/bin/n2l-files-preflight),
which performs exactly the checks and output of the inline command in
[n2l_mailbox_session.py](../../../src/nand2linux/tools/n2l_mailbox_session.py)
and exits 0; only an exact `<shell>: n2l-files-preflight: not found` reply
makes the host type the inline command once; a not-ready reply is final.
Missing readiness or unsafe metadata refuses with Linux healthy, no mailbox
writes and no quarantine (retry when ready, or select relay for an older
image). HELLO must match the readiness epoch; uncertainty after ownership
begins keeps the durable guard.

**Version.** Files offers mailbox v3 first; only a verified bare version-2
MALFORMED answer permits the single v2 retry, every other outcome is refused
with the guard kept. v3 sends setup (BEGIN>PATH>COMMIT) and publication
(SEAL>MODE>PUBLISH) as one record each, pipelines CHUNK/NEXT with credit 2 and
receipts riding the next fragment, and asks the daemon to hold its reply
instead of polling; each step completes locally only after its receipt is sent,
so a single-block copy is six records. The ready message and
`mailbox-files-open` event name the version.

**Progress.** Staged bytes (payload ranges accepted by checked bridge write
replies, never headers or padding), whole-request sent bytes and guest
acknowledged bytes stay separate; Sending calls staged bytes "sent" (not guest
acceptance). Relay transfers use acknowledged payload bytes. The source Pump
timestamps samples; at most one event per accepted 256-byte burst (≤ 256 per
block), native sequences publishing together after their replies; a failed
burst adds nothing. Rates use the last five seconds (≤ 128 samples plus one
older boundary); before a positive interval, after 5 s without a sample or at
zero rate the status says Measuring. Percentages are floored; ETA is remaining
payload time only. After staging the label is Waiting for FPGA confirmation,
after acknowledgement Verifying; replacement publication and readback have
Finishing/Verifying phases (indeterminate, no ETA) and keep upload counts. Only
the checked publication/readback receipt and handback mean success;
cancellation handback never claims verification; no new block after cancel. A
file ≤ 65,400 bytes shows Sending samples within its single block while guest
ACK stays 0; empty files go straight to verification; multi-file copies show the
file index and reset measurements per file. Prestart estimates use samples of
the same backend, port, baud and native transport. Per-request and per-phase
timing with packet and exchange counts is logged as in the
[transport contract](../../src/nand2linux/hostbridge/HAS.md#throughput-boundaries).

**Receipts.** Every Copy receipt (to FPGA, checked replace, already present, to
host) records the host's `sha256` plus `check` `{"alg": "xxh32" | "sha256",
"value": hex}` and `verified_by`: `guest-xxh32` for a
[mailbox v4](../../src/nand2linux/hostbridge/HAS.md#version-4-xxhash32-digests)
session or an `n2l-hostd --check`, else `guest-sha256`. Consumers (Build Run,
collision review, replace readback) compare `sha256`.

**Authority.** The app owns workspace state and finite handlers;
Controller/Workbench stay the only device authority. TUI and CLI share actions,
confirmation binding, job tracker and audit. Structured state has both paths,
bounded rows, selected paths, source, destinations, pending choices, progress,
receipts and disabled reasons. Navigation and inspection are read-only in
either mode; copy, delete, service transitions and confirmation need control.
Activity records attempts, rejections, confirmations, status and receipts with
caller, never contents or typed secrets.

## Files tests

| Test | Coverage |
| --- | --- |
| [`test_n2l_copy_setup.py`](../../../src/nand2linux/tools/tests/test_n2l_copy_setup.py) | Guarded echo and optional STAT across real FileChannel ACK and terminal transitions, bad receipts, errors, cleanup. |
| [`test_n2l_mailbox_native.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_native.py) | Compiles the real guest C harness with warnings as failures and runs host file/child channels against its worker over v2 and negotiated v3 (exact 1 MiB round trip, 1 MiB + 1 and v2 256 KiB + 1 refused without records); absence cleanup; a destination appearing before publication; attached CLI jobs, confirmed delete and checked closure through the production Session and a bridge packet model. Outputs under `workdir/`; no UART. `N2L_MAILBOX_GUEST_ROOT` may name the guest checkout; command and source hashes recorded. |
| [`test_n2l_mailbox_host.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_host.py) | Record and batch validation, pending-window refusal, guard retention, old-daemon ACK rejection, lost bridge WRITE without replay; installed preflight helper and inline command give identical output for every readiness case; only not-found types the inline command. |
| [`test_n2l_mailbox_v3_host.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_v3_host.py) | v3 offer, single v2 retry, every no-retry HELLO outcome, applied-prefix refusal, v3 batch bounds. |
| [`test_n2l_files_limit.py`](../../../src/nand2linux/tools/tests/test_n2l_files_limit.py) | Negotiated per-file limit and messages. |
| Planning, worker, host store | Selection exclusivity, target mapping, recursion, limits, rename/skip/replace, invalidation, path attacks; no-follow, no-replace, atomic replace, digest failure, cancel, uncertainty. |
| Pilots and attached CLI | Every visible action and gate, no board action on tab entry, progress, handback; single-file selection, conflict hashing, rename refusal, stale results; file-row clicks and control bounds at 134×36, 120×40, 160×50 (a visible flag alone is not reachability); typing into the command field without leaving Files; obsolete tab-activation events ignored. |

Physical acceptance checks both directions with SHA-256, collision choices,
busy-shell refusal and VGA return on the DE2-115 with the exact image and
service identified (daemon/driver provenance, or exact relay artifact).
