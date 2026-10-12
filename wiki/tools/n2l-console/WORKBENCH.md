# Console workbench

Workbench components of the [console](SPEC.md): preview, service models,
`/host`, guest C services, remote commands and the shared-window probe. The
[wire page](WIRE.md) owns their envelopes; the [Files workspace](FILES.md)
owns Inbox/Dropbox copy.

## Local preview

Preview opens one checked Host file, or the bounded verified read of one
checked FPGA file, in a local modal; missing, cancelled or failed reads create
no eligibility; it never builds, uploads or runs.
[The viewer](../../../src/nand2linux/tools/n2l_workbench_preview.py) shows at
most 65536 bytes. Generic HOST preview uses `regular_slice(path, offset,
length)` (offset 0) with a leaf-nofollow nonblocking descriptor; Files reads
use their rooted store; Build snapshots and C preview use `source_bytes` with
nofollow traversal of every component. Nonregular files, invalid ranges, leaf
replacement and size/mtime/ctime changes across the read are rejected; large
files give a prefix labelled TRUNCATED with exact range and total size
(coherent snapshots, not a sandbox). A completed download (≤ 256 KiB) is reread
and its size/SHA checked; only a matching current-controller receipt earns
`Verified guest download` (the same path through HOST is labelled HOST; no
sidecar import). `T`/`H` select UTF-8 text or hex (invalid UTF-8 and controls
escaped; hex with offsets and printable gutter; empty files explicit; long
lines wrap). Arrows, PgUp/PgDn, Home/End scroll; Esc/Q/Enter/Ctrl-C close;
every other key and mouse event (F2..F5/F10, connection, Run/Build shortcuts)
is consumed even while loading or failed. Closing a pending read discards its
result only; errors never invalidate selection, plan, artifact or diagnostics.
Preview needs the host worker idle (never steals a Build), runs beside the UART
worker, leaves the VGA grid unchanged, and never auto-reads or executes.
[Preview tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_preview.py)
cover empty/UTF-8/invalid/control data, bounds, truncation, long lines, range
errors, special files, symlinks, replacement, mutation, receipt hash mismatch,
failed/cancelled reads, preserved Build state, key isolation; `PreviewScreen`
tests cover the modal.

## Tab actions

[n2l_workbench_ui.py](../../../src/nand2linux/tools/n2l_workbench_ui.py)
supplies `Workbench` to the app (`action`, `remote_command`, `poll`, `lines`;
its curses-era `key` router remains only for unit tests). `--host-directory`
redirects the drop-box listing (default `src/nand2linux/sw/dropbox` or the
saved setting) and `--sdk-manifest` supplies a manifest; startup scans,
validates, connects and builds nothing. The model keeps its low-level command
grammar for diagnostics and tests; visible Files actions do not expose the old
Send as is, Compile and send, `/host` or reservation controls. The local
worker holds no Session; the 50 ms tick polls the UART owner on every tab.
Switching tabs cancels nothing and sends nothing. C/Ctrl-C on a local tab
cancels only the HOST job (late results discarded); a busy job queues nothing;
errors and filenames are escaped; on exit the worker is cancelled and joined
within 35 s before console cleanup. [UI tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_ui.py)
cover plan/build, one-use outputs, paging, invalid selection, missing SDK, late
success after cancel, plan scrolling, escaping; app pilots prove the owner is
polled on every tab and local keys never reach guest input.

## File and child service models

[n2l_file_service.py](../../../src/nand2linux/tools/n2l_file_service.py) and
[n2l_child_service.py](../../../src/nand2linux/tools/n2l_child_service.py) are
transport-independent Python references (no wire kinds, not wired to the Pump;
no guest Python assumed). Their syscalls may block even with O_NONBLOCK and
must never run in the Pump or relay loop; guest integration needs an owned
worker with bounded nonblocking IPC, one operation, deadlines and reaping.

