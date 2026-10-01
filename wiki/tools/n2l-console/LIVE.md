# Live Linux terminal and actual VGA mirror

Owner: #87. [Requirements](PRD.md), [checked Session](SPEC.md).
Protocol authority: [n2l_live.py](../../../src/nand2linux/tools/n2l_live.py);
the C peer consumes its generated `c_definitions()` header, not independent numbers.
[Pump](../../../src/nand2linux/tools/n2l_live_session.py) runs under the existing
Session lock. [Relay](../../../src/nand2linux/sw/live/relay.c) is foreground Linux
userspace; no board, kernel or baud change. Offline tests and separately scheduled
firstmate physical evidence have different scope, described below.

## Routing and display

Original init/script/login shell stay alive. Explicit shell continuation prevents
exec optimization. Script is the only UART reader; it forwards input to inherited
slave PTY. Relay saves/restores its termios and file flags, reads only that slave,
keeps its outer stdout/stderr silent, writes protocol via write-only ttyS0, and
writes child PTY output directly to tty1. Child starts a new session/controlling
PTY with normal settings, TERM=linux and fixed80x30. Its inherited cwd/environment
do not migrate original shell jobs/local variables. Child closes fds>=3 before
exec. Foreground apps are supported through the child PTY; escaping processes or
arbitrary root daemons are not a containment claim.

Shared `text_window.h` acquires exactly600 volatile32-bit words read-only at the
existing canonical text window. Full2400 cells are retained. CP437 printable
glyphs map to Unicode; control bytes map to a middle dot and never become terminal
controls. Sampled0xDB is displayed as a full block, including the VGA driver's
software cursor when present; this is not an independent cursor or pixel/font proof.
No UART transcript is substituted for memory. No duplicate terminal stream is
sent by default. Host resizing changes viewport only. In the app, keys reach the
child only in the VGA tab's keyboard mode (see "Keyboard mode in the app");
there every key goes to the child and Ctrl-] leaves the mode. Ctrl-] outside
keyboard mode, or Return, requests the clean return (STOP) described here.

## Bounded wire/state contract

2000000 8N1 is the current default (the 2 Mbaud-only DMA image); explicit 500000 and 115200 legacy sessions remain supported.
Session and actual UART owner rates must agree before entry. COBS+zero-delimiter frames carry `NV`,version1,type,
64-bit session owner,32-bit sequence/base,16-bit offset/total, <=192 payload bytes,
and CRC32. Maximum independently framed unit222 wire bytes. Decoder permits
4096 consecutive bytes without a valid frame; byte4097 faults. Owner identity is
a session discriminator, not authentication. CRC detects printk corruption; it
does not prevent a privileged writer from forging records.

The pure host framing API reserves revision2 for the workbench integration.
`Frame` and `Decoder` require explicit selection of that revision; all existing
callers and the deployed C terminal relay remain revision1. Decoders never learn
or switch revision from received traffic. A wrong-revision frame is corruption,
not a READY/capability handshake or permission to send file/Run requests. The
192-byte payload and222-byte wire limit remain unchanged.
Revision2 framing alone provides no service capability: matched guardian,
capability handshake, application records and scheduling are still required.
Pure tests cover exact legacy bytes, explicit round trips, unsupported revision
rejection and mixed-stream isolation; they do not establish a deployed workbench.

The video sender/receiver and input sender/receiver take the same explicit
revision, defaulting to1. Full/delta fragments, abandoned-image receipts and
partial-PTY-write input receipts retain that revision throughout their lifetime.
Cross-revision input delivery faults remain sticky; a cross-revision video
fragment invalidates assembly without publishing a new grid. These pure helpers
support revision2 composition without changing the deployed revision1 Pump or
granting file/child authority by themselves.

### Workbench file-envelope boundary (not yet deployed)

The pure [file codec](../../../src/nand2linux/tools/n2l_workbench_wire.py)
allocates revision2-only kinds14 FILE_REQUEST,15 FILE_EVENT,16 FILE_EVENT_ACK.
Revision1 rejects these kinds. The frame owner is the session, `base` is the
nonzero file-job ID, `seq` is the nonzero request ID. `offset` is zero and `total`
is exactly the single envelope length, never the file size. Parsers require all
three expected identities; no implicit credit, retry, deadline renewal or
capability follows from parsing. A future matched capability handshake must gate
all service traffic; existing Pump and C relay remain revision1-only.

Fields are fixed-width big-endian, explicitly translated rather than copying a
native guest structure. Request header is `u8 operation,u32 fragment_sequence,
u64 file_offset`; event header is `u32 generation,u8 operation,outcome,state,cleanup,phase`,
`i32 errno,count,u32 fragment_sequence,u64 file_offset`. Each carries at most128
data bytes (maximum141/157 payload bytes). ACK contains exactly the big-endian
u32 generation and identifies only the received event. Operation values1..11 name BEGIN,PATH,COMMIT,CHUNK,SEAL,MODE,
PUBLISH,RETARGET,NEXT,CLOSE,CANCEL, independently of guest internal enum values.
The guest adapter must map by operation name, not cast the wire byte to its enum.
Event outcome1..3 is OK/FAILED/UNKNOWN; states0..10 follow the file-state contract;
cleanup0..3 and syscall phase0..14 preserve outcome versus cleanup distinctions.
Errno is nonnegative0..4095; count preserves signed32-bit representation.
The service, not framing, validates operation-specific payloads and transitions.
Path/descriptor fragments and file offsets never enlarge the transport limits.
The host UI emits at most85 data bytes per FILE PATH/CHUNK/RETARGET and CHILD
descriptor DATA fragment. This is a pacing policy, not a
wire ABI reduction: both codecs and the unchanged guest continue accepting
variable payloads up to128 bytes, and incoming file events may still contain
128 bytes. A full host FILE fragment frame encodes to exactly128 bytes (BEGIN99),
CHILD DATA to124 and ordinary INPUT to62;85 is the largest fragment that fits
the cap. Every outgoing Pump frame is rejected before write-uncertainty
state changes or I/O if its encoded length exceeds128. The candidate0.5ms native
byte pacing and six-second host lease remain enforced. Console-framed Pump
writes wait20ms after each encoded `0xA5` before sending the next byte, allowing
the UART mux candidate to expire before more console bytes arrive. On Windows,
one console-only `Y` RPC carries the complete1..128-byte frame and performs
pacing inside the native process; repeated host/native calls cannot consume its
gap budget. The request is `Y + length:u16be + budget_ms:u16be + frame` with a
1..3060ms native wire-completion budget starting when the child admits the frame.
The reply is `accepted_count:u16be + fault:u8` (0 or1). A full count with the
fault flag still means uncertainty. Short or late native writes
latch close-only state. Other transports split immediately after A5 on the host,
with a500ms per-segment limit. Native Y retains a500ms plus20ms per encoded A5
wire budget, plus a separate maximum2s host pipe-admission/receipt allowance.
Pipe admission cannot consume the reserved wire interval. The host admits Y
only when both fit its remaining six-second lease; the receipt
deadline is capped by that lease. Direct serial retains its one immutable
whole-frame deadline of500ms plus20ms per encoded A5. Native byte-write
timeouts are at most100ms and checked against the wire budget.
Frames are never resumed after a short/late write. Returned accepted prefixes
are retained; if the native receipt itself is lost, delivery remains unknown.
The128-byte frame cap bounds the conservative native wire maximum at3.06s and
wire-plus-receipt reservation at5.06s. Queued work also reserves50ms for the
interval between its headroom check and request dispatch. Before consuming
queued application requests or file/child credit, the host waits for that
headroom, requesting renewal when needed. Control records and receipts for
already received child/file events use their actual frame's wire-plus-receipt
budget under the existing lease, or fault before a native
write if insufficient headroom remains. They do not wait for the conservative
queued-work admission headroom. All byte values are supported;
there is no data-pattern rejection or escaping change. Hardware bridge requests,
checked-shell typing, loader and receiver-bootstrap traffic retain their own
write paths and do not use these console-frame gaps. A short/late bounded frame still yields UNKNOWN with its exact
accepted prefix retained. Paced128-byte native writes have live precedent in
the canonical receiver bootstrap, which splits its records at128 bytes under the
same500ms bound. Tests cover multi-fragment85-byte payloads and tails,
path/retarget/child descriptor offsets, exact128/124-byte full fragments and
the previously permitted171-byte FILE frame's pre-wire rejection. No target
runtime rebuild is implied. Per64 payload bytes the one-credit cycle costs141
paced downlink bytes (107 request,34 ACK); per85 it costs162, so the same
paced adapter carries about16% more payload per downlink byte before any other
scheduling change.
This codec does not authorize publication or execution, and is not target proof.

