# Isolated C workbench service prototype

`service.c/.h` is a Linux/POSIX C11 component for a dedicated new-session guardian,
not a UART program or a deployed executable. `host_test.c` exercises real host
fork/exec/wait/pipe/file syscalls with pipe substitutes for device descriptors.
Only the explicitly invoked host fixture runner compiles/runs it:

```sh
python3 -B src/nand2linux/tools/n2l_workbench_guest_test.py \
  --output "$PWD/workdir/n2l-workbench-c-FRESH"
```

The output must be fresh/canonical below this worktree's workdir. One process tree
at a time; compile20s and fixture25s caps, hard60s campaign limit, identity-bound
teardown on success/error/assertion/timeout, no automatic retries. Logs/pins/real
return codes and pre/post-cleanup ownership are retained. C compilation uses
`-Wall -Wextra -Werror`. These are host ELF fixtures, never target ELF execution.

## APIs and lifetime

`wb_init` establishes a fresh exact service contract/session with IDLE child slot.
`wb_reserve` copies literal bounded argv/cwd and a monotonic reservation ID;
`wb_launch` forks a per-reservation reaper R, which forks C and calls execve (no shell/PATH interpretation). Shell and Run
both use this single slot. Credentials/environment remain inherited, not sandboxed.
A CLOEXEC error pipe distinguishes exec/chdir/setup errno from exit127. Wait status
preserves normal code versus terminating signal. `wb_exit_ready` additionally
requires error-pipe closure, output EOF, R family-ECHILD proof and successful R exit; child death alone does not prove that
its descendants released their output fds. This stage uses ordinary pipes as
stdio interfaces, NOT an implemented guest PTY/controlling-terminal adapter.

`wb_worker_start` forks one worker; it retains only internal request fd3 and response fd4, closing all
inherited standard/device/PTY descriptors with close_range before any service.
The original scratch-write fixture remains separate from the file API below.
Production file operations use worker_files.c, with no guest Python dependency. `WB_PROBE` inspects fd closure; `WB_STALL`
blocks only in HOST_TEST and returns ENOTSUP in production source.

