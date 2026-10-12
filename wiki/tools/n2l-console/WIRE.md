# Workbench wire protocol

Revision-2 file and child envelopes, negotiated capabilities and the receiver
bootstrap that carry the [workbench](WORKBENCH.md) over the
[live wire](LIVE.md#bounded-wirestate-contract).

## Workbench file envelopes

Revision 2 only, not yet deployed. The codec
[n2l_workbench_wire.py](../../../src/nand2linux/tools/n2l_workbench_wire.py)
`c_definitions()` owns the constants; golden byte tests bind layouts.

| Item | Contract |
| --- | --- |
| Kinds | 14 FILE_REQUEST, 15 FILE_EVENT, 16 FILE_EVENT_ACK; revision 1 rejects them. Owner is the session, `base` the nonzero job ID, `seq` the nonzero request ID, `offset` 0, `total` the envelope length. Parsers require all three identities and grant no credit, retry, renewal or capability. |
| Request | Big-endian `u8 operation, u32 fragment_sequence, u64 file_offset` + ≤ 128 data bytes (≤ 141 payload). Operations 1..11: BEGIN, PATH, COMMIT, CHUNK, SEAL, MODE, PUBLISH, RETARGET, NEXT, CLOSE, CANCEL; the guest maps by name, never casts. |
| Event | `u32 generation, u8 operation, outcome, state, cleanup, phase, i32 errno, count, u32 fragment_sequence, u64 file_offset` + ≤ 128 bytes (≤ 157). Outcome 1..3 OK/FAILED/UNKNOWN; state 0..10; cleanup 0..3; phase 0..14; errno 0..4095; count signed 32-bit. |
| ACK | Exactly big-endian `u32 generation`. |
| BEGIN | 56 bytes: `u32 kind, path_bytes, length, reserved=0`, `u64 offset`, 32 raw SHA-256 bytes. Kinds 1..4 upload/read/list/stat (5 delete, see [`:rm`](WORKBENCH.md#files-ui-and-remote-mailbox-composition)); `path_bytes` 2..4096 including NUL via PATH fragments; length 0..256 KiB; READ needs positive length and a signed-64-safe end. |
| MODE, STAT | MODE u32 0600 or 0700; STAT data 32 bytes `u64 size, device, inode, u32 mode, reserved=0`. No native padding or endianness on UART. |
| Lifecycle | Contiguous request IDs from 1 per session, no gaps or wrap; each event a distinct increasing nonzero generation (a late UNKNOWN after OK gets a new one); only the exact current tuple ACK consumes; one last-consumed tuple is inert; other ACKs fault; counter exhaustion faults. |

`FileChannel` (transport-free) requires exact revision-2 READY
`N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1\0IDLE` with zero sequence,
base and offset (a matched-peer assertion, not authentication or probing). One
request holds credit until its matching ACK is written completely and on time;
the request-through-ACK bound is 7 s (around the guest's 5 s worker step;
replies do not extend it), except the [hash capability](#selective-hash-operation-deadline-capability).
An asynchronous UNKNOWN starts its own ACK deadline. Timeout, invalid
identity, STOP or UNKNOWN latch the channel; clock equality expires.

`WorkbenchPump` composes the channel with the terminal Pump at revision 2
without opening a transport or launching a child (initial child IDLE,
keyboard mailbox disabled). The one-request UI mailbox stays busy through the
on-time ACK; outcomes publish before ACK, completions after; UNKNOWN latches a
session fault. File records run after due lease/input control and VGA updates,
pending keys first. Pacing debt at 2048 wire bytes/s with a 20 ms minimum and no
banked idle credit: outgoing debt runs from write start (a slow paced write
adds no second hold), incoming from receipt. STOP is the final downlink,
discards unsent mailbox work and never ACKs a later event. `Session.workbench`
uses the live launch, identity and shell-return path with its own confirmation
and exact revision-2 READY (a revision-1 confirmation cannot authorize it),
never reserves or launches a child, and needs the matched guest selected by
`N2L_LIVE_WORKBENCH` in the same relay source.

**`file-burst-v1`** is negotiated only through READY
`N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1;file-burst-v1/W\0IDLE`, W a
digit 2..8 (guest `WA_WINDOW` 4). The host accepts exactly the legacy or this
string; anything else (other order, window, non-IDLE) faults before any request,
with no downgrade or mid-session change; a legacy host faults on the burst
string, so the burst-aware host must deploy before a guest advertising it. The
deployed host uses `min(W, DEPLOYED_WINDOW)` with `DEPLOYED_WINDOW=1`
([n2l_workbench_channel.py](../../../src/nand2linux/tools/n2l_workbench_channel.py)):
the three-credit `BURST_WINDOW` runs only in isolated tests (a physical
three-credit upload stopped receiving events and lease ACKs after 2,125 staged
bytes); more credits need physical executable-size upload and readback
qualification. Frames, revision, the 128-byte bound, pacing, 7 s,
lease and priority are unchanged.

| Rule | Contract |
| --- | --- |
| Streaming | Only CHUNK (RECEIVING) and NEXT (READING); others, and all at window 1, need an empty adapter. Under W the host keeps `outstanding + unreceipted < W` of one operation and job; CHUNK fragments contiguous with 85 data bytes except the tail; NEXT carries predicted offset `start + 128k`, so a burst read follows a STAT of the path and reads `min(length, size - offset)` of a regular file (special files one-credit; listings one-credit). |
| Shrinking file | Fails the JOB, never the session: a short fragment (READING, count = data length below the predicted size, contiguous) or an early terminal digest (DONE, count 0, SHA-256 of exactly the collected bytes) when the new size is on a 128-byte boundary or at the read offset; the host stops issuing, keeps bytes, resends nothing; predicted fragments return FAILED; Cancel releases the job. Inconsistent offset, count, state or digest is corruption. |
| Events and receipts | One event per slot in request order with the global increasing generation, validated against the oldest outstanding request; duplicate, reordered, gapped or late events fault. One cumulative receipt names the newest event and consumes all older ones, sent when nothing is outstanding or W events are unreceipted; the guest accepts only a receipt for a transmitted retained event (last consumed tuple inert). An UNKNOWN among receipted events latches after the receipt; FAILED completes the stream. |
| Guest storage | W slots of ≤ 141 request and ≤ 157 event bytes; the one-credit worker gets the next slot only after the previous reply; excess requests, non-streaming requests into a busy adapter or receipts for untransmitted events fault; worker loss makes the submitted slot UNKNOWN, drops unsubmitted ones and halts admission. |
| Deadlines | Each request keeps its own 7 s from its write (a burst never extends its first fragment); lease, console-frame deadline and the 1.0 s pump read bound may fault sooner; pacing time consumes the response allowance. |
| Scheduling | At most one file frame per Pump iteration after due lease, pending keys and video receipts. Window > 1 (model only) charges only downlink start-of-write debt; deployed window 1 uses receipt-charged pacing. |
| UI | A `Stream` is one UI credit: `file-progress` with `sent` (completely written requests) and `acknowledged` (guest-reported) after every event, `file-complete` after the final receipt; Files shows `acknowledged/total`, `sent` and an acknowledged rate. Cancel stops new fragments, drains and receipts outstanding events, then sends CANCEL. |

```text
IDLE --BEGIN--> ACTIVE(one-credit ops: outstanding<=1, unreceipted<=1)
ACTIVE --CHUNK/NEXT under W--> STREAMING(outstanding+unreceipted<W, same op)
STREAMING --event(oldest request, gen+1)--> STREAMING
STREAMING --receipt written (drained or W unreceipted)--> STREAMING | ACTIVE(drained)
ACTIVE --SEAL/MODE/PUBLISH/NEXT(list)/CLOSE/CANCEL/RETARGET (empty adapter only)--> ACTIVE
event state DONE(7)/CANCELLED(8) receipted --> TERMINAL (new job may BEGIN)
any: mismatch | deadline | short/late write | UNKNOWN receipted | STOP --> FAULTED (sticky, no replay)
```

## Selective hash-operation deadline capability

Exactly two READY strings carry it:
`N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1;file-burst-v1/4;file-hash-v1/55/60\0IDLE`
(`HASH_READY`) and the same with `;file-delete-v1` before `\0IDLE`
(`DELETE_READY`, adding the [host-only delete](WORKBENCH.md#files-ui-and-remote-mailbox-composition)).
Only these grant SEAL, MODE, PUBLISH and CANCEL 55 s for the guest worker
request and 60 s request-through-receipt, classified by the validated operation
at admission (never size, progress, later state or a claimed operation); a
reply never restarts the clock. PUBLISH includes both identity hashes; CANCEL
includes hashing an owned partial upload (no-op or error CANCEL alike).
Descriptor assembly and cleanup deadlines are not extended. All other
operations, and legacy or burst-without-hash READY, keep 5/7 s; child, lease,
input, video, STOP, frame and session bounds are unchanged. Unknown, duplicate,
reordered or altered tokens and any second READY fail closed; an old host
rejects the token rather than applying 7 s. The launch plan binds the
supported capability in its confirmation; no renegotiation or silent upgrade.
The separate worker stays the only hash executor; nothing is removed or cached.
FPGA responsiveness during a large hash (input/VGA service, throughput, p95,
round trip) remains a deployment qualification requirement.

## Workbench child records

[Child codec](../../../src/nand2linux/tools/n2l_workbench_child_wire.py)
(revision 2, not yet deployed): kinds 17 CHILD_REQUEST, 18 CHILD_EVENT, 19
CHILD_EVENT_ACK; session identifies the guardian, `base` a nonzero increasing
reservation, `seq` a contiguous child-request ID from 1 (independent of file
IDs), offset 0, total the envelope length.

| Item | Contract |
| --- | --- |
| Request | `u8 operation, u32 fragment_sequence, u32 offset` + 0..128 bytes; operations 1..6 BEGIN, DATA, COMMIT, RUN, CANCEL, CLEANUP. BEGIN carries only u32 descriptor length 8..8227; DATA from sequence 1/offset 0, contiguous; others have no data. One acknowledged outcome grants one next request. |
| Descriptor | `u16 argc, u16 cwd_length, cwd`, then argc × `u16 argument_length, argument` (big-endian, no terminators); cwd and argv[0] literal absolute paths; no NUL; empty non-executable arguments allowed; ≤ 32 arguments within 4096 bytes including eventual terminators; cwd ≤ 4095; ≤ 8227 total, assembled apart from `Frame.total`; no interpolation, PATH search or concatenation. |
| Lifecycle | COMMIT validates and reserves without forking; only RUN launches; assembly bounded 30 s from BEGIN, never renewed; CANCEL only before RUN; CLEANUP requests termination, not proof of exit. |
| Event | 18 bytes `u32 generation, u8 operation, u8 state, i32 errno, i32 exit_code, i32 signal`; states 1..7 PREPARING, RESERVED, RUNNING, EXITED, LAUNCH_ERROR, CANCELLED, UNKNOWN. Exit: code 0..255, signal 0; signalled: code -1, signal 1..64; launch error: positive errno, code -1, signal 0 (never an invented 127); others code -1, signal 0; only LAUNCH_ERROR/UNKNOWN carry errno. |
| ACK | Exactly u32 generation with matching session/reservation/request; must match an already exposed event; last consumed receipt inert. |

Terminal success or launch error is reported only after exec status, PTY
output delivery and family/reaper proof; the exact final receipt releases the
slot; UNKNOWN never authorizes reuse. Child lifetime has no short timeout (lease
and explicit cleanup apply). The event's request identity tracks the latest
admitted control. Keyboard records bind `base` to the active reservation
(sequence session-global); input is enabled only after the RUNNING receipt is
sent, disabled on terminal or UNKNOWN; CLEANUP disables input immediately
(a RUNNING cleanup receipt does not reenable it); terminal events discard
unsent keys; unacknowledged sent keys fault rather than migrate. The host
[child channel](../../../src/nand2linux/tools/n2l_workbench_child_channel.py)
enforces descriptor/control deadlines and slot credit in `WorkbenchPump`,
separate from file credit (lease and keys, then child control, then file
traffic).

## Canonical receiver bootstrap

`/upload-workbench` and `Session.upload_workbench` use the
`canonical-receiver-v1` plan read by `n2l_workbench_session.read_plan` with the
strict static RV32 ELF validator (256 KiB file, 1 MiB LOAD memory), binding
bytes, digest and destination to a distinct confirmation (old per-command
confirmations are invalid). It never executes the runtime; `Session.workbench`
re-verifies length and SHA-256 before launch, and missing matched validation is
an error, never a legacy fallback.

| Item | Contract |
| --- | --- |
| Plan | Exact receiver SHA-256; 384-byte raw / 512-byte base64 data chunks; 1088-byte maximum line; 128-byte maximum native write; 15 s guest read timeout; 7 s host ACK authority. Setup ≤ 1375 commands of ≤ 1024 bytes and 15 s each; setup and transfer share the 2700 s whole deadline. |
| Setup | Checked commands verify base64/wc/SHA/no-replace tools, a fixed piped `read -r -t` case, stty saving and sh; the script is staged with noclobber in 96-byte raw / 128-byte base64 chunks and hash-verified. Typing uses echo credit (≤ 8 bytes before an exact echo check, 80-column wraps; Enter only after the full echo); adapters send each window in one exchange ≤ 0.5 s; Windows uses `F`: 1..8 payload bytes, expected echo payload length to length+3 (one CR CR LF wrap), one 500 ms deadline, raw RX ≤ 32 bytes returned with the TX prefix count, never sending Enter, retrying or another window. Mismatch, short or late completion permits only close. |
| Receiver | One foreground script saves terminal state, traps EXIT and HUP/INT/TERM, selects canonical input with echo and echonl off, emits a nonce-bound READY. Records: ASCII base64 with exact nonce, four-digit sequence and encoded length, one line/ACK credit, validated (sequence, length, charset) and appended with a literal printf format; input is never evaluated. A full record is 531 bytes with newline, below the pinned Linux 6.12.109 N_TTY 4096-byte canonical limit ([source manifest](../../../src/nand2linux/sw/third_party/manifest.json)); full chunks are multiples of three bytes so padding appears only at the end. |
| Writes | Five native writes per full record, each ≤ 500 ms, split at 128 bytes, 0.5 ms requested pacing (record gaps ≈ 0.26 s), within the shared 7 s authority. `receiver-write` events log each piece's offset, counts, timestamps and deadline; `receiver-ack` sequence, length, record and final-piece start, receipt and deadline. One complete `random: crng init done` line just before an otherwise exact ACK is accepted with a `receiver-console-noise` event; anything else faults. |
| Authority | The first line uses the fixed launch bound; later lines use a timestamp taken just before the previous line's final native piece (with its newline) + 7 s, published only after an exact write and valid on-time ACK; each line's ACK must arrive before its own send-start + 7 s; every write and END rechecks; all within 2700 s and below the 15 s guest timeout. Failure, cancel, short/late or mismatch is UNKNOWN with raw bytes kept and no replay, sync, abort, overwrite or sweep. |
| Completion | A separate END line requests decode, byte count and SHA-256; the receiver restores the terminal mode before no-replace hard-link publication, removes only its staging link, emits RESTORED:0 and size/hash-bound DONE; the host still requires the original shell's zero status and prompt. Traps restore best-effort; SIGKILL, kernel failure or lost completion prove nothing. |

Host tests run the generated script in a real host PTY (bash, not BusyBox):
15 s timeout, signal exit, termios restoration, hash/conflict failure,
no-replace publication, binary equality, the full 117164-byte record
generation, expired/stale authority, pauses between all five pieces, two full
records and a partial tail, script staging, padding and final lengths, timing
evidence, startup and final receipts, the original status/prompt oracle.

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  live "$RELAY_ELF" "$RELAY_SHA256" /tmp/n2llive87a/relay
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --mode linux \
  --prompt 'Pe10911fa> ' --nonce "$FRESH_NONCE" --output "$FRESH_WORKDIR" \
  --confirm "$LIVE_PLAN_DIGEST" live "$RELAY_ELF" "$RELAY_SHA256" /tmp/n2llive87a/relay
```

The CLI `live` opens the shared TUI on its Session; a connected TUI can use
`/live ELF SHA GUEST` then `/confirm DIGEST`.