The service adapter must require contiguous request IDs starting1 per session,
no gaps or wrap. Each emitted event receives a distinct increasing nonzero u32
generation within the session. A late UNKNOWN after an acknowledged OK uses a
new generation even for the same request. Only the exact current session/job/
request/generation ACK may consume an event. One exact last-consumed ACK tuple
may be retained as inert duplicate history; it cannot dismiss newer uncertainty
or grant credit. Other stale/mismatched ACKs fault, never retry. Counter
exhaustion faults rather than wraps. These lifecycle rules require adapter tests;
the pure codec only validates representation and expected identities.

BEGIN payload is56 bytes: big-endian `u32 kind,path_bytes,length,reserved=0`,
`u64 offset`, then32 raw SHA256 bytes. Kinds1..4 are upload/read/list/stat;
path_bytes2..4096 includes the terminal NUL, supplied through PATH fragments.
Length is0..256KiB; a READ requires positive length and signed64-bit-safe end.
MODE is big-endian u32 and must explicitly select0600 or0700. Successful STAT
data is32 bytes: `u64 size,device,inode,u32 mode,reserved=0`, all big-endian.
Native guest structure padding/endianness never appears on UART. The file codec's
`c_definitions()` owns wire constants for the matched adapter; golden byte tests
bind the layouts independently of native structure sizes.

The transport-free host `FileChannel` requires exact revision2 READY data
`N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1\0IDLE` with zero sequence,
base and offset before admitting requests. This is a matched-peer capability
assertion, not authentication or automatic probing. One request consumes credit
until its matching event ACK has actually been written completely and on time.
The default seven-second absolute request-through-ACK bound allows transport
around the guest's five-second worker step; the explicit hash capability below
is the only exception. Replies do not extend either bound. Session
lease and per-I/O limits still apply and can fault sooner. An asynchronous
active-job UNKNOWN starts a distinct ACK deadline and remains an UNKNOWN outcome
after receipt. Timeout, invalid identity, STOP or UNKNOWN latches the channel;
no operation is replayed. Clock equality expires. The Pump must enforce authority
before/after I/O and report uncertain writes through the same fault path.
These fake-clock tests do not demonstrate physical transfer throughput or attach
the channel to the current revision1 Pump/relay.

`WorkbenchPump` composes that channel with the same single-owner terminal Pump
at explicit revision2; it neither opens a transport nor launches a child.
Its initial child state is IDLE (keyboard mailbox disabled). A one-request UI
mailbox remains busy through the complete, on-time event ACK. Outcomes are
published before ACK and completions only after ACK; UNKNOWN is retained and
latches a session fault. Short/late writes do not restore credit or retry.
File records run after due lease/input control and received VGA updates, with
pending keyboard delivery taking priority. Both incoming and outgoing file
record sizes accrue pacing debt at2048 wire bytes/second with a20ms minimum
record interval and no accumulated idle credit. An outgoing record's debt runs
from the start of its native write, so a paced write that already took
longer than its debt adds no second hold; an incoming record is charged from
receipt because its transmission start is not observable. Debts still
serialize: idle time is never banked. A received record can precede
its debt repayment; this bounds subsequent host credit, not guest transmission
timing. The matched guest must enforce its own scheduling bound. The
[throughput model tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_throughput.py)
replay the measured2.8ms-per-paced-byte native cost, one guest credit and the50ms
UI tick on a fake clock to bound host scheduling gains (about1.2x for the85-byte
fragments) and to cover held credit, delayed events, short writes, disconnect,
cancellation and revision/capability rejection; they are model facts, not live
throughput evidence. STOP remains
the final downlink, discards unsent mailbox work and never ACKs a later file
event. The revision1 entry point and deployed relay are unchanged.
`Session.workbench` uses the same locked foreground launch/identity verification
and shell-return synchronization as `Session.live`, but requires its own plan
confirmation and exact revision2 capability/IDLE READY. A revision1 confirmation
cannot authorize it. Entry never reserves or launches a child; the caller must
explicitly select Run. The matched guest runtime and physical acceptance remain
required before exposing this path as a deployed feature. The guest composition
is selected explicitly by `N2L_LIVE_WORKBENCH` in the same relay source. It
connects the #103 service/adapters without a second UART reader or codec;
HOST_TEST integration is separate from the required SDK/FPGA qualification.

### Bounded burst file credits: file-burst-v1

The accepted path above is one credit: request, event, receipt. `file-burst-v1`
is a matched host+guest extension negotiated only in READY and never inferred
from traffic. Frame kinds, header revision2, the128-byte encoded downlink bound,
0.5ms requested native byte pacing, the bounded console-frame pacing above, the7s ordinary request-through-receipt
bound, lease and control/input priority are all unchanged. Only credit rules
for streaming operations and receipt semantics differ.

**Negotiation.** The guest advertises its slot count in the READY capability
string: `N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1;file-burst-v1/W\0IDLE`
with W a single digit2..8 (the current guest declares4, `WA_WINDOW`). The host
accepts exactly the legacy string (window1) or exactly this
string. The deployed host currently uses `min(W, DEPLOYED_WINDOW)` with
`DEPLOYED_WINDOW=1` in
[n2l_workbench_channel.py](../../../src/nand2linux/tools/n2l_workbench_channel.py).
This retains the one-credit request/event/receipt cycle even when the guest
advertises four slots. The three-credit `BURST_WINDOW` remains a codec/model
bound exercised in isolated tests; enabling more than one deployed credit
requires physical executable-size upload and readback qualification. A
three-credit physical upload stopped receiving file events and lease ACKs after
2,125 staged bytes, so model throughput is not evidence of live reliability.
Any other READY, including a different revision digit, order, window outside
2..8 or a non-IDLE child state, is a capability mismatch that faults before any
request; there is no downgrade, retry or mid-session change of window. A legacy
host receiving the burst string faults for the same reason, so mixed versions
never silently reinterpret each other.

**Frame layouts** are the existing revision2 file envelopes: request
`u8 operation,u32 fragment_sequence,u64 file_offset` plus <=128 data bytes, event
`u32 generation,u8 operation,outcome,state,cleanup,phase,i32 errno,count,
u32 fragment_sequence,u64 file_offset` plus <=128 data bytes, receipt exactly
`u32 generation` with `seq` naming the request whose event it identifies.
No new kind, field or byte is introduced.

