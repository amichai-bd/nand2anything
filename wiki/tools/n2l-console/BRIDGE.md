# Console hardware bridge

Hardware-bridge VGA mirror, JTAG keyboard and temporary Files mode of the
[console app](APP.md); the [hostbridge HAS](../../src/nand2linux/hostbridge/HAS.md)
owns the wire.

## Bridge mode

On a synced Linux prompt the first Start screen sends one `/bridge-probe`: a `PING` without a
claim via `Session.bridge_probe` (16 bytes; a bitstream without the bridge
shows them to the shell as noise). An unanswered probe sets
`Controller.prompt_noise`; Start screen then runs `/key 03`, `/listen 0.5` and
`/sync` (clearing the flag) before its presence command, stopping if that
sync faults (else the presence command's 80-column echo check would fault on
the noise). An answered probe sets `Controller.bridge_present` and Start
screen issues `/bridge`: `Session.bridge` (`n2l_bridge_session.run`) claims the
ownership token and mirrors VGA text memory.

| Capability | Frame read |
| --- | --- |
| PING bit 19 | Bounded `FRAME` stream contract. |
| bit 18 | Version-2 `READ_BURST`: nine 64-word bursts and one 24-word burst per 2400-cell frame (10 requests). |
| neither | Version 1: 37 bursts of 16 words and one of 8 (38 requests). |

Each reply must match sequence, address, byte enable and count with OK status
and valid header/payload CRCs; only a complete 2400-byte grid is published as
the same `live-grid` the relay uses. UART still carries escaped console text
and lease/release packets. The stream client holds at most one frame, reads ≤
4096 bytes at a time, limits decoded payload to 64 words, and validates all ten
ordered chunks and the matching `DONE` (sequence, identity, address, byte
enable, count, status, CRC) before publication; only frame cancellation uses an
auxiliary UART request.

**Readout loss is not a fault** (owner decision). While a `FRAME` is
outstanding, and only then, a chunk payload CRC failure or any header CRC
failure is framing loss: a resync is recorded and captured bytes are rescanned
and discarded (never as console text) up to the next CRC-valid header, at most
`HUNT_LIMIT` (16384) bytes; a skipped chunk address or a `DONE` with chunks
missing is also loss. After 0.1 s without progress a partial block is abandoned
and a `FRAME_CANCEL` probe of the same identity sent; `OK` then
`FRAME_CANCELLED` (active) or `MALFORMED` while owned (idle) proves the
terminal; at most three probes, each answered within 0.1 s (a late reply is
ignored during the next frame). The frame is not published; the session logs
`bridge-frame-dropped` (reason, discarded bytes, probes, running and
consecutive counts), publishes `frame-dropped`, keeps the last good frame live,
appends `N dropped` to the VGA status and records `frames_dropped` in
`bridge-exit`. Twenty consecutive drops, an exhausted probe or hunt bound, or
the 1 s frame deadline fault. Still fail-closed: CRC-valid protocol violations
(identity, sequence, byte enable, misaligned or duplicate chunk, count,
premature `DONE`, `BUSY`/memory terminals), the Stop cancel reply,
claim/refresh/release PINGs, Files window bursts, the mailbox and the JTAG
`INPUT`/ACK path. A header lost exactly on its boundary may leave payload
indistinguishable from console text until resync. Drops leave mode `bridge`
and input active.

**Stop** waits for any outstanding auxiliary response, sends one matching
cancel and drains its reply and the frame terminal before release, within the
deadline. A late cancel `MALFORMED` is benign only with a complete validated
matching `DONE` or after readout loss of the same frame; expired or unowned
`BUSY` never is. Release proof needs the current frame terminal, every
outstanding auxiliary request completed and the explicit release ACK; `DONE`
alone never suffices while a cancel ACK is missing or invalid. Valid
BUSY/memory error terminals permit checked cleanup without publishing. An
earlier frame's terminal cannot authorize handoff after a later bad frame.
Unproven termination quarantines and blocks automatic Files handoff.