| Model | Contract |
| --- | --- |
| `Upload` | Nonzero session/transfer identity, length 0..256 KiB, canonical SHA-256. One outstanding chunk of ≤ 128 bytes (within `n2l_live.PAYLOAD`) with increasing sequence/offset; the next credit only after a complete chunk write (short writes advance a private cursor, no early ACK); uncredited, out-of-order or oversized chunks fail; stale sessions are rejected without affecting the active transfer. Seal needs exact length/hash and temporary fsync; publication is separate; nothing launches or sets executable mode. |
| `AtomicFile` | O_EXCL mode 0600 temporary under a held directory fd; same-directory link, unlink temporary, directory fsync (consistency within the RAM filesystem, not power persistence). An existing destination is CONFLICT (no overwrite operation); other publication failures UNKNOWN (the link may exist). UNKNOWN, PUBLISHING and COMPLETE cannot be cancelled or replayed; earlier cancel removes only the owned temporary; cleanup never removes the destination; lost ownership needs reconciliation. |
| `ReadFile` | ≤ 256 KiB range in 128-byte chunks with sequence, absolute offset and final SHA-256 of bytes read; short reads are not EOF; not restricted to `/host`; no snapshot promise. |
| `ChildSlot` | Inert reservation model for an explicitly NEW idle session with exact service revision/capability match (not a transport header version). Open Shell and Run reserve the IDLE slot with increasing IDs; launch holds an immutable literal argv (1..32 strings, 4096 encoded bytes) with absolute executable and cwd; no PATH lookup, prompt inference, injection, implicit launch or interruption. RESERVED → RUNNING only on matching confirmation; launch errno or exact exit/signal → EXITED, IDLE only after matching acknowledgement; a lost session is UNKNOWN. |

[Offline tests](../../../src/nand2linux/tools/tests/test_n2l_file_service.py)
run real file syscalls in temporary fixtures with injected failures:
partial-write credits, SHA/length/sequence faults, conflict races, old-file
preservation, cancel, empty files, post-link uncertainty, bounded reads,
reservation exclusivity, exact status/argument preservation.

## Host mailbox: `/host`

`/host` is the one directory users see: the host writes, Linux only reads.
Before the relay takes the console, `/workbench` (`n2l_live_session._run`,
after the identity probe) runs the checked shell steps of `host_area_commands`
(`n2l_file_service.py`): mount a 4 MiB tmpfs at hidden `/.host-rw`, bind it at
`/host`, remount the bind `ro,noexec`, then verify both mounts in
`/proc/mounts`, directory identity with BusyBox `test -ef`, an exclusive
`mktemp` write visible through `/host` and a refused write through it (removing
only its own temporary). Each step needs exit 0 and its exact output, so a
BusyBox without bind/remount or a pre-existing plain `/host` or `/.host-rw`
fails activation before any relay exists; re-activation with exactly those
mounts is accepted (`host-area-ready` event). Fresh images establish the pair
before hostd; the writer, capacity, no-replace and logging contract is
[hostbridge Linux](../../src/nand2linux/hostbridge/LINUX.md). The UI offers
`/host/NAME` (`offered_write`); uploads and deletes use `write_path` (the same
name under `/.host-rw`); LIST, STAT and downloads use `visible_path`
(`/host/NAME`, refusing `/.host-rw`, hidden from the root listing). Linux copies
files out before editing or running (for example Run `/bin/cp /host/NAME
/tmp/NAME`, then Run `/tmp/NAME`). The mount stops accidental writes, not a
hostile root.

## C guardian and worker

[workbench/service.c](../../../src/nand2linux/sw/workbench/service.c) and its
[README](../../../src/nand2linux/sw/workbench/README.md) (API, records,
dependencies, fixture command) implement fresh-session child reservation,
literal execve, CLOEXEC exec-error reporting, one filesystem worker, bounded
nonblocking IPC and separate cleanup state in Linux/POSIX C (qualified RV32
musl/syscall support required).