**Streaming operations** are CHUNK (upload, state RECEIVING) and NEXT (read,
state READING). Every other operation, and any operation when the window is1,
requires an empty adapter: no outstanding request and no unreceipted event.
Under window W the host may hold up to W streaming requests and events of the
same operation and job: `outstanding + unreceipted < W` before each new request.
Request IDs stay contiguous; CHUNK fragments carry contiguous
`fragment_sequence`/offset and85 data bytes except the tail; NEXT fragments
carry the predicted offset `start + 128k`, so a burst read is preceded by a STAT
job of the same path and reads exactly `min(length, size-offset)` bytes of a
regular file. Special files are read with one credit instead, and directory
listings stay one-credit. A file that shrinks between STAT and NEXT takes one
of two consistent shapes, and both fail the JOB, never the session: a short
fragment (state READING, count equal to the data length but below the predicted
size, offset contiguous), or an early terminal digest (state DONE, count0,
32-byte SHA256 of exactly the bytes the host has collected, offset contiguous)
when the new size falls on a128-byte boundary or at the read offset. In both
cases the host stops issuing, keeps the received bytes, re-sends nothing, and
already-issued predicted fragments return FAILED from the guest worker; the
channel and session stay healthy, the Files tab shows FAILED, and Cancel
releases the job so a new job can run. A fragment or terminal event that is
inconsistent (offset, count, state or digest) is protocol corruption and
faults the session.

**Events and receipts.** The guest answers each slot with exactly one event,
in request order, with the session-global increasing generation. The host
validates each event against the oldest outstanding request (identity,
operation, generation, sequence/offset/state) and faults on any mismatch: a
duplicate, reordered, gapped-generation or late event is protocol corruption,
never resynchronized. One receipt is cumulative: `seq` and `generation` name the
newest received event, and it consumes that event and every older unreceipted
event on both sides. The host sends it when no request is outstanding or when
W events are unreceipted; the guest accepts only a receipt naming a transmitted
retained event and treats the exact last consumed tuple as inert. Any UNKNOWN
among the receipted events latches the channel after the receipt is written
(no replay); FAILED completes the stream with the failing event.

**Storage and backpressure.** The guest keeps W slots of at most141 request
and157 event bytes; its worker remains one-credit and is fed the next slot only
after the previous reply is captured. A request beyond W, a non-streaming
request into a busy adapter, or a receipt for an untransmitted event faults the
guest adapter. Worker loss converts the submitted slot into an UNKNOWN event,
drops never-submitted slots, and halts admission; the host sees exactly the
possibly-delivered prefix.

**Deadlines.** Each ordinary request keeps its own absolute7s bound from its write; the
channel deadline is the earliest bound over outstanding and unreceipted work,
so a burst of W fragments never extends the receipt bound of its first fragment.
Each ordinary guest slot keeps the same7s bound. The session lease, bounded
console-frame deadline above and1.0s pump read bound still apply and may fault
sooner. Pacing does not restart the request-through-receipt deadline: time
spent writing reduces the remaining response/receipt allowance. A worst-case
A5-heavy write followed by a slow guest operation can therefore fault even
when each would fit its separate bound; valid binary data does not waive the
combined bound, renew authority, or authorize replay.

### Selective hash-operation deadline capability

Two exact READY strings carry this capability:
`N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1;file-burst-v1/4;file-hash-v1/55/60\0IDLE`
(`HASH_READY`, earlier relays) and the same with `;file-delete-v1` appended before
`\0IDLE` (`DELETE_READY`, the relay that also implements the host-only delete; see
SPEC "Host mailbox"). Only one of these immutable initial capabilities grants
SEAL, MODE, PUBLISH and CANCEL
55 seconds for the entire guest worker request and 60 seconds for the host/guest
request-through-receipt interval. Classification uses the validated operation at
admission, never file size, progress, subsequent state or an event's claimed
operation. A reply cannot restart the clock. PUBLISH includes both full identity
hashes inside the same bound. CANCEL includes hashing an owned partial upload;
even no-op/error CANCEL is classified identically. Existing descriptor assembly
deadlines can expire sooner; this grants no extension to assembly or cleanup.

All other operations retain 5/7 seconds. Child, lease, input, video, STOP, cleanup,
per-frame and session bounds are unchanged. Legacy READY and burst-without-hash
READY retain 5/7; an old host rejects the new token rather than silently using a
7-second receipt bound. Unknown, duplicate, reordered or altered capability
tokens and any second READY fail closed. The new host launch plan binds the
supported hash capability alongside the existing legacy profile in confirmation.
There is no runtime renegotiation, automatic retry or silent guest upgrade.

The separate worker remains the only filesystem/hash executor; the guardian
continues nonblocking terminal/input/video and child service. Host fake clocks
must cover all four operations, ordinary operations, equality/late results and
receipts, worker failure/cancellation and no deadline renewal. Host tests do not
prove FPGA scheduling responsiveness: measured input/VGA service during a large
hash operation and the unchanged #108 throughput, p95 and round-trip acceptance
remain required before deployment qualification. No hashes or identity checks
are removed or cached by this exception.

**Scheduling and priority.** The Pump writes at most one file frame per loop
iteration after due lease, pending keyboard records and video receipts, so
control frames preempt a burst between fragments. Under a model-only window
larger than one the host paces its own downlink records (start-of-write debt,
2048 wire bytes/s,20ms minimum); guest events are bounded by the window rather
than charged as debt. Deployed window1 uses the receipt-charged policy.

**Host UI contract.** A stream (`Stream` in the channel module) is one UI
credit: the Pump issues fragments, validates events, publishes `file-progress`
with `sent` (bytes in completely written requests) and `acknowledged` (bytes
the guest reported) after every event, and `file-complete` with the whole
stream after the final receipt. The Files tab shows `acknowledged/total`,
`sent` and an acknowledged-bytes rate for both directions; sent bytes are never
shown as delivered, and the one-credit path reports the same fields per
fragment. Cancel stops new fragments, drains outstanding events, receipts them,
then the UI sends CANCEL; nothing sent is retracted or resent.

**State machine (host FileChannel, per job).**

```text
IDLE --BEGIN--> ACTIVE(one-credit ops: outstanding<=1, unreceipted<=1)
ACTIVE --CHUNK/NEXT under W--> STREAMING(outstanding+unreceipted<W, same op)
STREAMING --event(oldest request, gen+1)--> STREAMING
STREAMING --receipt written (drained or W unreceipted)--> STREAMING | ACTIVE(drained)
ACTIVE --SEAL/MODE/PUBLISH/NEXT(list)/CLOSE/CANCEL/RETARGET (empty adapter only)--> ACTIVE
event state DONE(7)/CANCELLED(8) receipted --> TERMINAL (new job may BEGIN)
any: mismatch | deadline | short/late write | UNKNOWN receipted | STOP --> FAULTED (sticky, no replay)
```

Verification: [throughput model tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_throughput.py)
cover the deployed one-credit negotiation and executable-size upload, isolated
two/three-credit codec paths, exact receipts, late/short writes, no replay,
negotiation accept/reject/fallback, credit exhaustion and refill with slow
guests, the declared-slot bound, reordered/duplicate/generation-gap events, late
events, partial writes, disconnect and cancellation mid-burst, worker UNKNOWN never
relabelled, control preemption between fragments, STAT-sized burst download with
digest verification and honest progress. In the calibrated model an8KiB upload
runs at about130B/s with window1,169 with2 and191 with3 or4, against the live
one-credit103B/s; these are model facts. The guest adapter source
([wire_adapter.c](../../../src/nand2linux/sw/workbench/wire_adapter.c),
[workbench_bridge.h](../../../src/nand2linux/sw/live/workbench_bridge.h)) is
uncompiled and unqualified until the separately authorized guest build and the
receiver-capacity campaign; live throughput is not claimed. Deployment order:
the host that understands `file-burst-v1` must be deployed before any guest
rebuild advertising it, because the accepted host faults on the new READY
string; root decides that order.