**Keyboard** uses an independent persistent JTAG worker; no bridge path sends
the unsupported UART `APPLICATION_INPUT` opcode; the physical PS/2 keyboard is
unchanged; nothing else is a keyboard fallback. The worker translates the
bounded 4096-byte host queue into Set-2 make/break, at most 256 source bytes
per batch, reporting unsupported bytes. Wire contract:
[input HAS](../../src/nand2linux/input/HAS.md) (manual instance 0, IR width 2,
IR1 submit, IR2 nonmutating status). It attaches to clean nonbusy status,
checks each submit's baseline, validates sequence, exact accepted prefix and
cumulative total, and resubmits only a known refused suffix within the same 3 s
batch deadline; an unknown write, scan error, reset or discontinuity poisons
input (no replay, FIFO clear, reset or key-release writes). The VGA worker is
independent of JTAG startup, scans and faults.

| JTAG setting (flag with dashes) | Contract |
| --- | --- |
| `jtag_cable`, `jtag_device` | Exact names, default blank (input visibly unavailable; VGA, Files, terminal, loading usable). |
| `jtag_instance` | 0. |
| `jtag_tck_hz` | ≤ 10 MHz. |
| `jtag_clock_mode` | Default `fixed-original-6mhz` (6000000 Hz; only an exact original `USB-Blaster [...]` name; no clock query or change, by the documented family contract). `adjustable` needs a positive `jtag_cable_index` verified against the name, then sets and reads back `JtagClock` before locking. Mismatch fails closed. |
| `quartus_bin`, `windows_python`, `wsl_distro` | Shared with the settings form. |

Construction, loading and validation never enumerate or open hardware. One
Quartus process and device lock live per bridge keyboard session; Windows
Quartus runs under a native Windows Python worker (WSL Python never launches
it). The native child is created suspended, assigned a non-breakaway kernel
job, then resumed, so containment precedes any child code; cleanup uses
bounded native termination. Tcl replies use flushed **stderr** (Quartus
buffers stdout). Startup 10 s native (12 s via the WSL proxy); scans 2 s. A
close acknowledgement requires unlock, device close and child exit; EOF, a
failed close or forced termination proves nothing. Takeover or leaving keyboard
mode invalidates pending input: queued and held escape bytes are discarded
with source offsets (cumulative across discards); held state never crosses
ownership generations; in-flight accepted bytes keep receipts; a partially
delivered Set-2 stream is uncertain (keys may stay pressed), disables input
and is never completed over UART. Return stops and joins the worker before
handing back the bridge; failures need explicit reconnect.

**Timing events** (no frame or keyboard content): `bridge-frame` (frame
number, byte/request counts, burst size or stream identity, monotonic request
start, final read completion, publication time, request-to-receipt and
request-to-publication ms; streams add `first_received_at` and `received_at`);
`bridge-frame-ui-delivery` when the Controller applies its latest pending grid
(only the latest is kept); `bridge-frame-widget-updated` and
`bridge-frame-ui-refresh` in the app; `input-enqueued` (time, offset, length);
`bridge-input-ack` per translated batch range with `batch_complete`. These are
host boundaries, not pixels, remote latency or game response.

**Run entry from unknown mode.** A confirmed Build Run can enter the bridge
from mode `unknown` when the same Session holds the exact successful approved
input operation (full delivery, payload SHA-256) plus an earlier successful
unowned PING, or a fully verified mailbox Files interval (version claim, CLOSE,
unowned release, guest-guard completion; Files publishes presence only then
and creates no Run receipt), all on the same transport, native owner,
port/baud, prompt, nonce and protocol identity. `/key` and `/input` never
create it. `console.screen` and `console.command.bridge` share this rule; no
probe, relay launch, restart, replay or sync is attempted to make a foreground
eligible. Source digest, copy identity and control generation are rechecked at
confirmation; after delivery the immutable invocation receipt survives source
edits, selection changes and CLI↔TUI handoff, but a changed
Session/transport/owner/protocol or any other nonpassive operation invalidates
it (passive listen does not). Loader, go, monitor and warm reset clear bridge
presence under the operation lock. Programming requires disconnect, which
clears Controller bridge state; after any external reset or reprogram,
reconnect and verify the bridge before a new Run (no hardware identity
discovery is claimed). Takeover never cancels a running bridge or strands a
delivered Run.

