# Console loader and reset

Loader, boot DMA and warm-reset contracts of the [console](SPEC.md).

<!-- wiki-budget: warm reset, N2L1, N2DMA and loader operations form one admission and uncertainty chain with shared native opcodes and tests -->

## Once-only warm-reset consumer

`Session.warm_reset` and TUI `/warm-reset DEPLOYMENT_JSON APPROVED_SHA256
HELPER_ELF`, then the displayed `/confirm DIGEST`. The source ships **no
reset-capable loaded profile**; `reboot`, connect and Linux commands are
unchanged; nothing here uploads a helper, resets a device or qualifies
hardware.

**Deployment attestation** `n2l.warm-reset-deployment.v1` has exactly: port,
native_identity, native_token, source_head (40-character commit),
sof_sha256, rom_bin_sha256, kernel_sha256, deployment_evidence_sha256,
helper_sha256, helper_source_sha256 (full lowercase SHA-256), capability
`0x57520100`, baud, guest `/tmp/n2lr`. `native_identity` is the exact Windows
adapter OPEN identity `PID:creation-time-hex:token` (positive decimal PID,
lowercase hex creation time, the same 32-hex-digit native_token).

| Version | Rates and protocol |
| --- | --- |
| v1 | 115200. |
| v2 | Adds `rom_baud` equal to `baud`; 115200 or 500000. |
| v3 (legacy) | `rom_baud=500000`, `baud=2000000`: earlier 500 kbaud-control DMA fits only; an explicit transition to that controller's rate, refused for the selected SOF. |
| v4 | `rom_baud=2000000`, `boot_protocol="N2DMA-v1"`, `baud=2000000`; must name the SOF selected by `cfg/console_dma.json`; the host rate never changes. |

Other mixed-rate tuples, objects, malformed identities and embedded-token
mismatches are refused before dispatch; no rate is guessed. Tests use the
production OPEN parser with fake process/packet boundaries and reject a changed
PID or creation time before any shell command. The approved file hash and plan
confirmation bind the whole reviewed record (never inferred from CAPABILITY or
candidate files); device deployment and helper compile qualification precede
approval. Old console-loader hardware is refused. Helper bytes and source hash
are rechecked at execution; ELF magic/hash admission is not ABI qualification.

**Admission:** verified outer Linux shell; Session and transport at the
attested Linux baud; exact native owner identity, token and port; no pending
input or unresolved guest guard. A framed relay must already have completed
STOP/END, original shell status/prompt and livesync; reset never performs
hidden cleanup or injects into a live child. Exclusive Session ownership covers
all phases. The cooperative shell, exclusive input owner, pinned helper and
truthful deployment are explicit assumptions (N2L1 is not cryptographic image
authentication).

**Sequence** (45 s aggregate cap):

1. Nonce/echo/status/prompt sync (5 s); guest helper SHA identity (10 s);
   helper `--check` (5 s) printing exactly `N2L_RESET_READY 57520100
   00000040`; empty pending input and 100 ms recorded quiescence (any byte is
   retained and refuses dispatch).