### Explicit workbench child records (not yet deployed)

The [child codec](../../../src/nand2linux/tools/n2l_workbench_child_wire.py)
allocates revision2 kinds17 CHILD_REQUEST,18 CHILD_EVENT,19 CHILD_EVENT_ACK.
Outer session identifies the guardian, base identifies a nonzero monotonically
increasing reservation, and seq is a contiguous child-request ID starting at1,
independent of file-request IDs. Offset is0; total is this envelope's length.
Request payload is big-endian `u8 operation,u32 fragment_sequence,u32 offset`,
then0..128 bytes. Operations1..6 are BEGIN,DATA,COMMIT,RUN,CANCEL,CLEANUP.
BEGIN carries only a big-endian u32 descriptor length8..8227; other fragment
fields are zero. DATA starts at sequence1/offset0 and advances contiguously by
actual descriptor bytes. COMMIT/RUN/CANCEL/CLEANUP have no data or fragment fields.
One acknowledged outcome grants one next control request; no replay or ID wrap.

Descriptor bytes are `u16 argc,u16 cwd_length,cwd`, followed by argc repetitions
of `u16 argument_length,argument`, all lengths big-endian and without terminators.
The cwd and argv[0] are literal absolute paths. All strings exclude NUL; empty
non-executable arguments are allowed. At most32 arguments consume at most4096
bytes including their eventual C terminators; cwd is at most4095 bytes. The
maximum combined descriptor is8227 bytes, assembled separately from Frame.total.
No shell interpolation, PATH search or implicit command concatenation is allowed.
COMMIT validates complete descriptor bytes and reserves the slot without forking;
only a separate explicit RUN launches the reserved argv. Descriptor assembly has
an absolute30s bound from BEGIN, never renewed by fragments. CANCEL applies only
before RUN and releases staging/reservation. CLEANUP requests termination of the
owned running reservation; it is not proof of exit or descendant cleanup.

Event payload is big-endian `u32 generation,u8 operation,u8 state,i32 errno,
i32 exit_code,i32 signal` (18 bytes). States1..7 are PREPARING,RESERVED,RUNNING,
EXITED,LAUNCH_ERROR,CANCELLED,UNKNOWN. An ordinary exit has code0..255 and signal0;
a signalled exit has code-1 and signal1..64. A launch error has positive errno,
code-1 and signal0, never an invented exit127. Non-exit states have code-1 and
signal0. Only LAUNCH_ERROR/UNKNOWN can carry errno. Generation increases globally
within the child channel. ACK carries exactly its big-endian u32 generation and
the matching session/reservation/request. A receipt must match an already-exposed
event before refreshing underlying state; an unseen replacement must not be
consumed. Only the exact last consumed receipt is inert on repetition.

The guardian reports terminal success/launch error only after applicable exec
status, PTY output delivery and reservation-family/reaper proof; the exact final
receipt releases the slot. Immediate pre-fork failure/cancel releases only a
reservation proven never launched. UNKNOWN never authorizes reuse. Running child
lifetime is not bounded by a short file/control timeout; the lease and explicit
cleanup still apply. Child-event request identity tracks the latest admitted
child control, including asynchronous exit after an acknowledged RUN/CLEANUP.
Workbenched keyboard records and their ACKs must bind base to the active
reservation; sequence remains session-global. Child input is enabled only after
the RUNNING receipt is fully sent, and disabled on terminal/UNKNOWN. Pending
input cannot silently migrate into a later child. The host
[child channel](../../../src/nand2linux/tools/n2l_workbench_child_channel.py)
enforces descriptor/control deadlines and slot credit in `WorkbenchPump`.
Its child mailbox is separate from file credit; lease and pending keyboard
delivery precede child control, which precedes paced file traffic. CLEANUP
disables keyboard input immediately and a RUNNING cleanup receipt does not
reenable it. Terminal events discard unsent keys; unacknowledged sent keys
fault the session rather than migrating to another reservation. Host lifecycle
tests do not establish guest PTY cleanup or physical acceptance.

One acknowledged complete video base, one immutable in-flight update, one latest
replaceable pending sample. Delta runs are ordered offset/length/data; dense changes
fall back to full. Final reconstructed-grid CRC is validated before publication
and ACK. Base advances only on exact ACK. Wrong base, dropped fragments and bad
CRC retain old grid stale; bounded resync requests a new full baseline. Unchanged
acknowledged grid produces no video traffic; timestamp remains last actual sample
received, not fabricated freshness from a lease. Sample cadence target200ms is
not a wire-throughput guarantee. Full encoded update2794 bytes/~242.5ms minimum;
one80-cell row118 bytes/~10.2ms; one cell39 bytes/~3.4ms at line rate.

Expiry or RESYNC retains the sequence and reconstructed-grid CRC of the most
recently abandoned image. An exact late ACK for that one image is consumed
without changing the current image/base, lease or deadline. Owner, framing CRC,
header shape and live authority remain mandatory. Other stale sequences and
wrong hashes fault; this is not an arbitrary history window or permission to
revive a quarantined session. Repeated RESYNC without a current image preserves
that one identity.

Image lifetime distinguishes sending from ACK waiting. Sending is bounded by
six seconds from immutable-image creation; progress never extends this bound.
Only acceptance of the last fragment's last byte by the UART write starts ACK
waiting, bounded by eight seconds from the original image creation. This reserves
at least two seconds after a write accepted within the send bound; early writes
leave more time for queued transport bytes to reach the host. A successful write
is not proof that the host has drained those bytes. Encoding is not a write, and a
write returning after the sending deadline cannot revive it. Sending expiry
faults/quarantines instead of continually replacing a partially sent image.
ACK expiry may retire the image and request a new full baseline. Host assembly
has an eight-second absolute bound; fragments, corruption and new sequence
numbers never extend it. Three consecutive host RESYNCs remain the limit.

These are scheduling bounds, not measured Windows/FPGA throughput promises.
A full image takes thirteen fragments; a permitted sub250ms host read per
fragment alone can exceed the old two-second image limit, before control writes
or fragmented reads. The six-second send envelope and absolute image/ACK bound provide
explicit margin for the bounded offline slow-bridge cases. The lease, per-RPC
and key-ACK deadlines remain unchanged and can fault sooner. Physical soak and
transfer/video coexistence must still establish the actual supported envelope.

Host publishes each completed CRC-valid grid before synchronously sending its
unchanged VIDEO_ACK. Publication does not establish guest receipt of ACK. If that
write fails or is late, retain the cells but immediately publish stale, then follow
the existing fault/quarantine path; no retry or successful-health claim. The guest
acknowledged-base rule and all deadlines remain unchanged. Connected active live
mode displays `LIVE/OK` for internal Session health `busy` (exclusive ownership);
this is display-only. Faulted health and its red styling remain authoritative.

