# Live Linux terminal and VGA mirror

Protocol authority: [n2l_live.py](../../../src/nand2linux/tools/n2l_live.py)
(the C peer consumes its generated `c_definitions()` header); the
[Pump](../../../src/nand2linux/tools/n2l_live_session.py) runs under the
Session lock; the [relay](../../../src/nand2linux/sw/live/relay.c) is
foreground Linux userspace (no board, kernel or baud change). The app's
[bridge mode](BRIDGE.md#bridge-mode) replaces this relay for mirroring and typing when
the bitstream answers `PING`; the relay remains the fallback and the legacy
Files backend.

## Routing and display

The original init/script/login shell stays alive (explicit shell continuation
prevents exec optimization); script is the only UART reader and forwards input
to the inherited slave PTY. The relay saves/restores its termios and file
flags, reads only that slave, keeps outer stdout/stderr silent, writes protocol
through write-only ttyS0 and child PTY output directly to tty1. The child gets a
new session and controlling PTY with normal settings, TERM=linux and fixed
80x30, the inherited cwd and environment (not the shell's jobs or locals), and
closes fds ≥ 3 before exec. Escaping processes and root daemons are not
contained.

Shared `text_window.h` reads exactly 600 volatile 32-bit words of the canonical
text window; all 2400 cells are kept. CP437 printables map to Unicode, control
bytes to a middle dot (never terminal controls), sampled `0xDB` to a full block
(including the driver's software cursor; no pixel or font proof). No UART
transcript substitutes for memory and no duplicate terminal stream is sent.
Host resizing changes only the viewport; small windows crop with row/column
ranges, tiny ones request a resize; mouse needs terminal and multiplexer
forwarding, with Shift-key navigation and Ctrl-] as fallbacks. Keys reach the
child only in the app's [keyboard mode](APP.md#textual-console-app-dashboard-styling)
(there Ctrl-] only leaves the mode and `0x1d` is never sent); outside it Ctrl-]
or Return requests STOP.

## Relay identity probe timing

The shared [live entry](../../../src/nand2linux/tools/n2l_live_session.py)
bounds the prelaunch shell identity/capability probe in two phases:
`IDENTITY_WRITE_SECONDS` (30 s) for transmission including the newline and
pacing; only success before that deadline starts `IDENTITY_REPLY_SECONDS`
(30 s) for exact echo, output, zero status and prompt (60 s maximum). The
`_command` continuation checks the write deadline before granting the reply
allowance. Short or late writes (final-byte pacing included) fault without
continuation or retry; mismatches prevent launch. The reply allowance covers
guest-side ELF SHA-256 on the 12.5 MHz CPU. Workbench host-area setup
commands use the same separate 30 s typing and 30 s reply allowances, anchored
to each accepted newline; a failed step stops before the next command or relay
launch. Live and workbench plans expose `identity_write_seconds`,
`identity_reply_seconds` (and workbench `host_area_write_seconds`,
`host_area_reply_seconds`) inside the confirmation digest, and omit standalone
`whole_seconds`/`command_seconds`: activation uses these phase bounds then
renewable leases. Tests
([live](../../../src/nand2linux/tools/tests/test_n2l_live_session.py),
[workbench](../../../src/nand2linux/tools/tests/test_n2l_workbench_session.py))
use a fake clock: 25 s identity typing and 20 s host-area typing each followed
by a 6 s reply, absent replies, short/late writes, rejection and digest
binding.

## Bounded wire/state contract

2000000 8N1 is the default (2 Mbaud-only DMA image); explicit 500000 and
115200 legacy sessions remain. Live and workbench plans declare
`keep-explicit-owner` with rates 500000, 115200 and 2000000, and entry checks
the actual owner rate against the Session rate.