2. The fsynced, exclusive, port-scoped [guest quarantine](LIVE.md#persistent-guest-quarantine)
   is created as UNKNOWN **before the first reset-command byte**, binding
   deployment, native owner, operation identity, raw evidence paths and (v3,
   v4) the exact request and nonce. Persistence failure prevents dispatch; any
   possible delivery leaves uncertainty across Session, restart and close. No
   write or reset is ever replayed.
3. Request: v1/v2 `/tmp/n2lr --request\n`; v3/v4 `/tmp/n2lr --request-ack
   NONCE\n` with a fresh 128-bit nonce (32 lowercase hex). Both use 20 ms
   character pacing plus margin and a 2 s absolute dispatch deadline.
4. The helper rechecks capability and STATUS `0x40`, emits
   `N2L_RESET_ARMING 57520100 00000040` (v3/v4 append ` NONCE`), drains the
   guest tty, then waits 10 ms more (the 8250 drain can exclude the 1024-byte
   mux queue, 16-byte PHY FIFO and one shifter character: 1041 characters,
   ≤ 5.205 ms at 2 Mbaud). A failed marker, drain or wait prevents the store.
   v3/v4 first disable echo and clear stale input, then wait ≤ 10 s for
   exactly `N2L_RESET_COMMIT NONCE\n`; timeout, mismatch or tty failure exits
   without a store. The store is one aligned fullword key store to
   `0x20000108`, fenced, after restoring tty settings. No generic
   address/value, retry, register poll or FENCE.I.
5. Host, v3/v4: after the request, confirm native TX queue and shifter drained,
   then require the exact echo followed by the complete marker at 2 Mbaud
   within the 10 s ROM deadline (echo alone is not permission); extra or
   prequeued bytes fault. Send the one commit line, drain TX (v3 then switches
   to 500000; v4 keeps 2000000), wait 250 ms (tail wait, scheduling, rearm),
   send exactly one `I` and require a fresh `N2DMA\x01\x02\n` within the same
   deadline. No banner, no `P`.
6. Host, v1/v2: baud never changes; within one 10 s ROM deadline retain all RX,
   require the complete fresh `\r\nn2l-boot N2L1\r\n` banner, no residual
   input, another quiet boundary, then exactly one `P` answered by exactly
   `06 N2L1`.

The marker proves only that the helper reached its checked request path; the
host never relies on output after commit. `--probe-arming` runs check, marker,
drain and tail wait without a store: never a substitute for the request or
fresh ROM identity, never clearing a failed request's quarantine. Old buffers,
prequeued, partial, wrong or late frames and silence are not proof. A missing or wrong identifier
leaves state uncertain and never resends `I` or the request. Success completes
the quarantine and sets mode loader; any failure stays faulted/UNKNOWN with no
second store, retry, baud guess, reopen or Linux reload; recovery is a separate
firstmate action.

The [helper](../../../src/nand2linux/sw/warm_reset/request.c) is a separately
qualified, uploaded artifact outside the console Buildroot package. Host C and
fake tests cover the store logic and host uncertainty; RV32 code generation,
`/dev/mem` permissions and physical warm reset remain separate obligations.

## Matched N2L1 pure backend

[Wire contract](../../../src/nand2linux/cfg/console_uart.json),
[pure codec](../../../src/nand2linux/tools/n2l1.py) and
[fake tests](../../../src/nand2linux/tools/tests/test_n2l1.py) (profiles from
`tests/loader_profile_fixture.py`) own the reusable N2L1 contract, the only
UART loader backend; the boot-only [N2DMA transfer](#boot-dma-transfer) is
separate. The codec never opens a port.

### Explicit accepted-replay binding

There is no default or global loader profile and no fallback. `load`, `go` and
`monitor` take the externally reviewed profile path and its exact SHA-256
(never discovered or inferred from a build); without them the command refuses,
naming them. The profile is read once, validated, recursively frozen, kept in
Prepared, and its digest is covered by plan confirmation.

`n2l.console-loader.v2` is the only schema. Its layout is the canonical pinned
map at its current digest; its UART, deadline/chunk limits and codec prototype
digest must equal `src/nand2linux/cfg/console_uart.json`. Roles are exactly
one of the two [loader payload sets](../n2l-linux/SPEC.md#loader-payload-sets):
the Linux tuple or the single `monitor` role. Every payload hash is an actual
approved SHA-256 (missing or pending kernel, DTB or rootfs refuses). Rootfs is
provenance-only for the embedded initramfs, not a segment.

`hardware.binding_form` is the retained-replay form below or
`console-synth-v1`, binding a bitstream from the console's own Synthesize
(its `binding` names the run's `result.json` and `stage`). The
[Linux tools SPEC](../n2l-linux/SPEC.md#loader-binding-forms) owns both forms,
the console form's admission list, the layout re-pin rule and the
`n2l_console_binding.py` builder.

**Retained replay.** `binding` has exactly five confined relative paths:
`project` (compiled tree), `snapshot`, `record` (original native run),
`replay`, `fit`. Hardware carries the retained build digests, `replay_sha256`
and `fit_sha256`; profile hashes bind all three records. Original compile and
timing-audit steps need successful exits within their recorded bounds and
empty native leftovers: start, end and timeout finite non-boolean numbers,
positive timeout and duration, duration strictly below timeout, exit integer
zero. Replay provenance binds the original record/error hash, source head and
status with `native_rerun=false`; only the original `quartus_version` decoding
field and the added replay provenance may differ. The fit verdict is PASS with
empty failures and blocked lists; the original record keeps status FAIL and
its nonempty error: explicit reviewed adjudication, not a waiver.

Source/snapshot, the sole exact QSF mutation, selected MIF, ROM geometry,
binary/hex/MIF equality and SOF checks run against the compiled tree; the
qualified protocol head/path/hash must match the immutable boot manifest and
name the canonical boot-loader firmware source. Paths keep
traversal/symlink/hash/size rejection.
[`test_loader_replay_binding.py`](../../../src/nand2linux/tools/tests/test_loader_replay_binding.py)
covers cross-pairs, changed execution facts, failed/late/uncleared steps,
failed or blocked fit, protocol mismatch, missing payload identity,
paths/symlinks, stale confirmation and the fake-transport load path without G.
The repository ships no activated profile.

### Profile, binding and codec

| Item | Contract |
| --- | --- |
| Geometry | Region starts, sizes and exclusions come only from `n2l_boot.pinned_layout`; the profile pins the map digest, so a map change is a new qualification. |
| Clock | The UART reference clock agrees between the pinned map, canonical `cfg/platform.json` (the profile's clock-source path; `cfg/software.json` holds recipe pins only) and the current DTS. Fast divisor = reference_clock/(16*fast_baud), exact integer/u16. |
| Provenance | Pins protocol source, ROM binary/hex/MIF, snapshot, compile record, compiled QSF and SOF. `current_protocol` binds the canonical ROM source path and hash, which must initialize the control baud; `qualified_protocol` names the same path and hash, with head equal to `hardware.source_head`. Nothing is read from git history: stale sources are re-qualified, not admitted. |
| `verify_binding(ROOT)` | Explicit root; reads retained `project/inputs.json` and `acceptance-run-record.json`, verifies pinned hashes, input closure (with the exact recorded compiled-QSF exception as exact bytes), selected ROM MIF, MIF-hex-binary identity, compiled SOF/report binding; authenticates the boot manifest (N2L1 protocol, exact input path/hash, current DTS as input, loaded DTB equal to the one built with that ROM). No discovery, native invocation or mutation; returns provenance only. |
| `prepare_hardware_image(paths, binding_root)` | Exactly the profile's payload keys; bounded immutable bytes checked against profile hashes before segments. Raw boot artifacts are not Linux ELFs; unrecognized bytes rejected. `prepare_image` validates caller-hashed synthetic bytes for fake tests only. |
| Codec | P/B/W/Z/R/G framing, little-endian fields, CRC32, full padded-byte R verification. `N2L1(..., profile=)` and `prepare_image(..., profile=)` are required. The bounded transport owns neither port nor lock: the caller serializes under Session, jointly poisons uncertainty, keeps raw I/O and bounds native calls. Partial logical progress is allowed for bounded views; a short driver write faults at the byte adapter without retry; an empty read is not progress; exceptions, clock regression or deadlines poison the codec. |
| `identify(current_baud)` | Only profile control/fast baud after external admission; P at fast baud supports reconnect. P verifies identity and never discovers mode in unknown/Linux. |
| `verify_existing` | Full R comparison before entry when continuity was lost. |
| `load_verified` | W/Z then R for every chunk. |
| `go` | Requires fully verified bytes; sends G exactly once, `G <entry> <dtb>` from the profile reservations (`dtb` 0 for the monitor set); reports **boot-pending** after ACK, never Linux-ready; consumes nothing after the ACK. |

Readback means CPU/cache-visible, not isolated SDRAM persistence or
coherence. These identities are not equivalent firmware: current observed-OE
terminal parking does not imply it was loaded into older qualified hardware.
JSON holds no approval, device identity or physical eligibility.

## Boot DMA transfer

`n2l_console_dma.py` is the boot-only same-owner N2DMA transport. Its
`DmaPort` uses the Session clock, guard, raw logs, pending RX and native port
owner, never a second handle. Both port owners provide `write_dma`,
`drain_dma`, `read_binary`, `set_baud`: the WSL `WindowsSerial` adapter and
the direct `open_port` (Linux `/dev/tty*`, whose drain polls the driver queue
to its deadline, never an unbounded `tcdrain`). A short or late write or drain
is a wire fault, never retried. It does not import the N2L1 profile (an
earlier map edition).

| Item | Contract |
| --- | --- |
| Profile | `src/nand2linux/cfg/console_dma.json`. A `/dma-load` plan checks all three image lengths and SHA-256, displays the profile ID, SHA-256 and pinned SOF SHA-256, and rechecks before the first device operation; an altered profile or image refuses. `LOADER_READY` remains an external claim about the programmed board. |
| Command | `/dma-load FW SHA KERNEL SHA DTB SHA LOADER_READY [READBACK]` then `/confirm DIGEST`: one transaction with identification and acknowledged handoff at exact 2 Mbaud (set before `I`), stored-SDRAM digest, optional exact readback and one CPU release. Result `boot-pending`. |
| Handoff guard | `HANDOFF_GUARD_SECONDS` (20 ms) after the hello and after `b`, polling the owned port so stray bytes reach the raw log before the transaction fails. |
| Native `D` | One 1..8192-byte contiguous piece; returns completed count and an uncertainty flag. |
| Native `T` | Waits for the driver TX queue to empty plus a 1 ms shifter guard. A partial, late or unconfirmed write/drain closes the transaction; no frame or boot token is replayed. The native rate selector admits 2,000,000; N2L1 keeps its qualified rates. |

**Boot drain.** After CPU release the operation reads passively and sends
nothing (the native RX queue is bounded: COM requests 64 KiB and reports the
effective size; 4096 bytes if a driver keeps pyserial's default).
Every byte goes to the raw RX log and a Session boot transcript. The drain ends
at a line-start configured prompt followed by 2 s without output (any later
byte restarts the 2 s), or at 120 s; `boot_bytes`, `boot_prompt` and a
`dma-boot-drain` event record it. No prompt by the deadline keeps
`boot-pending`, healthy, transcript kept (no fault, probe or Linux claim). A
transcript over 1 MiB, a transport error or a cancel faults. Until the job
returns, Sync and every wire operation are refused as busy, never queued.
`listen` bytes in `boot-pending` go to the raw log only. The
[VGA readout recorder](../n2l-capture/SPEC.md#live-readout-recording) alone
calls `dma_load(..., observe_boot=False)`: it returns at release with
`boot_bytes` 0, `boot_prompt` null, no drain event, empty transcript, and
appends the boot log itself.

**Sync from `boot-pending`** resumes the transcript: within a new 120 s window
it needs the line-start prompt (kept or arriving) then 2 s of quiet before
sending its checked command. Missing prompt, excess output or a failed command
faults without claiming Linux; success clears the transcript. Loader mode
refuses Sync.

**Result metrics:** source payload bytes, UART byte totals, payload-write
elapsed time and useful bytes/s, verification time, hardware scan cycles at
the 12.5 MHz clock, cumulative write and scan SDRAM wait cycles (the `v`
reply; 32-bit, may wrap), full elapsed time. Credit stalls, timed with the
transport clock in the result and `dma-boot-pending` event:
`zero_credit_seconds` sums intervals from a write leaving no free credit until
reply handling (`a`, or `Q/q` recovery) returns one; a credit wait is such an
interval while another `W` is ready; `credit_wait_count`,
`credit_wait_seconds`, `credit_wait_max_seconds`, `credit_wait_fraction` =
`credit_wait_seconds / payload_write_seconds`, with `credit_wait_max_seconds
<= credit_wait_seconds <= zero_credit_seconds <= payload_write_seconds`.
Timing adds clock reads only.

**Probes.** `/dma-probe BAD_CRC_RETRY|WRONG_DIGEST FW SHA KERNEL SHA DTB SHA
LOADER_READY [READBACK]`, separately confirmed, with separately named
diagnostic images; never a production load. `BAD_CRC_RETRY` sends one bad
CRC32 write, requires an uncommitted `a` and `Q/q` cursor zero, resends the
chunk and completes verification and boot. `WRONG_DIGEST` changes one manifest
digest with a valid CRC, loads the real bytes, requires a stored-SDRAM
mismatch with the real digests, sends a boot request and requires no reply
(never the commit token), leaving the session reset-required.

Fake tests: adapter framing, CRC, immutable images, guard, NAK, partial,
deadline, clock and lost-G cases, profile/linkage failures, map-derived entry,
fast admission, full existing-image verification, boot-pending tail retention.
The drain test drops RX beyond 4,410 unread bytes with a boot log over 6 KB and
syncs 45 s after release, requiring zero loss, a successful Sync and a raw log
with the clocksource line and prompt; others cover a missing prompt (nothing
sent, transcript kept, later prompt accepted), a post-prompt byte restarting
quiet, and the transcript cap.

## Explicit Session loader operations

The [Session adapter](../../../src/nand2linux/tools/n2l_console_loader.py)
reuses the codec under the Session lock, native owner and raw streams. CLI
`load`/`go` and TUI `/load`/`/go` take exactly:

```text
V2_PROFILE APPROVED_SHA256 BINDING_ROOT FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY     # Linux payload set
V2_PROFILE APPROVED_SHA256 BINDING_ROOT MONITOR BAUD LOADER_READY                       # monitor payload set
```

The profile's roles select the shape; `monitor` (TUI `/monitor`, monitor-set
arguments) is admitted only for a monitor profile and does load, entry and
report in one transaction. Paths are local provenance. `LOADER_READY` asserts
externally established **current** loader-ready state; a port open, receipt,
silence, prompt or failed operation never establishes it, and Linux never
receives a loader command. BAUD is the admitted rate; the wire contract is
single-rate (control, transfer and console all 500000; a profile declaring
distinct rates is refused), so the host never sends `B` and never changes baud
after selection.

CLI `--plan` validates the binding and pinned image bytes without a device;
execution repeats it and needs `--confirm DIGEST`; the TUI shows the plan and
`/confirm DIGEST` runs that immutable snapshot. Plans bind operation, profile,
image hashes and addresses, baud, initial prompt and bounds; load and entry
have distinct confirmations.

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan load PROFILE APPROVED_SHA256 BINDING FW KERNEL DTB ROOTFS 500000 LOADER_READY
# With external loader-ready authorization: add --port PORT --output workdir/FRESH
# --windows-python NATIVE_PYTHON --confirm DIGEST; then plan/confirm go separately.
```

| Plan `action` | Sequence |
| --- | --- |
| `write-and-readback-only` (load) | P, W/Z, full R; returns loader mode, never G. |
| `full-readback-then-one-G-and-Linux-sync` (Linux go) | Fresh P and full R (even after a load receipt), one G, Linux acquisition. Never W/Z. |
| `full-readback-then-one-G-and-monitor-report` (monitor go) | Full R, G, monitor report. |
| `write-and-readback-then-one-G-and-monitor-report` (monitor) | W/Z + R, G, monitor report. |

Admission: no initial passive drain; a pending tail, Linux/live/boot-pending
mode or unresolved guest quarantine refuses. **Linux after G:** same owner and
500000 baud; retain all RX and passively acquire the configured initial prompt
at a line boundary within 120 s (≤ 256-byte reads); coalesced bytes after the
candidate prompt stay pending and fault before shell input; only then the
nonce-tagged `:` sync establishes Linux. Wrong or missing prompt, status,
deadline or response faults codec and Session; no G retry, purge or reset.
`--prompt` names the initial shell.

**Monitor after G** ([monitor](../../src/nand2linux/monitor/HAS.md)): the byte
`0x21` is written once right after the ACK (`echo` reports whether the monitor
saw it in its 20 ms window, mostly consumed by ACK latency); CR LF lines are
collected passively, each logged as `MONITOR <line>`, until `REPORT`, within
60 s (`MONITOR_SECONDS`), 64 lines and 4 KiB of unterminated text. The shared
oracle [`n2l_monitor_report.parse`](../../../src/nand2linux/tools/n2l_monitor_report.py)
(as in the Verilator smoke) requires banner `MONITOR 1 <digest8>` equal to
`build_digest8` of the loaded bytes, the exact check list in order, consistent
`SUMMARY` counts, and the `REPORT` SHA-256 over banner, checks and SUMMARY. A
`TRAP`, foreign banner, malformed report or silence faults (mode `unknown`, no
retry, no second G or echo); FAIL lines are a result. Success sets mode
`monitor` (event `mode` with `ok`, `failed`, `report_sha256`, `echo`) and
returns `report`, `report_lines`, `summary` (`9/9 PASS <digest8>` or `<n>
FAIL: <names> <digest8>`) and `seconds`; idle bytes after `REPORT` stay
pending.

Mode `monitor` means the monitor owns the UART and the ROM is gone: `sync` is
wrong-mode, `exec`/`input`/programs need `linux`, bridge entry and new loader
admissions are refused; Linux after a monitor run needs a reset or reprogram
(a new `unknown` connection). See the [bring-up path rule](SPEC.md#bring-up-path-rule).

**Native support.** Windows `S` changes only baud on the open handle
(acknowledged exact baud; never reopens or purges). Native `L` writes ≤ 128
loader bytes in one driver call, returning the u16 prefix length and a fault
flag; each completion ≤ 500 ms with driver timeout ≤ 100 ms; partial or late
writes permit close only. The stock direct-serial opener lacks these methods
and is rejected before loader I/O. Limits are profile-owned (including 5 s W
and 3600 s whole).

Tests:
[`test_n2l_console_loader.py`](../../../src/nand2linux/tools/tests/test_n2l_console_loader.py)
(admission, ownership, image checks, short/late writes, baud, immutable plans,
lost G, chunked boot/tail acquisition, strict sync, UI routing);
[`test_loader_monitor.py`](../../../src/nand2linux/tools/tests/test_loader_monitor.py)
(monitor shapes, `G <monitor> 0`, one-rate transaction with no B or baud
change on a baud-aware transport, the echo byte, canned
PASS/FAIL/missing-echo/idle reports, foreign-banner/TRAP/silence faults,
mode-`monitor` refusals). Offline tests prove bounds and failures, not loader
capacity, throughput or a hardware load.