The app's VGA tab holds one bordered actual VGA display in every connection
state (the Terminal tab keeps the controller transcript and the observed RX/TX
counters in its status row). A short terminal scrolls the mirror pane and the
status block names the size that shows it whole; no host history is shown and
the full 80 columns and 30 rows are always rendered. In keyboard mode ordinary
page keys, arrows, Tab and Ctrl-C are guest input while a program runs
(Shift-PgUp/PgDn have no TERM=linux sequence and transmit nothing; see
"Keyboard mode in the app"). Help is a local modal overlay; keys are consumed until dismissal, not
queued for later guest delivery. The `Return` button opens a confirmation to
end the child shell and return to the original shell via graceful STOP; only
Confirm performs that action, Escape or Cancel dismisses it. Keyboard Ctrl-]
retains its direct graceful STOP behaviour outside overlays. Disconnected,
checked and faulted states retain only actual sampled cells and label the panel
last/stale VGA; they never imply a live connection. The command entry remains
available outside live mode for explicit checked commands and plan
confirmations. Local status/errors remain visible in the status row.

The footer buttons expose Connect (F2), Disconnect (F3), Recover (F4) and View
(F5), disabled actions carrying their reason as a tooltip; they are ordinary
focusable widgets (Tab, Enter, mouse) and never become guest input. Connect
requires an idle disconnected controller without an unresolved owner.
Disconnect uses the existing cooperative close only for an idle non-live
session; live sessions use Return/STOP. Recover performs only a bounded listen
in an idle healthy Linux or passive-only session, not shell synchronization or
protocol recovery. With guest quarantine while disconnected, Connect is
disabled with the read-only reason and Recover opens a passive-only connection
with one explicit activation, without sending or automatically listening;
subsequent Recover activations perform only bounded listen. Native
close-unknown still blocks any reopen. The exact layout, keys and tests are
specified in [SPEC.md](SPEC.md#textual-console-app-dashboard-styling).
Connected quarantine is labelled QUARANTINED/PASSIVE with UNKNOWN mode and stale
actual VGA. Passive reconnect detaches old live/file controls, while HOST/Build
stay local. Faulted non-live sessions can cooperatively disconnect their known
native handle without clearing guest quarantine. Restart UI view resets local viewport/dialog state only: no guest reset,
process restart, transport reconnect or ownership change. HOST/Build remain
separate local tabs. No action connects automatically.

Small windows crop the current grid and show row/column ranges;
very small windows request resize. Resizing never changes sampled cells.
Mouse buttons/wheel require terminal and multiplexer mouse-event forwarding;
Shift-key viewport navigation and Ctrl-] remain keyboard fallbacks.

Input records contain1..32 bytes; the protocol permits up to4 outstanding,
with exact sequence required. The host sends one INPUT at a time so a later
paced record cannot consume the preceding record's ACK window.
Guest ACK means full record written to child PTY, not application processing.
Short PTY writes retain exact progress; never replay uncertain keys. Local worker
queue4096 and UI mailbox4096 have independent explicit bounds; overflow rejects
the new submission. Initial key-record pacing1000 encoded bytes/s is conservative
and unmeasured, with no20ms per-character shell delay. Every independent video
fragment allows control/input scheduling. Key ACK timeout2s starts after the
complete paced record write and faults without retry; write time is separately
bounded by the frame deadline and existing lease.

## Entry, lease and return