Bridge admission is checked under the operation lock before any wire work: a
prewire refusal sends nothing, leaves health unchanged and reports a failed
operation without fault, quarantine or `live_blocked`. After the claim/write
path begins, short/late writes, refused or lost claims, ambiguous replies and
release failures keep the fault and ownership guards. RELEASE proves ownership
release, not program exit: a bridge entered for a foreground Run, or one that
sent scancodes, returns mode `unknown` with `bridge_released: true`,
`shell_mode: unknown`, `program_exit: not observed` and no automatic `/sync`;
a bridge from checked Linux with no scancodes keeps Linux and the checked
Return sync.

**Writes.** Bridge packets use `WindowsSerial.write_bridge`: exactly one
16-byte candidate through native `L`, one driver write, never the paced `X`
(its sleeps can exceed the UART mux's 64-character inter-byte timeout, about
5.56 ms at 115200, leaking bytes to the shell); short or late completion is a
wire fault even with a full count. Mailbox packets use native `P`.
`bridge-write-attempt` records intent before submission (raw TX still means
acknowledged write); `P` records `bridge-sequence-attempt` (first sequence,
item count, request bytes, headers) and `bridge-sequence` (count, code, RX
bytes, ms). `bridge-primary-failure` keeps the initial exception,
`bridge-release-failure` cleanup failure; a closed or wire-faulted adapter gets
no release attempt; `bridge-exit` records both errors, token and release
fields. A lease timeout does not reset Linux; recovery needs proven native
release and checked shell recovery, never blind retries, guard deletion or
relabeling. Reads separate the 1 s protocol deadline from native completion:
every admitted read gets at least 0.5 s native allowance; late bytes are kept
but a reply after the protocol deadline is not accepted; missing replies keep
the bounded idempotent retry; input and release are never replayed.

**Transport parity.** The direct `open_port` (native Linux `/dev/tty*`)
exposes the `WindowsSerial` method set (`write_bridge`, `bridge_sequence`,
`write_loader`, `duplex_uart`, `write_binary`, `write_echo_credit`,
`exchange_echo_credit`, `write_console`, `backend_summary`, DMA operations)
with each native opcode's bounds in process (`L`/`B` one write ≤ 500 ms; `P`
and `Q` ≤ 1.5 s; `X`/`E`/`F` paced 0.5 ms ≤ 500 ms; `Y` the console-frame wire
time with the A5 gap); `bridge_sequence` runs the very `P` code the adapter
embeds. Each operation keeps the caller's absolute deadline (end =
min(deadline, now + cap); an expired end transmits nothing); writes are
nonblocking against that end, never reconfigure the port or `tcdrain`. A short
or late write or driver exception on the wire latches `wire_fault`, after which
every operation (reads and DMA included) refuses until reopen.

## Temporary Files mode

`Start Files (pause bridge)` (separate from F6) accepts a healthy checked
Linux prompt, or an active bridge keeping idle-shell provenance with no queued
keys, on the same writable Session. From the bridge it stops new input,
requests graceful release and waits for the worker; release must be OK for the
current token with ownership bits clear, else the session is quarantined with
no shell command. Queued keys and partial escapes are discarded with evidence.
Only a fresh successful release keeping Linux mode permits checked sync. Then
the legacy relay backend does its pinned build/presence/identity check and
activation confirmation, or the mailbox backend claims the bridge for the
daemon [HELLO/OPEN/READY handshake](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service)
(no upload or shell replacement); neither opens another UART owner. Controls
are fresh per interval; only matched READY enables live FPGA Files. Mailbox
ACK is never a publication result. The relay child starts IDLE; nothing implies
Run; a reserved child keeps its keyboard routing. Bridge polling and keyboard
injection stay paused with VGA marked paused/stale.