| Item | Contract |
| --- | --- |
| Frame | COBS with zero delimiter: `NV`, version, type, 64-bit session owner, 32-bit sequence/base, 16-bit offset/total, ≤ 192 payload bytes, CRC32; ≤ 222 wire bytes. The decoder allows 4096 consecutive bytes without a valid frame; byte 4097 faults. Owner identity is a discriminator, not authentication; CRC catches printk corruption, not forgery. |
| Revisions | Revision 1 for the deployed relay and all existing callers; revision 2 reserved for the workbench and selected explicitly (`Frame`, `Decoder`, video and input senders/receivers, default 1). Decoders never learn revision from traffic; a wrong revision is corruption, never a capability handshake. Fragments and receipts keep their revision for life; cross-revision input faults stay sticky; a cross-revision video fragment invalidates assembly without publishing. Revision 2 framing grants no service by itself. |
| Downlink cap | Every outgoing Pump frame ≤ 128 encoded bytes, checked before any write-uncertainty change or I/O. The host UI emits ≤ 85 data bytes per FILE PATH/CHUNK/RETARGET and CHILD DATA fragment (a pacing policy: codecs and guest accept ≤ 128): a full FILE fragment frame is exactly 128 bytes (BEGIN 99), CHILD DATA 124, ordinary INPUT 62. Per 85 payload bytes a one-credit cycle costs 162 paced downlink bytes against 141 per 64 (107 request, 34 ACK), about 16% more payload per downlink byte. |
| A5 gap | Console-framed writes wait 20 ms after each encoded `0xA5` so the UART mux candidate expires. Windows sends one console-only `Y` RPC per 1..128-byte frame and paces inside the native process: request `Y + length:u16be + budget_ms:u16be + frame` with a 1..3060 ms native budget from admission; reply `accepted_count:u16be + fault:u8`. Native budget 500 ms + 20 ms per encoded A5, plus ≤ 2 s host pipe admission/receipt (bounds 3.06 s wire, 5.06 s with receipt, plus 50 ms dispatch margin; see [adapter loop](SERIAL.md#adapter-loop)). Other transports split after each A5 with 500 ms per segment; direct serial keeps one whole-frame deadline of 500 ms + 20 ms per A5. Native byte timeouts ≤ 100 ms; requested 0.5 ms byte pacing. Frames are never resumed; accepted prefixes are kept; a lost receipt leaves delivery unknown. All byte values allowed. Bridge, checked-shell, loader and receiver-bootstrap traffic keep their own paths. |
| Headroom | Before consuming queued application requests or file/child credit, the host waits for 5.06 s + 50 ms headroom within the six-second lease, renewing if needed; control records and receipts for already received events use their own frame's budget or fault before writing. |

## Video and input

| Item | Contract |
| --- | --- |
| Images | One acknowledged base, one immutable in-flight update, one replaceable pending sample. Deltas are ordered offset/length/data; dense changes fall back to full. The reconstructed-grid CRC is validated before publication and ACK; the base advances only on exact ACK; wrong base, lost fragments or bad CRC keep the old grid stale and bounded resync requests a full baseline. Unchanged grids send nothing; the timestamp is the last real sample. Cadence target 200 ms (not a throughput guarantee): full update 2794 bytes ≈ 242.5 ms, one row 118 bytes ≈ 10.2 ms, one cell 39 bytes ≈ 3.4 ms at line rate. |
| Abandoned image | Expiry or RESYNC keeps the sequence and CRC of the most recently abandoned image; an exact late ACK for it is consumed without changing image, base, lease or deadline; other stale sequences or wrong hashes fault. |
| Lifetime | Sending ≤ 6 s from immutable creation (progress never extends); ACK waiting starts when the UART write accepts the last fragment's last byte and ends 8 s after creation (≥ 2 s after an in-time write). Send expiry faults/quarantines; ACK expiry may retire the image and request a baseline. Host assembly 8 s absolute; three consecutive host RESYNCs is the limit. A full image is 13 fragments. These are scheduling bounds; physical soak must establish the envelope. |
| Publication | Each complete CRC-valid grid publishes before its synchronous VIDEO_ACK; a failed or late ACK write publishes stale at once and faults, no retry. Active live mode shows `LIVE/OK` for health `busy` (display only). |
| Input | Records of 1..32 bytes; protocol allows 4 outstanding with exact sequence, the host sends one at a time. Guest ACK means written to the child PTY; short PTY writes keep exact progress; uncertain keys never replay. Worker queue 4096 and UI mailbox 4096 bytes reject overflow. Initial pacing 1000 encoded bytes/s (conservative, unmeasured; no 20 ms per-character delay). Every video fragment yields to control and input. Key ACK timeout 2 s after the complete paced write, no retry. |

In the app, disconnected, checked and faulted states show only actual sampled
cells labelled last/stale; connected quarantine shows QUARANTINED/PASSIVE with
UNKNOWN mode and stale VGA. F2 Connect requires an idle disconnected
controller with no unresolved owner; F3 Disconnect closes only an idle
non-live session (live uses Return/STOP); F4 Recover only listens (bounded) in
an idle healthy Linux or passive session, and with guest quarantine while
disconnected opens one passive-only connection without sending or listening;
F5 View resets the viewport only. Native close-unknown blocks reopen. Return
opens a confirmation (Escape or Cancel dismisses) before graceful STOP.
Passive reconnect detaches old live/file controls; faulted non-live sessions
may disconnect their known handle without clearing quarantine. Nothing connects
automatically.

## Entry, lease and return

Entry needs known checked Linux, a matching explicit owner rate, an immutable
approved ELF identity and confirmation, then strict shell checks with the
[identity write/reply bounds](#relay-identity-probe-timing). The sole READY is
owner-bound; the guest sends no video before the first LEASE. The host renews
every 1 s and its authority expires 6 s after each completed renewal send
(guest lease 8 s); the first deadline starts when the launch line's newline is
accepted, so typing time is not lease time. Late ACKs cannot revive authority.
Lease sends and accepted ACKs are logged with owner, sequence, send time and
deadline; a lease-expiry event carries the last read/write timing and byte
count. Pump RPC bounds: 1.0 s direct RX, 2.0 s native `R/256`, 0.5 s per
fallback TX segment, the direct whole-frame deadline (≤ 3.06 s), native `Y` ≤
5.06 s; each rechecked after return and clamped to the lease or STOP/END
deadline. The guest rechecks the lease after poll, record receipt and around
key writes. Native `R`/`D` phase markers share one 2.0 s deadline (physical Files reads
faulted with a generic deadline at the former 0.25 s bound, on `R/256` at
1.0 s after 8064 download bytes and on a late `D` at 1.0 s, none separating
driver latency from host scheduling; physical Copy/Finish acceptance remains
required). For
one native `R` the host keeps a bounded trace of pipe-write admission and each
`R`/`D`/header/body select and read, each stamp monotonic, thread CPU and
process CPU nanoseconds, with thread ID, deadline and counts (no payloads),
attached to any `live-read-fault`.

**Timing records** (one per validated occurrence, never per poll; copies of
accepted fields only; they never fault, renew or authorize anything):
`input-enqueued` (owner, counter, cumulative offset, bytes; under the mailbox
lock), `input-sent` (owner, reservation, seq, bytes, queue range, write
start/return), `input-acked` (after the INPUT_ACK validator), `file-request-sent`
(owner, job, request, operation, fragment sequence, offset, payload bytes,
write times), `file-event-received` (after channel validation: generation,
operation, outcome, state, bytes, count, offset), `file-receipt-sent` (every
receipted generation, write times). Offsets tile exactly so every UI byte maps
to one INPUT record. The offline
[timing report](../../../src/nand2linux/tools/n2l_timing_report.py) computes
host-side input latency (byte-weighted p95 from enqueue to INPUT_ACK receipt;
fixed-size-probe p95 over ≥ 20 single-byte probes) overall, under transfer
(enqueue-to-receipt overlapping any job's first-request-to-last-receipt
window) and outside; `under_transfer_minus_outside_p95_ms` is judged against
100 ms only with ≥ 20 probes and ≥ 64 bytes on both sides, else
`insufficient` (never against `overall`); per-job throughput (payload bytes
over first request to covering receipt) and duration. It rejects (with reason
and nonzero exit) missing, duplicated, unmatched or non-monotonic records,
unsent or unreceipted input without discard evidence
(`live-exit-unsent`/`child-exit-unsent`) or a fault, and jobs with UNKNOWN,
FAILED or CANCEL (a late UNKNOWN never counts); after a recorded fault the claim
is `partial` with `unsent_after_fault`/`unacked_after_fault`. Every record is
schema-checked; no corrupt log yields `ok` or an uncaught error. Latencies
include host IPC and adapter time.

**STOP** is the final host record; accepted unsent input is reported and
discarded. Child shell exit requests the same handshake. The guest kills and
reaps its owned child and foreground group, restores outer flags and termios,
sends END with cleanup status and returns to the original shell continuation.
With persistent local input, successful teardown and a complete END permit the
local RELEASE even if an earlier fault keeps END and status nonzero (this does
not clear host quarantine); incomplete END or failed teardown prohibits it. The
host requires cleanup 0, exact shell status/prompt and independent strict sync
before checked Linux; no END ACK follows STOP; trailing shell bytes stay in raw
logs. Lease or fault quarantine is persistent and not automatic restoration:
input stops, child cleanup is attempted, the outer raw PTY stays owned until an
owner-bound STOP; no callable fault recovery exists; the UI blocks
reconnect/sync and keeps owner, READY/STOP/write-state evidence. Native close,
relay death or unknown launch/write state prove nothing.

## Persistent guest quarantine

Native handle ownership and guest protocol state are distinct: native close
removes only its native guard. Before any live/workbench identity or takeover
command, receiver bootstrap byte, warm reset or window probe, the originating
Session exclusively creates and fsyncs an immutable guest record in the shared
ownership directory, named by the SHA-256 of the canonical port identity (COM
number normalized; POSIX paths resolved), binding port, attempt token,
operation, nonce, native identity/token when available, original prompt, guest
artifact, raw evidence paths and (live) protocol owner. Portless transports are
offline fixtures only.

Only the originating attempt writes while the record exists; create/fsync
failure prevents takeover; empty, corrupt, replaced or unresolved records fail
closed; cancel, exceptions, partial setup, short/late writes, host death and
native close leave it. No PID death, lease timeout, visible prompt, elapsed time
or reset clears it. Clearing needs matched live END plus original zero
status/prompt and livesync, or receiver RESTORED 0/DONE with full count/SHA and
original status/prompt; completion evidence is logged before removal and
directory fsync. Writable CLI/TUI connects reject quarantine before opening the
port and Session write entry points enforce it independently; CLI
`listen`/`status` and TUI `/connect-passive` may open (exclusive native rules
unchanged) for observation and close only. No generic force/clear command:
recovery is a separately authorized exact-owner operation with reviewed release
evidence. Ordinary shell input has no journal. Tests cover durable-before-write
ordering, restart after native close, fault/cancel/short-write retention,
exclusive creation, malformed records, passive-only behavior, native guard
preservation and exact completion predicates, all with private output roots.

## Relay from the app

[Start screen](APP.md#start-screen) builds the relay from checked-in sources
with the default SDK (argv and `--strip-debug` of the qualified
`slot108hostfsrelaycompile02` build; bit-identical, sha256 `e06804f0…`). The
image ships the same relay: the `n2l-relay` Buildroot package builds the staged
sources with the identical argv ([Linux software](../n2l-linux/SPEC.md)) and
`/etc/inittab` copies `/usr/bin/n2l-relay` to `/tmp/n2lwb06/relay` at boot.
Physical acceptance copies a validated executable into the Inbox with a
complete SHA/size receipt before any reviewed keyboard Run.

## Opt-in relay diagnostics

A workbench relay launched with `N2L_RELAY_DIAG=1` keeps the last 64 metadata
records in memory, frozen at the first fault (no payload, no diagnostic UART
output). After teardown, END and local input release have been attempted, it
exclusively creates `/tmp/n2l-relay-<ownerhex>.diag` (mode 0600, never
replacing files or symlinks) with one write of ≤ 4096 bytes; failures never
change the relay result or authorize recovery, and a missing diagnostic is not
cleanup evidence. Diagnostic mode adds timestamp overhead that may affect
timing faults; normal mode samples nothing. Host tests use `N2L_TEST_DIAG_DIR`.
Format: `N2L-RELAY-DIAG/1`, then decimal result, first fault site (line in
`relay.c`, or 10000 plus line in `workbench_bridge.h`, bound to the build
record's source hashes; 0 means no live-loop fault), STOP-observed flag,
received bytes and valid packets; then rows of six hex integers: monotonic ms,
stage, four fields.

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

## Live tests

[Throughput model tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_throughput.py)
replay the measured 2.8 ms per paced byte, one guest credit and the 50 ms UI
tick on a fake clock: deployed one-credit negotiation and executable-size
upload, isolated two/three-credit paths, exact receipts, late/short writes, no
replay, negotiation accept/reject/fallback, credit exhaustion and refill, the
declared-slot bound, reordered/duplicate/gapped events, partial writes,
disconnect and cancel mid-burst, UNKNOWN never relabelled, control preemption,
STAT-sized burst download with digest verification, honest progress. In the
model an 8 KiB upload runs about 130 B/s at window 1, 169 at 2, 191 at 3 or 4
(about 1.2x for 85-byte fragments), against the live one-credit 103 B/s; model
facts only. Pure framing tests cover exact legacy bytes, explicit round trips,
unsupported revisions and mixed streams; fragmentation tests cover 85-byte
payloads and tails, path/retarget/descriptor offsets, exact 128/124-byte
fragments and pre-wire rejection of a 171-byte FILE frame. The guest adapter
([wire_adapter.c](../../../src/nand2linux/sw/workbench/wire_adapter.c),
[workbench_bridge.h](../../../src/nand2linux/sw/live/workbench_bridge.h)) is
uncompiled and unqualified until the authorized guest build and capacity
campaign. Fake framing, delta, input, Pump deadline/STOP, native bulk adapter
and compiled host PTY/ASan tests cover source behavior.

## Acceptance evidence

Physical smoke established sampled command output, normal STOP/END, checked
sync and native close; owner use showed interactive shells and apps in actual
cells (2.818 s smoke figure: whole-command enqueue to validated grid, not
per-key latency). These are bounded observations, not latency, paste or
long-session guarantees. Long-session robustness is unresolved: one owner
session failed after 829.299 s with `video resync budget exhausted` (230
images, then three RESYNCs on the fourth timeout under the former fixed 2 s
image deadlines, fragments and lease ACKs still flowing; cause unknown); its
exact-owner STOP recovery is not a reusable command or a PASS. Reusable loader
integration and live failure recovery are not established.