Known checked Linux, a matching explicit 2000000, legacy 500000 or legacy 115200 owner rate, and immutable approved ELF identity/confirmation are
required. Strict shell checks precede foreground launch, with separate
[identity write/reply bounds](SPEC.md#relay-identity-probe-timing) for both live
and workbench. Sole READY is owner-bound;
guest emits no video until first LEASE. Host renews at1s, authority expires6s after
renewal send; guest lease8s. The initial host deadline starts when the checked
shell launch line's terminating newline has been accepted, after the per-byte
write completes. The relay cannot start before that newline; counting the
several seconds spent typing the line as relay lease time can otherwise fault
before READY. Each later deadline starts at the completed renewal send. The
host remains below the guest's eight-second lease, including the final 20ms
shell-byte pacing delay after newline acceptance.
Late ACK cannot revive authority. Host evidence logs
each completed lease send and accepted ACK with owner, sequence, send time and
authority deadline. A lease-expiry event includes the last read/write timing and
byte count, held as constant-size metadata (no per-poll event or payload copy).
The same ordered sink also receives one timing record per validated occurrence,
never per poll: `input-enqueued` (owner, enqueue counter, cumulative queue
offset, bytes; stamped under the mailbox lock), `input-sent` (owner,
reservation, seq, bytes, the queue byte range the record carries, native write
start/return), `input-acked` (owner, reservation, seq; only after the existing
INPUT_ACK validator accepted the frame), `file-request-sent` (owner, job,
request, operation, fragment sequence, offset, parsed payload bytes, write
start/return), `file-event-received` (owner, job, request, generation,
operation, outcome, state, payload bytes, count, offset; only after the channel
accepted identity and generation) and `file-receipt-sent` (owner, job, request,
generation, every receipted generation, write start/return). Records copy what
the validators accepted; rejected or duplicate frames produce no record, and no
measurement can fault a session. Byte offsets tile exactly, so merged and split
enqueues bind every UI byte to one INPUT record. The offline
[timing report](../../../src/nand2linux/tools/n2l_timing_report.py) pairs
records by exact identity and computes host-side end-to-end input latency
(byte-weighted p95: every byte a sample from enqueue to INPUT_ACK receipt;
fixed-size-probe p95: single-byte enqueues carried alone, at least20 probes),
reported overall, under transfer and outside transfer. A sample is under
transfer when its enqueue-to-receipt interval overlaps any transfer window
(first file request sent to last receipt sent of a job; a straddling sample
counts as under), and outside only when the whole interval lies outside every
window. The A3 comparison `under_transfer_minus_outside_p95_ms` is evaluated
against the100ms criterion only with sufficient samples on both sides (at least
20 probes; at least64 bytes for the byte-weighted statistic), otherwise it is
reported as insufficient; `overall` is never used as a baseline. Per-job
operation throughput (parsed
payload bytes over first request to covering receipt) and whole-job duration
(first request to receipted terminal event). It rejects a claim, with a reason
and nonzero exit, when records are missing, duplicated, unmatched or not
monotonic, when unsent or unreceipted input bytes have neither explicit discard
evidence (`live-exit-unsent`/`child-exit-unsent`) nor a recorded fault, or when a
job carries an UNKNOWN or FAILED outcome or a CANCEL; a late UNKNOWN is never
counted as throughput. A recorded fault does not excuse such bytes: the input
claim is then `partial` (neither ok nor rejected) with the unsettled counts
reported as `unsent_after_fault`/`unacked_after_fault`; a file job interrupted
by a recorded fault is likewise `partial`. Every record is schema-checked
(finite non-negative times, positive identities, bounded byte counts, known
operations/outcomes/states, contiguous fragments, receipts bound to their
event's request), any per-job rejection propagates to the report status and
the nonzero exit, and no corrupted log can produce `ok` or an uncaught error. These latencies include host IPC and native adapter time
and cannot separate guest-internal latency.
These are host observations, not proof that the guest received a transmitted
frame. They do not renew authority, change deadlines, authorize retries or make
an uncertain session recoverable. Pump RPCs are bounded
to1.0s direct-serial RX,2.0s native R/256 IPC,0.5s per fallback TX segment,
or the immutable direct-serial whole-frame console TX deadline (at most3.06s),
and checked again after return. Native opcode Y alone uses the larger wire-plus-receipt
IPC cap (at most5.06s); existing shell/loader/bridge opcodes keep their bounds. Transport uncertainty stops
writes. Guest rechecks lease after poll, record receipt and before/after key writes.
The native RX bound covers admission, the nonblocking driver read and its reply
under one immutable2.0s host IPC deadline, matching the existing non-Y adapter
cap. Direct-serial RX remains bounded to1.0s. Both are clamped to the current
host lease or STOP/END deadline and never renew either.
One physical Files session faulted with a generic adapter deadline after its
BEGIN receipt while the previous pump read bound was0.25s. The exact failed
native RPC was not recorded, so Windows scheduling remains a hypothesis rather
than an established cause. A single `live-read-fault` event
records the attempted request, start, absolute deadline, return time, authority
boundary, previous successful read and bounded error when a native read throws
or returns late. Healthy polls do not add events; late bytes remain in raw RX
and cannot revive expired authority.
One later physical Files session still timed out on `R/256` with the 1.0s
budget after repeated successful leases and 8064 download bytes. That event
identifies the request, not whether Windows was delayed before calling the
serial driver, inside its read, or while returning the reply. The private
native `R` reply therefore places byte `R` on stdout before the driver read
and byte `D` immediately after it, followed by the existing length/data
packet. All three stages share the original caller deadline. Missing, wrong
or late markers and partial header/body replies latch unknown ownership;
there is no retry. At a deadline the host records whether stdout is already
readable without consuming late bytes, so a delayed host thread is not
mistaken for proof that native never admitted the request. The markers
do not change UART bytes. A fully received body
that returns late still reaches Pump for raw RX retention before the existing
late-read fault.
For one native `R` request, the host keeps a bounded timing trace of pipe-write
admission and each `R`/`D`/header/body select and read. Each three-number stamp
is monotonic, current-thread CPU and process CPU nanoseconds; the trace also
records the host thread ID, deadline, phase counts and byte counts, never UART
payloads or file paths. A `live-read-fault` includes this last-request trace.
Wall/CPU deltas can expose a delayed host resumption or pipe operation, but
cannot establish when Windows emitted a marker or when the driver read began.
After the phase markers were deployed, one physical Files session faulted on a
late `D` (`native-read`) marker with the1.0s native deadline. The admission `R`
marker had already been consumed; the observation does not distinguish a slow
driver read from host scheduling after `D` was emitted. The bounded native
deadline is now2.0s end-to-end, still capped by the same lease and the adapter's
existing non-Y maximum. Missing, wrong or late phases and partial replies still
fault without retry; physical Copy/Finish acceptance remains required.

STOP is the final host record. Accepted unsent input is explicitly reported and
discarded, never replayed. Child shell exit requests the same STOP handshake.
Guest kills its owned child/foreground group and reaps child, restores outer
flags/termios, sends END cleanup status, then returns to original shell continuation.
With persistent local input, successful teardown and a completely transmitted
END permit the local RELEASE handshake even when an earlier session fault
keeps END and shell status nonzero. Incomplete END or failed teardown prohibits
RELEASE. This local ownership restoration does not clear host quarantine.
Host requires cleanup0, exact shell status/prompt and independent strict sync before
checked Linux. No END ACK is sent after STOP. Host raw logs retain trailing shell bytes.

Lease/fault quarantine is persistent, NOT automatic shell restoration. Input stops;
owned child cleanup is attempted; outer raw PTY remains owned until owner-bound STOP.
No reviewed callable fault-recovery operation is provided in this milestone. UI
blocks reconnect/sync after live failure and retains owner, READY/STOP/write-state
evidence. Closing native serial does not prove guest exit. Unknown launch or native
write state must not be treated as known quarantine or recovered by shell commands.
Abrupt relay death also cannot prove cleanup. These are explicit deployment limits.

## Acceptance evidence

Fake framing/delta/input tests, host pump deadline/STOP cases, fake native bulk
adapter, and compiled host PTY/ASan tests cover source behavior. Firstmate's
separate physical smoke established actual sampled command output and normal
STOP/END, checked-shell sync and native close. Owner use demonstrated interactive
shell/apps in actual VGA cells. These are bounded observations, not latency,
paste-delivery or long-session guarantees. The observed2.818s smoke measurement
is whole-command enqueue-to-validated-grid callback, not per-key latency.

Long-session robustness is unresolved under #87: a retained owner session failed
after829.299s with `video resync budget exhausted`. It completed230 images before
incomplete images were replaced; three RESYNC requests exhausted the consecutive
recovery budget on the fourth timeout. Complete acknowledged images reset that
budget; it is not cumulative over the session. That executed version used fixed
two-second image deadlines. CRC-valid fragments and lease ACKs continued during the failure;
retained logs do not establish the underlying throughput/scheduling cause.
Firstmate's separate exact-owner STOP recovery does not provide a reusable user
recovery command and does not turn the failed session into PASS. Preserve the
failure, quarantine limitation and source/evidence attribution in review.

#87 remains open for reusable loader integration, remaining acceptance/review,
and unresolved live failure/recovery. #102 owns platform integration; console
evidence does not complete it. No Files/Build-and-Run workbench is implemented.

## Invocation

Revision-2 workbench bootstrap uses the matched HOST workbench's strict static
RV32 ELF validator (256 KiB file / 1 MiB LOAD-memory limits), not the legacy
32 KiB Clang helper profile. `n2l_workbench_session.read_plan` performs a bounded
read and binds the bytes, digest and destination to a distinct confirmation.
`Session.upload_workbench` uses the explicit `canonical-receiver-v1` plan below.
Its checked setup is bounded to1375 commands,1024 bytes per command,15 seconds
per command; setup and the complete transfer share the unchanged2700-second
whole-operation deadline. Workbench setup/entry alone uses shell-echo credit:
at most eight typed ASCII bytes precede an exact
echo check, including the existing 80-column wraps. Enter is sent only after
the entire line was echoed. Transports with the bounded binary-write adapter
send each eight-byte window in one exchange, capped at 0.5 seconds and the
remaining command deadline; short, invalid or late counts fault without retry.
This reduces host IPC overhead without increasing outstanding UART bytes.
The Windows adapter has a separate echo-credit operation capped at eight bytes
in one host exchange. It uses the same native one-byte writes and 0.5 ms inter-byte
pacing as ordinary framed writes; all sleeps/writes consume the original maximum
500 ms completion budget. A short or late write stops before any later byte,
retains the actual completed prefix count, and permits only cooperative close.
FIFO depth does not establish loss-free acceptance of an instantaneous burst.
Exact echo acknowledgement, not write completion or assumed FIFO capacity,
grants the next bootstrap window. Physical throughput/reliability remains a
separate bounded acceptance requirement; no deadline is extended by pacing.
For Windows bootstrap, the F operation combines one paced window and native echo
collection in one host exchange, avoiding a separate IPC round trip for every
partial serial read. Payload is1..8 bytes; expected echo is payload length through
payload length+3 (one possible80-column CR CR LF wrap). Native TX plus echo reads
share one original maximum500ms deadline, capped by the command deadline. Raw RX
storage is bounded32 bytes and the reply contains the actual TX prefix count and
all bytes read, including wrong/extra/late echo; it does not fabricate an echo.
The host logs TX/RX once and independently requires the exact expected bytes,
no extras and timely full completion before granting another window. Native
mismatch/short/late completion permits only close. F never sends Enter, retries
or another window. Existing pending-byte and pre-command read guards remain:
matching an echo does not prove future bytes absent or promise line silence.
Non-Windows transports may retain the separate write/read path; Windows selects F.
Missing, late or mismatched echo faults without
further writes; command status/prompt checks remain mandatory. This replaces
fixed 20 ms typing sleeps only on this explicitly confirmed bootstrap path;
the deadline still bounds slow or stalled peers and is not a speed guarantee.

### Persistent guest quarantine

Native serial-handle ownership and guest protocol state are distinct. A successful
native close removes only its native port guard; it never proves guest recovery.
Before any live/workbench identity/takeover command or receiver bootstrap setup
byte, the originating Session exclusively creates and fsyncs an immutable guest
record in the existing repository-shared ownership directory. Its filename uses
the SHA256 of the canonical port identity (COM number normalized; POSIX paths
resolved). It binds the port, attempt token, operation,
nonce, native identity/token when available, original prompt, guest artifact and
raw evidence paths; live entry additionally binds the protocol owner. Portless transports are
offline fixtures, not a supported way to address a device.

Only the originating active attempt may continue writes while its record exists.
Create/fsync failure prevents takeover. Empty, corrupt, replaced or unresolved
records fail closed; cancellation, exceptions, partial setup, short/late writes,
host death and native close leave them intact. No PID-death, lease timeout,
visible prompt, elapsed-time or automatic reset rule clears guest ownership.
Matched live END plus original zero-status/prompt and existing livesync are
required before clearing the exact owned record. Receiver completion requires
RESTORED0/DONE with full byte count/SHA and original zero-status/prompt. Completion
evidence is logged before matching-record removal and directory fsync.

New CLI/TUI writable connects reject quarantine before opening the port; Session
write entry points independently enforce it. CLI `listen`/`status` and explicit
TUI `/connect-passive` may open under the unchanged exclusive native ownership
rules. This connection permits only passive observation and close, not sync,
input, execution, takeover or clearing the record from observed bytes. TUI HOST
operations remain local. There is no generic force/clear/recovery command.
Firstmate-directed recovery is a separate explicitly authorized exact-owner
operation whose release evidence must be reviewed before the specific guard can
be retired. This patch does not automate that recovery or retroactively invent
guards for older sessions. Arbitrary ordinary shell input outside live/receiver
operations is not newly given a durable transaction journal.

Verification covers durable-before-write ordering, restart after native close,
fault/cancel/short-write retention, exclusive creation, malformed records,
passive-only fresh CLI/TUI behavior, distinct native guard preservation and exact
live/receiver completion predicates. All test guards use private output roots.

### Canonical receiver bootstrap

The upload plan binds the exact generated receiver SHA256,384-byte raw chunks,
512-byte base64 chunks,1088-byte maximum line,128-byte maximum native write,
15-second guest read timeout and7-second host ACK authority. Its distinct flow
and confirmation invalidate old per-command upload confirmations. Legacy helper
and program profiles remain unchanged. The receiver does not use or invent a
revision1 FILE service, and does not execute the uploaded ELF.

Checked setup verifies base64/wc/SHA/no-replace tools, a successful fixed piped
`read -r -t` case, stty state saving, and sh availability. It stages the exact
script in the fresh destination directory with noclobber and verifies its hash.
Script staging retains separate96-byte raw/128-byte base64 chunks so checked
shell commands do not grow with data records.
One explicitly launched foreground script saves terminal state, installs EXIT
and terminating HUP/INT/TERM traps, selects canonical input with echo and echonl
disabled, then emits a nonce-bound READY. No data is sent before exact startup
echo and READY. Host writes384-byte raw chunks as ASCII base64 with exact nonce,
four-digit next sequence and encoded length; there is one line/ACK credit only.
Native writes request0.5ms pacing and retain the original maximum500ms bound, split at128
bytes. The receiver validates sequence/length/charset and appends with a literal
printf format before acknowledging. Input is never evaluated as shell code.
Each full data record occupies531 bytes including newline, below the pinned
Linux6.12.109 N_TTY4096-byte canonical limit. The pinned Linux archive in the
[source manifest](../../../src/nand2linux/sw/third_party/manifest.json) owns this
source-capacity evidence; it is not physical throughput proof. Full chunks are
multiples of three raw bytes, so concatenated base64 has padding only at the end.
Five native writes per full record retain their individual500ms limits and the
shared7s authority, not five fresh authority windows. At0.5ms requested byte pacing,
record gaps alone total about0.26s; UART/driver/scheduling/ACK delays are not assumed
bounded by that estimate, and exceeding any existing deadline still faults.
The smaller record limits per-record guest processing work; it is not a claim
of improved whole-upload throughput. It does not change live FILE burst sizing,
window credit, wire pacing, or guest relay behavior.
`receiver-write` events record each piece's line-relative offset, requested and
returned byte counts, start/completion timestamps and unchanged write deadline.
`receiver-ack` events record sequence, encoded length, record start, final-piece
start, ACK receipt and the unchanged record deadline. These observations do not
grant or extend send authority.
The host also accepts the one complete Linux `random: crng init done` printk
line immediately before an otherwise exact ACK, and records a
`receiver-console-noise` event. Other, repeated, partial, or trailing output
still faults without sending the next record. This does not relax the ACK,
pending-byte, or deadline checks.

Host send authority is not renewed from ACK receipt time: the first line uses
the fixed launch bound. Later writes use a timestamp taken immediately before
the previous line's final native piece (containing its sole newline), plus7s.
This timestamp precedes completion of that canonical line and therefore precedes
the guest's next read; partial final writes never grant authority. The new
anchor is published only after full exact write and valid on-time ACK. Each
current line's writes still respect previous authority and its own send-start+7s
deadline; its ACK must arrive before its own send-start+7s deadline. Every
native write and END rechecks remaining authority. This is conservatively below
the guest15s read timeout; a buffered stale ACK cannot authorize writes after
the receiver may have returned to the parent shell. All bounds also respect the
single2700s whole deadline. Failure/cancel/short/late/mismatch is UNKNOWN, with raw
bytes retained and no replay, sync, automatic abort, overwrite or cleanup scan.

After all ACKs a separate exact END line requests decode, full byte count and
SHA256 checks. The receiver restores the saved terminal mode before no-replace
hard-link publication, removes only its exact staging link noninteractively,
and emits RESTORED:0 and size/hash-bound DONE. The host still requires the
original shell's exact zero-status marker and prompt. Timeout/EOF, invalid input,
append/decode/hash/mode/publication failure cannot claim DONE. Traps provide
best-effort restoration on handled exits; restoration failure, SIGKILL, kernel
failure or lost completion never prove restored mode or permit automatic retry.
Staging and published files are not swept after uncertainty. This is a trusted
single-owner transfer, not confinement against concurrent privileged mutation.

Host tests exercise the generated script in a real host PTY (host bash, not a
claim of BusyBox target behavior), including actual15s read timeout, signal exit,
termios restoration, hash/conflict failure, no-replace publication and binary
byte equality. Deterministic tests cover full117164-byte record generation,
expired/stale authority, pauses between all five native pieces, bounded writes,
two full records plus a partial tail in the host PTY, small script staging,
chunk-boundary padding and final-record lengths, per-piece/ACK timing evidence,
startup and final receipt validation,
and preservation of the original shell status/prompt oracle. Target BusyBox
timeout/restoration and representative throughput still require a bounded
firstmate physical trial before the full upload.

Bootstrap upload never executes the runtime. A separately
confirmed `Session.workbench` entry verifies guest length and SHA256 again before
launch. Missing matched workbench validation is an error, never a legacy fallback.
The legacy upload/program/live validators and limits are unchanged.

After separate reviewed upload and verified checked-shell readiness, inspect the
local immutable relay plan (no connection). Then use a fresh output/nonce and the
exact returned digest for the separately authorized live launch:

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  live "$RELAY_ELF" "$RELAY_SHA256" /tmp/n2llive87a/relay
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --mode linux \
  --prompt 'Pe10911fa> ' --nonce "$FRESH_NONCE" --output "$FRESH_WORKDIR" \
  --confirm "$LIVE_PLAN_DIGEST" live "$RELAY_ELF" "$RELAY_SHA256" /tmp/n2llive87a/relay
```

The CLI opens the shared TUI on its existing Session. A connected checked TUI
can instead use `/live ELF SHA GUEST` then `/confirm DIGEST`. Never start a
second owner beside a connected TUI. These examples do not establish the current
guest path, prompt or idle state, and never authorize recovery by blind shell sync.

## Bridge mode (#163)

When the bitstream carries the [UART host bridge](../../src/nand2linux/hostbridge/HAS.md),
the app's Start screen uses it instead of this relay for the screen mirror and
typing: `n2l_bridge_session.py` claims the token, reads VGA text with
`READ_BURST`, injects Set-2 scancodes with `APPLICATION_INPUT` and releases on
Return; Linux is unaware and the 16550 console keeps flowing on the same wire
(the board escapes a console `0xA5` or `0x5A` as `0xA5 <byte>` while the host
owns the bridge; the host splitter drops the prefix). The relay remains the fallback when `PING` does not
answer and the only path for the Linux filesystem tab (console SPEC, "Bridge
mode"). With #162's Linux side in the image, a file dropped through the bridge
(`n2l_hostdrop.drop`: window chunks + mailbox commit, hostbridge HAS "Drop
protocol") appears read-only under `/host` on the guest with the digest the
host computed; the console's Files tab does not use that path yet. Evidence per session: `bridge-entry`/`bridge-exit` events (frames,
scancodes, packets, released, timeouts) in `events.jsonl`; every packet in
`tx.raw`, every received byte in `rx.raw`.

**The VGA readout tolerates link loss** (owner decision 2026-09-30,
[local-N2L-VGA-TOLERANT-01](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/298)). The
mirror is read many times a second, so a frame whose bytes arrive corrupt
or lost is dropped, never shown, and the session continues. The last good
frame stays on screen and the VGA status row appends `N dropped`. Each drop
logs `bridge-frame-dropped` and `bridge-exit` records `frames_dropped`.
Framing is resynchronized on the next CRC-valid header, and a lost terminal
is proven with a bounded `FRAME_CANCEL` probe. Keyboard input uses the
independent JTAG worker and keeps flowing, with no lost or replayed keys.
Every other path keeps strict CRC and fails closed. The bounds are in the
console SPEC stream-client section.

## Keyboard mode in the app

The console app's VGA tab (console SPEC, "Textual console app") is the only
place host keys enter this relay or the bridge. Its **keyboard mode** — entered
by clicking the mirror or pressing `K`, shown by the highlighted border and the
`KEYBOARD → FPGA` banner — forwards **every** key as the TERM=linux bytes of
this contract through `Controls.put`: Esc, Ctrl-C, Tab, arrows and the F-key
sequences included, nothing reserved for the host. Two Ctrl-] meanings must not
be confused: **inside keyboard mode Ctrl-] only leaves the mode** (the relay or
bridge keeps running and the byte `0x1d` is never sent); **outside it Ctrl-]
and the Return button request the relay's STOP** (bridge: the token release)
with the return sequence below. Switching tabs, clicking elsewhere or the end of
the child leave keyboard mode without stopping anything. Outside the mode no key
reaches the child, and Ctrl-C there never cancels the live owner (that would
quarantine the guest); it says the key reaches Linux only in keyboard mode.

## Relay from the app

The Textual console's **Start screen** builds this relay itself from the checked-in sources with the
default SDK (same argv and `--strip-debug` as the qualified `slot108hostfsrelaycompile02` build; the
result is bit-identical, sha256 `e06804f0…`), caches it under `<repo>/workdir/console/relay/`, checks the
guest for a matching copy and then follows exactly the `/workbench` plan + `/confirm DIGEST` contract
above with one confirmation click; a missing relay is offered as the bounded `/upload-workbench`
bootstrap with its ~25 min estimate, never started unasked. See the console SPEC, "Start screen".

Since #160 the Linux image ships the same relay: the `n2l-relay` Buildroot package builds the staged
sources with the identical argv (see the [Linux software spec](../n2l-linux/SPEC.md)) and
`/etc/inittab` copies `/usr/bin/n2l-relay` to `/tmp/n2lwb06/relay` at boot, so the presence check
finds the matching sha256 on a fresh boot and Start screen goes straight to the one-confirmation
launch; the upload offer remains the fallback for an older image or a mismatching source build.

Physical acceptance must copy a validated executable into the Inbox with a
complete SHA/size receipt before any reviewed keyboard Run; an unpublished
temporary file or sent bytes alone cannot satisfy it.

### Opt-in relay diagnostics

A workbench relay launched with `N2L_RELAY_DIAG=1` retains the last 64 metadata
records in memory and freezes them at its first fault. There is no payload text
and no diagnostic UART output. After teardown, END and local input release have
been attempted, it exclusively creates `/tmp/n2l-relay-<ownerhex>.diag` with mode
0600 and performs one write of at most 4096 bytes. Existing files and symlinks
are never replaced. File creation/write failure cannot change the relay result
or authorize recovery; a missing/partial diagnostic is not cleanup evidence.
Diagnostic mode adds timestamp sampling overhead and can affect reproduction
of a timing fault. Normal mode does not sample diagnostic timestamps or create
files. Host-only tests require an explicit `N2L_TEST_DIAG_DIR` instead of `/tmp`.

The ASCII format begins `N2L-RELAY-DIAG/1`, followed by decimal result, first
fault site, STOP-observed flag, received-byte count and valid-packet count.
Remaining rows are six hexadecimal integers: monotonic milliseconds, stage and
four stage fields. The first-fault site is the line number in `relay.c`, or
10000 plus the line number in `workbench_bridge.h`, bound to the exact relay
source hashes in its build record. It is diagnostic provenance, not a stable
protocol error code. A zero site means no live-loop fault was recorded; it does
not turn a nonzero startup/teardown result into success.

| Stage | Four fields |
| --- | --- |
| 1: receive | read result, previous partial-frame bytes, scan count, lease sequence |
| 2: validated envelope | kind, request/sequence, job/base, payload bytes |
| 3: FILE admitted | request, job, occupied adapter slots, previous pending deadlines |
| 4: FILE event prepared | request, job, occupied slots, event bytes |
| 5: FILE event transmitted | occupied slots, pending deadlines, 0, 0 |
| 6: FILE ACK consumed | request, job, consumed slots, remaining deadlines |
| 7: first fault | source site, received bytes, valid packets, lease sequence |
| 8: FILE operation | operation, sequence, low 32 bits of offset, data bytes |
| 9: fault worker snapshot | worker PID, worker busy, file event available, operation error |
| 10: fault slot snapshot | occupied slots, first request, submitted/event-valid/transmitted bits, pending deadlines |

Live/workbench plans declare `keep-explicit-owner` with supported baud rates
500000, 115200 and 2000000. They do not promise a fixed rate while preserving an
explicit legacy connection. Entry checks the actual owner rate against the
Session rate and retains existing identity, ownership and lease checks.
