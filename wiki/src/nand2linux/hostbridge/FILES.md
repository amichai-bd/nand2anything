# Mailbox Files service

This page owns the version-2, version-3 and version-4 request/response service over the
existing shared window and mailbox. Version 3 ([below](#version-3-pipelined-requests))
adds negotiated pipelining on the same hardware. Version 4
([below](#version-4-xxhash32-digests)) is version 3 with xxHash32 integrity
digests instead of guest SHA-256. Versions 2 and 3 stay supported. [HAS](HAS.md) owns RTL addresses and packets;
[Linux](LINUX.md) owns driver/daemon packaging; the console [Files contract](../../../tools/n2l-console/FILES.md)
owns user-visible paths, confirmations, receipts and limits.

The service uses the existing nand2linux host integration; it does not change
clocks, SDRAM access or boot loading. Deployments require the matching
Linux driver and daemon described by [Linux](LINUX.md). Native verification
and physical acceptance are separate gates in [DV](DV.md).

## Product behavior

The shared TUI/CLI Files backend supports browse/stat, bounded text/hex preview,
Copy in both directions, recursive selected folders, confirmed deletion,
no-replace/approved rename/checked replacement and the Build Copy receipt.
Sources remain navigable, destinations remain Host Dropbox and FPGA Inbox.
Existing no-follow traversal, digest, file/batch/path bounds, cancellation and
uncertainty behavior are preserved. Run remains a separately confirmed UART
keyboard command, never an automatic copy side effect.

Use one Session, one UART owner and one claimed hardware bridge. Pause VGA
while Files owns the bridge, keep its pause visible, and resume only after a
checked service close. The Linux shell is not replaced by a relay process.
Files admission accepts an explicitly selected 115200, 500000 or 2000000 baud
only when the checked Linux session and the native UART owner report the same
rate. The higher rate changes UART serialization time; the existing bridge
claim, mailbox sequence/ACK, bounded service deadlines and uncertain-result
rules still apply. It does not imply that the Linux daemon can service requests
at wire speed.
Initial admission retains the checked idle Linux requirement. Hardware bridge
presence alone does not imply this service: require the versioned daemon
handshake. Missing capability fails clearly before any file mutation; no
silent fallback/replay after a mailbox request. Keep explicit legacy relay
compatibility for images without this service. The `files_backend` setting is
explicitly `mailbox` or `relay`: new settings default to mailbox; imported
settings lacking the field preserve relay until changed. Missing capability
identifies the required image or explicit legacy choice; it does not switch
transport itself.

## Readiness before mailbox ownership

Before any request/window/SEQ write, the host performs a bounded checked-shell
preflight on the already idle Linux console. There is no automatic minutes-long
UI wait, fallback or request replay when the daemon is not ready.

The guest publishes `/run/n2l-hostd.ready` as an atomic, root-owned regular file,
mode0600, never a symlink. Its entire ASCII content is exactly:

```text
n2l-mailbox-files-v2 PID START_TICKS EPOCH_HEX16
```

The `v2` in this line names the readiness record format and service family for
both protocol versions; the protocol version is negotiated by HELLO only.
There is one trailing newline, single spaces, a positive decimal PID, unsigned
decimal `/proc/PID/stat` field22 start ticks, and exactly16 lowercase hexadecimal
digits for the nonzero epoch. Host preflight checks file type/owner/mode and
strict shape, matches the live PID's start ticks (parse stat after its final
`)`), and binds subsequent HELLO to that exact epoch. A missing or stale record
leaves the mailbox/window unchanged. A later daemon death remains an unresolved
transaction under the normal ownership guard; readiness does not remove that
race or authorize retry.

The daemon checks mounts, acquires the exclusive driver open, verifies ABI2,
then removes any stale readiness record. A rejected second open cannot erase
the active owner's record. Startup waits alive in strong blocking
`getrandom(flags=0)` for a fresh nonzero epoch; it reads no mailbox record while
waiting. Linux6.12's strong RNG wait invokes its entropy-generation path.
There is no weak/predictable fallback. SIGTERM/SIGINT interrupt startup waiting;
normal runtime shutdown removes readiness before closing the device. After
SIGKILL the host rejects a stale PID/start-ticks pair.

Before publication, the guest creates `/tmp/n2l-inbox` only if missing and verifies
that it is a real root-owned0700 directory. It refuses a symlink, unexpected
mode/owner or other existing object without chmod/replacement. Host preflight
rechecks current Inbox identity, ownership and mode at every admission interval;
the readiness file does not attest an unchanged Inbox path. Existing filesystem
worker no-follow/hash/publication semantics remain authoritative.

## Reuse

Reuse existing `workbench/service`, `worker_files`, `wire_adapter`,
`child_adapter` and the existing N2LV/2 file/child codecs. They retain the
filesystem worker, bounded syscall supervision and file state semantics.
The transport carries their frames; it does not add another filesystem
implementation. Child protocol compatibility supports existing reviewed file
replacement helpers, not automatic application launch. Legacy interactive reserved-child
commands remain available through the explicitly selected relay backend. The daemon owns a worker session independently of UART terminal input.

## Single-window ownership

Host owns window bytes before committing SEQ. It first requires STATUS.pending
clear and no unresolved prior transaction. It fills bytes at offset zero,
writes descriptor SIZE/OFFSET/NAME/SHA256, then writes a new nonzero SEQ once.
NAME is `.n2l-rpc-v2` padded with zeros to32 bytes. Descriptor SHA256 hashes the
entire request record (xxHash32 for a [version-4](#version-4-xxhash32-digests)
record other than HELLO). SEQ equals the request transaction ID and differs from
the preceding committed value. No mutating bridge WRITE is retried.

From commit until response ACK, only Linux writes the window. Linux snapshots
the complete request before changing any window bytes. The driver writes the
bounded response before ACK with ordered naturally aligned MMIO operations.
Once pending clears, host reads and validates the complete stable response
before any next window write. Pending clear alone is not success. Response
identity, length and digest must match. Independent publishers are serialized;
legacy hostdrop cannot interleave with an open RPC session.

A timeout, lost WRITE response, short I/O or mismatched reply makes the
transaction unresolved. The host retains a durable owner/transaction guard and
never reuses the window, replays a request, or automatically starts a different
transport. The port-keyed persistent Session guest guard covers the entire
mailbox session from before the first window/descriptor WRITE until checked
CLOSE and hardware bridge release. It records epoch, nonce, transaction, request
digest and phase before writes, survives TUI/CLI restarts and blocks legacy
writers through the existing shared admission checks. It belongs in the
existing ownership directory, not a disposable per-run log directory. Bridge token expiry is not mailbox ownership recovery. Recovery may
inspect an already-completed response, but must prove exact identity/outcome
before releasing that guard. Linux restart is not proof of file cleanup or
publication. Cold boot resets the hardware window and guest RAM together.

## Record format

All outer fields are little endian. Record limit65536 bytes including64-byte
header. OPEN retains the small COBS/CRC READY frame. EXCHANGE uses raw
N2LV/2 header fields and typed file/child bodies under the outer SHA256; do not
serialize native C structs.

| Offset | Bytes | Meaning |
| --- | --- | --- |
|0|4|`N2MQ` request, `N2MS` response|
|4|2|Version 2, or the negotiated 3 or 4|
|6|2|Opcode, echoed by response|
|8|4|Nonzero transaction, equal to descriptor SEQ|
|12|4|Body bytes, at most65472|
|16|8|Daemon epoch; zero only for HELLO request|
|24|8|Nonzero client session nonce, echoed|
|32|32|Digest of header bytes0..31 followed by body: SHA256, or xxHash32 in a v4 record other than HELLO|
|64|variable|Body|

Every response body starts with u32 status: OK0, MALFORMED1, UNSUPPORTED2,
STALE_EPOCH3, BUSY4, NO_SESSION5, PROTOCOL6, UNCERTAIN7. Errors have no further
body. Validate outer length/digest/transaction/opcode/nonce before interpreting
status. HELLO response supplies the current nonzero daemon epoch; every other
response must match the request epoch unless reporting STALE_EPOCH (which is
never accepted as operation success).

| Opcode | Request body | Successful response after status |
| --- | --- | --- |
|HELLO1|empty|ASCII `n2l-mailbox-files-v2;block=65400;credit=1;receipt=600s` (no NUL); version 3 below|
|OPEN2|empty|Encoded N2LV/2 READY frame for nonce, advertising current workbench file/delete/child contract|
|EXCHANGE3|frame batch|frame batch of available events|
|CLOSE4|empty|empty, only after clean worker/child cleanup|

A frame batch is u16 count0..1 followed by count repetitions of u16 raw
length and one24-byte N2LV/2 header followed by its typed body. The header is
big-endian `NV`, version2, kind, session u64, request u32, job u32, offset u16
(always zero), body length u16. No inner COBS or CRC is added; the complete
outer digest covers header and payload. No trailing bytes. Requests admit only
FILE_REQUEST, FILE_EVENT_ACK, CHILD_REQUEST, CHILD_EVENT_ACK. Responses admit
only FILE_EVENT and CHILD_EVENT. OPEN alone returns READY. Each inner frame
session equals the outer nonce. The guardian drains and discards bounded helper
stdout/stderr through the existing workbench output interface, so output cannot
block an exit-status-based replacement helper. It never writes child output to
UART or VGA. Mailbox Files does not offer interactive reserved-child input.
Validate the entire batch, including allowed kinds, lengths and nonce binding,
before dispatching its first frame. EXCHANGE with count0 polls pending events. Existing request IDs, generations,
credits and receipt semantics remain authoritative with exactly one outstanding request/event; an outer OK is only
transport acceptance, not filesystem publication. Duplicate poll observations
are not duplicate filesystem operations.

HELLO is read-only and never claims/replaces a worker session. OPEN requires
current epoch and no other active session. A successful OPEN initializes one
workbench service and returns READY; it does not launch a shell. A second OPEN
while active is BUSY, including the same nonce unless it is an exact cached
transaction. EXCHANGE and CLOSE require the currently active epoch and nonce
before polling, dispatch, cleanup or changing active-session high-water state.
An absent session or wrong nonce returns NO_SESSION with no active-session
side effect, including for empty EXCHANGE and CLOSE. CLOSE after successful
closure also returns NO_SESSION unless redelivering its exact cached transaction.
CLOSE starts bounded cleanup; BUSY means still closing and permits
only subsequent CLOSE polls (fresh transaction IDs) and read-only status HELLO.
OK means worker/child closure proved; UNCERTAIN retains the session and refuses
new mutations. Do not equate daemon disconnect with cleanup.

The daemon keeps the last transaction identity+request digest+response. If the
driver redelivers an exact pending transaction, return the cached response
without repeating side effects; the same transaction with different bytes is
PROTOCOL. Within one nonce, transaction IDs strictly increase (no wrap), except
for exact redelivery of that cached last transaction. An earlier ID is refused.
HELLO from another nonce must not reset the active session's high-water mark.
The daemon retains high-water marks for at most 256 admitted OPEN nonces per
epoch, including closed sessions, without eviction. Only validated OPEN for a
new nonce allocates an entry; read-only HELLO and rejected probes do not.
At capacity a new nonce's OPEN returns BUSY before worker creation; existing
nonces retain their replay checks. The host obtains a fresh nonce for each Files
interval. A deliberate daemon restart can provide a new epoch only after
checked closure; it is never automatic recovery of an active or uncertain
operation. No successful prior file outcome is inferred from that restart.
Ordinary host code never retries. A daemon obtains a new random
64-bit epoch before reading pending records after restart; old-epoch OPEN,
EXCHANGE and CLOSE refuse without side effects. The restarted daemon cannot
claim knowledge of an old mutation outcome.

## Version 3: pipelined requests

Version 3 removes per-operation round trips on the existing hardware: one
record can carry a receipt plus the next requests, ordered file operations can
be chained, CHUNK/NEXT streams keep two requests outstanding, and the daemon
can hold its reply until requested events exist. Everything above applies to
version 3 unless this section says otherwise. Implementation:
[`mailbox.c`](../../../../src/nand2linux/sw/hostd/mailbox.c) and
[`wire_adapter.c`](../../../../src/nand2linux/sw/workbench/wire_adapter.c).

### Negotiation and v2 compatibility

Every record header carries its version. A v3 host sends HELLO as a version-3
record (empty body, epoch zero). A v3 daemon answers in a version-3 response:

```text
n2l-mailbox-files-v3;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;receipt=600s
```

The host compares these bytes exactly; any other OK payload fails closed. A
v2-only daemon answers the version-3 HELLO with MALFORMED in a version-2
response whose body is only the status. That HELLO is read-only in both
daemon versions: it changes no session, high-water mark or nonce ledger; the
only window write is the daemon's own response, as for every HELLO. The host
then requires pending clear and the committed SEQ, releases no guard and
records no quarantine. Exactly that verified reply, and nothing else, permits
one version-2 HELLO with a fresh transaction, after which the v2 contract
above applies. Every other outcome fails closed with no retry: a timeout, a
late, short, corrupt or mismatched response, any other status, a
version-3 MALFORMED, a second MALFORMED, or a v3 capability mismatch. The v3
daemon answers unknown record versions the same way as a v2-only daemon. A v2 host is unaffected: its version-2 HELLO still receives the exact
v2 capability, and a v2 session keeps credit one, u16 batch counts of 0..1 and
the one-event responses.

OPEN's record version fixes the session version. EXCHANGE and CLOSE of the
other version are MALFORMED before any high-water, dispatch or cleanup effect.
READY and the inner N2LV/2 file/child frames are unchanged.

### Limits

| Field | Value | Meaning |
| --- | --- | --- |
| `block` | 65400 | CHUNK/NEXT data bytes per request, as v2. |
| `credit` | 2 | Outstanding streaming CHUNK or NEXT requests of one job, counting unreceipted events. |
| `frames` | 4 | Frames per EXCHANGE batch in either direction. |
| `chain` | 3 | Queued non-streaming chain slots, counting unreceipted events. |
| `limit` | 1048576 | File bytes per upload BEGIN and per read range. |
| `hold` | 1000 ms | Longest reply hold for a waiting EXCHANGE. |
| `receipt` | 600 s | Immutable per-request event/receipt budget, as v2. |

A record still fits the 64 KiB window: a receipt plus one full CHUNK is 65535
bytes. Two full-block data requests or events never share a record. The
worker's per-operation deadline is 5 s. In mailbox builds a CHUNK adds 100 µs
per data byte (`WB_STREAM_US_PER_BYTE`) and a NEXT 200 µs per block byte
(`WB_NEXT_US_PER_BYTE`), so a full CHUNK gets 11.54 s and a NEXT 18.08 s
([scheduling](#scheduling-and-limits)). SEAL, MODE, PUBLISH and CANCEL get
the `file-hash-v1` 55 s plus, in mailbox builds, 100 µs per BEGIN-length byte
for each identity rehash. SEAL, MODE and CANCEL rehash the file once and
PUBLISH twice. The 12.5 MHz guest rehashes at about 56 µs per byte (about
58.7 s for 1 MiB, past a fixed 55 s). At `limit`, SEAL and MODE therefore get
159.9 s each and PUBLISH 264.7 s. A whole chain's worst case, 584.4 s, stays
inside the 600 s receipt budget that every chain member has from admission.
The deadline is still immutable from submission, and a worker that misses it
fails closed as UNKNOWN. Mailbox builds use these limits for v2 sessions too;
the relay build keeps 256 KiB, the fixed 5 s and the fixed 55 s.

### Batches

A v3 request batch is u8 count 0..4, u8 wait, then the v2 frame repetitions
(u16 length, raw N2LV/2 header, typed body). The whole batch is validated
before dispatch, as in v2, and additionally:

- receipts (FILE_EVENT_ACK, CHILD_EVENT_ACK) precede all requests, with at most
  one of each kind;
- at most one CHILD_REQUEST;
- FILE_REQUEST frames share one job and have consecutive request IDs.

A violation is MALFORMED with no effect. Frames then dispatch in order.

Every non-OK v3 EXCHANGE response carries, after its u32 status, a u32
`applied`: the number of batch frames dispatched before the refusal. Every
refusal before dispatch (MALFORMED, the whole-batch PROTOCOL below, NO_SESSION,
STALE_EPOCH, BUSY, UNCERTAIN) reports 0. If frame k fails at dispatch, the
response is PROTOCOL with `applied` = k: frames 0..k-1 took effect exactly
once (a receipt released its slots, a request was admitted and will execute
once, in order), and frames k onwards were never dispatched. The session then
latches UNCERTAIN. Later EXCHANGEs report UNCERTAIN, the admitted prefix's
outcomes stay unresolved, and nothing is replayed.

wait selects the reply hold. 0 answers at once. 1 answers once the oldest
unsent file event is ready. 2 answers once every admitted file request has its
event. Either hold also ends when no file request is outstanding, on UNKNOWN,
on uncertainty or at 1000 ms; it covers file requests only, never child state.
Other values are MALFORMED. The host's response wait
([limits](#scheduling-and-limits)) bounds the hold plus the guest's record
processing and reply writing, so a hold never extends any deadline; a hold
that expires answers with whatever events exist and the host polls again.

A v3 response batch is u8 count 0..4, u8 flags, then frame repetitions: the
child event (if any) first, then file events oldest first, as many as fit the
record. Flag bit 0 (`more`) means further events were ready but did not fit;
other bits are zero. Download events carry up to 65400 bytes, so each NEXT
event normally has its own response.

### Request identity, credit and chains

Every request keeps its v2 explicit identity (job, request ID) and receives
exactly one event with the next generation, in request order. Receipts stay
cumulative and name the newest transmitted event. Before dispatching, the
daemon checks the batch as one unit against current state: each receipt
names a transmitted, unreceipted event (or repeats the last receipt exactly);
the first file request carries the next expected request ID and, unless it is
BEGIN, the active job; and, after the receipt releases its slots, the requests
are admissible. Otherwise the whole batch is refused with PROTOCOL. Nothing is
dispatched, but the host's view of credit or identity has diverged, so the
session latches UNCERTAIN.

Admission, after the receipt:

- With no retained slot, any operation valid for the job may start.
- Streaming: another CHUNK (or NEXT) behind the same operation while fewer
  than `credit` slots are retained.
- Chains: the successors BEGIN>PATH, PATH>PATH, PATH>COMMIT, SEAL>MODE,
  SEAL>PUBLISH, MODE>PUBLISH, RETARGET>RETARGET and RETARGET>PUBLISH while
  fewer than `chain` slots are retained. Streaming and chain slots never mix.

The single worker still executes one request at a time, strictly in order; a
later chain member is submitted only after the previous event is captured.
A FAILED event does not cancel the rest of a chain; each later member gets its
own event, and the worker state machine fails it (EINVAL) without side
effects. A failed SEAL therefore yields FAILED MODE and PUBLISH events and no
publication; the host then CANCELs as in v2. An UNKNOWN event halts the
adapter: unsubmitted members are dropped unexecuted, get no event, and the
session is uncertain (fail closed, as v2).

PUBLISH runs only in state SEALED. Only a SEAL of the same job whose running
digest matched the BEGIN SHA256 reaches that state, and its identity check
rehashes the file against that digest. A failed or absent SEAL therefore
leaves MODE and PUBLISH to fail with EINVAL, whether they are chained or sent
later. RETARGET after CONFLICT returns to SEALED without a new SEAL; its
PUBLISH repeats the identity rehash.

The combined publish is the chain SEAL>MODE>PUBLISH in one record with
wait 2. The daemon returns three events in one response: DONE, or CONFLICT
(then RETARGET>PUBLISH is another chain). Each member keeps its v2 identity
check, fsync and no-replace link. Setup is BEGIN>PATH>COMMIT in one record.
The wire minimum for a small upload is therefore four records: setup,
receipt+CHUNK, receipt+publish chain, and a final receipt. The production host
client completes each step locally only after that step's receipt has been
transmitted, so it sends each step's final receipt alone: six records for a
single-block upload (the v2 host needs 24).

### Failure and uncertainty outcomes

| Condition | Status | Effect |
| --- | --- | --- |
| Bad batch shape, order, count or wait; typed body invalid (for example BEGIN above `limit`) | MALFORMED | Nothing dispatched; session unchanged. |
| Wrong session version | MALFORMED | Nothing dispatched; no high-water change. |
| Out of credit or chain capacity; receipt for an untransmitted, unknown or already-released event; skipped, repeated or earlier request ID; wrong job | PROTOCOL | Nothing dispatched; session UNCERTAIN. |
| Frame k refused at dispatch | PROTOCOL, `applied` = k | Frames before k applied once, frames from k never dispatched; session UNCERTAIN; no replay. |
| Worker loss, deadline expiry or UNKNOWN event | UNCERTAIN, or an UNKNOWN event | As v2; dropped chain members never execute. |
| Exact redelivery of the last transaction | cached response | No repeated effect, as v2. |

A lost or late response, a response for another transaction or a changed
duplicate leaves the outcome unresolved on the host, as in v2. The host never
replays a request: a new transaction repeating an admitted request ID is
PROTOCOL. A later v3 event whose job, request or generation does not match the
host's oldest outstanding request is a host protocol failure: guard retained,
no window reuse.

## Version 4: xxHash32 digests

Version 4 is version 3 with every guest SHA-256 replaced by
[xxHash32](https://github.com/Cyan4973/xxHash/blob/dev/doc/xxhash_spec.md)
with seed 0. The threat is accidental corruption on a local development board,
not an adversary, and nothing here authenticates.

On the 12.5 MHz guest, the board benchmark over 1 MiB measured:

| Digest | Wall | Wall per byte | CPU per byte |
| --- | --- | --- | --- |
| xxHash32 | 649 KB/s | 1.54 µs | 0.69 µs |
| SHA-256 | 26.2 KB/s | 38.2 µs | 17.3 µs |

xxHash32 is about 25 times faster. The guest shared its CPU during the run,
so wall time is about 2.2 times CPU time. Everything in
version 3 applies unless this section says otherwise. Guest:
[`digest.c`](../../../../src/nand2linux/sw/workbench/digest.c); host:
[`n2l_digest.py`](../../../../src/nand2linux/tools/n2l_digest.py).

### Digest field

A digest keeps its 32-byte field. An xxHash32 value is little endian in bytes
0..3 and bytes 4..31 are zero. A nonzero byte 4..31 is a mismatch.

### Negotiation and compatibility

A v4 host sends HELLO as a version-4 record. A v4 daemon answers in a
version-4 response:

```text
n2l-mailbox-files-v4;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;receipt=600s;digest=xxh32
```

HELLO records of every version keep SHA-256 in the record and descriptor
digests, request and response. A v2 or v3 daemon checks the descriptor before
it parses the record, so it must see a valid HELLO to refuse the unknown
version read-only. A v2-only or v3 daemon answers the v4 HELLO with the bare
version-2 MALFORMED of [v3 negotiation](#negotiation-and-v2-compatibility).
Exactly that verified reply permits one v3 HELLO with a fresh transaction,
after which the v3 rules apply, including their one v2 step. So a v4 host
sends at most three HELLOs. Every other outcome fails closed with no retry,
as in v3: any other status, a version-4 MALFORMED, a version-3 MALFORMED, or
a capability other than the exact string above. A v4 daemon answers v3 and v2
HELLOs with their exact capabilities, and those sessions keep SHA-256
everywhere. The daemon selects a session's digest at OPEN from the record
version.

### What changes in a v4 session

| Digest | v2, v3 | v4 |
| --- | --- | --- |
| Record digest, bytes 32..63, of OPEN, EXCHANGE and CLOSE in both directions | SHA-256 | xxHash32 |
| Descriptor digest ([HAS](HAS.md#mailbox-167)) of those requests: the whole record | SHA-256 | xxHash32 |
| Upload BEGIN digest: the complete file | SHA-256 | xxHash32 |
| Worker running digest, updated as each CHUNK is received and compared at SEAL | SHA-256 | xxHash32 |
| SEAL, MODE, PUBLISH and CANCEL identity rehash | SHA-256 | xxHash32 |
| Download terminal NEXT event | SHA-256 | xxHash32 |

- **BEGIN encoding.** The wire BEGIN layout is unchanged, and its `reserved`
  word stays zero. The daemon's adapter passes the session digest kind to the
  worker internally.
- **Refusals.**
  - A v4 BEGIN whose digest field has a nonzero byte 4..31 makes its whole
    batch MALFORMED.
  - A record digest mismatch is MALFORMED, as in v3.
  - A descriptor mismatch leaves the record unanswered and ends the daemon, as
    in v3.
- **What the host keeps as SHA-256.** Host identity is independent of the
  session digest. The host computes both digests over its snapshot: xxHash32
  for the wire, and SHA-256 for its identity and receipts. The ownership
  guard's request binding (`mailbox_request_sha256`) also stays SHA-256 in
  every version.
- **Receipts.** The console [Files contract](../../../tools/n2l-console/FILES.md)
  names the digest that proved guest and host bytes equal.

### Deadlines

- **Board-derived costs.** Replacing each v3 SHA-256 pass with an xxHash32
  pass in the same terms gives:
  - a rehash of about 19.3 µs per byte (wall): 56 − 38.2 + 1.54;
  - a CHUNK or NEXT block of about 39.4 µs of worker CPU per byte:
    56 − 17.3 + 0.69;
  - a record of about 46.8 µs of daemon CPU per request and response byte,
    for two passes: 80 − 2 × (17.3 − 0.69).
- **Rehash term.** In a v4 session the size term of a hash request (SEAL,
  MODE, PUBLISH, CANCEL) is 40 µs per BEGIN-length byte per rehash pass
  (`WB_XXH_US_PER_BYTE`) instead of 100 µs, about twice the 19.3 µs estimate.
  The fixed 55 s is unchanged, because READY's `file-hash-v1/55/60` is
  unchanged. At `limit`:
  - SEAL, MODE and CANCEL get 96.9 s;
  - PUBLISH gets 138.9 s;
  - the combined publish chain gets 332.8 s, inside the 600 s receipt budget.
- **CHUNK and NEXT deadlines.** Their size terms are unchanged. They cover the
  pipe transfer and write, and the CPU the worker shares with the daemon. With
  the costs above, both the block and the daemon's record work shrink, so
  these deadlines only gain margin.
- **Host response wait.** It is unchanged. Its per-byte term, sized for two
  SHA-256 passes per record byte, also gains margin.
- **Evidence.** The margins are from the one-CPU native model ([DV](DV.md)).
  Physical 1 MiB copies on the rebuilt image are the acceptance.

## Driver ABI

Legacy read remains80-byte descriptor plus SIZE bytes, bounded by64KiB. Only one
open file description owns the device at a time (second independent open is
EBUSY; duplicated fds are the same owner). A read snapshots exactly one pending
record and marks it delivered; no second dispatch before reply. Closing leaves
an unanswered mailbox pending for the next daemon, without fabricating ACK.

Before using the response ABI, query `N2L_HOSTWIN_GET_ABI`, defined as
`_IOR('N', 0x40, __u32)` in shared `n2l_hostwin_uapi.h` beside the driver.
On the supported RV32/Linux ABI the ioctl number is `0x80044e40`; it copies
native `__u32` value 2 to the caller. Stage the same header for the daemon
and kernel builds. Legacy write4 ACK is accepted only for the exact previously read
legacy descriptor's pending SEQ. It cannot acknowledge an RPC descriptor.
RPC reply write is magic `N2LR`, u32 SEQ, u32 response_bytes, response bytes;
count must equal12+response_bytes, 64<=response_bytes<=65536, and the read owner,
RPC marker and still-pending SEQ must match. Copy all user bytes to private
memory and validate before the first window write. Reject stale or malformed
writes without changing window/ACK. Serialize read/reply/close ownership; keep
IRQ masking balanced. The driver never interprets filesystem operations.

## Scheduling and limits

The daemon's guardian polls the device and calls existing nonblocking worker
supervision; filesystem syscalls stay in the existing isolated worker. No
unbounded syscall runs between request receipt and transport response.
Host waits for a mailbox response, polling status every 50 ms, for at most
5 s plus 200 µs per request byte and per possible response byte. An EXCHANGE
counts a full 65,536-byte response; HELLO, OPEN and CLOSE count none. That is
about 31.2 s for a full CHUNK and 18.1 s for an empty poll. The 5 s covers the
fixed guest overhead, including the v3 hold. The per-byte term covers the
12.5 MHz guest's window copy, two SHA-256 passes (xxHash32 in v4) and response caching, which
measure about 80 µs per byte on the board: a full block needs over 5 s by
itself. The per-byte term is 2.5 times that measurement.

The host wait does not cover the guest worker. Its deadline per CHUNK and
NEXT is immutable from submission: 11.54 s for a full CHUNK and 18.08 s for
a NEXT ([limits](#limits); `request_timeout` in
[`service.c`](../../../../src/nand2linux/sw/workbench/service.c)). It covers
the pipe transfer, the file I/O and a SHA-256 update of the block while the
single guest CPU is shared with the daemon. A queued block reaches the worker
when the previous block's reply is captured, during the daemon's handling of
a later record. The board estimate is about 3.7 to 4.0 s of worker CPU per
full block. A block that runs while the host commits the next full record has
the CPU mostly to itself. The last full upload block instead shares it with
the final short record and the holding polls after it. A download block
shares it with the daemon's digest and caching of the previous full event
response for its whole run, so NEXT gets twice CHUNK's per-byte term. On the
board, the last full block of a 1 MiB upload took about 5.0 s under a fixed
5 s deadline, and it missed that deadline in one of two runs. The one-CPU
native model ([DV](DV.md)) measures the margin. Its worst CHUNK used about
52% of 11.54 s (about 6.0 s) and its worst NEXT about 65% of 18.08 s (about
11.8 s), where a NEXT worker gets about a third of the CPU. Under the model,
a 100 µs NEXT term (11.54 s) failed the 1 MiB download in most runs. The
model's hold competes for the CPU, which is an upper bound on the board's
1 ms polling hold. The publication's rehash deadlines are in [limits](#limits). A
worker that misses a deadline fails closed as UNKNOWN and then UNCERTAIN, so
a 1 MiB board copy up and back is the acceptance evidence for full blocks.

Window send throughput is about 8 KB/s in v2 and v3 alike, set by
round-trip latency rather than the wire:

- Native-sequence items run strictly in order, each waiting for its reply.
- A `WRITE_BURST` needs two round trips: the header waits for `BULK_READY`,
  then the payload waits for OK.
- One round trip measures about 16 ms on the board, so each 256 B burst
  costs about 32 ms against 1.53 ms of 2 Mbaud wire time.
- v3 reduces mailbox records, not bursts: a 64 KiB record still needs 256
  serialized bursts. That is also why its commit takes about 8.6 s.

Accepted bridge traffic keeps the existing2s claim alive. Every bridge header
transaction and admitted payload phase has one immutable1s deadline including
native write and reply, no retries. A failed/late phase ends the session.

One mailbox request sends the same bridge packets in the same order through
either transport: three checks (capability, status clear, previous SEQ), the
window bursts, SIZE, OFFSET, marker and digest words, SEQ, then status and the
64-byte response header, and finally the response body. A pending status ends
the commit run before the header read. Each later poll reads status, then the
header only when it is clear. The response deadline above starts no later than
SEQ transmission. Through the owned Windows adapter the host groups these
packets into bounded native sequences
([`P`](../../../tools/n2l-console/SPEC.md#private-windows-serial-adapter)): one
for the checks, one or more for the window write, commit and first poll, one
per later poll and one for the body. The guard update still precedes the first
window write. Direct serial keeps one packet per exchange. Neither transport
retries a packet. After a failure or missing reply the host sends nothing more
in that sequence, then applies the same fault, quarantine and no-replay rules
as for a single packet. Bytes the host did not send are not logged, and their
sequence numbers are reused.
Mailbox file request/event receipt budget is an immutable600s from admission,
not extended by polls or progress. Worst-case request fill has256 bursts times
2 phases, plus at most32 descriptor/control transactions,5s guest response and
bounded response reads/receipt. Reverse data has257 read transactions plus
small request/receipt traffic.600s bounds these admitted transaction allowances
at either supported baud; it is a timeout allowance, never a throughput target.
Worker syscall limits remain5s, plus the CHUNK/NEXT per-block-byte term, and hashing55s plus the size term in [limits](#limits); enlarging the transport receipt
budget does not weaken worker supervision. Legacy relay retains7/60s budgets.

Maximum file data is65400 bytes per CHUNK/NEXT. Upload record overhead is105
bytes (64 header+2 count+2 envelope length+24 raw header+13 request metadata),
so a full request is65505 bytes. Download adds4 status and29 event metadata,
so a full response is65525 bytes. Padding to words still fits65536. One block
means one adapter admission and one supervised filesystem work item, even though
hardware uses256-byte staging bursts. NEXT terminal SHA256 is a separate event.

All daemon translation units compile with `N2L_MAILBOX_BLOCK`: worker buffers
hold65400 bytes and the file adapter has one slot. Large packet/codec scratch
lives in process-owned storage, not64KiB stack locals. Internal pipes transmit
48-byte metadata plus actual payload, retaining partial nonblocking I/O and
immutable worker deadlines; control requests do not ship full-block padding.
Legacy relay translation units retain128-byte packets and four adapter slots.

Cancellation stops future blocks and uses the existing acknowledged CANCEL at
the next consumed/receipted boundary. Cancellation before the first block issues
no CHUNK, preserves event generation and still sends real CANCEL for the open
job. Interruption during window fill/commit/read remains unresolved: guard stays,
no window reuse, publication claim or automatic replay. Outer transaction count
is bounded with no wrap in one session.

Legacy hostdrop records retain their consume-versus-publish semantics and cannot
be confused with this reserved marker. An old daemon rejects/ACKs the marker;
stale request bytes lack response magic/digest and must never become success.

## Throughput boundaries

Bulk bursts fill/read the shared data window. Mailbox descriptor words still
use separate acknowledged writes on the wire. Native sequences remove the
per-packet WSL-to-Windows round trip but not the per-packet bridge
request/reply. Control requests, event receipts, directory collision checks
and publication remain part of every copy. Tiny files therefore
retain substantial fixed overhead even when their data fits one CHUNK. Guest
control handling also retains full-capacity buffer clears/copies; variable-length
worker IPC removes wire padding but does not eliminate those memory operations.

UART baud specifies wire capacity, not an end-to-end file rate. USB adapter
receive latency can dominate short request/reply traffic. FTDI documents a
[configurable receive latency timer](https://ftdichip.com/Support/Knowledgebase/settingacustomdefaultlaten.htm);
its deployed value and any driver change must be recorded when comparing runs.
The TUI does not silently modify OS driver settings. Keep a single UART owner
and close the port before an authorized adapter restart.

Measure complete user operations, setup/control work and acknowledged file-data
phases separately. The session event log provides this breakdown. Each
`mailbox-request` event carries the Files label (`hello`, `open`, `poll`,
`file-<operation>`, `file-ack`, `child-request`, `child-ack` or `close`),
milliseconds for check, commit, poll and read, the poll count, and the change
in bridge packets, native sequences and native adapter exchanges.
`mailbox-files-phase` records the preflight, claim, HELLO/OPEN, service, CLOSE
and release intervals. `mailbox-files-timing` summarizes these by phase and by
request label. Comparisons must identify file size/hash, directory contents,
admission/restore boundaries, baud and adapter settings. Exclude confirmation
waiting only when reporting a separately labeled active-operation duration;
preserve the complete job duration as well. A larger-file improvement does not
establish low latency for tiny files or a particular VGA refresh rate.

## Verification

Use independently checked shared codec vectors, malformed/short/oversized input,
stale epoch/nonce/SEQ, wrong-nonce CLOSE and empty EXCHANGE preserving the
active owner, duplicate identity with changed bytes, response corruption,
old-daemon ACK, pending-window refusal, no WRITE replay, driver exclusive-open
and stale-response refusal.
[`test_n2l_mailbox_batch.py`](../../../../src/nand2linux/tools/tests/test_n2l_mailbox_batch.py)
runs the embedded native sequence source against the bridge packet model. It
checks that batched and unbatched requests send identical wire bytes (with and
without pending polls), that a refused burst or descriptor write stops the
sequence with the exact accepted-byte prefix, that a lost commit reply is
never replayed, the phase and batch deadlines, and the adapter's size, budget
and reply-code checks. Exercise real guest C service via a native memory/
record harness from Python for browse, preview, uploads/downloads, empty and
boundary files, conflicts/rename/replace, confirmed delete and folder behavior.
Prove worker failure/cancel/daemon restart cannot turn UNKNOWN into success.

TUI/CLI tests preserve finite capabilities, confirmations, jobs, audit and Build
receipts. Scope regression includes existing relay consumers. Cross-compile the
driver and daemon with exact recipe/source provenance before image qualification.
Physical acceptance uses the existing FPGA, the exact rebuilt Linux image, both
copy directions with hashes, preview/list/delete, VGA pause/resume and game Run.
Report measured payload and setup times separately from theoretical bandwidth.