| Part | Contract |
| --- | --- |
| Guardian | Closes inherited device descriptors in both children; keeps a child-leader identity until cleanup; subreaper/WNOHANG observation; stub lease/input/video callbacks run before bounded polling. Two anonymous pipes (the target has no CONFIG_NET, so no AF_UNIX); fixed records keep partial offsets with one credit; one write/read per tick. Partial EOF or broken pipe makes pending work UNKNOWN. Worker acceptance samples CLOCK_MONOTONIC after read; at or past the deadline is UNKNOWN (caller snapshots cannot authorize late completion). Targeted and catch-all reaping clear worker identity, credit and IPC ownership. Whole-component cleanup is an explicit terminal operation stopping worker and child group, never Run-exit acknowledgement. Child status, launch errno, UNKNOWN and cleanup INCOMPLETE are distinct fields. The NEW-session boundary keeps the original shell waiting for the guardian; guardian death may return framed bytes to it (UNKNOWN, not permission to STOP, reconnect or probe). No exec replacement or getty change. |
| [File worker](../../../src/nand2linux/sw/workbench/worker_files.c) | Browse/stat/read and upload/seal/mode/no-replace publish behind two pipes: one job, 128-byte credit, 256 KiB upload/range, 4095-byte path plus NUL, 8192-byte descriptor storage, immutable 30 s assembly and ≤ 5 s operation deadlines; only the [hash capability](WIRE.md#selective-hash-operation-deadline-capability) grants hash operations 55 s guest / 60 s receipt. Names stay bytes (UI escapes). Mode 0600/0700 is an explicit prepublish operation, never a Run. Conflicts permit a new basename or cancel only. Temporary cleanup verifies fd/device/inode/path/size/SHA (not atomic against root races); replaced or uncertain paths are kept and reported UNKNOWN; published-name uncertainty never authorizes deletion. Events carry outcome, errno/phase and independent cleanup state; consumption releases credit, never retransmission. Worker loss between acknowledged steps emits matching UNKNOWN/cleanup-INCOMPLETE; the first unconsumed UNKNOWN survives reaping; DONE/CANCELLED stay final; reaping does not remove orphan temporaries. |
| [Child reaper](../../../src/nand2linux/sw/workbench/child_reaper.c) | Separates child-family reaping from the file worker; normal exit keeps worker, video and files alive and never kills descendants. Acknowledgement needs exact status, consumed output, family-ECHILD and successful reaping before IDLE, else UNKNOWN. Group SIGTERM may request cleanup; escaped descendants stay incomplete. Output backpressures the child. Real PTY boundary: the reaper is controlling session leader and subreaper; a cooked 80x30 slave with TERM=linux; the guardian feeds master output by bounded peek/consume to the VGA terminal sink; input is an explicit ≤ 128-byte operation with partial-write accounting; output EOF (Linux PTY EIO) is separate from family proof. |
| Child adapter | Stages literal descriptors under the 30 s assembly deadline; COMMIT only reserves, a separate RUN launches the PTY; cancel only for proven unlaunched reservations; separate contiguous request IDs and increasing generations; the transport owns the 7 s control-through-ACK deadline and lease (no running-child lifetime timeout); outcomes stay until ACK; fast EXITED follows acknowledged RUNNING as a new generation. |
| [Wire adapter](../../../src/nand2linux/sw/workbench/wire_adapter.c) | Consumes matched revision-2 file envelopes through generated constants (not CRC/COBS or UART). BEGIN/MODE/STAT scalars are explicit big-endian; paths and data raw bytes; no native-struct copies. External session/job/request identities are separate from internal IPC IDs; event generation increases within a session without wrap; only the exact current tuple ACK consumes the event; the one remembered consumed tuple is inert on repeat; a late UNKNOWN after OK gets a new generation; a FILE receipt must match the exposed tuple, and if worker loss replaced the event the old receipt faults (a guessed generation cannot create and consume an unexposed event). Malformed traffic faults before new admission. |
| `wb_close_from` | Shared by service and reaper: prefers SYS_close_range; without libc definitions only the Linux RV32 syscall 436 mapping (pinned 6.12.109 UAPI); other architectures ENOSYS; closes first..UINT_MAX with flags 0 and propagates errors. |

[host_test.c](../../../src/nand2linux/sw/workbench/host_test.c) and its
[runner](../../../src/nand2linux/tools/n2l_workbench_guest_test.py) (fresh
`workdir/`, one owned subprocess tree, 20 s compile, 25 s fixture, 60 s
campaign, exact source/compiler hashes, argv, return codes, teardown on
failure) cover fork/exec/worker/child/guardian-death vectors, literal
arguments and cwd, fd inheritance, exec errno, stalled/cancelled workers, late
replies, surviving descendants, controlling tty, terminal signals,
backpressure and repeated reservations. Root owns codec/Pump/PTY integration,
child input binding (no old queued input into a new reservation) and final
handoff.

## Files UI and remote mailbox composition

**`/mailbox-hello`** runs only from checked idle Linux at the owner baud after
the daemon readiness check: it claims the bridge, records mailbox SEQ and
STATUS, sends exactly one guarded HELLO, and requires matching opcode,
transaction and nonce, the ready daemon's epoch, status OK and the exact Files
capability; it records the reply SHA-256, committed SEQ, cleared STATUS,
elapsed time and successful release before clearing the guest guard. No OPEN,
data or retry. The core-only ACK register is unreadable: a matched reply and
cleared STATUS establish it through the hardware contract. Readiness refusal
keeps the shell; malformed reply, changed epoch, timeout or unproven release
quarantine with the guard kept.

[Mailbox Files](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service) owns the
shared-window transport and daemon; its host adapter exposes the same typed
file/child completion interface. Relay lease, shell launch and child behavior
apply only to the explicitly selected legacy backend. The
[Files workspace](FILES.md) owns Inbox/Dropbox copy; the `/host` upload
and reserve commands below are legacy.

The workbench takes injected fresh WorkbenchControls and matched FILE/child
codecs, never owns a Session or reader, submits one typed request at a time,
and advances only on published `file-complete`/`child-complete` after full
on-time ACK; earlier `file-event`/`child-event` UNKNOWN only latches
uncertainty. Session uncertainty disables further operations.

| Command | Contract |
| --- | --- |
| `:upload PATH MODE` | A validated Build result reread and rechecked (static RV32 ELF, exact SHA-256 and size, ≤ 256 KiB); canonical paths under `/host`; explicit 0600/0700; seal and no-replace publication; EEXIST offers a new basename or Cancel. |
| `:upload-data /host/NAME [0600]` | The HOST data snapshot selected with D, reread and matched (`data snapshot changed since selection`); mode 0600 only (`0700 is reserved for validated ELF uploads`); never validated as ELF, reserved or run. Empty files are legitimate (BEGIN length 0 with the empty SHA-256, no CHUNK). Same frames, fragment size, pacing, window and guest service as ELF uploads. On completion one `data-upload` record (owner, job, snapshot path/SHA/size, mode, requested and published path/SHA/size) goes to `events.jsonl`; refusals write nothing. |
| `:rm /host/NAME` | Host-only delete: BEGIN kind 5 (no length or offset) whose COMMIT unlinks exactly one regular file through `/.host-rw` (directories and symlinks refused) and fsyncs the parent; a failure after the name is gone is UNKNOWN. Sent only to a relay whose READY advertises exactly `file-v1;idle-child-v1;no-replace-publish-v1;file-burst-v1/4;file-hash-v1/55/60;file-delete-v1` (`DELETE_READY`); otherwise refused locally (older relays fault on an unknown kind). Replacing is delete then upload. |
| Reserve, Run | Reserve accepts literal JSON argv/cwd and stages/commits without execution; Run launches separately; an occupied child is never replaced; exit status, signal, launch errno and UNKNOWN shown separately. |

Basenames starting `.n2l-` are reserved for worker temporaries and the
activation probe. Guest listing and reading use Linux permissions beyond
`/host`: names escaped, ≤ 256 entries per listing (truncated listings closed),
downloads ≤ 256 KiB ranges validated by offset, sequence, size and terminal SHA
into a new local file without replacement. `file-event-received` follows the
channel validator; a later rejection faults the job and the offline report
rejects its claim.

Child telemetry in `events.jsonl` (observations, not authority):
`child-request-sent` (owner, reservation, request ID, operation, write times;
no argv bytes), `child-event-received` (validated events: generation,
operation, state, errno, exit code, signal; includes clean asynchronous exit),
`child-receipt-sent` (after the exact ACK's timely write: identity, status,
write times, `input_active`). RUNNING alone is insufficient (a CLEANUP receipt
can keep RUNNING with input disabled); an offline probe requires a settled
RUNNING/input-active receipt and rejects later pending requests, terminal
events, faults or reservation changes before further input.

`/workbench ELF SHA GUEST` uses root's immutable workbench plan and distinct
`/confirm` digest and calls `Session.workbench` on the owner worker, injecting
controls and codecs only for that new session (missing modules refuse); it
never upgrades a live session or launches a child. `/upload-workbench` has its
own confirmation and only calls `Session.upload_workbench`. Both read the
runtime through the 262144-byte workbench profile, never the 32 KiB
program/helper reader.

**Mailbox transfer.** Mailbox Files negotiates the
[block service](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service) before its one-credit
block capability; Files, Build Copy and CLI share the Pump and worker with one
CHUNK/NEXT per block of up to 65400 bytes (legacy relay keeps its fragments).
Single native bridge writes send one 16-byte header or one payload+CRC (≤ 258
bytes), one IPC each; binary reads accept ≤ 4096 bytes (`READ_BINARY_MAX`).
Each phase has an immutable deadline across write and reply and never replays
mutations. Progress counts acknowledged payload bytes (no framing or polls)
and records `setup_seconds`, `payload_seconds`, `elapsed_seconds`,
`payload_rate_bps`, `elapsed_rate_bps`, `eta_seconds`; rates and ETA are
unknown until payload is acknowledged over a positive interval; ETA excludes
seal/publication and is suppressed on cancel.

[Data-upload tests](../../../src/nand2linux/tools/tests/test_n2l_hostfile_upload.py)
cover snapshot bounds (0, 262144, 262145 bytes), link/directory refusal, `.c`
as data, `:upload-data` refusals, 8 KiB and empty round trips at window 1 and 3
with SHA-256 on both ends, and identical frame sequences for an ELF and data of
equal length.

## Shared-window probe

`/window-probe OFFSET BYTES SEED` (`console.command.window-probe`) is a bounded
raw read/write proof of the shared window, independent of Files and the
daemon. OFFSET (window-relative) and BYTES (4..4096) are word aligned, decimal
or `0x` hex, OFFSET+BYTES ≤ 65536; SEED is a 32-bit decimal or `0x` value;
anything else is rejected before wire traffic. It runs only from checked idle
Linux at the owner baud (not Files, bridge or live) with no unresolved guard.
In one Session operation:

1. Create the durable guest guard and claim the bridge.
2. Prove the window idle under the [HAS ownership rule](../../src/nand2linux/hostbridge/HAS.md#shared-window):
   mailbox CAPABILITY `0x4d420100` and STATUS.pending clear; otherwise release,
   clear the guard and refuse (no window traffic, shell and Session healthy).
3. Save the range with version-2 READ_BURST and durably record the bytes and
   both digests in the guard before the first write.
4. Write the pattern with WRITE_BURST (256-byte bursts) and read it back
   exactly.
5. Write the saved bytes back and read them back exactly.
6. Reread STATUS and SEQ: unchanged.
7. Release the bridge, then clear the guard.

Pattern: concatenated `SHA256("n2l-window-probe" || SEED as u32 LE || block as
u32 LE)` for blocks 0, 1, …, truncated to BYTES, with any word equal to the
saved word inverted (each byte XOR `0xff`). Whole operation 20 s, checked
between bursts; each packet keeps its bridge deadline. After the first write
any failure (lost or late completion, pattern or restore mismatch, deadline,
mailbox change, unproven release) faults the Session, sets mode `unknown`,
keeps the guard with the saved bytes and blocks the controller; a failed
restore is never a pass; nothing is retried. The receipt
(`window-probe-verified` event and job result) records address, offset, bytes,
seed, burst count, original and pattern SHA-256, save/write/read/restore
seconds, mailbox SEQ and STATUS before and after, request packets, elapsed
seconds and the verified release. The core-only UART diagnostic words
(`0x10000008`, `0x1000000c`,
[platform HAS](../../src/nand2linux/platform/HAS.md#uart-receive-diagnostics))
are not bridge-readable; a board receipt pairs the probe with checked
`console.command.exec` reads before and after.