IPC uses two anonymous pipes. The legacy relay uses fixed176-byte internal records;
`N2L_MAILBOX_BLOCK` uses48-byte metadata plus actual payload (up to65400 bytes),
as specified in [Mailbox Files](../../../../wiki/src/nand2linux/hostbridge/HAS.md#mailbox-files-service).
These are process IPC records, not UART allocations. The target disables CONFIG_NET, so no socket or AF_UNIX dependency
is permitted. One request/response credit is reserved when queued; fixed buffers
retain read/write offsets. The guardian performs at most one nonblocking write
and one read per tick. Short progress and EAGAIN retain credit; only a complete
validated ID/kind/length/count record can finish. EOF (including partial records),
write failure, timeout/cancel or worker death during a request yields UNKNOWN and
revokes credit. No replay or automatic restart. The owned worker accumulates one
request, performs its operation, and drains one reply before reading another;
only that worker may block on pipe I/O. Fixed records and one credit bound traffic
and storage without assuming read/write record boundaries or PIPE_BUF atomicity.

Worker deadlines use internal CLOCK_MONOTONIC samples after hooks/output and
immediately after pipe reads, before accepting results. Equality expires work;
clock failure fails closed. Dedicated guardian installs a caught SIGPIPE handler
so EPIPE reaches cleanup; caught dispositions reset on child exec (tested), rather
than leaking SIG_IGN into user programs. Only an explicit start after verified
worker reaping can replace W. HOST_TEST seams force7-byte I/O and deterministic
before/equal/after hook/read deadlines; pipe fixtures cover EOF/backpressure.

`wb_tick` calls nonblocking lease/input/video hook interfaces first, then performs
bounded nonblocking IPC/output reads and WNOHANG waits. It never executes file
open/write/fsync, a blocking wait or sleep. Hooks are stubs supplied by tests;
real scheduler fairness, UART framing and target latency are not established.

Operation status, child status/exec errno and cleanup status are distinct fields.
`wb_cleanup_start` is an explicit whole-component teardown, not normal child-exit
acknowledgement or file cancellation. It kills the retained child group/worker,
then ticks poll reaping/output EOF. The reservation leader R remains a WNOWAIT zombie until
matching exit acknowledgement or cleanup so its PID cannot be reused for a
foreign process group. R is a dedicated child-family subreaper; G owns R and W
separately and adopts remnants if R dies. Cleanup is COMPLETE only after ECHILD
and output closure; both targeted and catch-all reapers clear a reaped worker
identity, outstanding credit and IPC fd. Escaped live descendants cause INCOMPLETE, never a fabricated
successful handoff. The fixture explicitly kills its own escaped descendant for
teardown. No production kill-by-name/stale-PID scan exists.

`wb_child_exit_ack(session,reservation)` re-arms only after exact child result,
output EOF AND consumed buffered output, R's family-ECHILD record, R status-pipe
EOF and actual successful R exit/reaping. Stale acknowledgement cannot release
another reservation. Normal C exit never signals descendants or stops G/W;
surviving escaped descendants keep R alive and the slot unavailable. Explicit
`wb_child_cleanup_request` sends SIGTERM to the pinned R process group; R catches
it to retain reaping authority, while exec resets caught handlers in C. Ignored
SIGTERM or escaped descendants remain incomplete; no automatic kill escalation.
R death without complete proof makes child state UNKNOWN and forbids re-arm.
`wb_output_peek/consume` drains the bounded4095-byte output buffer; when full,
reads stop to backpressure the child rather than discard output. Normal exit
acknowledgement retains the file worker and session; whole cleanup is distinct.
PTY/VGA adapter, wire codec and final handoff remain root integration work.

The selected future product boundary preserves original-shell return: original
shell waits for a long-lived guardian; surviving-guardian failures retain framed
ownership. Guardian death may return input to the original shell, so ownership
becomes UNKNOWN and no automatic recovery write is safe. Remembered READY/journal/
beacon cannot prove quarantine. No exec replacement/getty changes, termios/STOP/
END implementation, owner02 retrofit or physical action is included here.

## Explicit target dependencies and unproven boundaries

This is NOT a freestanding raw-syscall binary and no guest Python is assumed.
RV32 integration requires qualified C/static-musl RV32IMA ILP32 toolchain, Linux
headers and libc wrappers for fork/execve/waitid(WNOWAIT)/waitpid, setsid, prctl
CHILD_SUBREAPER, pipe2/read/write/dup3/fcntl, sigaction, close_range,
clock_gettime(CLOCK_MONOTONIC), kill and file syscalls. close_range absence fails closed; there is no arbitrary
fd-ceiling fallback. The pinned6.12 kernel's configuration/syscall availability,
musl target linkage, memory/stack footprint and actual timing need verification.
No target compile or SDK rebuild is performed by this runner. Internal IPC uses
fixed-width integers but is not a cross-platform serialized wire ABI.

A blocked/unreaped worker or escaped descendant can prevent final cleanup; the
UART owner must remain responsive and quarantined rather than await it. Root
credentials can subvert process groups or the guardian: process tracking is not
security confinement. Fsync/atomic publication, when integrated, concern runtime
filesystem consistency only; FPGA RAM storage is not power-persistent.

The owning [console SPEC](../../../../wiki/tools/n2l-console/SPEC.md) distinguishes
source/host-process evidence from target, protocol and physical acceptance.

## C file service and guardian event API

`worker_files.h/.c` owns descriptor and filesystem state; `sha256.c` is a local
implementation tested against known vectors and Python hashlib. `wb_file_request`
takes matched session, monotonic job ID, internal operation, sequence/offset and
<=128 bytes in the legacy build or65400 in the mailbox block build. It only queues; the worker alone executes syscalls. `wb_file_event`
returns an immutable reply until exact session/job/request event consumption.
No new credit before consume. Outcomes distinguish errno, state CONFLICT, UNKNOWN,
and cleanup; phase identifies the syscall step that failed. The legacy internal
packet size176 is not a UART frame or allocation. Legacy scratch operations are test support.

BEGIN carries typed wf_begin (kind UPLOAD/READ/LIST/STAT/DELETE, path bytes, length/range,
offset, SHA). PATH fragments assemble in one fixed8192-byte descriptor buffer;
file paths are <=4095 bytes plus NUL, canonical absolute, raw bytes with no UTF8
requirement. COMMIT validates exact assembly before any filesystem action.
Guardian assembly deadline is30s from BEGIN, never renewed by parts or commit;
ordinary worker steps retain their <=5s deadline and final post-read clock gate;
the explicit hash capability below and, in mailbox builds, the per-block-byte
CHUNK/NEXT term ([mailbox Files limits](../../../../wiki/src/nand2linux/hostbridge/HAS.md#limits))
are the exceptions. Run argv
assembly is not implemented by this file descriptor API.

UPLOAD accepts <=256KiB, exact sequence/offset and128-byte chunks. It loops over
actual short writes inside W, hashes written bytes, and ACKs only a full chunk.
SEAL verifies length/hash, temp identity and fsync. MODE is an explicit0600/0700
request against the sealed temp, never inferred from extension. PUBLISH uses
linkat no-replace, then removes only the temp and fsyncs its directory. EEXIST
retains CONFLICT; RETARGET accepts ordered basename fragments (<=255 bytes+NUL),
requires explicit publication afterward. Retarget assembly has its own immutable
30s deadline from the first fragment. No overwrite or execution side effect.

Before publish/cancel, compare held fd, recorded device/inode, current temp path,
size and full current content SHA with bytes actually written. Replaced/modified
paths yield UNKNOWN and remain untouched. These checks and unlink/link are NOT
atomic against concurrent root mutation and do not establish confinement. Identity
capture failure cannot authorize deletion. Worker death closes fds through Linux
but may leave an orphan temp; no cleanup scan or uncertain-path replay. Fsync on
RAM filesystems addresses runtime consistency, not power persistence.

READ supports any permitted path with a bounded1..256KiB range and64-bit offset;
NEXT returns <=128 bytes and a separate terminal SHA event (count0,length32).
EOF/range end closes fd. EAGAIN/error is explicit failure, no automatic next retry.
LIST uses getdents64 in a4096-byte buffer, validates record bounds, and fragments
raw names<=255 bytes into128-byte events; sequence is entry ordinal and offset is
name-fragment offset, count is full name length. Includes dot entries; UI may hide
them. No sorting, snapshot or recursive-stat promise. STAT returns wf_stat; CLOSE
and CANCEL own only this file job and never terminate a foreground child.
Read/list paths are not restricted to /host. DELETE (kind 5, no length/offset)
unlinks exactly one regular file named by its COMMIT path (the host uses the rw
view `/.host-rw`), refusing directories and symlinks, then fsyncs the parent; a
failure after the unlink is UNKNOWN. A relay built from this source advertises the
exact `WB_DELETE_CONTRACT` READY (`...;file-hash-v1/55/60;file-delete-v1`); the
host sends kind 5 only after seeing it, since an older relay faults on an unknown
kind. The host-owned read-only `/host` bind is established by the host's launch
plan, not by this service.

The current Files workspace also uses BEGIN kind 6 (MKDIR) and kind 7 (RMDIR),
both with zero length/offset. The worker opens each parent component using
directory descriptors and `O_NOFOLLOW`. MKDIR creates one 0700 directory or
accepts an existing real directory; RMDIR removes only an empty real directory.
Both fsync the parent. A mutation followed by an uncertain sync/close result
is UNKNOWN. The app offers these kinds only in its freshly compiled and
verified Files interval, never to an attached older relay.

Additional target dependencies: openat/fstat/fstatat/fchmod/linkat/unlinkat/fsync,
getdents64/read/write/pread/lseek/close,64-bit off_t and musl stat layout. Actual
RV32 linking/config/mount behavior and timing remain unproven. No sockets added.
Host tests use only fresh workdir files and owned subprocesses, fault phases,
non-UTF8/long names, no-replace races, max binary roundtrip and killed workers
before/after link. No target ELF execution, scheduler, PTY or physical proof.

File lifecycle is tracked independently of in-flight pipe traffic. Loss/cancellation
of W while RECEIVING, SEALED, CONFLICT or another nonterminal job is idle still
emits UNKNOWN with the last file request/job identity and filesystem cleanup
INCOMPLETE. First unconsumed UNKNOWN survives subsequent reaping. Process cleanup
may become COMPLETE while this filesystem uncertainty remains. Successful DONE
and fully CANCELLED jobs do not retroactively change on worker death. No orphan
scan/unlink or child signal is performed by this file-loss path.

`child_reaper.c` adds no target syscall family beyond existing fork/exec/wait,
prctl subreaper, setsid, pipe and sigaction dependencies. R retains only child
input/output/exec-error pipes and its fixed16-byte status-record pipe before C
fork; afterwards only the status writer remains. C inherits ordinary0/1/2 and
CLOEXEC errno fd, no worker/UART/VGA/status pipe. R is a session/group leader, C
inherits that reservation group; the PTY boundary below preserves this topology.
Two status records fit bounded pipe capacity; guardian accumulates partial reads
nonblockingly. A host fixture proves consecutive child releases while W survives,
16KiB output backpressure, escaped-descendant gating and missing-R-proof UNKNOWN.
These are host-process checks, not a physical or qualified RV32 execution claim.

## Matched file envelope adapter (no transport)

`wire_adapter.c/.h` translates the frozen revision2 file envelope into service
calls. It consumes a header already decoded by the existing CRC/COBS codec, checks
revision/kind/session/job/request/offset/total, and never owns a serial fd. Protocol
constants are generated by exact Python oracle3ff31d9a61da12006dbb7a2e7bfc270690d20655;
no second framing implementation or numeric-kind owner is introduced. BEGIN56,
MODE4 and STAT32 scalar fields are read/written explicitly big-endian. Native
struct copies occur only within worker IPC; paths/chunks/digests remain raw bytes.

`wa_init` binds a fresh service with no pending/active file operation. Caller must
separately establish the exact new-session capability/IDLE handshake. `wa_request`
requires contiguous external request IDs starting1 globally in that session,
without wrap/gaps, and validates all encoding before service admission. Explicit
switches map operation names to internal enums. One mapping retains external job/
request, internal auto request ID, operation and job kind; it survives ordinary
ACK to attribute later idle-worker loss. Any rejected envelope/admission faults
the adapter; no implicit sequence repair, retry or authority recovery.

`wa_event` exposes a bounded encoded event, not a UART write. New outcomes receive
nonzero session-global u32 generations without wrap. Repeated peek retains the
same bytes/generation; a late UNKNOWN for an acknowledged OK receives a new one.
`wa_ack` consumes the internal event only for exact current session/job/request/
generation. It remembers one consumed tuple; an exact repeat is inert and cannot
consume a newer UNKNOWN or grant credit. Other stale/mismatched/guessed receipts
fault. Receipts must match the previously exposed tuple before refresh and still match
after refresh; replacement UNKNOWN cannot be consumed by an old or guessed ACK.

The adapter keeps `WA_WINDOW` ordered slots (READY advertises `file-burst-v1/4`,
see the owning [LIVE spec](../../../../wiki/tools/n2l-console/LIVE.md#live-linux-terminal-and-vga-mirror)). Streaming
CHUNK/NEXT requests of one job may occupy up to `window` slots; every other
operation needs an empty adapter unless `chain` is set, when the ordered
successors of the [mailbox v3 chains](../../../../wiki/src/nand2linux/hostbridge/HAS.md#request-identity-credit-and-chains)
may queue behind it. `wa_releasable`/`wa_admits` preview a receipt and requests
without side effects. `wa_pump` captures the one-credit worker's reply into
its slot with the next generation, consumes the internal event, and submits the
next queued slot; `wa_event` exposes retained events strictly in order and
`wa_transmitted` marks each as sent. `wa_ack` accepts only a receipt naming a
transmitted retained event and consumes it with every older one (`consumed`),
reporting `unknown_consumed`; worker loss makes the submitted slot UNKNOWN,
drops never-submitted slots and halts admission. This burst source is
uncompiled: the host fixture runner and C vectors must be extended before it is
qualified.

Root owns actual transmission/deadline/credit authority: encoding is not a send,
and this adapter adds no lease, handshake, video scheduling, child wire actions,
PTY/VGA routing, STOP/END or live-session upgrade. Ordinary host7s request-through-ACK and
guest<=5s ordinary worker budgets remain distinct; actual on-time ACK write is the host
credit gate. Adapter protocol fault must be handled by root's session supervisor.

`wb_init` accepts legacy `WB_CONTRACT` (ordinary timeout for every operation),
exact `WB_HASH_CONTRACT`, or current `WB_DELETE_CONTRACT`. The latter two include
`file-hash-v1/55/60` capability: SEAL/MODE/PUBLISH/CANCEL select an immutable
55000ms worker deadline at admission and a 60000ms wire receipt bound. Other
requests, descriptor assembly and cleanup keep their existing bounds. No
progress or reply renews a deadline. All full hashes remain in the unchanged
worker; cancellation of an owned partial upload still verifies its identity.
See the owning [negotiation and acceptance contract](../../../../wiki/tools/n2l-console/WIRE.md#selective-hash-operation-deadline-capability).

Optional matched host campaign, same ownership/caps as ordinary HOST_TEST:

```sh
python3 -B src/nand2linux/tools/n2l_workbench_guest_test.py \
  --output "$PWD/workdir/n2l-workbench-wire-FRESH" \
  --wire-oracle "$PWD/workdir/n2l-workbench-wire-oracle"
```

The oracle directory contains exact git-extracted n2l_live.py and
n2l_workbench_wire.py, empty __init__.py and binding.json. Fixture generation checks
fixed head/hashes before importing, writes constants/golden vectors only under
fresh output, and records all input/output hashes. No mutable relay source is copied
into product code. Tests compare all11 operation/event vectors, typed endianness,
identity/bounds/gaps/wrap and actual worker-loss generation/ACK behavior. No target
execution or automatic host/guest protocol negotiation is implied.


### PTY composition boundary

`wb_launch_pty` launches only an already reserved literal argv/cwd. It allocates
one Linux PTY with an 80-column, 30-row cooked terminal (canonical input,
echo, signals, CRLF output), and sets child `TERM=linux`. `wb_launch` retains
the ordinary pipe boundary for existing consumers/tests. There is no automatic
shell launch or input injection.

G owns two close-on-exec, nonblocking references to the **same master**:
`input` for writes and `output` for reads. R owns slave copies on fd3/4 only
until fork, exec-error fd5, and status fd6. R calls setsid/TIOCSCTTY and remains
the session leader and subreaper; it catches terminal INT/QUIT/TSTP and explicit
TERM so C can receive terminal signals without destroying family accounting.
C inherits the slave as fd0/1/2, exec-error fd3 with CLOEXEC, and no other fds.
Caught signals reset on exec. R closes slave/error fds after fork and retains
only status fd6. W never inherits this PTY (its close-range boundary also covers
a W started after launch). No UART, VGA or file-worker descriptors reach C/R.

`wb_input_write(session,reservation,data,len)` makes one nonblocking write of
1..128 bytes. Positive count is the accepted prefix; EAGAIN/EINTR accepts no
bytes. The caller owns the remaining suffix, authorization and scheduling;
there is no hidden queue/replay. Input is accepted only while RUNNING.
The existing output peek/consume interface carries actual PTY bytes, including
ANSI sequences, echo and kernel terminal processing. Root composition writes
these bytes to its existing VGA terminal sink and consumes only delivered bytes.
The bounded 4095-byte buffer stops PTY reads when full. PTY EIO after slave close
means output EOF, never family proof; exit receipt still requires exact status,
all output consumed, R's ECHILD proof and successful R exit. A new reservation
requires that receipt. Ordinary exit never kills surviving descendants.

Dependencies: Linux PTMX/devpts/TTY, TIOCSPTLCK, TIOCGPTPEER, TIOCSCTTY,
termios/winsize/foreground-group ioctls, setsid, subreaper, close_range and the
existing pipe/fork/exec/wait operations. No networking requirement. Host PTY
fixtures prove host behavior only; target kernel/SDK/runtime qualification and
VGA integration remain separate. No outer-terminal/raw ownership policy or
guardian-death recovery guarantee changes here.


### Matched child adapter

`child_adapter.c/.h` consumes revision2 child envelopes from exact oracle
 a56aa1ce7c7ab819ff6212150e35101fc73e7872 through generated C_ constants. It
uses the same decoded-header boundary, explicit operation/state switches and
big-endian fields; no second codec or UART owner. Child request IDs/generations
are independently contiguous/nonwrapping. BEGIN/DATA/COMMIT assemble at most8227
bytes with one immutable30s deadline; literal argv totals4096 including NULs,
cwd4095, argc32. Only separate RUN calls the PTY launcher. A proven unlaunched
reservation may be cancelled; UNKNOWN never authorizes reuse.

An exposed ordinary outcome stays pending through its exact receipt: a fast
child cannot replace exposed RUNNING with EXITED. After receipt, full output and
family proof can emit the next terminal generation. Before any RUNNING exposure,
a proved fast exit may be the direct RUN response. UNKNOWN replaces ordinary
outcomes; receipts must match the exposed tuple before refresh and still match
after it. Exact last-consumed receipt is inert. Terminal ACK alone calls child
exit acknowledgment/re-arm; launch errno waits applicable family/output proof.

Caller must maintain the7s absolute control-through-ACK budget and lease; reply
encoding does not renew authority. There is no running-lifetime timeout here.
Root owns actual writes, input gates and child INPUT/ACK reservation binding:
input sequence stays session-global, base is current reservation, input enables
only after RUNNING receipt transmission and old pending input must never migrate.
No child input wire implementation is introduced here. A fault/UNKNOWN latches
this adapter and requires root's explicit session fault handling.


`fd_close.h` is the single service/reaper close-range helper. It prefers libc's
SYS_close_range. Only Linux RV32 may use syscall436 when that macro is absent:
pinned Linux6.12.109 asm-generic/unistd.h line781 defines __NR_close_range436,
while pinned musl1.2.6 arch/riscv32/bits/syscall.h.in omits it. Other unsupported
architectures return -1/ENOSYS. Every call retains UINT_MAX upper bound and flags0;
syscall errors propagate, with no capped fallback or successful failure path.