`Finish Files / resume bridge` refuses while a request is pending. Relay: STOP,
then matching END, original-shell status/prompt, checked sync, completed worker
and healthy Session before a new claim. Mailbox: matching successful CLOSE
proving worker/child cleanup, then checked bridge release; BUSY needs bounded
owner-bound CLOSE polling; UNKNOWN keeps the durable guard. Failure stays
quarantined. Files started at a prompt returns to the prompt; cancelling
activation keeps the shell; Start screen resumes mirroring. Every transition,
build result and confirmation binds to its Session and workflow; reconnection
invalidates old screen/send/Files state and confirmations; late builds cannot
populate a new workflow.

## Bridge tests

| Test | Coverage |
| --- | --- |
| `test_n2l_bridge_session` | Exact frame bytes and 10/38 request counts, capability fallback, bad sequence/address/count/byte enable/status/CRC, keyboard no-replay, release; lost/wrong-token/still-owned/disconnected release, quarantine, discarded keys; modeled native-RPC/protocol deadlines, jitter, protocol-late rejection with retention, primary-error preservation, no cleanup write on a closed adapter. |
| `test_n2l_bridge_stream` | Fragmented/coalesced streams, auxiliary replies, sequence wrap, cancel/DONE races, terminal-proof reset, complete-frame discard. |
| `test_n2l_bridge_readout_loss` | Payload bit flip, dropped bytes and runs (the owner sessions' 357-byte and 118/258-byte runs), duplicated byte, garbage, lost header, chunk, `DONE` or reply: one drop then exact frames, probe retry, late replies, probe/hunt/consecutive bounds, JTAG keys exactly once in order during drops; `StrictAfterLossTests`: Stop cancel, error terminals after a loss, `BUSY` probe reply, duplicate or backward chunks, unsolicited `FRAME_CANCELLED`, a late probe reply of another identity, release and Files bursts fail closed. A host-clock pause during a partial frame must not create a drop (charging it to UART time is the negative control). |
| `test_n2l_console_tui` | `/bridge` through the real Controller and Session over the lossy link: drops never latch `live_blocked` and a later `/sync` succeeds; a CRC-valid wrong identity still latches. |
| `test_n2l_jtag_keyboard` | Settings round trip, bounded backpressure, open/close failure, unknown delivery without replay, ownership and held-escape cancellation, source offsets, frame progress during a stalled scan. Wire protocol, status wrap, prefix refusal and Tcl stderr protocol: `tools/jtag/tests/test_n2a_jtag_keyboard.py`; native cleanup has a hardware-free Windows fixture. |
| `test_n2l_run_bridge`, `_ui` | Prewire refusal versus claim/write/release uncertainty, exact delivery, changing frames, key injection without replay, stale Session/owner/protocol, raw input and unsupported probe rejection; mounted TUI and CLI Run→VGA→Return, observation after source edits, CLI→TUI handoff; Return writes no shell bytes for an unknown foreground. |
| `test_n2l_console_app` pilots | Release → sync → READY → file operations → proven handback, no implicit Run, child keyboard routing, refusal with an in-flight file, stale results and reconnects during pause/sync/build/confirmation/return, late builder and expired confirmation isolation. |
| Native adapter | One bulk write per bridge packet, relay writes paced, short/late failure. |

Synchronous UART fixtures advance a modeled clock only by 8N1 RX byte time
and idle polls (model writes complete immediately; production deadlines
unchanged; late frames and cancel replies still fault); Stop-ACK fault tests
allow baud-derived frame and ACK time plus bounded polls then require the
missing-ACK fault. The real JTAG worker and the real-clock PTY drain deadline
(`test_n2l_console.test_drain_is_bounded_by_the_deadline_and_succeeds_on_a_late_drain`)
keep real clocks. Controller and mounted TUI tests cover latest-frame delivery
and distinct model/widget/refresh events. The final-image physical Files
campaign separately verifies readonly mounts, publication, identical downloads,
no-replace refusal and restored VGA/keyboard.
