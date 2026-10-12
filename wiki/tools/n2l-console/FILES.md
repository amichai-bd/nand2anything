# Files workspace contract

The [console PRD](PRD.md) owns user intent, [SPEC](SPEC.md) owns the application
and device lifecycle, and [CONTROL](CONTROL.md) owns attached CLI authority.
This page owns the Files workspace and transfer semantics shared by TUI and CLI.

## Visible model

The Files tab has two persistent panes. **Host · Drop box** is on the left and
starts at `src/nand2linux/sw/dropbox`; it may descend into real directories
below that root. **FPGA · Linux** is on the right and may browse any readable,
canonical absolute directory permitted by the guest service. Its header shows
whether the list is offline, loading, or live. Opening the tab has no device
effect. **Browse FPGA** explicitly starts the Files service, pauses a running
VGA bridge, and lists `/`. A busy or unverified Linux shell refuses the request
with a recovery instruction. The service never starts merely because the user
checked a host item.
An explicitly selected 2 Mbaud connection uses this same Files workspace after
checked Linux sync and the usual exclusive bridge claim. Rate selection does
not change mailbox ACK, file hash, confirmation, timeout or uncertain-result
rules. The default connection is 2 Mbaud (the 2 Mbaud-only DMA image); 500 kbaud
remains an explicit legacy choice.
Build selects a repository catalog program or an explicitly browsed regular
`.c` source independently of Files, including custom sources outside the drop
box; see [the Build contract](SPEC.md#textual-console-app-dashboard-styling). Only the retained legacy
`build.select-source` action requires a checked source at the drop-box root.
Files navigation does not change Build's catalog/custom source selection.
Build's explicit Copy to FPGA uses the validated ELF from its generated output
directory as a one-file source of this same bounded Copy engine. Its Inbox name
is the Ready snapshot name, the program plus a short SHA-256 prefix (for example
`/tmp/n2l-inbox/donut-ee59becc.elf`). Before the Files preflight, one short
shell check reports an existing file with the same name and bytes as
already present and skips the transfer. The check is the image's
`n2l-hostd --check` xxHash32 when the Session has proven a Files v4 guest,
otherwise one typed SHA-256 (see
[SPEC](SPEC.md#textual-console-app-dashboard-styling)); any other existing
name gets the ordinary collision review below. Build alone neither copies nor starts a program; only
the explicitly confirmed Build+Copy+Run job chains them. A matching Inbox
publication receipt is the only Build Run candidate; Run uses a checked-shell
confirmation and the existing UART input route described in
[SPEC](SPEC.md#textual-console-app-dashboard-styling).

Each row shows an entry name, type when known, size when known, and a checkbox.
Checking one or more rows in one pane clears all checks in the other pane.
Changing a path clears that pane's checks. A selection has one source side and
no hidden destination picker. The two actions read **Copy to FPGA →** and
**← Copy to Host**; only the action matching the selected source is enabled.
The fixed FPGA destination is `/tmp/n2l-inbox` (a writable RAM filesystem
directory); the fixed host destination is the drop-box root. A selected file
lands at `DEST/name`; a selected folder lands at `DEST/name/...`, preserving
its bounded subtree. Files bootstrap refuses a symlinked Inbox and checks its
root ownership and 0700 directory mode using BusyBox `ls -ldn`; a missing or
unexpected result blocks activation. The Inbox is not persistent across board resets. `/host`
remains an internal read-only/noexec staging mailbox and is never presented as
the destination. Files contains no compile controls and never calls a transfer
"Sync".

The lower panel stays visible and shows the current copy's source, destination,
acknowledged bytes, file count, exact result and last failure. The file lists stay
visible alongside the copy controls at 120×40 and 134×36 terminal sizes. Files
uses compact navigation buttons; the generic shell command box and action row
remain on Terminal, with global keyboard shortcuts available on Files. The `/`
and `:` shortcuts reveal the command box within Files without leaving its active
service; the box is hidden again on the next visit to Files. A dialog
may cover the workspace while CLI navigation changes tabs; closing the
dialog reapplies the current tab's layout before presenting the workspace. A helper
upload is labelled as preparation rather than asking the user to interrupt it
to obtain a shell. Browsing remains available during a copy, but starting
another copy is refused until the first
ends. Leaving Files while copying lets the operation reach a terminal result;
checked handback then restores the previous VGA bridge. An uncertain worker or
serial outcome is shown as UNKNOWN and blocks reuse until the existing recovery
contract restores a known state. No write is inferred from a packet send alone.

## Planning, collisions and approval

Both sides enumerate a bounded manifest before writing. Every source component
must be a regular file or real directory. Symbolic links, special files,
noncanonical paths, `.`/`..`, reserved internal basenames and paths escaping
the host drop box are refused. A copy permits at most 64 files, 8 directory
levels and 1 MiB of payload. The per-file limit is the active Files session's:
1 MiB only when a mailbox session negotiated v3 and its HELLO names that
`limit`, otherwise 256 KiB (legacy relay and mailbox v2). The limit is never
assumed from the version or the image. A host-side selection is frozen with a
1 MiB read bound before its session exists; the session's limit then applies
to the whole selection before the first transfer. An over-limit selection is
refused before any destination mutation, with a message naming the active
limit ([`n2l_files_workspace.file_limit`](../../../src/nand2linux/tools/n2l_files_workspace.py)). Listings are capped at
256 names per guest directory and 4096 names per host directory, with truncation
made explicit rather than treated as a complete folder. Preview reads at most
64 KiB and renders escaped text or hex, never executable content.
FPGA-to-Host planning reads each selected guest file into a verified bounded
local snapshot before collision review. Approval copies those frozen bytes,
and a changed or missing snapshot is refused; later guest edits cannot alter
the approved content. Temporary snapshots are removed after success, skip,
cancel or failure.

For one selected regular host file (including Build Copy), preflight inspects
only its exact Inbox destination with optional STAT; it does not enumerate
unrelated Inbox names. Directory and multi-file selections retain their bounded
complete listings. Optional inspection uses the existing worker records on both
mailbox and relay backends. Only this inspection job's matching, acknowledged
COMMIT with FAILED/ENOENT at the open phase, no cleanup and empty result may
start automatic CANCEL. BEGIN/PATH errors, other errors, UNKNOWN, stale or
mismatched receipts cannot establish absence. The job remains open until the
existing CANCEL is acknowledged with successful CANCELLED state and complete
cleanup; only then is a typed, path-bound absent result available for Copy.
The [worker contract](../../../src/nand2linux/sw/workbench/README.md) owns these
records. A missing or failed cleanup refuses copying, and owner cancellation
during inspection or cleanup stops the enclosing Copy. A new job cannot start
before the terminal acknowledgement.

An existing regular destination still requires the identity/size/hash review
below. The single-file path refuses directories and special files as destinations;
symlinks and traversal failures remain refused by the no-follow worker. Rename
checks the exact new destination with optional STAT and refuses an occupied name
before uploading. Inbox readiness, source revalidation, private staging,
SEAL/hash/fsync/MODE, matching publication receipts and checked handback remain
required. A name appearing after inspection is protected by atomic no-replace
PUBLISH; absence is never authorization to overwrite. A vanished parent is not
recreated by this path.

For every conflicting file target, including files nested in an existing
destination folder, one review list names the source, target and current
destination identity. The user chooses **Replace**, **Rename** to a valid
available basename, or **Skip** for each file collision. Existing real
destination folders merge with the selected source subtree after a bounded
complete preflight. In directory and multi-file selections, a folder-vs-file
or file-vs-folder collision offers Rename or Skip, never recursive replacement. The review lists every conflict and
its proposed choice; the progress panel reports copied paths and verified
bytes after the operation.
An existing destination file above the active per-file review bound can be skipped or
renamed around, but cannot be replaced through Files because its content cannot
be verified within the bound.
Nothing is written while this review is pending. Confirmation is bound to the
source content/metadata, destination identity, session and control generation;
if any changes, planning must restart. A no-conflict plan starts immediately
when Copy is pressed. A conflict plan starts only after exact confirmation.
The user may cancel without a write. Rename affects only that destination row;
relative subtrees remain intact. A replace is staged and verified before an
atomic publication at the destination; a failed transfer preserves the old
file, and a changed destination is refused. If a whole batch fails, already
completed files remain with per-file receipts; it is not represented as an
all-or-nothing transaction.
The failed or cancelled job reports the verified file count and byte total, and
its completed per-file receipts remain in the bounded workspace history. The
file whose publication is uncertain is never counted as completed.

The host rechecks each existing parent directory before publishing into it.
When a reviewed folder batch creates a child directory or stages and publishes
a file, it advances that parent directory's reviewed identity only after
checking the exact expected name change and the directory's device/inode.
Other changes still stop the batch. A newly created child is checked again
after directory sync, and every path traversal remains no-follow.
FPGA file replacement reviews the current file digest and reads it again before
the replacement command. Cancelling while that command is running waits for
its terminal result; an unproved outcome is reported as uncertain. A host
directory-sync failure after a file or folder mutation is also uncertain and
blocks further Files mutations until the console is restarted and the drop box
is inspected.
The attached CLI reports such an outcome as an unresolved job and exposes the
affected Inbox path and any staged path for inspection. Further Copy and Delete
requests are refused in that TUI instance.

**Delete** is a separate exact-confirmed action on either side. It lists every
affected path before approval, refuses links/special files, checks identities
again at execution, and reports each completed deletion. No copy or preview
deletes anything. Deleting a nonempty directory requires a complete bounded
manifest and an explicit recursive-delete choice. No stale confirmation can
delete a later selection.
Host file Delete streams a digest for exact review, including files larger than
the Copy limit, without holding the file contents in memory. It refuses a host
file above 4 MiB before reading it so a review cannot stall the TUI on an
unbounded file. The entire selected Delete manifest is capped at 16 MiB and
checked before any file is hashed.

## Backend and authority

The [mailbox service contract](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service) owns
the shared-memory request/response transport, explicit backend selection,
guarded ownership and checked close. The same workspace operations use either
mailbox or explicitly selected legacy relay. A missing mailbox capability is
reported before file mutation, with no silent transport fallback. Mailbox
mode pauses VGA while Files owns the bridge and retains the ordinary Linux
shell; running a copied program remains a separate confirmed keyboard action.

Before any mailbox bridge claim, a bounded checked-shell preflight verifies
the daemon's [readiness record](../../src/nand2linux/hostbridge/HAS.md#readiness-before-mailbox-ownership), live
process birth identity and the current Inbox's real directory/root0700 metadata.
Guest startup provisions a missing Inbox; host preflight never creates it.
The host types `n2l-files-preflight;:`, calling the image's read-only
[`/usr/bin/n2l-files-preflight`](../../../src/nand2linux/sw/linux/buildroot/rootfs_overlay/usr/bin/n2l-files-preflight),
which performs exactly the checks and prints exactly the output of the inline
command in [n2l_mailbox_session.py](../../../src/nand2linux/tools/n2l_mailbox_session.py)
and always exits 0. Only a reply that is exactly the shell's
`<shell>: n2l-files-preflight: not found` line (an older image) makes the host
type that inline command once; a not-ready helper reply is final.
Missing readiness or unsafe metadata refuses activation with Linux still healthy,
without mailbox writes or quarantine. Retry explicitly when startup is ready, or
select legacy relay for an older image. HELLO must match the readiness epoch;
uncertainty after mailbox ownership begins retains the durable guard.

Files offers mailbox v3 first. The service contract owns the single v2 retry:
only a verified, bare version-2 MALFORMED answer to the v3 HELLO permits it,
and every other outcome is refused with the guard retained. In a v3 session the
host sends setup (BEGIN>PATH>COMMIT) and publication (SEAL>MODE>PUBLISH) as
one record each, pipelines CHUNK/NEXT with credit 2 and receipts riding with the
next fragment, and asks the daemon to hold its reply instead of polling. Each
step still completes locally only after its receipt is transmitted, so a
single-block copy is six records. The Files ready message and the
`mailbox-files-open` event name the negotiated version.

Settings and the finite CLI settings action select `files_backend` as `mailbox`
or `relay`. Fresh settings default to mailbox; imported nonempty settings without
this field retain relay until explicitly changed. Prestart Copy estimates use
comparable successful samples from the same selected or active Files backend,
port, baud and native transport; no comparable sample leaves that estimate
unavailable. Active Copy does not require history. Mailbox uploads show Sending
with the current file's staged-byte percentage, measured throughput and remaining
payload time labeled send ETA. Staged bytes count only payload ranges accepted by checked bridge
write replies; mailbox/batch/frame/request headers and word padding never count.
The source Pump timestamps samples, so draining a queued batch of events in the
UI cannot manufacture a high transfer rate. At most one progress event follows
each accepted 256-byte write burst (at most 256 per mailbox block). With native
bridge sequences, the accepted bursts of one sequence publish their progress
together after its checked replies. A failed burst adds no progress and no
retry; telemetry changes no wire message or authority. Per-request and
per-phase mailbox timing, with bridge packet and native exchange counts, is in
the session event log as specified by the
[transport contract](../../src/nand2linux/hostbridge/HAS.md#throughput-boundaries).

Staged bytes, whole-request sent bytes and guest file-service acknowledged bytes
remain separate in structured progress. The visible Sending label calls accepted
staging bytes “sent”; this does not mean guest acceptance or publication. Relay
uploads and downloads continue to use acknowledged payload bytes. Rates use recent samples from the
last five seconds (at most 128, retaining one older boundary sample). Before a
positive measured interval, after five seconds without a source sample, or with
zero measured throughput, rate/ETA are unavailable and the status says Measuring.
Percentages are floored, never inferred from elapsed time. ETA is only remaining
payload time and excludes setup, guest acknowledgement, verification, publication
and handback.

After all mailbox bytes are staged the label says Waiting for FPGA confirmation;
after guest acknowledgement it says Verifying. Replacement publication and
readback use distinct Finishing/Verifying phases and retain the uploaded payload
counts; their download counters cannot reset those counts. These phases use an
indeterminate bar and no ETA. A full payload is not a complete Copy: only the
checked publication/readback receipt and required handback permit success.
Cancellation/failed-operation handback never claims payload verification merely
because Files is closing. A pending cancellation keeps the existing bounded
in-flight block semantics; no new block is issued after cancellation.

A file no larger than 65,400 bytes now shows intermediate Sending samples within
its single mailbox block, while guest ACK remains at zero until the whole block
is acknowledged. Zero-length files go directly to verification without a byte
percentage. Multi-file copies identify the current file index and reset payload
measurements for a new file. Files, Build and attached CLI jobs share this
stage-aware presentation without adding display rows.

The Textual application owns the workspace state and finite action handlers;
Controller/Workbench remain the only UART/device authority. TUI buttons and
the attached CLI invoke the same actions, confirmation binding, job tracker and
audit. Structured state includes both paths and bounded rows, selected
relative paths, active source, fixed destinations, pending collision choices,
progress, receipts and disabled-action reasons. Navigation and inspection are
read-only under either control mode. Copy, delete, guest service transitions
and confirmation require the current controller. Activity records attempts,
rejections, confirmation lifecycle, status and receipts with TUI/CLI caller,
but no file contents or typed shell secrets.

A legacy relay Files interval compiles the relay from this source tree, verifies
its artifact and activates that exact build before offering Inbox Copy. It does
not reuse an unverified older relay. A mailbox interval instead requires the
qualified Linux image, versioned HELLO and matched OPEN/READY described in
[the transport contract](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service); it does not
compile or activate a relay. Both use the same host upload route, offering only the
fixed Inbox and internal staging area, creates parent directories through the
no-follow worker, and
publishes no-replace or checked replace from a sealed, digest-verified
temporary file. Host writes
use descriptor-relative, no-follow traversal below the drop-box root and
verified temporary publication. Reads use the existing bounded file channel;
verified host downloads are installed in the drop box only after receipt and
collision decision. Protocol uncertainty retains the existing no-replay rule.

Every Copy receipt (to the FPGA, a checked replace, an already-present file,
and to the host) records the host's SHA-256 of the bytes as `sha256`, in every
mailbox version. It also records the guest digest that proved the guest bytes
equal:

- `check`: `{"alg": "xxh32" | "sha256", "value": hex}`;
- `verified_by`: `guest-xxh32` for a
  [mailbox v4](../../src/nand2linux/hostbridge/HAS.md#version-4-xxhash32-digests)
  session or an `n2l-hostd --check` present check, and `guest-sha256`
  otherwise.

Consumers that compare receipts (Build Run, collision review, replace
readback) use `sha256`.

## Verification

The [setup tests](../../../src/nand2linux/tools/tests/test_n2l_copy_setup.py)
exercise exact guarded echo and optional STAT across real FileChannel ACK and
terminal transitions, including bad receipts, errors and cleanup. The
[native mailbox tests](../../../src/nand2linux/tools/tests/test_n2l_mailbox_native.py)
exercise the unchanged guest worker and Pump, including absence cleanup and a
destination appearing before publication. Workspace pilot tests cover single-file
selection, conflict hashing, rename refusal, cancellation, stale results and
unchanged directory/multi-file listing selection. These are offline evidence;
whole-Copy duration and restored VGA require separate physical measurement.

Pure planning tests cover selection exclusivity, exact target mapping,
recursion, limits, rename/skip/replace, source and destination invalidation,
and path attacks. Worker and host-store tests cover no-follow traversal,
no-replace, atomic replace, digest failure, cancellation and uncertainty.
Textual pilot and real attached-CLI tests cover every visible action and
ownership gate, no board action on tab entry, progress and handback. Layout
tests check actual file-row clicks and the bounds of tables, direction
controls and progress at 134×36, 120×40 and 160×50; a visible widget flag alone
does not establish that a control is reachable. Shortcut tests type into the
visible command field without leaving the Files service, and rapid view changes
must ignore obsolete tab-activation events. Native
guest tests do not count as physical evidence. Physical acceptance checks
both directions and SHA-256, collision choices, busy-shell refusal and VGA
return on the DE2-115 with the exact installed image and selected service
identified: daemon/driver provenance for mailbox, exact relay artifact for relay.

The host transport boundaries are exercised by
[`test_n2l_mailbox_host.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_host.py):
record and batch validation, pending-window refusal, durable guard retention,
old-daemon ACK rejection and a lost bridge WRITE without replay. It also runs
the installed preflight helper and the inline command against the same private
Inbox, marker and live process for every readiness case and requires identical
output, and checks that only a not-found helper reply types the inline command.
[`test_n2l_mailbox_v3_host.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_v3_host.py)
covers the v3 offer, the single v2 retry and every no-retry HELLO outcome, the
applied-prefix refusal and v3 batch bounds;
[`test_n2l_files_limit.py`](../../../src/nand2linux/tools/tests/test_n2l_files_limit.py)
covers the negotiated per-file limit and its messages.
[`test_n2l_mailbox_native.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_native.py)
compiles the real guest C record harness with warnings treated as failures and
runs existing host file/child channels against its supervised filesystem worker,
once over a v2 session and once over the negotiated v3 client (including an
exactly-1 MiB round trip, 1 MiB + 1 and v2 256 KiB + 1 refusals without records).
It also drives attached CLI jobs, confirmed deletion and checked Files closure
through the production Session and a model of the existing bridge packets.
Native paths and generated outputs are isolated below `workdir/`; the test never
opens a UART or changes board state. During isolated host/guest development,
`N2L_MAILBOX_GUEST_ROOT` may name the guest checkout; the default is the current
checkout. The build records the command and source hashes with its evidence.
