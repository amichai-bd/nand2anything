# nand2linux UART console specification

Use `bin/n2l_app` (or its alias `bin/n2l_tui`) without flags for disconnected interactive setup. The
[launcher contract](../launchers/SPEC.md) owns local preference validation and
catalog discovery; console operations and explicit CLI arguments remain owned here.

[Requirements](PRD.md); [shared TUI/CLI control](CONTROL.md). Implementation:
[session and CLI](../../../src/nand2linux/tools/n2l_console.py),
[console Controller and UI bridge](../../../src/nand2linux/tools/n2l_console_tui.py),
[Textual console app](../../../src/nand2linux/tools/n2l_console_app.py),
[core tests](../../../src/nand2linux/tools/tests/test_n2l_console.py),
[TUI and lifecycle tests](../../../src/nand2linux/tools/tests/test_n2l_console_tui.py),
[read-only helper](../../../src/nand2linux/sw/vga_text/vga_text_read.c).
The [platform contract](../../src/nand2linux/platform/HAS.md) owns CPU/MMU/TLB/cache/SDRAM and board integration. The explicit bring-up pipeline below owns console synthesis/programming actions. Physical acceptance is firstmate-owned.

## Host and command surface

The isolated boot DMA work supplies `src/nand2linux/tools/n2l_dma_codec.py` as
a pure first-version `W` frame encoder. It reads the pinned memory-map limits,
requires a nonzero generation, u16 sequence, 4 KiB-aligned role offset, full
intermediate chunk or exact short tail, and emits the 16-byte little-endian
header, payload and IEEE CRC32 over both. It has no serial transport, credit
or manifest negotiation, timeout, image-verification or CPU-release authority;
the current CLI/TUI `load` and `go` commands below remain N2L1 operations.
`test_n2l_dma_codec.py` checks exact wire bytes, header-inclusive CRC and
invalid boundaries. The framed host adapter is a separate child-3 deliverable.

The exclusive [live-session contract](LIVE.md) adds a foreground PTY relay and
actual memory deltas. Checked commands below remain unchanged outside live mode.

The interactive UI runs in a WSL terminal, not a GUI window: the dashboard-styled
Textual app (`n2l_console_app.py`, see "Textual console app") is the only human
UI; `n2l_console_tui.py` keeps the Model, the single-owner Controller and the
F2-F5 bridge it drives, and `bin/n2l_tui` is an alias that starts the same app
(there is no curses renderer). It starts disconnected and uses the same
`Session` as CLI/API callers; the CLI `live` operation shows its relay in the
Textual app on the existing Session. Serial is imported only when opening a
direct port. An explicitly selected native Windows
Python with pyserial can own COM through the private byte adapter below. No
dependency installation, interpreter discovery, port scan, or automatic connection.
Filesystem inspection of installed modules is not native runtime validation.

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan
python3 -B src/nand2linux/tools/n2l_console.py decode WORDFILE
python3 -B src/nand2linux/tools/n2l_console_tui.py --smoke-test
python3 -B src/nand2linux/tools/n2l_console_tui.py --interactive
```

The last command opens a real terminal UI with no configured port. These device
examples are recipes for separately authorized use, not permission to transmit:

```sh
# WINDOWS_PYTHON is an explicit WSL path to the approved native python.exe.
python3 -B src/nand2linux/tools/n2l_console_tui.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --output workdir/console/tui1 \
  --prompt 'Pe10911fa> ' --nonce 87ca0001 --helper /tmp/n2l87-87ca0201/vga_text_read \
  --text-output uart-ttyS0

python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --output workdir/console/cli1 \
  --mode linux --prompt 'Pe10911fa> ' --nonce 87ca0002 --json exec pwd

python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --output workdir/console/text1 \
  --mode linux --prompt 'Pe10911fa> ' --text-output uart-ttyS0 \
  readtext /tmp/n2l87-87ca0201/vga_text_read
```

Omit `--windows-python` only for a directly accessible serial device. Never assume
WSL can open a Windows COM name itself. Match `--prompt` to the actual shell;
opening a port does not establish a prompt, image identity, or idle target state.
CLI device sequences open once, optionally listen (default 0.5 seconds), explicitly
sync for `--mode linux` Linux operations, execute, and close once. `status` opens
and closes without I/O. Output directories must be fresh, below this worktree's
`workdir`, and contain no symlink path components. Retain `rx.raw`, `tx.raw`,
`events.jsonl`, and CLI `result.json`. Failed close makes the CLI fail as well.
Exit codes: 0 success, 1 failure, 2 usage, 3 unsupported, 4 wrong mode.

| Operation | Contract |
| --- | --- |
| status | Connection/mode/health/port/baud; identity defaults to `none` |
| listen [seconds] | Passive observation window (0,60], no mode inference; one in-flight poll can finish within its separate2s completion bound |
| sync | Explicit Linux `:` command, exact echo/status/prompt verification; after DMA CPU release, first resume the boot transcript retained by the DMA operation and observe a complete boot prompt and two seconds of quiet within 120 seconds before sending it |
| exec LINE | Verified Linux only; one nonempty printable ASCII line, at most 2048 characters; returns normalized body |
| input BYTES | API sends exact bytes; CLI appends newline to input line; invalidates verified mode because raw input may enter a program or partial line |
| retrieve [/tmp/PATH] | Retrieves an earlier word file; never labels it live; existing default path retained for API compatibility |
| readtext /tmp/NAME/vga_text_read | Executes an explicitly deployed helper using `--text-output stdout` (default) or the fixed guarded `uart-ttyS0` profile, validates its complete frame, returns actual sampled cells |
| upload HELPER_ELF APPROVED_SHA256 | VGA helper only: pre-open ELF/hash checks, fresh `/tmp/n2l87-NONCE`, bounded transfer/length/hash verification, chmod/rename; never executes |
| upload-program ELF SHA GUEST | Explicit static program profile; `--plan` before `--confirm DIGEST`, no overwrite or automatic execution |
| run-program ELF SHA GUEST [ARG ...] | Separate confirmed run, fresh guest identity verification, quoted argv and strict status/prompt |
| live ELF SHA GUEST | Separate confirmed foreground relay with raw keys and actual VGA deltas; same Session and terminal UI, see [live contract](LIVE.md) |
| decode FILE | Offline 600-word file decoding; no serial import |
| load / go / monitor | Explicit externally admitted matched N2L1 image transfer / separate verified entry / the monitor payload set's load, entry and UART report in one transaction; see below |
| run/peek/poke/reboot | Unsupported with precise reasons, exit 3, no device open |

CLI/TUI loader commands require explicit external loader-ready admission and an
exact offline plan confirmation. Normal connect/Linux commands never probe the
loader or transmit `P`. The pure N2L1 backend below has no port owner; its Session
adapter uses the existing single owner. Generic reboot remains unsupported;
the separate explicit warm-reset consumer below requires matched deployment.
No guessed MMIO reset, JTAG, power, or reconfiguration fallback is permitted.

### Headless board actions

`python3 -m src.nand2linux.tools.n2l_headless` gives an agent two one-shot
commands that need no TUI. Without `--yes` each command only validates its
inputs and prints the offline plan (images and hashes, port and commands; or
scan-code count and the target cable/device), and opens nothing. With `--yes`
it acts on the real board, but it fails closed first. It refuses while any
console control endpoint exists in the runtime directory, whether that console
answers as live or resets, answers malformed data, fails its endpoint check or
times out. It also refuses while any native ownership record remains, and on
any error while looking. A running TUI is driven through its own
[control CLI](AGENT-CLI.md) instead.

- `boot --firmware FW --kernel IMAGE --dtb DTB [--run CMD]... [--port DEV] [--yes]`
  hashes the three files and runs the TUI's `/dma-load` + `/confirm` path:
  the same `n2l_console_dma.read_plan`, then `Session.dma_load` with the plan's
  own confirmation and loader-ready admission. It then runs `sync_linux` and
  one `exec` per `--run` (default `uname -a`). The board must be freshly
  programmed and waiting in its loader. The port is always released, and
  plan, raw RX/TX, events and `result.json` go to `workdir/headless/<time>/`.
- `type TEXT [--no-enter] [--cable NAME --device NAME --quartus-bin DIR] [--yes]`
  translates the text plus Enter with `keys_to_scancodes`. It refuses any key
  without a Set-2 code before opening anything. It then sends batches of up to
  four codes through the common `tools/jtag` host (`n2a_jtag_keyboard.open_transport`
  and `Session.send`, [contract](../jtag/SPEC.md)),
  resubmitting only a proven refused suffix, with no replay after uncertainty,
  bounded by `--seconds`.

Both commands default the port, JTAG cable/device and Quartus directory to the
console Settings (`workdir/launchers/n2l_tui.json` of the main repository), so
the same command serves the DE2-115, the only nand2linux board. Neither discovers a
device. Blank JTAG names refuse with exit 2, with or without `--yes`. An
explicitly empty `--cable` or `--device` also refuses; it never falls back to
the saved name. A dry
run or success exits 0. A device-side
failure or an unconfirmed release exits 1 and is recorded.
`tests/test_n2l_headless.py` checks both paths with fake sessions and
transports.

The [VGA readout recorder](../n2l-capture/SPEC.md#live-readout-recording)
(`n2l_vga_record session`) uses the same guard, DMA plan and Session, with
`observe_boot=False` (below). It is
the only caller that claims the bridge before a checked prompt: its explicit
boot phase admits only a `boot-pending` Session at 2 Mbaud directly after its
own DMA load. Its `uart` boot recording claims nothing: it only reads the
console passively until the prompt. Its typed-script phase uses the console's
normal admission (checked Linux) and types through the JTAG keyboard with the
same exact cable and device Settings as `type`. The console's bridge admission
is unchanged: it still requires checked Linux, or an approved foreground Run
with verified bridge presence.

## Once-only warm-reset consumer

The once-only reset interface provides `Session.warm_reset` and TUI
`/warm-reset DEPLOYMENT_JSON APPROVED_SHA256 HELPER_ELF`, followed by the exact
displayed `/confirm DIGEST`. This source consumer ships **no reset-capable loaded
profile**. Ordinary `reboot`, CLI connect and Linux commands remain unchanged.
No helper upload, device reset, kernel build or new physical qualification is
implied by adding this interface.

The externally reviewed deployment attestation has exact schema
`n2l.warm-reset-deployment.v1`: port, native_identity string, native_token,
source_head, sof_sha256, rom_bin_sha256, kernel_sha256,
deployment_evidence_sha256, helper_sha256, helper_source_sha256, capability,
baud and guest. SHA fields are full lowercase SHA256; source_head is the exact
40-character commit. Capability is0x57520100 and guest`/tmp/n2lr`. Legacy v1 binds115200;
v2 adds `rom_baud`, equal to `baud`, and admits115200 or500000. Mixed-rate
reset is refused before dispatch; neither rate is guessed.
Native identity is the exact Windows adapter OPEN identity string
`PID:creation-time-hex:token`: positive decimal PID, lowercase hexadecimal native
creation time and the same32-character lowercase hexadecimal native_token.
The v4 record is the reset contract of the selected 2 Mbaud-only DMA fit: it
adds `rom_baud=2000000` and `boot_protocol="N2DMA-v1"`, fixes `baud=2000000`
for Linux, and must name the SOF selected by `cfg/console_dma.json`. The host
rate never changes across the reset. The legacy v3 record (`rom_baud=500000`,
same other fields) belongs only to earlier 500 kbaud-control DMA fits; it is
an explicit transition to that controller's identification rate, not a
fallback, and is refused for the selected 2 Mbaud-only SOF. Other mixed-rate
tuples are refused. Objects, malformed identities and embedded-token mismatches are refused. Tests
exercise the production OPEN parser with fake process/packet boundaries and
reject a changed PID or creation time before any shell command or reset intent.
The explicit approved file hash and plan confirmation bind the complete record;
it is a reviewed deployment attestation, not a hardware identity query. No code
infers those facts from CAPABILITY or creates an attestation from candidate
files. Actual device deployment and helper compile qualification must precede
approval of that record. Old qualified console-loader hardware is refused and
its immutable SOF/ROM/kernel/protocol tuple is not replaced. Local helper bytes
and current source hash are rechecked at execution; ELF magic/hash admission
does not substitute for compiler/ABI qualification.

Admission requires verified outer Linux shell and both Session and transport at
the deployment-attested Linux baud, exact native owner identity/token/port, no pending input or unresolved
guest guard. A framed relay must already have completed its explicit STOP/END,
original shell status/prompt and livesync path; reset never performs hidden
cleanup or injects commands into a live child. In-process exclusive Session
ownership covers all reset phases. The cooperative shell, exclusive input owner,
pinned helper and truthful reviewed deployment are explicit assumptions: N2L1
is not cryptographic image authentication.

Within a45s aggregate cap: exact nonce/echo/status/prompt sync5s, guest helper
SHA identity10s, helper read-only `--check`5s, then empty pending input and100ms
recorded receive quiescence (each read bounded; any byte is retained and refuses
dispatch). The check output is exactly `N2L_RESET_READY 57520100 00000040`.
The existing fsynced, exclusive, port-scoped guest quarantine is then created
as UNKNOWN **before the first reset-command byte**. It binds deployment, native
owner, operation identity and raw evidence paths. Persistence failure prevents
dispatch; interruption after any possible delivery leaves uncertainty across
Session/restart/transport close. No ordinary write or reset replay is permitted.

Legacy v1/v2 use the fixed `/tmp/n2lr --request\n`. DMA v3 and v4 use
`/tmp/n2lr --request-ack NONCE\n` with a fresh 128-bit host nonce encoded as
32 lowercase hex digits. The exact request and nonce are recorded in the
fsynced UNKNOWN quarantine before the first request byte. Both forms are
admitted against existing20ms character pacing plus margin and a2s absolute
dispatch deadline. The helper rechecks exact capability and STATUS0x40. Legacy
requests emit
`N2L_RESET_ARMING 57520100 00000040\n`, drains the guest tty, then makes one
aligned fullword key store to 0x20000108, ordered by I/O fences. The Linux
8250 drain can exclude the downstream 1024-byte mux queue, 16-byte PHY FIFO
and one shifter character. Their 1041 characters take at most 5.205ms at
2 Mbaud if transmission progresses, so the helper waits another 10ms after
the tty drain. A failed marker write, tty drain or tail wait
prevents the store. The marker proves that the helper
reached its checked request path; it does not prove the reset was accepted.
For DMA v3 and v4, the marker appends the same NONCE before its newline. The helper
turns off tty echo and clears stale input before sending it. It then waits at
most10s for exactly `N2L_RESET_COMMIT NONCE\n` on stdin; timeout, mismatch or
tty failure exits without any reset store. The host sends this one commit line
at2 Mbaud only after receiving the exact request echo and matching marker with
no residual bytes. It drains the native TX path before any further step
(for v3, before switching to 500000).
The helper stores only after consuming the matching commit and restoring tty
settings. The host never relies on output after commit: reset may cut it off.
The helper's diagnostic `--probe-arming` performs the same capability/status
check, marker write, tty drain and 10ms tail wait, then exits without a REQUEST
store. A successful probe establishes only that the guest and UART arming path
ran in that execution. It cannot substitute for the once-only reset request or
fresh ROM identity, or clear a failed request's UNKNOWN quarantine.
No generic address/value, retry, register poll loop or FENCE.I is used. A
returned helper status cannot prove acceptance. Its output/exit may be
truncated; no successful request shell reply is required.

For v1/v2, baud never changes. Within one10s ROM deadline retain all RX,
require the complete fresh `\r\nn2l-boot N2L1\r\n` banner, no residual input,
another bounded quiet boundary, then send exactly one `P` and require exactly
`06 N2L1`. For v3 and v4, after the one request is dispatched, the same native owner
confirms that its TX queue and final shifter character have drained. It then
requires the exact command echo followed by the helper's complete arming marker
at 2 Mbaud, within the 10s ROM deadline. Echo alone is not permission to
send commit or change rate: the Linux shell may still be starting the helper. Extra or
prequeued bytes fault. After the marker and one commit-line TX drain, v4 keeps
2000000 baud (v3 alone changes to 500000),
waits 250ms for the helper's tail wait, guest scheduling and board rearm,
sends exactly one `I`, and requires a
fresh `N2DMA\x01\x02\n` within that same deadline. The v4 proof is one `I` at
2000000 baud with no host baud change. The DMA paths do not expect
a ROM banner or send `P`. A missing or
wrong identifier leaves the guest guard and reset state uncertain; it never
resends `I` or the helper request. Old buffers, prequeued replies,
partial/wrong/late frames and silence are not proof. Successful
recorded handoff completes the existing quarantine and changes mode to loader;
any failure stays faulted/UNKNOWN, with no second store, retry, baud guessing,
implicit reopen or Linux reload. Recovery is a separate explicit firstmate action.

The [helper](../../../src/nand2linux/sw/warm_reset/request.c) remains a separately
qualified/uploaded artifact, outside the persistent console Buildroot package.
Actual host C/fake tests cover the production store logic and host uncertainty;
RV32 code generation, Linux `/dev/mem` permissions, integrated hardware and physical
once-only warm reset remain separately qualified reset obligations.

## Matched N2L1 pure backend

### Explicit accepted-replay binding

There is no default loader profile. The loader form is
`/load V2_PROFILE APPROVED_SHA256 BINDING_ROOT FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY`
(and `/go` with the same arguments). CLI load/go use the same argument list.
Without the profile and its SHA256 the command refuses, naming them. The
caller supplies the externally reviewed exact profile SHA256; it is not
discovered from a device or inferred from a successful build. The selected
profile is read once, validated, recursively frozen and retained in Prepared;
its digest is included in the provenance covered by plan confirmation. No
global profile or automatic fallback exists.

`n2l.console-loader.v2` is the only profile schema. Its layout is the canonical
pinned map at its current digest, and its UART, deadline/chunk limits and codec
prototype digest are exactly the current wire contract in
`src/nand2linux/cfg/console_uart.json` (admission refuses any other value). Its roles are exactly one of the two
[loader payload sets](../n2l-linux/SPEC.md#loader-payload-sets)
(the Linux tuple, or the single `monitor` role with the
shape `V2_PROFILE APPROVED_SHA256 BINDING_ROOT MONITOR BAUD LOADER_READY`).
All payload hashes must be actual, approved SHA256 values; missing/pending
kernel, DTB or rootfs identity refuses admission. Rootfs remains provenance-only
for the embedded initramfs, not another writable segment. Existing exact
payload/size/alignment/readback/no-replay controls and sole Session owner apply.

The retained-replay `binding` object has exactly five confined relative paths:
`project` (compiled input/output tree), `snapshot`, `record` (original native
run), `replay` and `fit`. Hardware carries the retained build digests,
`replay_sha256` and `fit_sha256`. The profile hashes bind all three records;
no renamed/fabricated old-layout metadata is required. Original compile and
timing-audit steps must have successful exits observed within their recorded
bounds and empty native leftovers. Start, end and timeout must be present,
finite numbers excluding booleans; timeout and elapsed duration must be
positive, with elapsed duration strictly below timeout. Exit code must be the
integer zero. Replay provenance must bind the original
record/error hash, source head and original status, with `native_rerun=false`.
Only the original `quartus_version` decoding field and added replay provenance
may differ: steps, reports, mutations, errors and original FAIL are retained.
The separately hashed fit verdict must be PASS with empty failures and blocked
lists. This is explicit reviewed adjudication, not a general waiver for a
failed native run, and never a claim that the original record passed.
The original record must retain status FAIL and its nonempty error.

Existing source/snapshot, sole exact QSF mutation, selected MIF, ROM geometry,
binary/hex/MIF equality and SOF checks still run against the compiled tree.
Qualified protocol head/path/hash must match the exact immutable boot manifest;
the v2 qualified path must name the canonical boot-loader firmware source;
current source integrity is independently checked and cannot substitute for
compiled ROM identity. Paths and files retain traversal/symlink/hash/size
rejection. No current-image or physical authorization is conferred by any
retained record, profile, capability reply or plan. Actual deployment and
once-only warm reset remain separately authorized reset obligations.

Host tests in `test_loader_replay_binding.py` cover original/replay cross-pairs,
changed execution facts, failed/late/uncleared steps, failed or blocked fit,
protocol mismatch, missing payload identity, paths/symlinks, stale confirmation
and the actual fake-transport load path without G. The codec/Session fake
tests remain mandatory. An exact payload profile must be reviewed after the
image/DTB artifacts exist; the repository ships no activated profile.

The retained-replay form above is one of two hardware binding forms; a v2
profile whose `hardware.binding_form` is `console-synth-v1` binds a bitstream
the console's own Synthesize flow produced and its `binding` names the run
directory's `result.json` and `stage` instead of the five retained build records. The
[Linux tools SPEC](../n2l-linux/SPEC.md#loader-binding-forms) owns both
forms: what each proves, the console form's admission list, the layout
re-pin rule and the `n2l_console_binding.py` builder.

[Wire contract](../../../src/nand2linux/cfg/console_uart.json),
[pure codec](../../../src/nand2linux/tools/n2l1.py), and
[fake tests](../../../src/nand2linux/tools/tests/test_n2l1.py) own the reusable
matched N2L1 contract; tests build their synthetic profile with
`tests/loader_profile_fixture.py`. The codec itself never opens a port. N2L1 is
the only UART loader backend (the boot-only N2DMA transfer below is separate).

A v2 profile declares role names, entry roles, baud policy, deadlines and the
exact hardware binding. Region starts, sizes and exclusions come exclusively
from n2l_boot.pinned_layout; the profile pins the current map digest, so a map
change is a new qualification, never a silent redefinition of addresses. The
UART reference clock must agree between the pinned map, canonical
`cfg/platform.json` and the current DTS. Fast divisor derives from
reference_clock/(16*fast_baud), with exact integer/u16 checks. The profile pins
protocol source, ROM binary/hex/MIF, snapshot, compile record, compiled QSF and
SOF hashes; missing/mismatched linkage fails closed in
`verify_binding`/`prepare_hardware_image`.

The profile's clock-source path must name the canonical platform facts owner;
`cfg/software.json` contains recipe/download pins, not duplicate clocks.
`provenance.current_protocol` binds the canonical ROM source path and hash, and
that source must initialize the declared control baud. `provenance.qualified_protocol`
records the qualified hardware source head and must name the same current source
path and hash; its head must equal `hardware.source_head`. At hardware
admission, `verify_binding` authenticates the pinned boot manifest and requires
its N2L1 protocol and exact input path/hash to agree, the current DTS source to
be its input and the loaded DTB to match the DTB built with that ROM. Any
mismatch rejects admission before transport use. Nothing is read from git
history: a profile whose sources are not the current ones is re-qualified, not
admitted.

These identities are not equivalent firmware: current observed-OE terminal
parking does not imply it was physically loaded into the older qualified
hardware. Pure codec imports need the declared source integrity, not retained build
outputs; loading still requires every original ROM/SOF/QSF/snapshot guard.
JSON contains no approval, connected-device identity or physical eligibility.

`verify_binding(ROOT)` reads retained `project/inputs.json` and
`acceptance-run-record.json`, verifies their exact pinned hashes, original input
closure (with the exact recorded/pinned compiled QSF exception), selected ROM MIF,
MIF-to-hex-to-binary identity and compiled SOF/report binding. Root is explicit; no
machine-local default, discovery, native invocation or evidence mutation. The
accepted historical QSF disposition is represented by exact bytes, not permission
to accept arbitrary tool mutations. Returns retained provenance only.

`prepare_hardware_image(paths, binding_root)` requires exactly the profile's
payload keys (firmware/kernel/dtb and rootfs provenance for the Linux set, the
one `monitor` image for the monitor set), checks bounded immutable bytes and the
profile hashes before preparing transfer segments. Rootfs is checked provenance, not transferred.
Raw boot artifacts are not Linux executable ELFs; unrecognized bytes are rejected.
Lower-level `prepare_image` validates caller-hashed synthetic bytes against the
same map geometry for fake tests; it alone is not hardware compatibility/admission.
All consumers must establish external loader-ready intent before a P command;
P verifies protocol identity and must never discover mode in unknown/Linux.

Promoted codec preserves P/B/W/Z/R/G framing, little-endian fields, CRC32 and
full padded-byte R verification. Its bounded transport owns neither port nor
thread lock: caller must serialize under Session, jointly poison uncertainty,
retain raw I/O and bound native calls. Positive partial *logical* transport
progress is permitted for bounded views; actual short driver writes must fault
at the byte adapter without retry. An empty read is not progress. Exceptions,
clock regression or deadlines poison the codec and prevent further operations.

`identify(current_baud)` accepts only profile control/fast baud after external
admission; P at fast baud supports explicit reconnect. `verify_existing` performs
only full R comparison before entry when continuity was lost. `load_verified`
performs W/Z followed by R for every chunk. `go` requires full verified bytes,
sends G exactly once — `G <entry> <dtb>` from the profile's reservations, `dtb`
0 for a payload set without a dtb role (the monitor) — and reports
**boot-pending** after ACK, never Linux-ready. The codec takes the explicitly
loaded profile (`N2L1(..., profile=)`, `prepare_image(..., profile=)`, both
required) so the payload set, reservations and wire policy are the selected
profile's. No bytes after G ACK are consumed by the codec.
The Session adapter below owns post-G baud, boot acquisition and strict Linux
sync, or the monitor report.
Readback means CPU/cache-visible, not isolated SDRAM persistence/coherence proof.

The boot-only hardware DMA transfer has a separate same-owner transport in
`n2l_console_dma.py`. Its `DmaPort` uses the Session clock, guard, raw logs,
pending RX and native port owner; it never opens a second serial handle. Both
port owners provide its `write_dma`, `drain_dma`, `read_binary` and `set_baud`:
the WSL `WindowsSerial` adapter and the directly opened port from `open_port`
(native Linux `/dev/tty*`), where the drain polls the driver output queue up
to its deadline (never an unbounded `tcdrain`) and a short or late write or
drain is a wire fault, never retried. The selected production N2DMA profile is `src/nand2linux/cfg/console_dma.json`.
A normal `/dma-load` plan checks all three image lengths and SHA256 values
against it, displays its ID, SHA256 and pinned SOF SHA256, then rechecks the
profile before the first device operation. An altered profile or image
refuses the transaction. The external `LOADER_READY` claim still binds the
actual programmed board; the TUI cannot query a live SOF identity.
`/dma-probe` accepts separately named bounded diagnostic images and cannot
silently become a production load. The
DMA adapter does not import the historical N2L1 loader profile: that profile
pins an earlier memory-map edition and cannot qualify a DMA image. Its own
bounded clock, pending-byte and baud operations preserve the Session contract.
The shared transaction holds the HAS host handoff guard
(`HANDOFF_GUARD_SECONDS`, 20 ms) after the hello and after `b`. It polls the
same owned port through `DmaPort` during the guard, so any stray byte reaches
the raw RX log before the transaction fails.
The private native `D` request accepts one 1..8192-byte contiguous wire piece and
returns the completed byte count and an uncertainty flag. The `T` request
waits for the native driver TX queue to empty and applies a 1 ms shifter
guard. A partial, late or unconfirmed write/drain closes the transaction to
further writes; no frame or final boot token is replayed. The native rate
selector also admits 2,000,000 baud, while the existing N2L1 loader and
console profile retain their qualified rates. The TUI's `/dma-load FW SHA
KERNEL SHA DTB SHA LOADER_READY [READBACK]` command hashes the three bounded
files into a displayed plan, then `/confirm DIGEST` starts one same-owner
transaction. The explicit loader-ready claim is still external; identification
and the acknowledged handoff at exact 2 Mbaud (one host rate, set before `I`),
stored-SDRAM digest, optional exact
readback and the one-shot CPU release happen inside that transaction. Its
result is `boot-pending`; it cannot claim a Linux prompt or a qualified
runtime 2 Mbaud console.

After the CPU release, the same DMA operation keeps reading passively and
sends no byte. The native driver queue holds only a bounded amount of unread
RX (COM requests 64 KiB and reports the effective size in its OPEN reply;
4096 bytes if a driver keeps pyserial's default), so
a boot log left unread until Sync can lose its tail and the prompt. Every byte
goes to the raw RX log as it is read and to a Session boot transcript kept
for Sync. The drain ends when a line-start configured prompt is followed by
two seconds without output, or when 120 seconds pass. Any byte after the
prompt restarts the two seconds. The result reports `boot_bytes` and
`boot_prompt`, and a `dma-boot-drain` event records the same facts. If the
prompt has not appeared by the deadline, the session stays `boot-pending`
with a healthy status and the transcript kept; the drain does not fault,
probe or claim Linux. A transcript over 1 MiB, a transport error or a cancel
faults the session; the raw log still has every byte read. The `dma-load`
job stays busy until the prompt plus two seconds of quiet, or until 120
seconds after release. Until it returns, Sync and every other wire operation
are refused as busy and nothing is queued; the operator starts Sync again
after `dma-load` returns. Bytes read by `listen` in `boot-pending` go to the
raw log but are not added to the boot transcript.
The [VGA readout recorder](../n2l-capture/SPEC.md#live-readout-recording)
alone calls `dma_load(..., observe_boot=False)`. That call returns directly
after CPU release with `boot_bytes` 0, `boot_prompt` null, no
`dma-boot-drain` event and an empty transcript, still `boot-pending`. The
recorder's boot phase then reads the boot log as it arrives and adds it to
the same transcript. The console and headless paths keep the drain.

Explicit Sync from `boot-pending` resumes from the kept transcript. Within a
new 120-second window it requires the line-start prompt, in the transcript or
still to come, then two seconds without output, and only then sends its exact
checked shell command. Missing prompt, excess output, or failed command
faults without claiming Linux mode. Success clears the transcript. Loader
mode still refuses Sync. Board/SOF binding and timing acceptance remain
separate physical prerequisites. The result reports source payload bytes,
UART byte totals, payload-write elapsed time and useful bytes/s, the full
verification transaction time, hardware scan cycles converted using the
12.5 MHz clock, cumulative write and scan SDRAM wait cycles, and full elapsed
time. The `v` reply supplies hardware counters; host timing includes UART
serialization and scheduling. Counters are diagnostic and can wrap at 32 bits.
Host credit-stall fields, in the result and the `dma-boot-pending` event, time
the payload-write stage with the transport clock. `zero_credit_seconds` sums
every interval from the write that leaves no free credit until the reply
handling (an `a`, or `Q/q` recovery) returns one. A credit wait is such an
interval while another `W` is ready to send. `credit_wait_count`,
`credit_wait_seconds` and `credit_wait_max_seconds` report those waits, and
`credit_wait_fraction` is `credit_wait_seconds / payload_write_seconds`. Each
wait is also zero-credit time, so
`credit_wait_max_seconds <= credit_wait_seconds <= zero_credit_seconds <=
payload_write_seconds`. Timing adds only clock reads; protocol bytes, pacing
and deadlines are unchanged.

The separately confirmed `/dma-probe BAD_CRC_RETRY|WRONG_DIGEST FW SHA KERNEL
SHA DTB SHA LOADER_READY [READBACK]` command uses the same sole transport and
hash-bound image plan. `BAD_CRC_RETRY` sends one deliberately bad CRC32 write,
requires an uncommitted `a` reply and `Q/q` cursor zero, then resends that
same chunk and completes verification and boot. `WRONG_DIGEST` changes one
manifest digest with a valid frame CRC, loads the real bytes, requires the
stored-SDRAM result to report a mismatch and the real byte digests, sends a
boot request, and requires no reply; it never sends the commit token. That
probe leaves the session in a reset-required state. Its expected failure is
evidence about the boot gate, not a Linux boot claim.

Fake tests retain prior adapter framing/CRC/immutable-image/guard/NAK/partial/
deadline/clock/lost-G coverage and add profile/linkage failures, map-derived entry,
fast admission, full existing-image verification and boot-pending tail retention.
The post-release drain test uses a fake-clock driver that drops RX beyond
4,410 unread bytes and a boot log over 6 KB, then starts Sync 45 seconds
after release. It requires zero dropped bytes, a successful Sync, and a raw
log with both the clocksource line and the prompt. Other drain tests cover a
missing prompt (no bytes sent, `boot-pending`, transcript kept, a later prompt
accepted by Sync), a post-prompt byte restarting the quiet window, and the
transcript cap.
Only Python/fake transports and retained-file reads are required; no compiler,
native Windows, UART or board action. Hardware execution requires separate
firstmate scheduling and explicit intent, regardless of a matching profile.

### Explicit Session loader operations

[Session adapter](../../../src/nand2linux/tools/n2l_console_loader.py) reuses the
codec under the same Session lock, native port owner and raw evidence streams.
CLI `load` and `go`, or TUI `/load` and `/go`, take exactly:

```text
V2_PROFILE APPROVED_SHA256 BINDING_ROOT FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY     # Linux payload set
V2_PROFILE APPROVED_SHA256 BINDING_ROOT MONITOR BAUD LOADER_READY                       # monitor payload set
```

The explicitly approved profile's roles select the shape; the third operation `monitor` (TUI
`/monitor`, same monitor-set arguments) is admitted only for a monitor profile
and performs load, entry and the report in one transaction. These are local
provenance paths, not guest filenames. `LOADER_READY` explicitly
asserts externally established **current** loader-ready state, not permission to
discover a mode by sending P. BAUD is the explicitly admitted loader rate. The wire contract
(`src/nand2linux/cfg/console_uart.json`) is single-rate: control, transfer and console baud are
all 500000, and a profile that declares distinct rates is refused. The host codec has no
rate-switch path. It never sends the ROM's `B` command and never changes host baud after
the initial explicit selection.
Opening a port, a receipt, silence, a Linux prompt or a failed operation cannot
establish that admission. Existing Linux must never receive a loader command.
The caller needs separate firstmate authorization for actual hardware use.
Generic reboot/reset are not part of this loader workflow; the separately
confirmed warm-reset consumer has its own deployment and once-only admission.

CLI `--plan` validates retained binding and immutable pinned image bytes without
opening a device; execute repeats that preflight and requires `--confirm DIGEST`.
The TUI command displays the same plan and `/confirm DIGEST` executes only that
pending immutable snapshot. Plans bind operation, profile, image hashes/addresses,
admitted baud, initial Linux prompt and bounds. Load and entry have distinct
confirmations. Current build example (paths are caller-supplied):

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan load PROFILE APPROVED_SHA256 BINDING FW KERNEL DTB ROOTFS 500000 LOADER_READY
# Only with external loader-ready authorization: add --port PORT --output workdir/FRESH
# --windows-python NATIVE_PYTHON --confirm DIGEST to repeat that same load command.
# Then separately plan/confirm go PROFILE APPROVED_SHA256 BINDING FW KERNEL DTB ROOTFS 500000 LOADER_READY.
```

No initial passive drain is performed for loader commands. An existing pending
tail forbids admission. Linux/live/boot-pending modes and unresolved guest
quarantine forbid takeover. `load` identifies P (control and transfer rates
are the same 500000, so no B or baud change occurs), then W/Z and full
padded-byte R verification. It returns loader mode and never G. The plan's `action`
names exactly the commands sent: `write-and-readback-only` (load),
`full-readback-then-one-G-and-Linux-sync` (Linux go), and, for the monitor set,
`full-readback-then-one-G-and-monitor-report` (go) and
`write-and-readback-then-one-G-and-monitor-report` (monitor).
`go` identifies anew and performs full R comparison—even after a successful load
receipt—before one G. It never W/Z. G ACK means boot-pending, not Linux-ready.

Post-G uses the profile console baud (500000) on the same open owner; no rate
change occurs. It retains all RX and
passively acquires the configured initial prompt at a line boundary, within
120seconds and the unchanged whole-operation bound. Acquisition reads <=256-byte
chunks, not one IPC call per character. Any coalesced bytes after that candidate
prompt are retained as Session pending and fault closed before shell input.
Only then does existing exact nonce-tagged `:` echo/status/prompt synchronization
establish Linux mode. Wrong/missing prompt, status, deadline or response faults
both codec and Session; no G retry, purge, reset or recovery command is implicit.
`--prompt` must describe the initial shell, not a historical customized prompt.

**Monitor payload set.** For a monitor profile, `go` (full R comparison) and
`monitor` (W/Z + R) end differently from Linux because the entered image
prints its banner immediately at its profile console rate. ROM and monitor
both use 500000: no B or rate transition is needed, and the sequence is
`P W/Z+R… G`. No host baud change happens after monitor G.
Then the [monitor](../../src/nand2linux/monitor/HAS.md)'s report replaces the
Linux boot: the one byte `0x21` the `uart` check echoes is written once right
after the G ACK (informative: `echo` in the result says whether the monitor saw
it in its 20 ms window; the ACK latency alone consumes most of it), and the CR
LF lines are collected passively — each
published to the TUI log as `MONITOR <line>` as it lands — until the `REPORT`
line, bounded by 60 s (`MONITOR_SECONDS`) inside the unchanged whole bound, 64
lines and 4 KiB of unterminated text. The lines are judged by the shared
oracle [`n2l_monitor_report.parse`](../../../src/nand2linux/tools/n2l_monitor_report.py)
(the same code the Verilator smoke uses): banner `MONITOR 1 <digest8>` where
`digest8` must be the build digest recomputed from the loaded bytes in the
plan (`build_digest8`), the exact check list in order, `SUMMARY` counts
consistent with the lines, the `REPORT` SHA-256 recomputed from banner, check
lines and SUMMARY. A `TRAP` line, a foreign banner, a malformed report or
silence faults codec and Session (mode `unknown`, no retry, no second G or
echo byte); FAIL check lines are a **result**, not a fault. Success sets mode
`monitor` (event `mode` with `ok`, `failed`, `report_sha256`, `echo`) and
returns `report` (parsed), `report_lines`, `summary` (`9/9 PASS <digest8>` or
`<n> FAIL: <names> <digest8>`) and `seconds` (admission to `REPORT`). Idle-loop
bytes after `REPORT` stay pending, never discarded.

Mode `monitor` means the bring-up monitor owns the UART and the boot ROM is
gone (the monitor never returns to it): `sync` is wrong-mode with that
reason, `exec`/`input`/program operations require `linux` and bridge entry
rejects monitor mode (the confirmed-Run exception below applies only to
`unknown` mode), and a
new loader admission (`load`, `go`, `monitor`) is refused like in Linux mode —
a Linux load after a monitor run needs a reset or reprogram (a new connection
in mode `unknown`). The path rule is therefore operational: run the monitor
first, then Linux ([PRD](PRD.md#bring-up-path-rule)).

Windows native S changes only baud on the same open handle (acknowledged exact
baud); it never reopens/purges. Native L writes <=128 binary-loader bytes in one
driver call, returning actual u16 prefix length plus a native fault flag. Each
completion is <=500ms, with driver timeout at most100ms; partial or late writes
permit close only and are never retried. Logical codec segments may advance only
after a complete native piece. Existing paced X/E/F and Linux behavior are
unchanged. The stock direct-serial opener does not offer these bounded loader
methods and is rejected before loader wire I/O; the destination Windows adapter
and conforming fake transports do. No generic fallback bypasses the contract.

All image/command limits remain profile-owned (including5s W and3600s whole).
Offline tests establish bounds/failure behavior, **not** actual loader receive
capacity, throughput or successful hardware load within those limits. Physical
qualification remains separately scheduled; a matching historical hardware
binding is not new Session acceptance. Focused
[Session/native tests](../../../src/nand2linux/tools/tests/test_n2l_console_loader.py)
cover admission, ownership, image checks, short/late writes, baud, immutable
plans, lost G, chunked boot/tail acquisition, strict sync and shared UI routing;
[`test_loader_monitor.py`](../../../src/nand2linux/tools/tests/test_loader_monitor.py)
covers the monitor shapes, `G <monitor> 0`, the one-rate transaction with no
B or baud change (on a baud-aware transport model), the echo byte, the canned report (PASS, FAIL lines, missing echo, idle tail), the
foreign-banner/TRAP/silence faults and the mode-`monitor` refusals.

## Small Linux program profile

`program_plan(op, data, sha, guest, argv=(), budget=30)` is offline. The accepted
`rv32-clang-static-v1` profile deliberately reuses the unchanged reviewed Clang
ELF applicability checks in `validate_helper_elf`; it is not a general ELF parser.
It additionally requires disjoint load pages within virtual0x10000..0x10000000,
at most1MiB total load memory, no unknown program-header types and no ambiguous
executable data. This conservative supported user-space subset is not a physical
RAM map or proof that program instructions/syscalls are safe. Static ELF32 LE
RV32IMA ILP32 EXEC, exact supported Clang attributes, non-executable stack and
no interpreter/dynamic/WX/RVC requirements remain; other producer/ISA profiles
are unsupported. Original helper validator acceptance is unchanged.
The lower virtual-address subset stays below RV32 Linux6.12.109's
`arch/riscv/include/asm/pgtable.h` TASK_SIZE=FIXADDR_START (documented0x9fc00000);
it deliberately does not accept the entire user address space. BusyBox1.37.0
`coreutils/ln.c` supplies `-T` with no directory following and uses link without
unlink unless force/backup is selected; neither option is used here.

Paths have exactly `/tmp/NAME/FILE`, each component1..24 alphanumeric/underscore/
hyphen characters beginning alphanumeric. No nested directories, dot components,
shell syntax or arbitrary filesystem destinations. Upload checks `/tmp` is a
real writable directory and parent is absent (including dangling symlinks), then
creates the private parent mode700 without `-p`. All component/type checks are
repeated before publication/run. Never overwrite an existing parent or final path.
Staging uses reserved `.program.b64` and `.program.part`; final publication uses
same-directory `ln -T` without force, followed only on success by unlinking the
part name. This atomically refuses an existing final file, symlink or directory;
test-then-mv is insufficient. No fallback or cleanup after failure. This contract
does not protect against concurrent privileged guest filesystem mutation.

Upload:52..32768 bytes,192 raw bytes/chunk, at most171 chunks. The actual plan is
three base64/wc/SHA capability commands, one ancestor/absence/tool check, one
mkdir/staging/ln-no-replace capability check, chunks, decode, wc, SHA, publish:
**chunks+9 commands**, maximum180 (plus separate CLI Linux sync). Every command
has30s including paced input, echo and the guest reply, and the whole upload2700s.
The longer per-command bound covers the final publication command, whose full
terminal echo left too little reply time under the earlier 15s bound. A missing status/prompt still faults without replay. Plan derives
command count and maximum paced line length from that exact sequence;
impossible count/time plans fail before
port open. Probe ln no-replace behavior in the newly created directory before
transfer. No execute, resume or retry. Check exact decoded length/SHA before
chmod500/publication. Retain immutable input bytes and plan/hash provenance.

Run verifies local immutable artifact/profile, all guest components, regular
non-symlink executable file, exact byte length and SHA in the final shell command
immediately before safely single-quoted argv execution. At most16 printable ASCII
arguments, each<=128 characters; complete command including marker<=1024 bytes.
Finite `--run-seconds` (0,60], default30, must exceed planned paced transmit time.
The budget includes identity checks, execution and exact status/prompt acquisition.
No success after missing/uncertain prompt, nonzero exit, changed bytes or timeout;
sticky fault prevents later traffic, without guest interrupt/kill/retry. Only
terminating text-console programs are supported; no new interactive/binary reader.

Session `upload_program`/`run_program` require confirmation of the exact deterministic
plan digest and recheck Linux mode under the operation lock before events/I/O.
CLI `--plan upload-program ELF SHA GUEST` or `--plan run-program ELF SHA GUEST
-- ARG...` reads only the bounded local artifact; repeat with `--confirm DIGEST`
and explicit Linux/port/output options to act. TUI `/upload-program ELF SHA GUEST`
or `/run-program ELF SHA GUEST [ARG ...]` displays a local plan; `/confirm DIGEST`
submits it once to the same Session. Any other command invalidates the pending
plan. Busy input is refused, never queued; planning does not connect or transmit.
TUI uses shell-like quoting only for local argument parsing. Source bytes and plan
are retained in operation evidence. Confirmation expresses intent, not board
eligibility or an executable-safety certification.

Offline checks cover malformed/oversized ELF, max-size exact180-command success,
one-over limits before I/O, existing/symlink destinations, corruption/truncation,
cancel/partial/late transfers, mode races, changed run identity, quoted argv,
strict prompt failure, CLI/TUI dispatch and preservation of helper/text behavior.

Recipes (substitute the independently reviewed ELF and SHA; firstmate alone
schedules device use). First inspect the offline plan and its confirmation:

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  upload-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --mode linux \
  --prompt 'Pe10911fa> ' --nonce 87ca0601 --output workdir/console/program-upload1 \
  --confirm "$UPLOAD_PLAN_DIGEST" upload-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  run-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello -- 'hello world'
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --mode linux \
  --prompt 'Pe10911fa> ' --nonce 87ca0602 --output workdir/console/program-run1 \
  --confirm "$RUN_PLAN_DIGEST" run-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello -- 'hello world'
```

Match the actual prompt; the example is a retained destination prompt, not runtime
discovery. The program profile does not build the ELF. TUI equivalents are
`/upload-program ELF SHA /tmp/program87/hello`, `/confirm DIGEST`, then
`/run-program ELF SHA /tmp/program87/hello 'hello world'` and its separate
`/confirm DIGEST`. Normal shell/text and `--text-output uart-ttyS0` remain unchanged.
Never run a CLI beside a connected TUI or any other UART owner.

## Interactive terminal behavior

Passive listen stops starting reads when its observation window ends. A read
started inside that window has a separate2s completion bound, matching the private
Windows adapter's existing bounded exchange; it may finish after the window.
All returned bytes are retained and included in the passive result, including a
nonempty straddling read. There is no subsequent read or sleep after that return
if the window has ended. Result events record requested window, actual elapsed
time and completion bound. Thus listen takes at most window+2s with a conforming
transport; a stuck/overrun read, native exchange timeout or cancellation faults.
This is observation, not reply acceptance or mode verification. Active command,
sync and `_read_until` deadlines are unchanged; late active replies still fault,
even when empty or otherwise complete. No retry or automatic recovery follows.

Type `/connect`, `/listen`, then `/sync` only after firstmate has established idle
Linux shell state. Plain lines such as `pwd`, `ls`, `mkdir /tmp/example`,
`cd /tmp/example`, `printf 'hello\n' > proof.txt`, `cat proof.txt`, and `ls -la`
use `Session.exec`. A persistent TUI session preserves shell directory changes.
Use `/help` for controls and unsupported capability reasons; F1 opens the key legend.

The diagnostic `/uart-qual /tmp/NAME/uart_qual SHA256 rx|tx|duplex COUNT SEED`
is one TUI-owned Linux console-path byte job, separate from bridge and Files
traffic. The console daemon remains the sole reader/writer of physical `ttyS0`;
it forwards host bytes through the foreground shell PTY. It requires a verified
idle Linux shell and an exact 2,000,000-baud
session. The host first checks the guest ELF's SHA256 through a framed shell
command. Its normalized response must be exactly the digest, two spaces, the
literal helper path and one newline; extra text or another newline fails before
the guest lease. The helper then saves the inherited PTY termios, switches that
PTY to raw/no-echo mode,
emits an exact `N2Q_READY` line, and transfers 1..65536 seeded bytes in
32-byte bursts for guest TX and duplex traffic; RX-only uses at most eight
bytes per credit, below the 16-byte hardware RX FIFO depth.
The host compares every guest byte with an independently generated stream.
The guest compares every host byte and sends one `0x06` credit only after
verifying that burst. In duplex mode, the guest verifies four incoming bytes
and emits exactly the matching four outgoing bytes before the host sends the
next four; it must not prequeue the full 32-byte output burst. Duplex uses
the same xorshift state for its guest-to-host oracle but maps each low byte
to printable ASCII `32 + (byte % 95)`. Standalone TX and RX modes keep the
full seeded byte range. The console daemon mirrors guest output to Linux VT;
binary guest output containing `ESC Z` makes VT synthesize a terminal-ID
input reply, which can interleave with the guest's raw PTY input during a
duplex check. Printable duplex output isolates the physical serial test from
that display/input behavior while still varying every transmitted byte.
Duplex qualification therefore covers arbitrary host-to-guest bytes and
printable guest-to-host bytes under simultaneous load; standalone TX checks
arbitrary guest-to-host bytes separately.
The host uses one owned native adapter
request per 32-byte burst. That request alternates at most four host TX bytes
with at most four guest RX bytes. After native Q returns exactly the burst's
data, the host separately reads and checks the exact guest ACK before granting
the next Q. It reports how
many guest bytes arrived before all host bytes in that burst had been sent
as `host_unsent_guest_bytes`; this is only a scheduling diagnostic. The guest
PTY cannot report the physical UART TX queue, so DONE contains exact RX/TX
counts and result only. A positive host scheduling count does not prove
simultaneous physical TX/RX bit edges; that needs separate board evidence.
Interleaved reads aim to keep the 16-byte UART FIFO serviced. A failed native
duplex request reports independent short-send, short-receive and deadline
reason bits, its last received byte, counts and host scheduling
overlap. The host retains the accepted TX prefix and exact observed RX bytes
with their first mismatch against the seeded oracle; it never replays uncertain
bytes or treats an incomplete receipt as guest verification. A missing or
wrong separately read ACK faults the job before another Q. The guest's
absolute deadline is `40 s + 40 ms per requested byte`, and the host command
deadline is `45 s + 40 ms per requested byte`. This keeps an 8 KiB duplex job
bounded while allowing its measured per-burst host round trips. The host
still faults on any mismatch.
Physical qualification observed a first Q receive only 24 of 32 expected
guest data bytes within a 500 ms budget, with the data prefix exact;
Q therefore permits 1500 ms for interleaved data and 100 ms for its framed
native receipt. Other native loader/write operations retain their 500 ms
limit. A Q deadline still faults and forbids replay. An exact
`N2Q_DONE` counts/result with only an optional CR before its final LF,
the restored tty, checked shell status and prompt, no retained suffix, and a
100 ms quiet check complete the job. The count-scaled command deadline is
at most 2,666.44 seconds for the admitted 65,536-byte maximum; native read
receipts retain their separate 2-second cap. A mismatch, short/late
write, missing credit or prompt, cancellation or timeout latches a fault and
preserves the durable guest quarantine; no bytes are replayed. The job records
wire baud, helper digest, each direction's count, the host scheduling diagnostic, elapsed time and useful
bytes/s. Its exact byte oracle is stronger than a summary checksum, but this
job does not expose cumulative PHY framing or 16550 overrun counts; those and
an induced bad-rate recovery require separate physical qualification before
the 2 Mbaud runtime acceptance can close.

`/readtext` acquires one sample; `/refresh N` requests 1..30 samples, five seconds
between completed reads. Any keyboard activity stops further periodic samples.
Any failure stops the series. There is no continuous unbounded refresh and no
refresh during an active command. `/input LINE` sends a raw UART line;
`/key HEX` sends explicit bytes (for example `03`). These are UART input, not PS/2.
Raw input makes mode unknown: passively listen, establish target state, then
explicitly sync before resuming queries. Host `/cancel` or Ctrl-C never sends a
guest interrupt. `/disconnect`, `/quit`, and Ctrl-Q cancel/join before closing.

One worker owns the Session and transport. Submissions while busy are refused,
not queued; refused input is cleared, never replayed. Reconnect requires that
the worker has exited and the previous transport has closed. Each connect creates
a fresh `session-NNNN` directory. The view shows connection, verified mode, busy,
fault, port, baud, identity provenance, text provenance, UART transcript, and shell
input. `/status` exposes long fields in the log. No `FPGA loaded` inference exists.

If either transport's close raises, connection becomes `close-unknown` and health
becomes `faulted`. The controller retains that exact Session and transport, displays
the failure, and refuses reconnect even after the worker exits. Repeated disconnect
reports the original uncertainty without retrying transport close or discarding its
owner. Evidence files are closed, but their closure does not imply port release.
There is no UI command to clear this latch. Firstmate must independently establish
handle/process release before restarting; restart itself is not release evidence.
The Windows persistent ownership guard additionally applies across invocations.

The VGA pane contains only decoded actual memory samples. UART data and operation
results have a separate label (the transcript); guest controls/escape sequences
are escaped before drawing (`visible`). The pane is the VGA tab's 1:1 mirror; a
short terminal scrolls it instead of cutting the 30 rows (see "Textual console
app"). A failed sample
preserves the previous cells but labels them stale; disconnect also labels the
retained sample stale. No cells are synthesized from a transcript.

## Session ownership, parsing, and failure

`Session` retains its existing method signatures; `cancel` and `readtext` are
additive. A nonblocking operation lock rejects concurrent/reentrant callers.
`health=busy` is visible during operations. Cancellation uses a thread-safe event;
the owner checks it before and after bounded I/O and before the next byte. Close
waits for that owner and closes once. Closed-session mode records the last verified
mode for existing API consumers; every new session starts `unknown`.
`closed` is set only after transport close succeeds. Close events include an
explicit `outcome` (`closed` or `close-unknown`), so an attempted close is never
mistaken for confirmed release.

Transport exceptions, short/late writes, late reads (including empty reads),
unexpected echo/control/status/prompt, deadline, and interrupted I/O latch
`faulted`; no later write/retry is allowed. Every received byte is logged before
parsing, including late bytes and residual bytes after a reply. A pre-command
read detects already-arrived residual data without writing. Pending bytes are
never silently purged. Decode errors after a successfully framed shell command
reject that sample but do not imply transport uncertainty; the UI stops refresh.

Budgets: listen 2 seconds, sync 5, exec 30, input 5, retrieve/readtext 20; API
overrides must be within (0,60]. The absolute deadline includes transmission.
At 2 Mbaud every checked shell line (sync, exec, helper/program upload commands
and the mailbox readiness command) is typed in exact echo-credit windows of at
most eight bytes, with no per-byte 20 ms sleep: the Windows adapter's `F`
operation sends one window and returns its native echo in one exchange; other
transports write the window unpaced and read exactly its echo. At 115200 and
500000 baud, ordinary commands retain 20 ms per byte pacing, while Linux sync and
the mailbox readiness command keep the echo-credit transport, and
`Session.exec(..., echo_credit=True)` opts into it through the same guarded
operation and mode checks. Each window must match the exact bytes and 80-column
wraps before the next is sent, so at most eight typed bytes are ever unechoed,
and all command bytes must match before Enter, which keeps its pacing. Short,
late, missing, mismatched or extra echo faults at the first diverging byte,
without retry or Enter. Cancellation, residual-data refusal, guest quarantine
and ownership checks still apply. Echo credit never establishes command
completion: nonce, zero status and final prompt remain mandatory within the same
deadline. The readiness command retains healthy `NotReady` refusal and its
[identity/epoch checks](FILES.md#backend-and-authority). At 2 Mbaud the approved
Build Run line is typed the same way from its checked fresh prompt before its
paced Enter; other raw input is unchanged.
A transport's own bounded read/write may return after the deadline;
that operation is rejected and retained rather than accepted as late success.
Echo, body, status and prompt share one 1 MiB reply cap. Long shell commands
can exhaust the budget while typing. The relay's prelaunch identity probe uses
the separate [write and reply allowances](#relay-identity-probe-timing).

The strict echo profile reconstructs BusyBox's 80-column `CR CR LF` wraps counting
the configured prompt. For a nonempty line ending exactly at the right margin,
that last wrap already moves to column zero: Enter emits no additional newline.
Otherwise Enter emits `CR LF`. This follows BusyBox 1.37.0
`libbb/lineedit.c` (`put_cur_glyph_and_inc_cursor`, `goto_new_line`). The echo
must match those exact bytes before reply normalization. The receiver consumes
the complete exact echo before looking for the nonce-tagged status marker;
terminal wrapping may place the literal marker text from the command itself
at the start of an echo line. It then waits for the marker before recognizing
the final prompt, because
command output can itself contain a line beginning with the configured prompt
(for example, a `# ` comment). The status marker's leading newline remains
part of the reply, never part of the echo. It normalizes
only supported SGR colour codes and CRLF.
It is not a general VT terminal emulator. Changed prompts/columns, non-ASCII
output, background output, foreground interactive programs, or nonzero command
status fail conservatively. No echo fallback, blind retry, prompt guessing, or
reset follows failure. A closed host port does not establish an idle guest.
Live/workbench takeover and receiver bootstrap additionally persist guest
uncertainty across process restart. Their distinct shared per-port guest guard,
exact completion/clearance predicates and passive-only reconnect contract are
owned by [Persistent guest quarantine](LIVE.md#persistent-guest-quarantine).
CLI listen/status and TUI `/connect-passive` do not grant shell-write authority.

## Private Windows serial adapter

### Native link: the COM port

The native child reaches the UART cable through the pyserial COM port only.
There is no D2XX serial backend, `serial_backend` setting or
`--serial-backend` option. The adapter never loads `ftd2xx.dll` as a serial
backend.

**Saved settings compatibility.** An older settings file may still carry
`serial_backend`. The launcher still accepts the key when reading, so the
file loads, and `setup.load()` ignores it. On the first interactive app
start (`bin/n2l_app`), `setup.retire_serial_backend()` removes only that key
from the file. A saved `d2xx`, `auto` or unknown value then logs one console
note naming it and the COM port; a saved `com` is removed silently. The
note never repeats because the key is gone. The Doctor's TUI relaunch drops
an obsolete `--serial-backend VALUE` or `--serial-backend=VALUE` from the
recorded argv, so such a TUI still relaunches.

**Host requirement: FTDI LatencyTimer at 1 ms.** The FTDI virtual COM port
applies the registry LatencyTimer at every open, so a partial USB packet
waits up to that long. The Windows default is 16 ms, and changing it needs
admin rights (Device Manager > Ports > COMn > Port Settings > Advanced >
Latency Timer, 1 ms). At 16 ms a single bridge exchange takes about
15.7 ms. The console cannot read or set the timer through COM; the Doctor
reports the registry value read-only.

**DMA loads at 1 ms.** A 1 ms timer is supported for DMA loads only with the
host handoff guard: 20 ms after the hello and after `b`, the HAS host rule in
[`n2l_dma_transfer.py`](../../../src/nand2linux/tools/n2l_dma_transfer.py).
Without the guard, a 1 ms timer allows sub-millisecond `I`/`B`/`M` gaps,
and those loads lost the first frame. With the guard, 1 ms is physically
qualified for DMA loads on COM: 20/20 cold loads passed.

**COM receive loss at 1 ms and the VGA mirror.** On image v3-009 at a 1 ms
latency timer, COM bridge VGA mirrors lost board-to-host bytes: contiguous
runs of 63–357 bytes, and in one run the last 88 bytes of a frame including
`DONE`. The losses occurred while every host read had drained the driver
queue (reads returned fewer bytes than requested). The cause is below the
adapter's `read()` in the COM driver path, and not identified. The mirror
tolerates readout loss (stream client below). On the board, a COM 1 ms
VGA+JTAG soak ran 6553 frames with 10 dropped, 0 faults and 60/60 keys in
order.

**Driver queues.** After open, the child calls kernel32
`SetupComm(handle, 65536, 4096)` through its own ctypes binding. It does not
use pyserial 3.5's `set_buffer_size`, which ignores the BOOL result. A FALSE
result fails the open with the Windows error code. The child then reads
`dwCurrentRxQueue`/`dwCurrentTxQueue` back with `GetCommProperties` (a
FALSE result also fails the open) and reports them in the OPEN reply. The
read-back is reported, not required to equal the request, because a driver
may report other sizes; the board soak reported `[65536, 0]`.

- **Input queue, 64 KiB.** It holds 0.33 s of 2 Mbaud receive across host
  stalls, and the VGA mirror needs only receive. That the FTDI VCP also uses
  it as its USB IN transfer size is plausible (FTDI AN232B-04) but
  unverified here.
- **Output queue, 4096 bytes** (pyserial's default, firstmate decision).
  Every production DMA `D` frame is 4116 bytes, larger than that queue, so
  each chunk write blocks in `WriteFile` until the queue drains. The second
  in-flight chunk waits about 20 ms. The COM 1 ms 20/20 cold-load
  qualification ran with that pacing. A larger output queue would change
  every chunk's `D` return and the two-credit pipeline pacing, and it would
  need its own physical production-profile load before being called
  qualified.

**OPEN reply.** The child accepts `com` as its backend argument and refuses
any other value (including `d2xx` and `auto`) unopened. Without a backend
argument, the legacy test harness, it keeps the plain `OPEN <identity>`
reply. Its OPEN reply is `OPEN <identity> com queues=<rx>/<tx>`. The host
launches `com` and parses that form strictly: both decimal sizes, its own
identity token, nothing else. Any other reply, including the removed
`d2xx latency=1` and `REFUSED … d2xx …` forms, is an identity mismatch that
keeps the fail-closed ownership record. The host records `backend` (`com`)
and `com_queues`, adds them to the Session's `native-owner` event, and logs
one console line: "Serial link: COM port, driver queues rx N / tx M bytes".

[`test_n2l_console_com.py`](../../../src/nand2linux/tools/tests/test_n2l_console_com.py)
covers the COM link:
- the removed D2XX paths: no adapter code, setting, setup key or CLI flag;
- `SetupComm` rx 65536 / tx 4096, a FALSE result failing the open with its
  error code and closing the port, and the read-back sizes in the reply;
- the embedded child opening COM without loading a DLL, refusing `d2xx`,
  `auto` and unknown backends unopened, failed opens sending no reply, and
  the 4096-byte `R` bound;
- the host parser refusing every non-COM form while keeping the ownership
  record;
- saved-settings compatibility: each unsupported saved value replaced once, with the
  note for `d2xx`/`auto`/unknown only, other saved values kept, a file
  without the key untouched, the note logged once by `make()`, the Settings
  form having no serial-link radio, and COM opened from every entry point;
- the Doctor relaunch dropping the legacy flag.

This is simulated host evidence. Latency, throughput and DMA acceptance on
the board are separate.

### Adapter loop

`WindowsSerial` launches one explicitly named native interpreter using literal
argv, with one fixed embedded serial loop. No shell, server, socket, daemon,
generic RPC dispatch, second Session, or loader/shell protocol lives in the child.
The parent requests at most 256 RX bytes or exactly one checked-mode TX byte.
Live Pump requests one nonblocking native `R/256` at a time with a single
2.0-second host IPC budget for admission, driver-read marker and reply, clamped
to its existing lease or STOP/END authority. Direct-serial Pump reads retain
their 1.0-second bound. An adapter
timeout is an unknown target state and latches the existing no-replay fault;
the Pump records one bounded `live-read-fault` event with request timing and
the previous successful read. This budget does not alter guest lease lengths,
console-frame wire bounds, or checked-shell/loader/bridge read deadlines.
The private native R reply is `R` (request admitted), `D` (driver read returned),
then the usual u16 length and 0..256 data bytes. Host and native adapter are
launched from the same embedded source. All stages use the caller's one
absolute deadline; a missing/wrong/late marker or truncated packet latches
unknown ownership without retry. Timeout errors name the phase and count
partial reply-header/body bytes. A zero-time stdout readiness check at timeout
is diagnostic only and never consumes or accepts late data. A fully received
body returning after the deadline is passed to the existing caller, which
retains its raw bytes and faults; the adapter does not discard that evidence.
The physical late-marker observation was for `D` (`native-read`) after `R`
admission, so it cannot by itself separate driver latency from host scheduling.
The native2.0s bound matches the existing non-Y adapter cap; it does not extend
the host or guest lease, add a per-phase deadline, or permit replay.
Live mode adds private X for1..256 bytes with a caller completion budget capped
at500ms, returning the actual u16 count. The native child requests0.5ms gaps
between bytes under that absolute deadline; it does not retry a short write.
This pacing contract changes only requested spacing, not the128-byte frame bound,
85-byte file fragment, negotiated one-credit deployed policy, timeout or no-replay contracts. Fake-clock checks
prove requested gaps and deadline prefixes, not Windows scheduling or FPGA
receiver capacity. Physical throughput/latency acceptance remains required.
The per-byte
write bound stays `min(0.1s, remaining budget)`, but the child assigns pyserial's
`write_timeout` only when that bound changes: every assignment reconfigures
the open Windows port (SetCommTimeouts/SetCommState), which is a per-byte driver
call with no protocol purpose while the bound is constant. Pacing, deadline
checks and short-write handling are unchanged. Subsequent
byte I/O is refused on uncertainty while cooperative close remains possible.
Mailbox Files adds private `P`: one ordered host-bridge packet sequence per
native exchange. The request is `P`, u16 length (24..4096), u16 completion
budget (1..1500 ms), and 1..64 items. Each item is one CRC-valid 16-byte
READ, WRITE, READ_BURST (1..64 words) or version-2 WRITE_BURST header, then a
big-endian u32 mask and u32 expected value. A WRITE_BURST header is followed by
its CRC-valid payload. The child validates the whole request before writing
any byte; a malformed request exits the child, which is unknown ownership.

Items run strictly in order. Each header or admitted payload is one driver
write. Each phase has its own immutable 1 s deadline, capped by the batch
budget. The child reads RX with the host splitter's framing and escape rules
and takes the first reply with the item's sequence number, discarding
unrelated replies. A reply that arrives after its deadline is not accepted.
The child checks the same fields as the host. Every item needs status OK, the
same address, burst 0 (READ_BURST: the requested burst) and, for WRITE, the
echoed data. WRITE_BURST sends its payload only after the exact BULK_READY
(status `0C`, same address, burst 0, byte_en 15), then needs a completion with
status OK and the same fields. After each item the child also checks
`data & mask == expected`.

The reply is u16 completed-item count, u8 code, then every RX byte read in
this exchange (at most 16384), including console text. Codes:

| Code | Meaning | Item at the completed count |
| --- | --- | --- |
| 0 | All items completed. | None. |
| 1 | The mask condition was not met; the sequence stopped. | Sent and answered. |
| 2 | A reply was refused or mismatched. | Sent and answered. |
| 3 | No reply before the phase deadline. | Sent in full; outcome unknown. |
| 4 | A write was short or late. | Partly sent; latches the close-only wire fault. |
| 5 | The RX bound was reached before the reply. | Sent in full; outcome unknown. |

No item after the stopping item is sent, and nothing is retried. The host
allows 100 ms beyond the budget for the framed reply. It rejects a reply whose
count exceeds the items, whose code is unknown, or whose code 0 does not match
a full count. Such a reply is unknown ownership. The host retains all RX,
rechecks every reply with its own splitter, logs only the bytes that were sent,
and gives back the sequence numbers of unsent items. Codes 3 to 5, and any
host/native disagreement, fault the Session without replay.
[`test_n2l_mailbox_batch.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_batch.py)
runs this source in process against the bridge packet model and runs the full
embedded script once for framing.

Explicit loader mode adds bounded L/S as specified above; pending RX stays in
the parent Session. A write response
is emitted only after native pyserial returns its write count. The TUI and the
CLI open at 2000000 8N1 by default: the selected N2DMA image identifies,
loads, runs Linux and serves the host bridge at exact 2 Mbaud, and the
selected DTB keeps Linux and its host services there. Explicit
`--baud 500000` or `--baud 115200` selects a legacy N2L1/PMON initial rate;
no flag discovers or negotiates the board rate.

Recovery contract: a host that opens the 2 Mbaud-only DMA fit at a wrong rate,
or any failed identification, leaves the boot handoff in sticky `FAILED`. It
sends no reply and never releases the engine. Recovery is a remote SOF
reprogram through the console's USB-Blaster `pipeline.program`, then a fresh
2 Mbaud `I`; no KEY0 or power cycle is needed. The confirmed `/dma-load` plan
carries this text in its `recovery` field, and a failed DMA transaction
reports it in the status identity note.
The same owned 2 Mbaud session may enter VGA/keyboard bridge and
Files mode after strict Linux sync. Each mode retains its checked claim,
bounded operation, checked release and no-replay behavior; changing the UART
rate does not relax guest service deadlines. Frozen N2L1 and the qualified
PMON 500 kbaud profile remain explicit rollback inputs; selecting either
requires its own matching SOF, ROM and images. A failed high-rate exchange
never silently falls back to them.
DTR/RTS false before open, zero read timeout, 0.1-second write timeout are shared with
direct serial. POSIX direct serial requests exclusive opening; Windows serial
uses the native driver's exclusive port handle.

Pipe I/O is nonblocking with a 2-second exchange bound and 5-second startup bound.
Only native Y console-frame writes use a separate maximum2-second combined
pipe-admission/receipt allowance plus their unchanged 500ms plus20ms per
encoded A5 wire budget. Pipe admission cannot consume the reserved wire
interval. Y passes its native wire budget independently of the host receipt deadline;
the latter is capped by the current six-second host lease. Admission requires
both budgets to fit the remaining lease, with5.06s conservative headroom plus
50ms dispatch margin before queued application work is consumed. A missing,
truncated or late Y receipt leaves delivery unknown, even if stdout becomes readable when timeout is
observed; no write is replayed. The native count/fault flag still rejects
short or over-budget writes, including a full byte count with fault set.
Startup returns actual Windows PID, `GetProcessTimes` creation timestamp, and a
per-launch random token. The parent records that identity in a per-COM exclusive
ownership file under the repository's shared ignored `workdir/n2l-console-owners`.
The shared path prevents another worktree or output directory from bypassing
the guard. All normal evidence stays in the active worktree.

Close sends a private close request and requires `CLOSED` with the same identity,
emitted only after native `Serial.close()` returns, followed by bounded successful
child/proxy exit. Only then is the ownership guard released. A WSL interop PID,
its exit, or a kill alone is not native serial-release evidence. Missing startup,
I/O timeout, wrong identity, missing close acknowledgement, or exit timeout leaves
ownership unknown and the record intact. Subsequent invocations refuse to launch.
EOF is sent to encourage cooperative child exit, but never clears uncertainty.
No automatic native kill is implemented. Only firstmate's independent native
PID/start-time and port-release verification can resolve such a record; do not
remove it merely because a Linux PID disappeared. These paths are fake-tested;
bounded physical WSL/native startup and close have also been observed by the
firstmate. Such observations do not establish release for another session or
replace the per-session close checks.

## Relay identity probe timing

The shared [live entry](../../../src/nand2linux/tools/n2l_live_session.py)
used by live and workbench bounds the shell identity/capability probe in two
phases. `IDENTITY_WRITE_SECONDS` allows 30 seconds for command transmission,
including its terminating newline and pacing. Only successful completion before
that deadline starts `IDENTITY_REPLY_SECONDS`, a separate 30-second allowance
for the exact echo, identity/capability output, zero status and original prompt.
The existing `_command` continuation preserves the echo and normal reply parser;
it checks the original write deadline before granting the reply allowance.
The maximum combined allowance is 60 seconds. Missing replies fault within the
reply bound. Short or late writes, including final-byte pacing crossing the
write deadline, fault without reply continuation or retry. Identity/capability
mismatches still prevent relay launch.
The reply allowance covers guest-side ELF SHA256 on the 12.5 MHz CPU; selecting
the wrong console-input contract still fails identity even if the reply arrives
within the allowance.

The checked host-area setup commands in workbench entry use the same separate
30-second typing and 30-second reply allowances, each anchored to that command's
accepted newline. Long mount checks must not consume their reply allowance while
being typed. Workbench plans also expose `host_area_write_seconds` and
`host_area_reply_seconds`, bound into the exact confirmation digest. A failed
step stops before the next command or persistent relay launch, with no retry.
Live/workbench activation plans omit standalone program `whole_seconds` and
`command_seconds`: activation uses these explicit phase bounds, then renewable
lease bounds, rather than an inherited whole-process timeout. Standalone program
and receiver-upload plans retain their own enforced limits.

Both live and workbench activation plans expose `identity_write_seconds` and
`identity_reply_seconds` and include both values in the exact confirmation
digest. These budgets apply only to the prelaunch identity and host-area checks; relay launch,
leases and other command budgets keep their existing
contracts.

The [live Session tests](../../../src/nand2linux/tools/tests/test_n2l_live_session.py)
and [workbench Session tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_session.py)
exercise 25-second identity typing and 20-second host-area typing, each followed
by a six-second reply with a fake clock,
bounded absent replies, short/late writes without continuation or replay,
identity/capability rejection and confirmation binding for both budgets. The
existing core tests retain exact echo/status/prompt rejection coverage. These
are offline transport tests, not physical timing evidence.

## Text-memory and shell-mirroring contract

The [canonical memory map](../../../src/nand2linux/cfg/memory_map.yaml)
owns the address: `0x30001000`, 2400 visible cells / 600 little-endian words,
80x30 row-major. The legacy `0x20001000` aperture is not selected. The helper
maps one 4096-byte page with `PROT_READ`, reads only the first 2400 bytes via
600 volatile `uint32_t` accesses, then unmaps and closes. There are no writes or
font reads. It emits `VGA-TEXT-BEGIN 600`, exactly 600 `0x%08X` lines, and
`VGA-TEXT-END`. Acquisition errors emit no frame; output failure can truncate a
frame and must be rejected by the host. Both unmap and close are attempted.

`grid_hex` preserves every code; cell `4i+k` is bits `8k..8k+7` of word `i`.
`sha256` covers all 2400 bytes. `rows_grid` uses one `·` for each nonprintable
code; `rows_escaped` preserves those codes as `\xNN`. This is a sequential
memory sample, not atomic capture, font reconstruction, or physical raster proof.
Ordinary `/dev/mem` read/dd is not a validated path for this MMIO mapping; the
helper uses mmap. Firstmate's bounded helper/text/live evidence verifies this
route on the retained destination; it is not portable device discovery.

UART shell output and VGA memory can differ. The retained load001 rootfs inittab
requests `script -qfc "/bin/sh -l" /dev/tty1`, but falls back to a serial-only
shell if PTY/script setup fails. Kernel console messages on VGA do not prove
shell mirroring. Firstmate must establish the selected image's inittab, PTY and
script applicability and separately witness a harmless command in actual cells.
The software003 artifact precheck describes a different recipe with that wrapper
and `n2l-vga-export`; it is source/artifact evidence, not a running-board identity.
The software002 readback is prebuild only. Old load002 reached Linux/VGA boot
messages but failed echo/status/prompt acceptance; it is not a successful console
operation. The TUI does not require that exporter or a kernel/rootfs rebuild.

## Helper build and bounded upload plan

### Text output profiles

`Session.readtext(helper, budget=20, *, text_output='stdout')` preserves the
existing positional arguments and stdout behavior. CLI and TUI expose the same
`--text-output {stdout,uart-ttyS0}` choices. Unknown profiles are rejected before
transport I/O (before connection for CLI/TUI); no arbitrary device path is
accepted. The CLI's nondefault profile applies only to `readtext`. The TUI uses
its configured profile for `/readtext` and every bounded `/refresh` sample.
Results retain `text_output` and the TUI's provenance identifies UART routing.

`stdout` sends the frame through the shell's existing stdout. When that stdout
is a script PTY mirrored to VGA, the frame's 600 word lines also reach VGA and
pollute subsequent samples. `uart-ttyS0` instead executes exactly:

```sh
test -c /dev/ttyS0 && test -w /dev/ttyS0 && /tmp/NAME/vga_text_read > /dev/ttyS0
```

Only the validated helper path varies. The short-circuit guards precede helper
execution/redirection and fail the normal checked shell operation if the device
is absent, not a character device, or not writable. The common Session adds its
unchanged status marker outside the redirection. Command echo, helper stderr,
ordinary output, status and prompt continue through the script PTY. No termios
changes, extra reader, background writer, new ELF, kernel or adapter are needed.

This is an explicit **current nand2linux platform** profile, not UART discovery:
the retained rootfs runs `script -qfc "/bin/sh -l" /dev/tty1` on ttyS0; its DTB
selects serial0/ns16550a at 0x10000000, 500000n8. Linux's 8250 driver names that
node ttyS0 (major4, minor64). Root must establish that this platform/mirroring
profile and the verified helper still apply; the per-call guards do not prove
image identity or device major/minor. BusyBox script puts the outer UART in raw
mode; the direct helper frame can use LF while PTY echo/status retain CRLF.
Existing exact echo/status parsing and supported newline normalization remain
unchanged. No new permissive parser or ordering fallback is introduced.

Payload and echo/status travel through different guest paths. The retained root
probe succeeded in two separate CLI sessions and showed the ordinary marker
retained without new frame-hex pollution; that is bounded evidence, **not a
guarantee of ordering for every schedule**. Payload overtaking echo, nonzero
status, missing prompt or timeout faults the Session without retry. A malformed
frame after a complete successful shell exchange rejects the sample under the
existing decode contract. The TUI retains its previous grid and stops refresh.
Instrumentation command echo/status still alter VGA; do not claim a completely
nonpolluting observation or universal regular-refresh readiness.

For a separately scheduled operation on the verified retained platform:

```sh
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --prompt 'Pe10911fa> ' \
  --nonce 87ca0501 --mode linux --text-output uart-ttyS0 \
  --output workdir/console-readtext-87ca0501 \
  readtext /tmp/n2l87-87ca0201/vga_text_read
```

Use the same `--text-output uart-ttyS0` option with the TUI's explicit `--helper`.
The command is an invocation example, not automatic physical authorization.

### Source build and deployment

No compiled helper is distributed or automatically deployed by these tools. `readtext` requires
an explicit `/tmp/NAME/vga_text_read`; it never builds, uploads, or chooses one.
`upload HELPER_ELF APPROVED_SHA256` is explicitly limited to an independently
reviewed VGA helper artifact, not a generic file uploader. Small programs instead
use the separate upload-program/run-program profile above. The helper API remains
`Session.upload_helper(data: bytes, expected_sha256: str)`.

Before opening either serial backend, the CLI reads at most 32769 bytes, checks
the approved SHA256 and static ELF32 little-endian RV32 ILP32 applicability:
flags 0, bounded tables/segments/sections, executable aligned entry, no dynamic
segment/interpreter or writable executable segment, 4096-byte load alignment,
non-executable stack, uncompressed code and the exact reviewed Clang RV32IMA /
Zicsr / Zifencei / 16-byte stack attribute profile. Other producer profiles are
unsupported. These checks establish ABI applicability, not program semantics;
the supplied hash must come from independent helper review. The same immutable
bytes are revalidated by Session and transferred. The CLI retains `helper.elf`
and `helper-provenance.json` (local source path, size, SHA256, ELF entry/profile,
chunk count and guest destination) before opening the port, alongside normal
raw logs/events/results. Invalid artifacts return usage exit 2 without a port open.

After root schedules a reviewed deployment, the invocation shape is:

```sh
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 \
  --prompt 'Pe10911fa> ' --nonce 87ca0102 --mode linux \
  --output workdir/console-helper-87ca0102 \
  upload "$HELPER_ELF" "$APPROVED_SHA256"
```

The shown prompt is the retained load01 prompt including trailing space; root
must confirm it still applies. The nonce selects the fresh guest directory;
an existing directory refuses deployment, never resumes or overwrites it.

Pin the firstmate-selected destination recipe before compiling. The retained
load001 recipe is `a0478285106edccd33c9292e45f33a6a458541fc31e5ed575fea9ae2b8043ad7`;
its rootfs hash is `cffd240ebd742c3e6a962104eb8c4723b4e6e8bcc01bd225c60aeb3d7eece1ac`.
Read-only inspection of that archive found BusyBox hash
`4dc4f0b1025c0d14da9b39a5a17f657676786b6d29d230925b96dfd46c477af3`, ELF32,
little-endian, RISC-V machine 243, flags 0. This verifies historical ABI only.
It does not select those platform artifacts or prove a toolchain is available.

The [destination Buildroot defconfig](../../../src/nand2linux/sw/linux/buildroot/configs/nand2linux_defconfig)
requires RV32IMA, ILP32, no compressed/floating-point instructions and static
userspace. Its historical Buildroot compiler is unavailable. The helper instead
uses the explicitly pinned local Clang/LLD Linux target and a minimal
freestanding backend in the same C source; the default libc backend shares its
acquisition and framing logic. No target libc, sysroot, firmware or kernel build
is needed. Bare-metal `riscv64-unknown-elf-gcc` remains excluded.

The [helper build document](../../../src/nand2linux/sw/vga_text/README.md) owns
the exact tool hashes, command, primary Linux/musl ABI sources and ELF checks.
RV32 mmap2 takes `0x30001` in 4096-byte units; libc mmap still takes the byte
offset `0x30001000`. Reads and output framing are unchanged. Short writes are
completed with bounded progress; zero/error stops without retry. Retain compiler,
linker and source hashes, versions, exact argv, selected destination recipe,
ELF headers/attributes and output SHA256. Every compiler command is bounded to
30 seconds. Source builds and fake tests establish no target execution claim;
deployment and actual memory readback require separate firstmate scheduling.

For a separately scheduled upload, use only the existing healthy verified
Session and a fresh guest directory `/tmp/n2l87-NONCE`. Preflight available
BusyBox `base64`, `sha256sum`, and `wc`; no assumption from another rootfs.
Three checked commands decode a known base64 string and verify its count/hash,
before a single checked `mkdir -m 700 ... && : > .../helper.b64` command.
Limit the binary to 32768 bytes, split into at most 171 chunks of 192 binary
bytes encoded as at most 256 base64 characters. For each chunk, use one checked
`printf '%s' 'BASE64' >> /tmp/n2l87-NONCE/helper.b64` command with a 15-second
deadline and the normal exact echo/status framing. Do not change echo settings.
Decode into `helper.part` only after all chunks succeed. Require exact `wc -c`
and `sha256sum` equality with the host artifact before a separately checked
`chmod 500` and rename to `vga_text_read`. Limit the whole transfer/verification
sequence to 180 commands and 2700 seconds; a size/command/time excess refuses
the plan, never silently increases the budget. No retries, implicit resume,
execution, or cleanup on failure. Leave partial files as evidence; never touch
rootfs/kernel or overwrite an existing destination. One Session operation owns
the entire transfer lock, including capability checks and finalization. Each
Linux operation (`exec`, `input`, `upload_helper`) rechecks verified mode after
acquiring the operation lock and before operation events or transport I/O; an
intervening raw input cannot invalidate a pre-lock check and permit more bytes.
A mode change in that interval refuses the operation and faults the Session.
Each upload command gets at most 15 seconds and the remaining total deadline, with a unique
marker. At the maximum size, 171 chunk commands plus 8 other commands total
179 (180 including the CLI's preceding sync). Any unexpected body, nonzero
status, count/hash mismatch, transport error, deadline or cancellation faults
the Session and prevents all later writes. Partial files remain evidence;
disconnect only closes the host transport. A final explicit readtext invocation
is a distinct acceptance step. Physical deployment remains a firstmate gate.

## Offline verification and remaining gates

```sh
timeout 30s python3 -B -m unittest \
  src.nand2linux.tools.tests.test_n2l_console \
  src.nand2linux.tools.tests.test_n2l_console_upload \
  src.nand2linux.tools.tests.test_n2l_console_text_output \
  src.nand2linux.tools.tests.test_n2l_console_tui -v
python3 -B src/nand2linux/tools/n2l_console_tui.py --plan
workdir/dashboard/venv/bin/python -B -W error -m unittest src.nand2linux.tools.tests.test_n2l_console_app
```

Tests cover strict echo/colour, all 2400 decoded cells, malformed/truncated
samples, wrong mode, short/late/empty I/O, residual bytes, fault stickiness,
concurrent owner refusal, cancellation between bytes, close waiting for owner,
failed direct-serial close retaining its owner and refusing reopen without retry,
connect cancellation, reconnect without replay, bounded refresh, stale cells,
terminal control escaping, and native ownership acknowledgement/timeout/orphan
simulation. Upload tests cover maximum-size chunk/command bounds, actual helper
bytes on fake transport. The dedicated `test_n2l_guest_guard` suite covers
restart after native close, durable pre-write creation, malformed/concurrent
guards, passive-only reconnect and exact live/receiver handoff clearance. Other
console fixtures are portless and never create physical-port guest guards.
Upload tests also cover corrupt/truncated/interrupted transfers, absent
capability, occupied directory, cancellation, deadline and sticky no-later-write
behavior; CLI invalid ELF/hash/size rejection occurs before port open.
Text-output tests cover default/profile dispatch through CLI/TUI, invalid
profiles before I/O, missing/nonwritable nodes, helper nonzero status, payload
overtaking echo, truncated/reordered frames and stale-grid/refresh-stop behavior.
The embedded adapter loop runs only under Linux with a fake serial
class; no native interpreter or device is launched. `test_n2l_console_tui`
also covers the F2-F5 bridge permissions (quarantine opens read-only first,
listening never clears it, an unresolved native owner blocks everything) and
the `n2l_tui` compatibility entry delegating to the Textual app; the launcher
PTY test opens the disconnected app through `bin/n2l_tui`. The helper's focused host/fake tests and
target ELF checks are specified in its build document: exact words/framing,
both backends, acquisition/cleanup failures, short/zero/error writes and static
RV32 ELF bounds. Target mmap behavior, native serial lifecycle, shell/mirroring,
upload/hash verification and physical text readback have separate bounded
firstmate evidence. They are not claims from offline tests or approval for a
new device session. Current [live limitations](LIVE.md#acceptance-evidence)
include long-session resync and callable quarantine recovery; short-session
success does not establish those capabilities.

## Standalone HOST browser and build backend

Implementation: [n2l_workbench.py](../../../src/nand2linux/tools/n2l_workbench.py).
Verification: [test_n2l_workbench.py](../../../src/nand2linux/tools/tests/test_n2l_workbench.py).
These standalone APIs import no console/transport code. The TUI consumes them
through a separate local worker; guest transfers and Run are separate workflow gates.

`browse(path, offset=0, limit=100)` returns sorted HOST entries and total count.
Pages contain at most200 entries; directories above4096 entries are rejected.
Kinds distinguish files, directories, symlinks and special files. Display names
escape control characters; filenames remain literal filesystem arguments.
`HostBrowser` adds directory navigation and single `.c` selection; failed new
selection clears the previous candidate. It never opens special files or follows
selected leaf symlinks. Selection reads at most1MiB with nonblocking/no-follow
open and descriptor checks. These are ordinary trusted HOST operations, not a
host or guest sandbox. Sources stay editable in external tools.

`plan_build(source, sdk_manifest, output)` is inert: it reads/validates inputs
and returns the exact argv and source/SDK identities without creating output
or invoking a compiler. `build(plan, cancel=threading.Event())` is an explicit
host-only action. It revalidates identities, creates a fresh canonical directory
under this worktree's `workdir/`, snapshots source as `hello.c`, and writes
`plan.json`, bounded `diagnostics.log`, `hello` and `result.json`. Existing output
is refused. The initial profile supports one translation unit with SDK headers;
project-relative header trees, build scripts and custom compiler flags are not
supported. No stale artifact is substituted after failure.

### Local SDK manifest

The schema is a JSON object with these fields:

| Field | Contract |
| --- | --- |
| `schema` | Integer1 (normalized SDK) or integer2 (pinned internal links). Booleans are invalid. |
| `target`, `abi`, `isa`, `compiler_kind` | `riscv32-linux-musl`, `ilp32`, `rv32ima_zicsr_zifencei`, `gcc`. Schema2 also accepts target `riscv32-buildroot-linux-musl`. |
| `root` | Canonical absolute path to a provisioned SDK. Local manifests and machine paths stay in workdir. |
| `sysroot` | Canonical relative directory below root. |
| `files` | Exact mapping of every SDK regular file's relative path to SHA256; manifest itself may be inside root and is excluded. At most50000 files, each at most512MiB. |
| `symlinks` | Required in schema2: exact relative link name to literal relative target mapping, at most50000 entries. Schema1 rejects all links. |
| `roles` | Relative paths resolving to pinned files for `compiler`, `linker`, `assembler`, `cc1`, `stdio`, `libc`, `libgcc`, `crt1`, `crti`, `crtn`, `crtbegin`, `crtend`. Tools must be executable; stdio/libc/crt1 must resolve below canonical sysroot. Schema1 also requires crti/crtn below sysroot; schema2 permits GCC runtime copies inside the pinned SDK. |
| `provenance` | Nonempty provenance record supplied by provisioning, naming source/config identities and real compile validation evidence. |

Every inventory file is hashed before use. Schema1 requires a normalized
installation with no symlinks. Schema2 verifies a raw Buildroot host tree without
relocation or modification: directory links are inventoried but never traversed;
each literal target must match and resolve within the SDK root. Absolute targets,
escaping links and loops reject the SDK. Internal dangling guest filesystem
links may remain inventoried, but no tool/runtime role may resolve to one.
Compiler invocation retains its selected alias path because Buildroot's wrapper
uses argv[0] to find the corresponding real compiler. Missing, extra, changed or
special files reject the SDK. A manifest is trusted provenance plus integrity
evidence, not authentication or proof that its tools implement C. Real
stdio/runtime compilation and upstream build-warning disposition remain separate
provisioning gates. No complete eligible SDK is shipped with this backend.
The [pinned SDK qualification record](SDK_QUALIFICATION.md) owns exact accepted
upstream-warning exceptions and their limits; it does not qualify target execution.

### Compilation and ELF profile

The fixed GCC argv selects RV32IMA_Zicsr_Zifencei, ILP32, C11, static/non-PIE,
no relaxation, debug-only linker stripping (`--strip-debug`), warnings as errors
and non-executable stack. Debug sections inherited from pinned static libraries
are not transferred to the guest; this is not `--strip-all`, a source optimization,
or a change to the runtime ABI. The fixed flag is visible in both CLI and TUI
Build plans; no custom flag or post-build artifact replacement is accepted.
Qualification compares fresh unstripped and stripped builds with the same pinned
SDK/source: entry, all program headers, allocated section layouts/content and
LOAD bytes must match, except ELF section-directory fields `e_shoff`, `e_shnum`
and `e_shstrndx` at byte ranges32..35 and48..51. Non-debug symbols remain available.
This source/tool qualification does not establish target execution.
Explicit SDK sysroot
and tool search directories avoid accidental PATH-based cross-tool selection.
The compiler receives literal argv with `shell=False` behavior, a clean minimal
environment (no inherited include/library/compiler-prefix/preload overrides),
`SOURCE_DATE_EPOCH=0`, and TMPDIR inside its fresh output. The process runs in
its own group, bounded to30 seconds and64KiB combined diagnostics. Cancellation,
timeout, excessive diagnostics and nonzero exit fail and terminate that owned
group; no existing application or console process is signalled. Diagnostic bytes
are retained as bytes; consumers must escape controls when rendering them.
Success requires a final cancellation/deadline check after EOF, process polling
and owned cleanup. Finishing exactly at the deadline fails; a final empty read
or rc0 cannot bypass the bound. Nonzero compiler status remains failure.

ELF validation requires ELF32 little-endian RISC-V EXEC, flags0/soft-float ILP32,
bounded/consistent header tables, no PT_INTERP/PT_DYNAMIC, readable nonoverlapping
LOAD ranges with matching file/virtual offsets within4096-byte Linux pages
(including when ELF `p_align` is0 or1), no W+X, a four-byte-aligned entry in
file-backed executable memory and an explicit
non-executable GNU stack. File size is at most256KiB; sum of LOAD memory sizes is
at most1MiB (not a total runtime heap/stack guarantee). Exactly one valid RISC-V
attribute section must declare RV32IMA with optional Zicsr/Zifencei. It also
accepts binutils' explicit implied subset labels Zmmul1.0 (already in M),
Zaamo1.0 and Zalrsc1.0 (already in A), in that canonical order, with M and A
still mandatory. These labels add no ISA requirements to the selected profile. The
initial parser accepts file attributes for arch,16-byte stack alignment and
unaligned-access indication; unknown extensions/attributes fail closed. ELF
attributes do not prove every instruction matches them: pinned toolchain/runtime
provenance and later target acceptance are required too.

A source change before or during compilation rejects the result; failed jobs
retain a failed result record and diagnostic evidence, never an eligible artifact.
Compiler fixtures in unit tests are explicitly fake, not proof of libc support.
No build result grants upload/run permission or claims FPGA execution.

### Offline commands and acceptance boundary

```sh
python3 -B src/nand2linux/tools/n2l_workbench.py --help
python3 -B src/nand2linux/tools/n2l_workbench.py browse src/nand2linux/sw
python3 -B src/nand2linux/tools/n2l_workbench.py plan /absolute/path/hello.c \
  --sdk workdir/sdk.json --output workdir/hello-plan-001
python3 -B src/nand2linux/tools/n2l_workbench.py build /absolute/path/hello.c \
  --sdk workdir/sdk.json --output workdir/hello-build-001
 timeout 60s python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_workbench -v
```

Plan/build examples require a separately provisioned SDK and selected source;
help/browse and tests require no SDK, UART or FPGA. Errors return nonzero JSON
status. Tests cover directory paging/types/control characters/navigation,
selection invalidation, SDK hash/inventory/path/profile rejection, exact internal
link preservation and mutation/escape/loop rejection, implied-ISA subset checks,
literal argv including the fixed debug-only linker profile,
clean environment, source staleness, compiler failure/timeout/cancellation/log
bounds and invalid target ELF. Process tests launch only Python fixtures.
Real static-musl SDK qualification, binary guest transfer faults,
explicit Run/exit status and firstmate physical acceptance remain separate workflow
gates. Video/resync/recovery and loader acceptance are not completed here.

### Textual console app (dashboard styling)

[n2l_console_app.py](../../../src/nand2linux/tools/n2l_console_app.py) is the
dashboard-styled human UI: a Textual 0.89.1 application (pinned with the
[dashboard requirements](../../../tools/dashboard/requirements.txt), palette in
`n2l_console_app.tcss`) with three shared regions: one row of bordered
status/action buttons three cells tall with centered labels, one borderless RX/TX/status line, and a three-row bordered tab bar (Terminal,
Files, Build, VGA). The active tab has a distinct border, fill and bold label;
keyboard focus adds a separate highlight. No extra underline row is reserved.
Content takes the remaining height above a single
context-sensitive shortcut line. There is no separate masthead, control row,
bottom action bar or reserved empty alert row. Terminal keeps a persistent
one-line command input; Files retains its existing `:` command access.
Opening a group is inspection only. Actions remain separate selections inside
its popup, with unchanged admission, confirmations and dispatch.

It is presentation only: it polls the existing
`Controller` and local `Workbench` every 50 ms on a Textual timer, never touches
the transport, and forwards `/` lines to `Controller.command` and `:` lines to
`Workbench.remote_command`. `--plan` and
`--smoke-test` work without a device; `--plan` also works without Textual. When
Textual is missing the app re-executes itself once through
`workdir/dashboard/venv/bin/python` (checkout or common git dir) and otherwise
fails with one actionable line, never installing anything. `bin/n2l_app` (alias
`bin/n2l_tui`) launches it through the [launcher contract](../launchers/SPEC.md)
with the guided setup; `n2l_console_tui.py --plan` stays an offline plan and its
`--interactive`/`--port` form starts this app.

Connection actions are in the UART popup; Linux exposes Sync and existing
shell actions; VGA exposes mirror controls. The Control popup contains Take
control, Follow and Activity, while its top button always identifies TUI/CLI
mode. Fixed `<` and `>` buttons navigate a horizontal window across the five
status groups and distinct Doctor, Settings, Help and Quit buttons; Control
stays visible. Activity opens a centered bordered window: its bounded event
snapshot groups newest commands first by sequence, keeping related details
chronological within each group. Each repeated interaction starts its own
command group; CLI request identities correlate interleaved details. Audit storage and event cursors remain
chronological. The snapshot scrolls independently of the title, `Q or Esc to close` hint and
three-row Close button. Q, Esc and Close dismiss only the window; ownership,
device operations and the underlying selected tab remain unchanged.
Help, Settings, stage details and confirmation dialogs also keep their exit
controls outside scrolling content. File Preview has a separate visible exit
hint and Close button. Inspection windows use Q/Esc/Close; confirmation-only
dialogs use Q/Esc/Cancel. Settings and file-conflict forms use Esc/Cancel so
`q` remains ordinary text in their input fields. Initial setup labels the exit
Quit because leaving that first screen exits the application. Dialog button
rows fit narrow terminals, including the Cancel target.
Opening any top button only inspects its popup, including Doctor,
whose existing action requires a separate explicit selection. View remains accessible as the existing
presentation-reset action. Existing F2–F5, F6, F9 and other shortcuts retain
their behavior. Unavailable actions remain visible and disabled, with a short
reason from the current shared action gate; full details stay inspectable.
A Sync button (also Ctrl-S) issues exactly `/sync` and is
enabled only on a connected, idle, non-live, healthy (`ok`, so neither passive
nor quarantined) session that is not `live_blocked`; the Controller and Session
preconditions still apply behind it. Keys `1`/`2`/`3`/`4`, or a mouse click, select Terminal, Files, VGA,
or Build respectively. F9 reaches Settings. The Files tab has two
persistent panes and no section-activation keys. `/` and `:` still focus the
command box outside keyboard mode; the finite CLI action registry and
[Files workspace contract](FILES.md) own file actions. Checking a row does
not send a board command. Terminal starts without command-box focus.
Ctrl-] outside keyboard mode requests the graceful relay STOP (bridge: the
token release) in live mode.

**Terminal tab (1)** contains the bounded controller log and a persistent
one-line command input. It has no duplicated VGA status card or action bar.
The common status line carries RX/TX and the current status; the tab bar or
key 3 reaches VGA. No mirror or Linux keyboard input lives on Terminal.

**VGA tab (3)** renders all 80×30 actual character cells at 1:1, including
blank cells and rows. The bordered Mirror remains 82×32 within a scrolling
pane; a small window scrolls rather than trimming or rescaling guest content.
Shared navigation and ownership remain visible. The area above the mirror has
one-line Live/Stale and measured FPS telemetry beside three-row Start/Stop
mirror and Keyboard on/off buttons. Start invokes the existing Start screen action (F6); Stop mirror is
the existing Return action with its existing confirmation and checked
STOP/release behavior. Keyboard uses the existing input-mode gate. Merely
entering this tab or opening the VGA group touches no device.

The VGA popup owns the detailed path, frame age/count, sample provenance,
viewport dimensions, input count, bridge token/PING and prerequisites. These
facts retain their original meanings: FPS is measured over the last three
seconds, counters are per mirror session, and bridge input counts queued
scancode source bytes. Live/stale and keyboard mode stay immediately visible
without requiring the popup. The mirror title remains ACTUAL VGA TEXT,
LAST VGA / STALE, or KEYBOARD → FPGA · Ctrl-] leaves, as appropriate.

Faults or UI errors highlight the relevant group and replace the ordinary
status summary with a bounded short message in the same one-line status area.
Full fault/error text is available in group details. Colour is accompanied by
text or a state glyph. No additional alert row consumes content height.

**Keyboard mode** is the only path for host keys into Linux. Enter it by
clicking the mirror or pressing `K` on the VGA tab; it needs a running mirror
whose Linux program accepts input (`Controls.active` on a writable, not
passive, session; a live relay with an IDLE child refuses with the `:reserve`
hint). Inside, the mirror is the focused widget and stops every key event, so
no App binding, tab digit, F-key, `/`, `:`, Tab or Ctrl-Q fires: **every** key
— printable characters, Enter `\r`, Backspace `\x7f`, Tab, Escape, arrows,
Home/End, PgUp/PgDn, Insert/Delete, Ctrl-A..Ctrl-Z including Ctrl-C, Ctrl-Q and
Ctrl-S, F1-F12 as their TERM=linux sequences — becomes the bytes of the live
contract (`live_bytes`) queued through `Controls.put` (the bridge session
translates them to scancodes, the relay forwards the bytes); a key with no
sequence (Shift-PgUp and the like) transmits nothing and is reported, a paste
is one bounded submission of at most 2048 bytes. Ctrl-C reaches Linux through
the App's priority binding, which checks the mode first. The mode is shown by
the cyan mirror border, its `KEYBOARD → FPGA` title and the compact VGA
line. Shortcut hints reflect the active tab/input mode; host-only hints are
not offered as usable shortcuts while keys are routed to Linux. The **only** key that leaves it is Ctrl-]; switching tabs (`1`/`2`
cannot, being Linux keys, but a click on a tab can), a click elsewhere or the
end of the Linux program leave it too, and the
mirror keeps running in every case. Outside the mode no key reaches Linux:
digits and F-keys keep their host meaning, Ctrl-] requests STOP, Ctrl-C while a
mirror runs only reports that it reaches Linux in keyboard mode (it never
cancels the live owner, which would quarantine the guest), and otherwise
cancels the current host operation; Ctrl-C never quits the app. Quit and
Disconnect stay refused while a mirror runs. A successful forwarded key clears
a previous transient input error from the status row. The popup Return action and the VGA Stop mirror control use the same handler.

**Styling** follows the repository dashboard: `n2l_console_app.tcss` repeats
the palette, round-bordered cards and accent conventions of
[tools/dashboard/dashboard.tcss](../../../tools/dashboard/dashboard.tcss) (the
dashboard exposes no Python palette module, so the values are copied with a
comment naming that source). Shared controls and telemetry use compact
one-line styling; colour and text/glyphs carry state. Dialogs and the actual
VGA frame retain borders. Padding must not reserve unused rows.
The interactive launcher clears an inherited `NO_COLOR` before Textual app
construction so agent-shell CLI preferences do not suppress the dashboard
palette. It restores the inherited value when the app exits. Plan and one-shot
CLI invocations do not change the environment; terminal color capability is
still determined by the terminal rather than forced by the app.
While the attached CLI owns control, the interactive screen is rendered in
grayscale to make that ownership visible. Returning control to the TUI restores
the dashboard colors in the same running app. This is a presentation change;
it does not change UART, VGA bytes, or control admission.

**Files tab (2)** follows the [Files workspace contract](FILES.md): a
Host drop-box pane beside a live-capable FPGA Linux pane, exclusive checkboxes,
directional copy into fixed destinations, bounded previews, exact collision
review and a persistent progress panel. Opening Files is local. Browse FPGA
explicitly acquires the guest Files service and pauses VGA; checked handback
restores it when the copy ends. The backend Workbench and finite CLI actions
retain separate low-level commands for diagnostics; they are not additional
visible Files controls. The [Build tab](FILES.md)
contains one full-width `SourceBrowser`, initially listing
`src/nand2linux/sw/demos`. The full current directory path wraps above it;
Up navigates to the parent, Browse exposes an inline absolute-directory input,
and Enter on a row opens a directory or selects a regular `.c` source or compatible static ELF (any filename).
Previous/Next page this same listing. Description, controls and selected-source
identity span the width below the browser, followed by compact Source/Details,
Build/Cancel/Copy and arguments/Run controls. Files selection/navigation remains
independent. Selecting via CLI reveals the source's parent directory, page and
row in this same browser. Only an actual catalog source path inherits its
metadata and default arguments; a custom namesake remains custom. Selection
preflights the bounded parent listing and regular-source snapshot before
replacing the selected source or invalidating its build/copy state. A refused
listing or source leaves the previous selection, arguments, browser and copy
receipt intact and reports that selection is unchanged.
The catalog owner is
[`console_programs.json`](../../../src/nand2linux/cfg/console_programs.json);
it supplies descriptions, controls and recommended argv for the standalone
[demos](../../../src/nand2linux/sw/demos/README.md). Sources are at most 1 MiB;
all path components are opened descriptor-relative without following symlinks,
and regular-file identity/size/timestamps are checked around each snapshot.
Source paths have no Files transfer depth limit. Listings contain at most 4096
entries and expose 100 per page; source preview shows a bounded 64 KiB snapshot
with explicit truncation, scrolling and Q/Esc/Close. Q typed into the browser
path input remains text; successful navigation hides that input and updates the listing.

<a id="donut-performance-measurements"></a>
**Donut renderer arithmetic and performance measurements.** The self-contained Donut demo retains its
80x30 frame layout, torus geometry, numeric operands and post-frame delay.
The renderer uses 32-bit integer Q12 multiplication, positive unsigned
reciprocal division and signed projection products. The qualified compiler
must provide 32-bit `int` and arithmetic signed right shifts, checked at
compile time. Removing wide intermediates preserves the existing rounding,
lookup table, 32,768 surface samples per frame and rotation increments.

The component-wise bounds rely only on table magnitudes at most 4096, not
exact trigonometric identities. Initial coordinates satisfy |x0|,|z0| <=13516
and |y0| <=3686; successive rotations give |y1|,|z1| <=17202 and
|x2|,|y2| <=30718. Therefore depth >=9422 and inverse depth <=1780.
The column scale product is at most 189562880; after its Q12 shift, multiplying
by x2 is at most 1421629040 in magnitude, below INT32_MAX. The row scale is
half as large. The largest Q12 input product is 70459392. Normal coordinates
are bounded by 1, 2, 3 Q12 units through the rotations, keeping luminance and
shade-level arithmetic within signed 32-bit range. Positive numerator 16777216
and positive depth make unsigned 32-bit reciprocal division exactly match a
signed 64-bit quotient. Timing accumulators and hardware counters
remain 64-bit. All 256 reachable orientations must retain the complete raw
cell arrays from the original renderer before the HUD is applied.

Rows 1, 2, 29 and 30 overlay frame/limit, completed count, average wall/render/
output milliseconds, requested and measured average sleep milliseconds, and
hardware-wide render IPC. Timing uses `CLOCK_MONOTONIC`; displayed values are
cumulative averages over completed frames and truncate to tenths of a
millisecond. IPC truncates to two decimals. A displayed frame N reports
completed samples 1 through N-1, so frame 1 displays `N/A`; no extra final frame
is emitted. Zero frames retains its existing empty-frame stream.

Wall time spans counter sampling, rendering, HUD construction, output and the
full requested post-frame sleep. Render time brackets the unchanged renderer;
output time brackets home/row writes through `fflush`; measured sleep spans
that flush's completion through the post-sleep clock read. It includes any
scheduler delay and clock overhead. These component averages can sum to less
than wall time because wall includes instrumentation and HUD overhead.
`period_ms` is an added sleep, not a deadline or target frame period; zero
removes the deliberate sleep. Clock failure makes all timing values `N/A`
for the rest of the run rather than silently treating failed reads as zero.

On the qualified Linux guest, IPC is the sum of retired instructions divided
by the sum of cycles in coherent perf groups around completed renders. Donut
embeds the byte-identical [perf helper](../../../src/nand2linux/sw/pmon/perf.h)
to preserve the single-source Build contract. It opens one pinned exclusive
cycles/instructions group with `perf_event_open(pid=-1,cpu=0)`, then RESETs and
ENABLEs before each render and DISABLEs and reads after it. The HUD explicitly
says `CPU0 perf; U+S+M`: this is hart-wide work, including other scheduled
userspace, kernel, interrupts and firmware while enabled, not process-only or
user-only IPC. There is no hardware privilege filter. Clock reads around the
renderer and the perf boundary overhead are inside the counted interval;
health reads, HUD, output and deliberate sleep are outside it.

The [PMON software contract](../../src/nand2linux/pmon/HAS.md#linux-software) owns capability,
permission, coherent-group and read validation. Only complete unscaled samples
(`time_running > 0` and equal to `time_enabled`) with nonzero cycles enter the
cumulative ratio. Missing capability, permission denial, group contention,
start/stop/read/health failure, malformed or incomplete data, and zero cycles
latch IPC `N/A` for the rest of the run and close the descriptors. The animation
continues; a clock failure independently invalidates timing. Zero frames opens
no perf descriptors. Normal exit and output-error exit close an open group.
There is no raw-CSR fallback or change to perf sysctls, counter-enable registers,
kernel/firmware configuration, geometry or RTL. A host or older guest without
the qualified PMON capability displays `N/A`.
Program frame measurements do not measure VGA
mirror polling or display scanout; faster mirror refresh cannot prove faster
program rendering.

Native regressions verify frame bounds, all 256 reachable poses against the
frozen original-renderer byte hash, UBSan arithmetic ranges, zero/nonzero
delay, known-clock averages, cumulative IPC arithmetic, and denied-counter
recovery. Qualified target compilation and actual CSR/physical timing
observations are separate gates.

One Build action creates a fresh plan and compiles in one cancellable host job,
including after same-path edits. No automatic copy or execution follows.
Compiler diagnostics and progress persist across Files browsing. Details and
`build.inspect` expose plan, output and artifact. Combined Build retains an
immutable plan summary separately from the consumable legacy plan, including
source/SDK identities and exact argv/output, so inspection remains available
after compilation. New selection/replanning clears that prior summary. The low-level planning-only
and displayed-plan APIs remain compatible; shared CLI actions are specified in
[CONTROL](CONTROL.md#build-program-actions). Successful selection, replan and build failure
invalidate old plan/result/copy eligibility. Copy and Run revalidate the selected ELF bytes at admission and confirmation,
without per-frame hashing. Ready and external executables do not depend on
current source or SDK files. Legacy `build.select-saved` retains its stricter
source/SDK freshness contract. Build names the exact Inbox destination so
possible collisions are explicit.
The browser uses available height with a ten-row minimum. All content below
it uses its natural height; action buttons have natural widths and three-row
targets. Below 64 columns, arguments and Run stack. The whole pane scrolls
through long paths, details, diagnostics and controls on short terminals.

Build has **Sources / Ready to copy** directory shortcuts with identical
navigation, selected-path/details and Build/Copy/Run controls. Sources opens
`src/nand2linux/sw/demos`; Ready opens the active checkout's `workdir/ready`.
Either can browse arbitrary directories; the complete selected file path stays
visible independently of the browsed directory. Build requires C and an SDK;
Copy requires a validated ELF and a guided handoff opportunity; Run requires its exact
verified guest receipt, checked shell and command confirmation. Disabled
controls expose the same concise reason as CLI capabilities.

Every successful build publishes an independent executable snapshot in Ready,
then commits the completed browser and selection together on the UI thread.
Cancellation/failure preserves the previous displayed browser and its row
identities, even if publication finished just before cancellation. Filenames are
the sanitized program name plus the first eight hex digits of the ELF SHA-256
(for example `donut-ee59becc.elf`), so the Build Copy Inbox path stays short;
no different version is discarded. The immutable
`workdir/host-builds/<id>/result.json` remains the provenance owner, linked by
that digest, and original artifacts remain intact. Publication writes and
fsyncs a private temporary, then links the complete file without replacement.
An identical rebuild or repeated discovery reuses the exact matching publication;
an existing name with different bytes is preserved and the new version takes a
bounded numeric collision suffix (`donut-ee59becc-1.elf`). In the guest Inbox,
the existing Copy collision review (no-replace, checked replace, rename or skip)
applies to an existing name. No second metadata index or persistent guest
receipt is introduced.

Ready discovery scans at most 4096 legacy build directories and exposes every
intact validated ELF, including versions whose original source/SDK changed.
Metadata reads are bounded to 16 KiB; ELF reads to 256 KiB. Incomplete, malformed,
changed or moved records are skipped without deleting originals, which remain
accessible by ordinary browsing. Legacy saved-list/select actions remain
available for source/SDK freshness inspection.

External executables need no application build record or SDK. Selection uses
no-follow regular reads and the existing static RV32 ILP32/ISA, load-memory,
entry, stack, SHA-256 and length checks. Selection commits only after the parent
listing and ELF validate; failure/cancellation preserves the prior selection.
Success increments the revision and clears old guest receipts. Selection,
Ready discovery and ELF boundary validation use existing background jobs.
Copy admission, collision confirmation, upload admission and both Run offer and
confirmation repeat exact-byte validation. Continuations bind result, revision,
control generation and Session/remote identity. Changed bytes clear stale
eligibility; unrelated source edits do not invalidate a selected executable.
Already authorized Copy retains its immutable inputs through control handoff;
unconfirmed actions expire. Existing Copy collision and checked Run gates apply.

Build, Copy/load, Run startup and pipeline jobs expose one shared progress
object to CLI and TUI: measured `current`/`total` bytes when available, otherwise
null counters and a phase label with an indeterminate bar. Elapsed time or an
estimate never becomes a percentage. A compact global row appears during active
jobs; Build retains its latest job outcome. Success/failure/cancellation comes
from consumed domain receipts, never acceptance or disappearance. Numeric
transfer completion alone does not prove publication or program exit.

Copy estimates retain the last 16 successful upload payload measurements in
memory, keyed by transport type, port and baud. Baud partitions measurements;
it is never converted to an assumed speed. A sample measures acknowledged
bytes between the first and last acknowledged payload progress timestamps,
excluding BEGIN/setup, approval, SEAL/publication and handback. It is admitted
only after matching size/SHA publication receipts and successful completion of
the whole Files Host-to-FPGA copy. Failed, cancelled, uncertain, empty and
single-progress transfers do not calibrate. Helpers, unrelated RX/TX and VGA
never contribute. Only samples within half to twice the requested payload size
are comparable; the range uses their measured seconds/byte and the remaining
acknowledged-byte count. The label says **About … transfer only (measured
copies)**. No comparable sample means **Transfer estimate unavailable**;
restart intentionally resets calibration. Estimates do not prove publication.

Deterministic backend and headless UI/CLI tests in
[`test_n2l_saved_builds.py`](../../../src/nand2linux/tools/tests/test_n2l_saved_builds.py)
and [`test_n2l_saved_builds_ui.py`](../../../src/nand2linux/tools/tests/test_n2l_saved_builds_ui.py)
cover restart discovery, changed source/SDK/ELF/snapshot, symlinks and stale paths,
failed-selection preservation, off-thread blocked verification, cancellation,
Sources/Ready layouts at 110×25 and 48×24, and measured-only estimates.
[`test_n2l_build_browser.py`](../../../src/nand2linux/tools/tests/test_n2l_build_browser.py)
adds multi-version/collision publication, source-independent external validation,
stale-byte Copy/Run refusal, selected-result reveal, shared measured/unknown and
terminal progress, and newest-command activity ordering. Host build acceptance
also runs a real configured SDK with output restricted to the worktree `workdir/`.

**Copy to FPGA Inbox** feeds only a validated, unchanged ELF to the same
bounded Files Copy engine and exact collision review. Its one-file SHA-256
publication receipt enables **Run** on that same Session; Build alone does
not.

**Already-present check.** When no Files interval is active, Copy first sends
one short checked `Session.exec`, after the shell check and before the Files
preflight and mailbox start. It never probes the guest to choose the check.

- **Which check.** The Session proves the guest's Files version at every
  checked mailbox Files close: CLOSE OK and bridge release verified.
  - The proof is bound to this Session, its transport and a guest generation.
    DMA load, reset and loader operations advance that generation. A
    reconnect is another Session. A bridge claim, such as the VGA mirror,
    keeps the proof.
  - A new Files interval clears the proof until its own checked close.
  - With a v4 proof and a file of at most 1 MiB, Copy types
    `n2l-hostd --check NAME SIZE </dev/null;:` (the space before `<` is required: BusyBox ash, the guest shell, reads `SIZE<` as a redirect of file descriptor SIZE). Every Files v4 daemon has that
    mode, and an older daemon would ignore the arguments and start. The check
    step reads `/dev/null`, never the console.
  - Otherwise (v2, v3 or no proof) Copy types the legacy check below for
    files up to 256 KiB. Larger files take the ordinary Copy.
  - So the first Copy of a Session, or the first after a load, uses the legacy
    check. Later Copies after a v4 Files interval use the fast check.
- **Why no probe.** An earlier probe grepped `/usr/bin/n2l-hostd` for the
  check mode's literal. BusyBox `grep` (image config: `EXTRA_COMPAT` unset)
  ends a line at every NUL byte and allocates for each line: v3-009's hostd
  has 16,052 such lines before the literal, and the probe overran the exec
  budget on the board. Stripping NULs first still took 12 s there. A fresh
  read-only mailbox HELLO needs the roughly 7 s readiness preflight, and a
  failed HELLO would quarantine the Session.
- **The v4 hostd check.** `n2l-hostd --check`
  ([Linux](../../src/nand2linux/hostbridge/LINUX.md#inbox-check-mode)) proves
  the Inbox already holds these bytes when its one line is:
  - `N2LCHECK:xxh32=` followed by the xxHash32 of the validated ELF (which the
    host reads again and checks against its SHA-256 first);
  - then the inode, an `ls` mode, link count 1, SIZE and the exact Inbox path.
- **The legacy check:**

  ```sh
  d=/tmp/n2l-inbox;p="$d"/NAME;test -d "$d" -a ! -L "$d" -a ! -L "$p" -a -f "$p"&&test $(wc -c<"$p") -eq SIZE&&sha256sum<"$p"&&ls -ldni "$p";:
  ```

  It prints the stdin digest and then the file's `ls -ldni` line only for a
  non-symlink regular file of the exact size in a non-symlink Inbox
  directory, and always exits 0. The Inbox already holds the bytes when the
  output is exactly `<sha256>  -` equal to the validated ELF, then exactly one
  single-link regular-file `ls` line of that size and path. It is limited to
  256 KiB, because the 12.5 MHz guest hashes at about 56 µs per byte within
  the 30-second exec budget.
- **Already present.** No transfer and no Files interval occur.
  - The Copy job result reports `already_present` with `files_copied` 0, and
    the progress text says **Already present**.
  - The receipt (marked `already_present`) enables Run exactly as a
    publication receipt does. Run's own check still re-verifies the digest.
  - The receipt records the host SHA-256, and `check` and `verified_by` name
    the guest digest that proved equality: `guest-xxh32` or `guest-sha256`.
- **Anything else** keeps the ordinary Copy and its collision review. That
  includes a different digest and `N2LCHECK:absent`.

Copy and Run each offer one guided confirmation from a healthy Linux or
unknown shell, active hardware bridge, or idle mailbox Files interval. Unsupported
relay intervals, disconnected/passive/faulted/quarantined sessions, conflicting
workers or missing validated artifact/copy receipts remain unavailable with a
reason. The modal and CLI confirmation show the copied path, digest, exact safely quoted arguments and
line. A later Host→FPGA Copy or admitted guest Delete invalidates the copied
candidate, including the legacy guest-delete command path. Preparation is one
checked `Session.exec` of a single check command, then the run line. The check
tests, in order and stopping at the first failure: the Inbox is a directory and
not a symlink (`inbox`), the file is not a symlink (`link`), it is a regular
file (`file`), `sha256sum` read through stdin prints the exact Copy-receipt
digest (`sha`), and only then `chmod 0700` succeeds (`chmod`). It prints the
digest and one `N2LRUN:<reason>` line and exits 0, so a failed condition is
reported by name rather than as a shell status. The check command is
`n2l-run-check NAME SHA256;:`, calling the image's
[`/usr/bin/n2l-run-check`](../../../src/nand2linux/sw/linux/buildroot/rootfs_overlay/usr/bin/n2l-run-check),
which performs exactly these checks for `/tmp/n2l-inbox/NAME` and additionally
reports `N2LRUN:usage` without touching files unless it receives one Inbox
name component and 64 lowercase hex digits. The trailing `:` keeps a missing
helper from producing a nonzero status. If the reply is exactly the shell's
`<shell>: n2l-run-check: not found` line (an older image), the host types the
same checks once as one inline shell program and applies the same success
rule; any other reply is judged as the check's output. The host requires exact echo,
zero status, prompt and the exact output `<sha256>  -` then `N2LRUN:ok`; it
also compares the printed digest with the receipt. Any other output stops Run
and names the failed condition. A nonzero status, uncertain transport or stale
receipt, selection, Session or controls stops before launch; there is no retry.
Accepted guided jobs retain authorization across control
takeover, with cancellation available throughout preparation. Saved/external
host executables retain their confirmation-time validation and source revision;
the guest digest is checked during preparation.

**Run reuses an unbroken Copy receipt.** A Build Copy receipt records the
file's identity: inode, `ls` mode string and size. It comes from one hostd stat
of the published path right after publication (or from the checked replace's
stat), or from the already-present check's `ls -ldni` line. The receipt also
records the Session's `guest_operations` count, which every admitted
non-passive Session operation (sync, exec, input, bridge/VGA, Files, DMA,
loader, reset, qualification) increments when it takes the wire; passive
listen does not. Run uses the receipt path only when all of these hold at its
start: the receipt carries an identity and belongs to the current Session (a
reconnect makes a new Session); the count is unchanged; no confirmed-Run
output is pending; the Session is in Linux mode and healthy; no Files interval
is active; and the controller is idle. Then the Copy's checked Files handback
or present check is still the last proof of the shell, so Run sends no Sync.
Its preparation is instead `p=/tmp/n2l-inbox/NAME;ls -ldni "$p"&&chmod 700 "$p";:`
(no digest is typed and the guest does not rehash). The host requires exactly
one output line naming that path, with the recorded inode, mode and size, one
link, and a regular-file type (a symlink shows as `l`). Otherwise Run stops
before launch with "copied file is not the regular, non-symlink file with the
inode, mode and size of the Copy receipt"; it never falls back after typing.
`chmod` may precede that host comparison, but a launch never does. If any
condition fails, Run performs the Sync and full hash check above, unchanged.
Accepted trade-off: the receipt path trusts that no guest process outside the
console changes the Inbox file in place while keeping its inode and size, for
example a background program from an earlier Run. The full check's rehash
would catch that; the receipt path does not. Deletes, renames and hostd
replacement all give a missing path or a new inode, which it does catch. A
mismatched file may be left at mode 0700, but it is never launched.
The Run job result reports `check: receipt` or `check: full`. A Run's own
input breaks the receipt, so a second Run takes the full check. A Copy
started from the bridge restores VGA (a bridge operation) and therefore
leaves the following Run on the full check; Build+Copy+Run avoids that
(below).

Each check command, helper or inline, is printable ASCII and at most 720 characters before the
status wrapper, within the existing 30-second exec budget at paced legacy
bauds; the helper call is 81 characters plus the quoted name. Arguments retain
the 512-character input and 16-argument bounds; the final safely quoted line
plus Enter is at most 1024 bytes. The final line contains only the executable
and arguments, so Up recalls that invocation. The controller sends it through
checked `Session.input` (the same byte writer as `/key HEX`); no child RPC or
second UART owner is created. This approved input allows 20 ms pacing plus
10 ms native RPC overhead per byte and 3 seconds margin, with a five-second
minimum and the existing 60-second ceiling; at 2 Mbaud it is typed in echo-credit
windows as described above. Late or short writes and echo mismatches still fault.
The workflow sends no shell sync/status command after launch, including during
VGA restoration. Success means the input worker returned the exact byte count
and Linux mode becomes unknown.
A short write, changed Session/controller, missing result or failure is
unresolved and never retried. Program exit is not inferred from byte delivery;
the operator observes it separately and explicitly runs `/sync` before another
checked shell operation. After a confirmed Run's input, the next shell
command on that Session (sync, exec or any checked command) first drains the
program's pending output passively, like the post-DMA drain: it sends nothing
and consumes retained bytes until 2 seconds pass without output, within a
10-second and 1 MiB bound, recording a `run-output-drain` event. If output is
still arriving at the bound, the command fails with "program output still
arriving", types nothing and leaves the Session healthy (not faulted); the
next command drains again. The drain does not prove the program exited; the
command's exact echo/status/prompt contract still establishes the shell. A confirmed Build Run may grant only foreground
hardware bridge observation as described below; it never grants relay or Files
entry, shell commands, or an execution/exit receipt.

The shared guided workflow binds approval to the source revision and validated
file identity, Session, current controls/Files interval and control generation.
Copy's preview includes exact host path, size, hash and Inbox destination; Run's
includes the exact copied path, hash and quoted command/arguments. Decline makes
no device changes. Unconfirmed previews expire on takeover; an accepted immutable
job continues through takeover and the new owner can cancel preparation. Once
Run delivery starts it cannot be cancelled or replayed through this workflow.

Approval permits `pause VGA → check Linux shell → copy/Run → restore VGA`.
Build Copy also performs checked Files closure; Run closes an existing idle
Files interval before checking the shell. These internal closure steps need no
second normal confirmation. Actual destination collisions retain separate
review. Independent Files-tab workflows retain their original admission and
explicit closure behavior. Guided Copy preparation supports the mailbox backend; legacy relay activation
still requires its existing separate workflow. With no Files interval active,
guided Run is independent of the selected Files backend. An active legacy relay
interval retains its existing explicit finish action before Run.

After bridge pause, a fresh successful release result must match Session,
operation, controls, start time and exact claim token before one existing
bounded shell sync is submitted. Old VGA rows, including a prompt, never prove
that no foreground program exists. Dialog approval explicitly permits the shell
check even when release leaves mode unknown; that check may reach a still-running
program. Only the existing exact echo/status/prompt contract establishes Linux
readiness. No synthetic mode change, Ctrl-C, retry or program termination is
permitted. Unproven release or shell check stops before copy/input, retains
fault/quarantine and tells the operator to finish any foreground program
deliberately and re-establish shell readiness.

The single job follows actual pause, check, copy/start, closure and restoration
phases. Build Cancel uses the shared job cancellation handler during preparation
and Copy; after Run delivery starts it reports why cancellation is unavailable. Keyboard input and conflicting operations cannot race preparation;
queued input is discarded by existing release and never replayed. Restore uses
ordinary checked-shell bridge admission after Copy, and the existing approved
Run observation receipt after input. Only fresh controls, readiness token and
an actual new VGA frame from the matching Session/operation complete restoration.
No frame within the bounded startup wait is restoration failure, followed by a
release request for that bridge; no retry occurs. Copy publication and exact
command-sent receipts survive closure/restoration failure. A job cannot report
success before required restoration; continuing observation no longer holds
the completed startup job open. `build.inspect.handoff` exposes action, phase
and whether prior mirroring must be restored.

**Build+Copy+Run** (`build.build-copy-run {"arguments":"..."}`) is one job
under one confirmation that chains the three ordinary steps; the separate
Build, Copy and Run buttons and actions remain. It needs what Build needs (a
selected C source and the SDK) plus a guided Copy opportunity. The confirmation
lists every effect: the Build of the exact source, the Copy destination pattern
`<program>-<SHA-256 prefix>.elf` with Copy's guided pause/check/copy/finish/restore
steps, and Run's single check and quoted invocation with its guided steps. On
approval the job runs Build, then Copy of the validated result exactly as the
Copy button would (including saved-executable validation and any collision
review, which stays a separate decision), then Run of that Copy receipt exactly
as the Run button would, each without a further confirmation. The one
difference is VGA: the Copy phase pauses the mirror but does not restore it,
and the Run phase restores it once after Run (the confirmation says "VGA stays
stopped until Run restores it"). With no bridge operation between the phases,
Run takes the receipt path above. It stops at the
first failed or cancelled phase, never continuing or retrying; each phase leaves
exactly the state its own button leaves, except that a job stopped after Copy
leaves VGA stopped, so a stopped job can continue with the
individual buttons. The job result and `build.inspect.flow` report each phase as
`pending`, `running`, `succeeded`, `failed` or `cancelled` (Copy reports
`already present` for an identical Inbox file, above), and the Build tab
shows the same summary. While it runs, the other Build mutations are
unavailable. Build Cancel cancels the composite job; after Run delivery starts
cancellation is unavailable, as for Run.

Verification: `test_n2l_guided_build` exercises mounted TUI and attached CLI
against fake UART/bridge and the native mailbox file worker, including the
post-keyboard unknown state, exact publication, one command delivery, no-frame
restoration failure, preserved receipts, stale approvals, cancel and takeover,
and Build+Copy+Run success plus stopping at a failed Build or Copy phase with
per-phase status and unchanged individual-step state, and an identical Inbox
file reported already present by Copy and Build+Copy+Run with no Files
interval or transfer. Which check the already-present case types, and the
`verified_by` it records, is covered below.
`test_n2l_build_run` runs the legacy present check in a real shell for
identical, changed, longer, missing, directory, symlink and symlinked-Inbox
cases. It runs the v4 hostd check line the same way, with the real `n2l-hostd`
sources built natively, adding the following cases:

- shorter, set-uid mode and hard-linked files;
- nine malformed argument lists, which print only the usage marker.

`BusyboxProbeTests` in the same file is the regression guard against probing
the guest binary. It builds the guest's BusyBox 1.37.0 `grep` and `tr`
natively from the pinned tarball, with `EXTRA_COMPAT` unset as in the image,
and counts their allocator calls:

- the old direct `grep` probe over the natively built hostd must exceed four
  times 5,000 calls; it made 53,554;
- neither typed check line (the v4 hostd check or the legacy check) may read
  `/usr/bin/n2l-hostd`, and each must stay under 5,000; both made 0.

The v4 line typed into an interactive shell on a PTY must return, and its
check step must not see the terminal as stdin.

The same class also builds BusyBox ash and runs the v4 line in it:
- **Setup.** Ash's stdin is a PTY, as on the guest console, and it runs under
  the guest's default soft `RLIMIT_NOFILE` of 1,024.
- **The line.** For sizes 1, 33,632 and 1 MiB, an argv-recording stand-in
  must see exactly `--check NAME SIZE`, and `[ -t 0 ]` must report stdin off
  the terminal.
- **Two in-test controls prove the oracle on every run:**
  - The pre-CRC-03 line (`SIZE</dev/null`, no space) must fail as it did on
    the board. For a size at or above the fd limit, ash prints exactly
    `ash: dup2(N,SIZE): Bad file descriptor` and runs nothing. A small size
    names an open fd instead (1 is stdout), and the check still never sees
    its size.
  - Without the redirect, the stand-in must see the terminal.

The class skips when the pinned tarball is unavailable.

`test_n2l_guided_build` proves the choice:

- with no proof, or with a v2 or v3 proof, an identical Inbox file is already
  present through exactly one typed `sha256sum` and no `n2l-hostd`, recording
  `verified_by` `guest-sha256`;
- with a v4 proof, it is through exactly one `n2l-hostd --check`, with no
  digest and no `grep`, recording `guest-xxh32`.

`test_n2l_mailbox_host` proves the proof itself:

- a checked close records the negotiated version;
- a later bridge operation keeps it, and another native owner ends it;
- a guest-replacing operation, the real DMA-load, warm-reset and loader
  entry points, or another Session ends it;
- every failed interval leaves none, including when an earlier proof existed.

`test_n2l_console` covers the post-Run drain reaching
quiet once and refusing without typing or faulting at its bound.
For the receipt path, `test_n2l_guided_build` proves a Run directly after Copy
types no Sync and no digest and reports `check: receipt`, then a second Run
takes the full check. It also shows each break forcing the full check: a
missing identity, another Session, a changed operation count, pending Run
output, a non-Linux or unhealthy Session, a Files interval, a busy controller,
an intervening sync, a failed Copy that touched the guest, and a Copy started
from the bridge whose VGA restore is counted, so the next Run syncs once and
takes the full check. `test_n2l_console` pins that every admitted non-passive
Session operation counts, including bridge-style `preserve_foreground` and
`invalidate_bridge` operations, while passive listen and a refused admission
do not. A replaced
Inbox file stops the receipt Run before launch. Build+Copy+Run syncs once and
reports `check: receipt` with VGA restored. Each test is bounded with
`try/finally finish(pilot)`, so a regression fails in seconds; a mutant that
drops any one condition fails. `test_n2l_build_run` runs the receipt line in a
real shell against the same, replaced, longer, mode-changed, symlinked,
hard-linked (two links) and missing file, and rejects an extra output line.
This is simulated host/native evidence; physical acceptance remains separate.

Catalog verification in `test_n2l_console_programs.py` and
`test_n2l_console_programs_ui.py` covers real/deep checkout paths, bounded reads,
symlink/FIFO refusal, same-path replan, cancellation, stale-source Copy/Run
rejection, CLI job completion, Files independence and layouts at 110×40 and
48×24 with scroll-reachable controls, directory/row selection, CLI page and
selection parity, visible popup exits and text-entry isolation. A taller
terminal expands the browser without stretching action buttons.

Headless Textual tests cover tab navigation, rows, selection exclusivity,
copy plans and receipts, collision approval, preview and deletion. Attached
CLI tests cover exact Run preview/confirmation, no bytes before approval,
the single check command, the final plain history line, reported chmod and
changed-hash failures, stale selection/controls, unknown shell mode after send
and short-write uncertainty, plus the inline fallback typed once after a
missing helper. `test_n2l_build_run` executes both the installed helper script
(guest paths redirected) and the inline check in a private host filesystem and
requires identical output, status and file modes for success and each named
failure (Inbox symlink, file symlink, missing or non-regular file, changed hash,
failed chmod), plus quoting, exact argument preservation, chmod only after a
matching hash, the helper's `usage` refusals and exact not-found detection.
`test_n2l_console` models native per-byte
latency at the maximum final line size, including excessive-delay rejection,
and covers 2 Mbaud echo-credit windows (never more than eight unechoed bytes,
no per-byte sleep), an echo mismatch faulting with no further write, and
unchanged 115200/500000 pacing.
These tests do not establish physical UART timing or actual guest Up-key behavior.
Backend command and transfer tests retain their own scoped coverage.

Started without `--port` (the launcher's no-argument path), the app first
shows one setup form — the same form F9 or the Settings button reopens later —
prefilled from the saved settings ([n2l_console_setup.py](../../../src/nand2linux/tools/n2l_console_setup.py):
transport radio buttons `Native Windows Python (COM port)` / `Direct serial
(/dev/tty...)` / `Start disconnected`, port, Windows `python.exe`, optional
SDK manifest, and a collapsed Advanced section (the drop box as a read-only
`host_directory` field whose hint names the `--host-directory` override,
prompt, guest helper, relay keyboard contract, Quartus bin directory, WSL
distribution, boot ROM directory, and the Monitor action's Linux loader
profile, its SHA256 and binding root — optional as a trio, existence and shape
checked only), each field with a short label and one hint line. The
`python.exe` field is prefilled when exactly one interpreter exists at
`/mnt/c/Users/*/AppData/Local/Programs/Python/Python3*/python.exe` — a
file-exists check; nothing is executed. `host_directory` is always
`src/nand2linux/sw/dropbox` below the checkout (`setup.DROPBOX`; a settings
root without one falls back to the root itself). Validation is the shared one (printable
port, executable native Python, existing host directory, manifest
file/size/schema/root, prompt and helper contracts) and a bad answer stays in
the form with `✗ field: reason`. **Connect & sync** saves the settings, applies
them to the Controller exactly as the CLI flags would (`port`, `status.port`,
`opener`, `windows_python`, `prompt`, `helper`, a fresh `workdir/console/app-UUID`
output, HOST directory and manifest), issues the ordinary explicit `/connect`
once through the bridge gating and then, once that connect worker has landed
with a connected healthy session, exactly one `/sync`; a refused, failed or
faulted connect drops the pending sync, which is never retried, and a sync is
never attached to a later connect. **Open disconnected** saves and
applies without connecting; **Quit** on the first screen exits the app;
Settings' **Save** persists and applies (port changes take effect at the next
Connect); Esc/Cancel closes the form and keeps the app running (only the first
screen's Quit exits). Enter inside a field keeps its text and moves to the
primary button. Nothing is opened, run or connected before Connect & sync.
With no port configured, Connect (button, F2, `/connect`) opens the same form
instead of the CLI error `/connect requires --port and --output`, and
`/connect-passive` opens it with **Connect read-only** as the primary action
(the passive connect, no sync); the UART status identifies the missing port.

#### Frontend verification

Headless Textual checks measure actual widget geometry at wide, 80-column and
narrow terminal sizes. Require a single three-row button strip, one-line
status/tabs, `<`/`>` access to every offscreen button with disabled endpoints,
visible pinned ownership, three-row buttons in Files, Build, VGA and popups,
one-line Terminal input and VGA telemetry, and retained
80×30 mirror data. Probe mouse/keyboard popup access to every prior action,
no device calls on menu opening, existing availability reasons, nested
confirmations and takeover invalidation. Preserve keyboard routing, tab/focus
transitions, Files/Build workflows and CLI action/argument contract parity.
The visible one-line context footer owns shortcut hints without mounting a
second, inactive binding-aware footer. Build focus lands on the shared Sources/Ready
browser; while that list is disabled for validation or Copy, focus lands
on the Sources navigation button. Headless checks exercise repeated binding
updates, both directory shortcuts and the disabled-list fallback.
Source checks and headless tests do not establish physical UART/FPGA behavior;
a live merged-app inspection verifies the displayed layout separately.

`IsolatedAsyncioTestCase` enables asyncio's debug timing checks. Headless
Textual redraws under test load may log `Executing <Task ... took ... seconds`
for callbacks exceeding the 0.1-second diagnostic threshold. Record these
messages and their durations; do not suppress them or use them as evidence of
interactive performance. This specific scheduling diagnostic is acceptable
only when every bounded protocol and interaction assertion passes, with no
timeouts, unhandled exceptions, `RuntimeWarning`, leaked resources or unfinished
tasks. Those failures remain blocking. Polling must stop before shutdown
prunes widgets; a missing-widget exception during teardown is a failure,
not an acceptable scheduling diagnostic.

#### Bring-up pipeline strip

The top button row presents five related status groups (FPGA, UART, Linux, VGA,
Build), distinct Doctor, Settings, Help and Quit buttons, and pinned Control.
Every button is three cells tall with a centered label. Fixed `<` and `>` buttons reveal the
offscreen buttons without wrapping or opening a menu. The existing ten pipeline
facts remain separate backend data from
[n2l_console_pipeline.py](../../../src/nand2linux/tools/n2l_console_pipeline.py):

| Group | Existing facts and controls |
| --- | --- |
| FPGA | FPGA, SOF, Programmed, Monitor |
| UART | UART and Bridge; existing connection controls |
| Linux | Linux and existing shell readiness/actions |
| VGA | Screen and existing display/input controls |
| Build | SDK and Program |
| Control | Existing takeover, Follow and Activity |
| Doctor, Settings, Help, Quit | Separate review popups for their existing actions |

Group labels summarize their existing facts without replacing the separate
states/provenance or hiding a failed stage behind a successful one. Clicking
only opens a scrollable status/actions popup; no detection, connect, synthesis,
programming, sync, takeover or other action occurs until explicitly selected.
At narrow widths a contiguous button window moves one button per arrow press.
The row never wraps; pinned Control and both arrows remain reachable by mouse
and keyboard. Disabled endpoint arrows show that no more controls lie that way.
Resizing clamps the window to the new width without resetting it unnecessarily.
All underlying stages remain inspectable, including when no action is available.

Each underlying stage remains `✔` ok, `✘` bad, `?` unknown or `…` running,
with its detail and where the truth comes from:
**live** (checked now from the open session, the settings or the filesystem —
never by probing a port), **last known** with its age, or **?** (not verifiable
yet). Its existing stage detail view retains: state, source and age, the time
estimate for its one action (median of the remembered durations in
`<repo>/workdir/console/pipeline.json`, else the documented default: connect 20 s,
sync 3 s, bridge probe 2 s, Start screen 25 s, relay build 2 s, relay upload 1500 s, cable
detection 2 s, synthesis 152 s, programming 40 s, build 5 s, upload 60 s, verify
SDK 8 s, monitor 30 s), a progress bar (real
acknowledged bytes when measured, otherwise indeterminate with phase) and
the log tail while a step runs, and exactly **one** action button: UART →
Connect & sync / Disconnect; Monitor → Run monitor (below); Linux → Sync / Recover; Bridge → Probe bridge
(one `PING` without a claim; the chip then says honestly "bridge vN present,
mode M", with the owner token while the mirror runs through it, or "no bridge
in this bitstream: relay path"; the result is forgotten on every disconnect
and connect because a new connection may be a new bitstream); Screen → Start
screen / Return to shell; SDK → Verify SDK (a background `verify_sdk` with log) or
Settings; Program → the Build tab; FPGA → Detect cable; SOF →
Synthesize; Programmed → Program FPGA. Actions route to the existing explicit
paths — nothing new reaches the guest, programming and relay launch keep their
confirmations. Completed Connect and Start screen runs and every background
step record their duration and result for the next estimate; failures record
the reason and never enter the estimate. The shared group strip costs one row; on a short terminal content scrolls.

The three board chips ([n2l_console_quartus.py](../../../src/nand2linux/tools/n2l_console_quartus.py)) never probe on their own. **FPGA** shows the last `jtagconfig` result
with its age (cable, device name and IDCODE, or the tool's own text on
failure); its action **Detect cable** runs `jtagconfig.exe` from the configured
Quartus bin directory once in the background (≈0.4 s measured, 15 s cap) and
remembers the result. **SOF** is live filesystem fact: the newest `*.sof` below
`workdir/` of the main checkout and of the console's own checkout (the console's
`workdir/console/quartus/<run>/stage/src/nand2linux/fpga/output_files/`, imported
copies under the same run tree, and the retained `workdir/*/project/output_files/`
locations, rescanned every 5 s; the stale check reads the run's `stage/inputs.json` and
ignores the entries the staging generates itself — the rewritten QSF, the QPF, `audit.tcl`
and the ROM MIF) with its age, and a **stale** flag when any `src/` input hash recorded in
the staged snapshot's `inputs.json` differs from the console's own working tree, a
worktree checkout included (a SOF without
a recorded snapshot is reported as unverifiable, not stale); its action
**Synthesize** first builds the boot ROM directory from the current sources
([n2l_boot_build.py](../n2l-boot/SPEC.md), into `<run>/boot`, ≈1 s) unless a
boot ROM directory is configured, then stages the canonical project from it
(`n2l_quartus.py --stage --boot DIR --output workdir/console/quartus/<run>/stage`)
and runs `quartus_sh --flow compile <board project>` in the staged QSF
directory with the log streaming into the chip modal (a cap,
`SYNTH_TIMEOUTS`: 5400 s for the DE2-115, whose compile
takes about 45–60 min on a 4-core host; the log and
`result.json` stay under that run directory and a failure names the log path).
A configured boot ROM directory is checked against the checkout with the SOF
rescan (`boot_dir_status`: every input its `manifest.json` declares is re-hashed
and compared with the recorded digest; `n2l_quartus.stale_boot_inputs` returns
the changed inputs with their recorded and current digests, and the staging
owner fails closed on the same list as `stale cached boot input: NAME (old →
new), …`). While any declared input differs, the SOF chip is bad and its detail
ends with `boot inputs stale: memory_map.h (cae536bce62a → …) — bootNNN-01 was
built before they changed`; its one action reads **Rebuild boot dir and
synthesize** and the SOF chip dialog (F8) opens one confirmation that names the
stale inputs, with that primary action and a secondary **Close** that does
nothing. Confirming runs, as the `sof` step: `rebuild_boot_dir` builds a fresh
sibling `boot<YYYYMMDD>-NN` (first free NN next to the configured directory;
below `workdir/console/boot/` of the checkout when the configured one is not
under that checkout's `workdir/`; naming never reuses an existing path, so the
old directory is kept untouched) with the same `n2l_boot_build.py` run, moves
the `boot_dir` setting to the new directory through the settings writer
(`n2l_console_setup.save`, the launcher's `workdir/launchers/n2l_tui.json`),
logs `settings boot_dir OLD → NEW` in the step, and then synthesizes from the
new directory as above. A directory without `boot_loader.bin`/`manifest.json`
is reported as unverifiable in the chip detail and refused by Synthesize as
before; a blank setting is never stale. There is no separate CLI for
Synthesize: `n2l_quartus.py --stage --boot DIR` itself keeps failing closed on a
stale directory, naming the inputs, and the rebuild is the console's action.
A successful Synthesize run directory is **bindable**: kept unmodified
and reviewed as such when the profile SHA256 is approved (the verifier proves
byte-identity with the approved profile and internal consistency, not the
directory's origin), it is the binding root of a `console-synth-v1` loader profile that
[`n2l_console_binding.py`](../n2l-linux/SPEC.md#loader-binding-forms) derives
from `result.json`, the staged snapshot, the boot ROM and the fitter/timing
summaries, so the SOF chip's bitstream and the Programmed chip's "design
running" refer to the same `sof_sha256` the loader profile admits; `/load`
and `/go` then take that profile, its SHA256 and the run directory as
`BINDING_ROOT`. Programming a SOF is still no loader admission, and the
profile confers no live identity: the loader's P/readback path stays the only
proof of what is running.
**Programmed** is verified live by a synced Linux prompt or by the monitor's
report ("design running: … answered");
otherwise it shows the last programming result with its age. Its action
**Program FPGA** is offered only while the UART is disconnected (programming
resets the CPU and ends any Linux session), needs a detected cable and a
known SOF, asks for one confirmation that names the SOF, its sha256 prefix,
the cable and the estimate, then runs exactly one
`quartus_pgm.exe -c CABLE -m jtag -o "p;<Windows path of the SOF>@1"` (120 s
cap); success needs exit 0 and the programmer's own success line. Every runner
kills its whole (WSL-side) process group on cancel or deadline and never
retries; a Windows tool started through the interop stub may outlive that kill,
which the log records and the next Detect/Synthesize/Program reports. Only
`n2l_de2_115.sof` is ever a candidate: other projects' bitstreams below
`workdir/` are ignored. Nothing
in this module touches the UART. The Quartus bin directory, the WSL
distribution used for `\\wsl.localhost` paths and the boot ROM directory are
settings (Settings → Advanced; a blank boot ROM directory means "build it";
a blank Quartus directory keeps the machine default and is checked only when an
action runs). The chips are also reachable without a mouse: F7 (FPGA),
F8 (SOF), F11 (Programmed) and F12 (Monitor) open the chip dialog whose primary
button is the one action (in keyboard mode on the VGA tab these F-keys are
Linux keys).
On a native Linux host the runners use the Quartus binaries without `.exe`
(`jtagconfig`, `quartus_sh`, `quartus_pgm`) and pass the SOF's Linux path to
`quartus_pgm`; the `.exe` names and Windows paths apply only when the
configured directory holds the Windows tools. The machine default directory is
`~/intelFPGA_lite/25.1/quartus/bin` when it exists, else the WSL install. The
board is the persisted setting `board` (Settings → Advanced): `auto` (the
default) takes it from the last successful FPGA detection, the device's IDCODE,
which must be `020F70DD` (EP4CE115, `de2_115`): nand2linux supports the DE2-115
only ([owner decision](../../project/architecture.md#nand2linux-board)), so any
other IDCODE, a DE10-Lite's MAX 10 included, leaves the board unresolved.
A detection succeeds only for exactly one cable with exactly one device; more
cables (including duplicate adapter names) or a multi-device chain are refused
as an ambiguous JTAG target, and enumeration order never chooses the board.
Starting a detection invalidates the remembered cable and IDCODE, so a failed or
ambiguous one leaves the board unknown rather than an older identity in force;
`de2_115` fixes it; a `de10_lite` setting or `N2L_BOARD` value is refused.
The environment variable `N2L_BOARD`, when set, is an explicit per-process override of the setting. With `auto` and no
detection yet (or another device), the SOF chip says the board is unknown and
Synthesize and Program refuse, naming the fix. Synthesize stages with `--board de2_115`
and compiles that project; only its SOF (`n2l_de2_115.sof`) is a candidate. Program refuses, before
its confirmation and again before `quartus_pgm` runs, unless the last detected
IDCODE is the selected board's FPGA and the SOF is that board's project
bitstream. Immediately before `quartus_pgm`, Program runs `jtagconfig` again
and requires the same single cable, its one device at the programmed position
and the confirmed IDCODE; a failed or changed detection (board swapped, cable
replugged, a second board added) refuses without running the programmer. A
`de2_115` setting on a cable that reports any other device is therefore never
programmed, and the result records the board and IDCODE.

**Monitor** ([monitor HAS](../../src/nand2linux/monitor/HAS.md)) sits
between UART and Linux because that is where it runs: through the boot ROM,
before Linux. The chip explains the rule in its detail — *monitor = fast
SoC-level check before loading Linux; Linux = the real flow* — and shows
`connect first` (disconnected), `not run` (connected, ROM listening), the last
remembered verdict with its age (`9/9 PASS <digest8>` or `<n> FAIL: <names>
<digest8>`, from `pipeline.json`), `…` while the action is in flight, or, in
mode `monitor`, the live verdict with "monitor idling; Linux needs the boot ROM
again (reset or reprogram)". Its one action **Run monitor** is offered only on
a connected, idle, healthy session in mode `unknown` or `loader` (with Linux
loaded the chip says the monitor runs before Linux and offers nothing). The
action needs the Linux loader profile of the programmed bitstream, its
reviewed SHA256 and the binding root from Settings → Advanced
(`loader_profile`, `loader_profile_sha256`, `loader_binding`; blank ones are
named in the error, and `/monitor PROFILE SHA BINDING MONITOR_BIN BAUD
LOADER_READY` remains the typed form). It then builds the monitor from the
checked-in sources in the background (`n2l_monitor_build.cached_build` below
`<repo>/workdir/console/monitor/<source key>`, one build per source closure),
derives the monitor profile from the Linux one (`profile_for`, written next to
the build as `profile-<sha256 prefix>.json`, named by its own digest so two
Linux profiles with one id never collide), issues the exact `/monitor` plan at the
session's current baud, and asks for **one** confirmation naming the image
size, build digest, the estimate and the plan digest — then issues `/confirm
DIGEST`, the same admission the CLI needs; Cancel drops the plan. When the
transaction lands the verdict, duration (`seconds`, admission to `REPORT`),
digest, failed checks and whether the echo byte was seen are recorded in the
history (a FAIL verdict never feeds the estimate), the report lines are already
in the log as `MONITOR <line>`, and the session is in mode `monitor`: Sync is
disabled, the Linux chip says Linux needs the boot ROM again, Start screen and
the bridge remain unavailable in monitor mode. Pilot tests cover the F12 dialog, the gating in
every mode, the unconfigured error, the exact `/monitor` and `/confirm`
lines, Cancel, the recorded result and the mode-`monitor` strip.

**Bridge mode** ([hostbridge HAS](../../src/nand2linux/hostbridge/HAS.md)): on
a synced Linux prompt the first Start screen sends one `/bridge-probe` — a
`PING` packet without a claim through `Session.bridge_probe` (no guest program,
16 bytes on the wire; a bitstream without the bridge shows them to the shell as
noise, which the next `/sync` clears). A probe nobody answered on a Linux prompt
sets `Controller.prompt_noise`; Start screen then runs `/key 03` (Ctrl-C aborts
the noisy line), `/listen 0.5` (drains its echo) and `/sync` (the exact-echo
proof, which clears the flag) before its presence command, and stops with an
error if that sync faults or leaves the prompt unsynced. Without this step the
presence command's exact 80-column echo check faults on the leftover noise
(observed on the aa76 bitstream). When the probe answers, `Controller.bridge_present`
is true and Start screen issues `/bridge` instead of building and launching the
relay: `Session.bridge` (`n2l_bridge_session.run`) claims the ownership token,
mirrors the whole VGA text memory. PING capability bit19 selects the bounded
`FRAME` contract in the [hostbridge HAS](../../src/nand2linux/hostbridge/HAS.md).
Without it, bit18 selects version2 `READ_BURST` requests: nine 64-word bursts
and one 24-word burst per 2400-cell frame. Without either capability, version1
uses 37 bursts of 16 words and one 8-word burst. Each reply must match the requested sequence, address,
byte enable and count, with successful status and valid header/payload CRCs.
Only a complete2400-byte grid is published as the same `live-grid` the relay
uses. UART continues carrying escaped console text and the lease/release packets.
Host keyboard input uses an independent persistent JTAG worker; no current bridge
keyboard path constructs or sends the unsupported UART `APPLICATION_INPUT` opcode.
The physical PS/2 keyboard and Linux driver remain supported unchanged.

The JTAG worker translates the bounded4096-byte host queue into Set-2 make/break
codes, consuming at most256 source bytes per batch. Unsupported bytes are reported.
Its wire contract is owned by the [input HAS](../../src/nand2linux/input/HAS.md):
manual instance0, IR width2, IR1 submit and IR2 nonmutating status only. It attaches
to clean nonbusy status and derives sequence/accepted-total state. Each submit
checks its prior baseline, then validates sequence, exact accepted prefix and
cumulative total. A refused prefix permits only the known suffix under the same
three-second batch deadline. An unknown write, scan error, reset or discontinuity
poisons input with no replay, FIFO clearing, automatic reset or key-release writes.
The read-only VGA worker continues independently of JTAG startup, scans and faults.
UART loading, Files, checked terminal commands and explicit legacy terminal relay
protocols retain their respective transports; none is a keyboard fallback.

Settings and launch flags provide `jtag_cable`, `jtag_device`, `jtag_tck_hz`,
`jtag_instance`, `jtag_clock_mode` and `jtag_cable_index` (flags replace underscores
with dashes). Cable/device default to blank, leaving keyboard input visibly
unavailable while VGA, Files, terminal and loading remain usable. Construction,
settings load and validation never enumerate or open hardware. `quartus_bin`,
`windows_python` and `wsl_distro` are shared with the existing settings form.
The exact cable/device names and instance0 are mandatory before input opens.
TCK must be at most10 MHz. The default explicit clock mode is
`fixed-original-6mhz` with6000000 Hz: it accepts only an exact original
`USB-Blaster [...]` cable name and issues no clock query/change command. This
uses the documented fixed-clock family contract, never an inference from a failed
parameter query. `adjustable` mode requires a positive explicit jtagconfig cable
index, verifies that index against the exact cable name, and sets/reads back
`JtagClock` before device locking. Any mismatch or unsupported command fails closed.

One Quartus process and device lock live for each active bridge keyboard session.
Windows Quartus runs under a native Windows Python worker, including when WSL
orchestrates it; WSL Python never launches Quartus directly. Native process-tree
cleanup creates the child suspended, assigns a non-breakaway Windows kernel job,
then resumes its sole primary thread. Containment therefore precedes any child
code or descendant creation; cleanup uses bounded native termination. Quartus Tcl
protocol replies use flushed **stderr**, because its stdout logger buffers replies
independently of Tcl flushing. Startup has its own10-second native bound
(12 seconds for the WSL proxy); individual native scans have a2-second bound.
A native close acknowledgement requires successful unlock, device close and child
exit. EOF, failed close or forced termination cannot prove device release.

The UI and attached CLI share the existing owner, enable and queue admission.
Ownership takeover or leaving keyboard mode invalidates pending JTAG input.
Queued-but-unsent and held escape bytes are discarded with source offsets;
held state never crosses ownership generations. In-flight accepted bytes retain
receipts. A partially delivered Set-2 stream is reported as uncertain (keys may
remain pressed), disables input and is never completed/released via UART.
Return stops and joins the keyboard worker before handing back the UART bridge.
Input failures require explicit recovery/reconnect before a fresh session; no
old queue is replayed. Host source offsets remain cumulative across discards.

The stream client holds at most one2400-byte frame, reads at most4096 bytes at a
time and limits decoded payload to64 words. It validates all ten ordered chunks
and matching `DONE` before publication: sequence, frame identity, address, byte
enable, count, status and CRC. Only frame cancellation uses an auxiliary UART
request; keyboard scans never enter the frame receiver.

**Readout loss is not a fault** (owner decision).
The mirror is read many times a second, so a corrupt readout only needs to
be dropped, never shown. While a `FRAME` is outstanding, and only then, the
splitter treats that frame's chunk payload CRC failure, or any header CRC
failure, as framing loss. It records a resync, then rescans the captured
bytes and discards them (never as console text) until the next CRC-valid
header, at most `HUNT_LIMIT` (16384) bytes. A later chunk address (skipped
chunk) or a `DONE` with chunks missing is also loss. When the frame shows
no progress for 0.1 s, a partial block is abandoned and the host sends a
`FRAME_CANCEL` probe of the same identity. `OK` then `FRAME_CANCELLED`
(active), or `MALFORMED` while owned (idle), proves the terminal. At most
three probes are sent, each answered within 0.1 s; a late probe reply is
ignored during the next frame. The frame is not published. The session logs
`bridge-frame-dropped` (reason, discarded bytes, probes, running and
consecutive counts), publishes `frame-dropped` and keeps the last good frame
live. The VGA status row appends `N dropped`; `bridge-exit` records
`frames_dropped`. Twenty consecutive drops, an exhausted probe bound or
hunt bound, or the 1 s frame deadline still fault. Unchanged and
fail-closed: CRC-valid protocol violations (identity, sequence, byte enable,
misaligned or duplicate chunk, count, premature `DONE`, `BUSY`/memory
terminals), the Stop cancel reply, claim/refresh/release PINGs, Files
window bursts, the mailbox and the JTAG keyboard `INPUT`/ACK path. A header
lost exactly on its boundary can leave raw payload that is
indistinguishable from console text until the resync starts. JTAG input
runs in its own worker and continues while frames drop. Keyboard mode is
gated on a running mirror with active input. A drop leaves the mode `bridge`
and input active, so it never ends the mirror or keyboard mode.

Stop waits for an outstanding auxiliary response, sends one matching cancel,
and drains its reply and the frame terminal before release. The deadline still
applies. A late cancel `MALFORMED` is benign only with a complete, validated
matching `DONE`, or after readout loss of the same frame (idle proof above);
an expired/unowned `BUSY` is never benign. Release proof requires
the current frame terminal, validated completion of every outstanding auxiliary
request, and the explicit release ACK. DONE alone never enables release or parser
relaxation while a cancel ACK is missing or invalid. Valid BUSY/memory
error terminals still permit checked cleanup after auxiliary completion, without
publishing the failed frame. A previous frame's
terminal cannot authorize handoff after a later incomplete or corrupt frame.
Unproven termination quarantines the session and blocks automatic Files handoff.

The `bridge-frame` event records the frame number, byte/request counts, selected
burst size or stream identity, monotonic request start, actual final read completion and publication
times, plus request-to-receipt and request-to-publication milliseconds. Receipt
means the transport returned the bytes later validated as the complete frame;
publication means the callback returned. Neither measures TUI rendering or
remote display latency. Streams also record `first_received_at`, the first
nonempty transport return after the request (which may contain console bytes),
and `received_at` covers the validated terminal. The Controller retains only the
latest complete pending bridge grid rather than queueing every frame. It records
`bridge-frame-ui-delivery` when it applies that grid to the model. The app records
`bridge-frame-widget-updated` after updating the mirror widget and
`bridge-frame-ui-refresh` in Textual's subsequent refresh callback. These separate
host boundaries do not prove terminal pixels, remote-phone latency or game response.
`input-enqueued` records in-process acceptance time, byte offset and length;
`bridge-input-ack` records checked JTAG accepted-prefix receipt for the corresponding translated
batch range. `batch_complete` identifies acceptance of its complete translated batch; join overlapping queue
offset ranges to measure acceptance through the final ACK. CLI subprocess and
socket timing are outside that interval. Timing events contain no frame or keyboard content.
The focused `test_n2l_bridge_session` regression verifies exact frame bytes and
10/38 request counts, capability fallback, rejection of bad sequence/address/
count/byte enable/status/CRC, keyboard no-replay and release behavior.
`test_n2l_bridge_stream` covers fragmented/coalesced streams, auxiliary replies,
sequence wrap, cancel/DONE races, terminal proof reset and complete-frame discard.
Its synchronous transport uses a local modeled clock advanced by returned 8N1
RX byte time and requested idle polls; model writes complete immediately.
Production frame/resync deadlines stay unchanged. Scripted late frame and cancel
replies must still fault and quarantine; host scheduler pauses do not count as
missing modeled bytes. Separate modeled native-RPC/protocol deadlines remain in
`test_n2l_bridge_session`; the real-clock PTY drain deadline remains in
`test_n2l_console.test_drain_is_bounded_by_the_deadline_and_succeeds_on_a_late_drain`.
`test_n2l_bridge_readout_loss` injects board-to-host link faults: a payload bit
flip, dropped byte and runs (including the two owner sessions' 357-byte and
118/258-byte runs), a duplicated byte, interleaved garbage, and a lost header,
chunk, `DONE` or whole reply. It checks one drop and later exact frames, probe
retry, late probe replies, probe/hunt/consecutive bounds, and JTAG keys
delivered exactly once in order while frames drop. It also checks that Stop
cancel, release, Files bursts and non-readout headers still fail closed.
Its synchronous UART fixture also advances a test-local clock only by 8N1 RX
bytes and idle polls, with immediate model writes and unchanged production
frame/resync bounds. A separately injected host-clock pause during a partial
replacement frame must not create another drop; charging that pause to UART
time is the negative control. Byte/idle progression and timely/late wire replies
have independent oracles. Stop-ACK fault tests allow the baud-derived full-frame
and ACK wire time plus bounded idle polls, then require the specific missing-ACK
fault and unproven release. The real JTAG worker uses explicit readiness/delivery
waits and retains its own real clock; the real-clock PTY deadline keeper above
remains unchanged.
`test_n2l_console_tui` runs `/bridge` through the real Controller and Session
over that lossy link. Dropped frames never latch the unresolved guest state
(`live_blocked`, "guest state unresolved"), and a later `/sync` is accepted.
In a control case, a CRC-valid wrong identity still latches it.
`test_n2l_console_com` checks the COM `SetupComm` sizes, a FALSE `SetupComm`
failing the open with its error code, the read-back sizes in the OPEN reply
and host log line, and the 4096-byte `R` bound. The Stop cancel reply, error
terminals after a loss, a `BUSY` probe reply, duplicate or backward chunks,
an unsolicited `FRAME_CANCELLED` and a late probe reply with another identity
stay fail-closed (`test_n2l_bridge_readout_loss`, `StrictAfterLossTests`).
`test_n2l_jtag_keyboard` covers the console settings round trip, bounded
backpressure, open/close failure, unknown delivery/no replay, ownership and
held-escape cancellation, source offsets and frame progress during a stalled
JTAG scan; the wire protocol, status attachment/wrap, prefix refusal and the
persistent Tcl stderr protocol (a Linux Tcl stub, no vendor package or device)
are covered by the common `tools/jtag/tests/test_n2a_jtag_keyboard.py`. Native process cleanup
has a separate hardware-free Windows fixture. These tests do not establish
physical input latency or cable behavior.
Controller and mounted TUI tests cover bounded latest-frame delivery and distinct
model/widget/refresh events, alongside existing Run and legacy bridge coverage.

A confirmed Build Run can enter the hardware bridge from Session mode
`unknown`, without asserting an idle Linux shell. Eligibility belongs to the same Session's exact successful approved
input operation (full byte delivery and payload SHA-256), with an earlier
successful unowned bridge PING, or a fully successful mailbox Files interval
whose supported-version claim, mailbox CLOSE, unowned release and guest-guard
completion were all verified. Files publishes bridge presence only after these
steps succeed, and the Controller retains that evidence so later Start screen
does not issue a new probe after Run. Files alone creates no Run receipt.
This evidence must belong to the same transport,
native owner, port/baud, prompt, nonce and protocol identity. Generic `/key` or `/input` never
creates this receipt. `console.screen` and `console.command.bridge` share this
eligibility; ordinary Linux bridge entry and the checked-shell legacy relay
path remain supported. No new probe, relay launch, restart, command replay or
shell synchronization is attempted to make an unknown foreground eligible.

Source digest, copy identity and control generation are rechecked at Run
confirmation. The approved guided job retains that immutable authorization through
ownership handoff; source/copy/session checks still gate actual delivery. After exact delivery, the immutable guest invocation
receipt survives host source edits/selection changes and CLI↔TUI ownership
handoff; these cannot alter the guest invocation already delivered. All later actions
still require the current control owner. Changed Session/transport/native owner
or protocol identity, or another nonpassive Session operation, invalidates the
receipt; bounded passive listen preserves it. Loader/go/monitor and warm-reset
operations clear earlier bridge-presence evidence under the operation lock,
even if the same transport subsequently returns to 115200 baud and Linux mode.
Programming requires disconnect first; disconnect/reconnect creates a fresh
Session and clears Controller bridge state. An out-of-band physical change
cannot be detected from local identity alone: after any external reset or
reprogram, reconnect and explicitly verify the bridge before a new Run. No
claim of hardware identity discovery is made. A valid receipt may support a
later explicit mirror entry after clean release, still without claiming idle
Linux. Ownership takeover does not cancel an already running bridge operation or
strand a delivered Run without observation.

Bridge admission is checked under the Session operation lock before entry or
wire work. A prewire refusal sends zero bytes and leaves health unchanged;
the Controller and attached job report a failed operation, without sticky
fault, quarantine or `live_blocked`. This exemption does not apply after the
claim/write path begins: short/late writes, refused or lost claims, ambiguous
replies and release failures retain existing fault and ownership guards.

Successful RELEASE proves bridge ownership release, not program exit. A bridge
entered for foreground Run, or one that has sent keyboard scancodes, returns
with mode `unknown` even if release succeeds. Return then reports
`bridge_released: true`, `shell_mode: unknown`, `program_exit: not observed`
and sends no automatic `/sync` or shell command. Exit the program deliberately
and establish that the prompt is idle before requesting an explicit `/sync`.
A bridge entered from checked Linux with no scancodes sent may retain Linux
mode and the existing checked Return sync. Files rejects a bridge without that
idle-shell provenance or with queued keys, and rechecks mode after release
before automatic synchronization. The separately confirmed guided Build handoff
above explicitly authorizes its bounded shell check after exact release even
from unknown mode. Discarded queued keys do not prove exit.

Bridge requests use `WindowsSerial.write_bridge`: exactly one 16-byte candidate
through the existing bounded native `L` bulk-write operation, one driver write.
They must not use the relay's paced `X` handler: its per-byte sleeps can exceed
the UART mux's 64-character inter-byte timeout (about 5.56 ms at 115200), causing
candidate bytes to fall through to the shell. Short or late native completion
is a wire fault even if the byte count is full. The paced relay path is unchanged.
Mailbox Files packets over the Windows adapter use native `P`, which keeps one
driver write per header or payload and the same wire-fault rule.

**Transport parity.** The directly opened port from `open_port` (native Linux
`/dev/tty*`) exposes the same transport method set as `WindowsSerial`
(`write_bridge`, `bridge_sequence`, `write_loader`, `duplex_uart`,
`write_binary`, `write_echo_credit`, `exchange_echo_credit`, `write_console`,
`backend_summary`, plus the DMA operations above), so every console, bridge,
Files, Screen, loader and echo-credit path selects the same operation on either
host. Each method performs its native opcode's semantics in-process with the
same size bounds and budgets (`L`/`B`: one write, at most 500 ms; `P`: at most
1.5 s; `Q`: at most 1.5 s; `X`/`E`/`F`: paced 0.5 ms, at most 500 ms; `Y`: the
console-frame wire time with the A5 gap). `bridge_sequence` executes the very
`P` code the Windows adapter embeds, bound to the port. Every operation keeps
the caller's absolute deadline (end = min(deadline, now + cap); preparation
spends the same authority and an expired end transmits nothing). Writes are
nonblocking driver writes against that end that never reconfigure the port or
wait on `tcdrain`. A short or late write, or any driver exception once an
operation touches the wire, latches `wire_fault`; from then on every transport
operation (including `read`, `write` and the DMA operations) refuses (close
only) until the port is reopened, as the adapter's exchange guard does.

Bridge reads separate the one-second protocol deadline from native RPC
completion. Every admitted read has at least 0.5 seconds of native scheduling
allowance, so a protocol deadline close to expiry does not orphan a healthy
adapter at a 50-ms RPC boundary. One in-flight read can extend observation by
at most that allowance; late bytes are retained but a reply received after the
protocol deadline is not accepted. Missing replies retain the existing bounded
idempotent retry policy; input and release are never replayed.

`bridge-write-attempt` records packet intent before native submission; raw TX
still means acknowledged complete write. A native `P` sequence instead records
`bridge-sequence-attempt` (first sequence number, item count, request bytes,
every header) before submission, and `bridge-sequence` (completed count, code,
RX bytes, elapsed milliseconds) after it. `bridge-primary-failure` preserves the
initial exception and `bridge-release-failure` separately records cleanup failure.
A closed or wire-faulted native adapter receives no release attempt. `bridge-exit`
records both errors, token and any release response fields. Cleanup must not
replace the primary failure or claim a clean exit. Native ownership quarantine
and the positive release-response checks remain in force. A bridge lease timeout
does not reset or halt Linux; recovery nevertheless requires independently
proven native ownership release and explicitly checked shell recovery, never
blind retries, guard deletion or relabeling an unknown Session as Linux.

Offline regression: the embedded native-adapter test asserts one bulk write per
bridge packet while relay writes remain paced, plus short/late failure handling.
Bridge model tests cover scheduling jitter, protocol-late reply rejection with
byte retention, primary-error preservation and no cleanup write on a closed
adapter. `test_n2l_run_bridge` exercises real Session/Controller prewire refusal
versus claim/write/release uncertainty, exact delivery, changing modeled frames,
key injection without replay, stale Session/native owner/protocol identity,
raw input and unsupported probe rejection. `test_n2l_run_bridge_ui` runs mounted
TUI and attached CLI Run→VGA→Return paths, continued observation after host source
edits/selection changes, and CLI→TUI handoff before starting the mirror. Existing
Build tests reject stale source and ownership at pre-send confirmation. Return must write no shell bytes for an
unknown foreground and keep the original command-sent receipt distinct.
These tests are offline models; actual game execution/exit, UART timing and
Linux recovery require separate physical evidence.

**Temporary Files mode** is explicit: `Start Files (pause bridge)` in the
Linux filesystem section is separate from F6. It accepts either a healthy
checked Linux prompt or an active bridge retaining idle-shell provenance with
no queued keyboard input on the same writable Session. From
bridge mode it stops new keyboard input, requests graceful release and waits
for the worker to finish. Release must be an OK response for the current claim
token with ownership bits clear; a missing, refused, wrong-token or uncertain
release quarantines the session and permits no shell command. Pending queued
keys and partial escapes are discarded with evidence, never replayed to the
shell or next owner. Only a fresh successful release result retaining Linux
mode permits checked shell sync. The selected legacy relay backend then performs
the pinned relay build/presence/identity check and exact activation confirmation.
The mailbox backend instead claims the bridge for the qualified daemon
[HELLO/OPEN/READY handshake](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service), with no
relay upload or shell replacement. Neither opens another UART owner.

Files controls are fresh for every interval. Only matched workbench READY
enables live FPGA Files capabilities; directional Copy uses the bounded source
snapshot, destination review and verified publication in [FILES](FILES.md). List/browse/download use
the selected backend's existing typed file channel; downloaded bytes require
its final digest.
Mailbox ACK is never used as a file publication result. The child starts IDLE;
no upload or transition implies Run. An explicitly reserved and started relay
child retains its existing keyboard routing. Bridge polling and keyboard
injection remain paused, with the VGA status marked paused/stale. Relay child
input is distinct from hardware-bridge input.

`Finish Files / resume bridge` refuses while a file request/transfer is pending.
For the legacy relay backend, its confirmation requests STOP; only the matching
END, original-shell status/prompt and checked sync, completed worker result and
healthy Session permit a new bridge claim. For mailbox, the matching successful
CLOSE must prove worker/child cleanup, followed by checked bridge release before
VGA can claim it again. BUSY requires bounded owner-bound CLOSE polling; UNKNOWN
retains the durable guard. The shell was never replaced. Failure stays quarantined with no automatic retry
or reclaim. Starting Files at a checked prompt returns to that prompt rather
than implicitly starting a bridge. Cancelling activation retains the checked
shell; Start screen explicitly resumes mirroring.

Every transition, asynchronous build result and confirmation is bound to its
originating Session and workflow. Claim tokens and fresh worker results bind
the release; fresh backend controls bind the return. Reconnection invalidates
old screen/send/Files state and confirmations, disables and detaches old
capabilities, and allows only a new explicit workflow on the checked Session.
Late build completion cannot populate a replacement workflow or issue a guest
command. A new image/session requires new activation and send confirmation.

Verification: `test_n2l_bridge_session` checks lost/wrong-token/still-owned and
disconnected release, quarantine and discarded keys. Textual pilots in
`test_n2l_console_app` check release → sync → READY → file operations → proven
handback, no implicit child Run, explicit child keyboard routing, rejection
with an in-flight file, stale results and reconnects during pause/sync/build/
confirmation/return, plus late builder and expired confirmation isolation.
`test_n2l_workbench_session`, the frozen codec remote tests and sanitized native
relay regression retain upload/publication/download/child behavior coverage.
These are offline checks; the final-image physical Files campaign separately
verifies readonly mounts, data/ELF publication and identical downloads,
no-replace refusal and restored bridge VGA/keyboard.

**Start screen** (VGA popup, Start mirror control or F6; enabled on a connected, synced,
healthy, non-live Linux prompt) is the one-click path to the live VGA mirror
and typing: the app builds the relay from the checked-in sources with the
default SDK ([n2l_console_relay.py](../../../src/nand2linux/tools/n2l_console_relay.py):
generated wire headers, the fixed qualified RV32 musl argv, `--strip-debug`,
`validate_elf`; cached under `<repo>/workdir/console/relay/<key>/` by
source+header+argv+SDK hash, so the second run is a cache hit and the build
reproduces the qualified relay bit-for-bit), runs one checked presence command
(`test -f GUEST && sha256sum GUEST`), and then either issues `/workbench ELF SHA
GUEST` and asks for **one** confirmation that shows the plan digest before
issuing the exact `/confirm DIGEST`, or — when the guest lacks a matching relay —
offers `/upload-workbench` with its estimate (~25 min at 115200) and does
nothing until that is confirmed. An image with the persistent console recipe ships the same relay
and copies it to that guest path at boot ([LIVE.md](LIVE.md), "Relay from the
app"), so on such an image the check succeeds without any upload. The relay keyboard contract (`legacy` default
or `persistent-v1`) comes from Settings → Advanced. Cancelling either modal
launches nothing (the pending `/workbench` plan is dropped as well). Quit and
Disconnect are refused while the screen is live: Return (or Ctrl-]) first, then
wait for the shell. The default SDK is the qualified toolchain relocated to
`<repo>/workdir/sdk/riscv32-buildroot-linux-musl/` ([n2l_console_sdk.py](../../../src/nand2linux/tools/n2l_console_sdk.py)
`relocate`: copy, re-root the manifest, re-hash, `verify_sdk`), prefilled in the
setup form when no manifest is saved. Status texts about the screen say what to
do (`screen not mirrored — press Start screen`, `No Linux session yet: Connect &
sync, then press Start screen`) instead of naming sampler internals.

F1, `?` or the Help button's review popup open a local key legend modal (`HELP_TEXT`,
also listed by `--plan`): global keys, the command boxes, quitting (Ctrl-Q or
Quit; Ctrl-C never quits), the VGA tab and keyboard-mode rules, the HOST/Build/Files
letters and the modal keys. It is presentation only (no controller or
workbench call); Esc, Enter, Q, F1, `?` or Close dismiss it, only one modal is
open at a time, and while it is open no key reaches the tabs, the command box
or the Linux child. Inside a focused text box every key, including `1`-`6`,
`/`, `:` and `?`, is text; Esc or Tab leaves the box first.

#### Doctor

The Doctor review popup offers two actions. **Run AI Doctor** (`app.doctor`)
writes a diagnosis bundle and starts a Herdr crewmate. It is described in this
section. **Run Script Doctor** (`app.script-doctor`, `/doctor script`) is a
deterministic in-TUI walk with no AI; it is described in
[Script Doctor](#script-doctor).

**Run AI Doctor** in the Doctor review popup, **Ctrl-D** (every F-key is taken:
F1–F9, F11 and F12 = Monitor; F10 is a menu key on some terminal emulators;
in keyboard mode on the VGA tab Ctrl-D is a Linux key) and the `/doctor` command
([n2l_console_doctor.py](../../../src/nand2linux/tools/n2l_console_doctor.py))
are always enabled — disconnected, faulted, quarantined or live — because the
Doctor reads state and files only and never touches the board. One press does
three things in order and reports each in the transcript:

1. **Bundle.** `bundle(controller, workbench, settings, repo_root)` collects the
   diagnosis from the objects the app already holds and `write_bundle` records
   it as `<checkout>/workdir/console/doctor/<stamp>/bundle.json` (schema 1,
   below; the stamp is UTC `YYYYMMDD-HHMMSS`) plus `SUMMARY.md` (one line per chip `✔/✘/? key — detail [source, age]`,
   the fault, the guard/native/Quartus records, every setting, the evidence
   paths, the transcript tail). Two presses in one second get a `-N` suffix; a
   stamp is never overwritten. Any key whose name contains `token`, `identity`,
   `password` or `secret` is replaced by `<redacted>` at every depth (guard
   record `native_token` / `native_identity`, owner record `token` /
   `native_pid_start_token`, the bridge owner token); evidence files (rx, tx,
   events, records, Quartus results) are named by path, never copied.
2. **Launch.** `workspace_id()` reads `herdr workspace list` (JSON) and takes the
   workspace labelled `nand2anything` (the focused one when several carry the
   label); `launch_plan` composes exactly the lines of the
   [herdr-orchestration skill](../../../.agents/skills/herdr-orchestration/SKILL.md)
   and `launch` runs them in order: `herdr pane list --workspace WS` (before),
   `herdr tab create --workspace WS --cwd <checkout> --label doctor-<stamp>`,
   `herdr pane list --workspace WS` (after) — the new pane is the one that
   appeared with the created tab's `tab_id` (read from the create reply when it
   carries one), else the one new pane whose `cwd` is the checkout —, then
   `herdr pane process-info --pane <pane>` until the pane's foreground is only
   a shell (`bash`, `zsh`, `sh`, `dash`, `fish`), polled every 0.5 s for at
   most 20 s (`PANE_READY_SECONDS`): a new tab still runs its shell startup,
   and an earlier start answers `agent_pane_busy: target pane … is not an
   available shell`. Then
   `herdr agent start doctor-<stamp> --kind codex --pane <pane> --timeout 30000
   -- --yolo` (or, with Settings → Advanced **Doctor crewmate harness** =
   `claude`, `--kind claude … -- --model claude-opus-5-5 --permission-mode
   auto`), retried after an `agent_pane_busy` answer until the same deadline,
   and `herdr agent prompt doctor-<stamp> '<prompt>'`. The tab label and
   agent name `doctor-<stamp>` (`agent_name`) obey herdr's agent-name rule — a
   lowercase letter first, then lowercase letters, digits, `-` or `_`, 1–32
   characters — which is why the stamp carries no `T`/`Z`.
3. **Report.** The transcript shows `Doctor: bundle <path> (summary <path>)` and
   `Doctor: tab <id> pane <id> agent doctor-<stamp> (<harness>)`. A failed step
   (no `herdr`, no workspace, a pane that is not a shell within the bound, a
   non-zero exit) is one `ERROR Doctor: crewmate not launched (<reason>); run
   manually: herdr tab create … && herdr agent start … && herdr agent prompt …`
   line; the bundle stays on disk. A tab this launch created is closed first
   (`herdr tab close <tab>`), so no orphan tab remains, and the reason ends
   `tab w4:t2B (label doctor-…) closed`. Only when that close fails does the
   line name the tab and pane ids and label (`tab w4:t2B pane w4:p2X (label
   doctor-…) already exist — reuse or close them`); the manual command then
   starts at `herdr agent start` with that real pane id.

The prompt names the bundle, the skill
[console-doctor](../../../.agents/skills/console-doctor/SKILL.md), the goal (a
stable console with Linux running and the VGA mirror live) and the **authority
rule** verbatim (`AUTHORITY_RULE`): software repairs — connect, sync, Ctrl-C +
listen + sync after PING noise, relay or boot-dir rebuild, guard archive with a
release note when the evidence proves the guest is at its prompt, settings
fixes — run on the Doctor's own authority; every **board action** — STOP
handback to a quarantined relay, program SOF, load/go Linux, monitor run, warm
reset, disconnecting a live relay — is offered only as a numbered
multiple-choice question in the Doctor's own pane with one `(recommended)`
option, waits for the owner's digit, is restated, then runs; never a default.
The AI Doctor has no TUI-side dialog protocol: its questions and answers live
in the Codex or Claude pane. The Doctor is a crewmate in the `AGENTS.md` sense, spawned by
the TUI on the owner's behalf; it reports in its pane and never widens its job.

Bundle schema (`schema` 1; every value is JSON-plain, paths are strings):

| Key | Content |
| --- | --- |
| `schema`, `timestamp` | `1`; UTC `YYYY-MM-DDTHH:MM:SSZ` of the press. |
| `repo` | `root`, `head`, `branch`, `worktree` (`unknown` when git cannot answer), `dirty` (bool or `null`). |
| `chips[]` | per chip: `key`, `state`, `label`, `detail`, `source`, `age`, `action` — the strip's own evaluation. |
| `status` | `connection`, `mode`, `health`, `fault`, `port`, `baud`, `busy`, `live_blocked`, `passive_only`, `console_input`, `live_owner`. |
| `bridge` | `present` (`null` = not probed), `prompt_noise`, `info` (version, mode; token redacted). |
| `screen` | `sample_state`, `sample_time`, `frame_updates`. |
| `evidence` | `output`, `session_output`, `rx`, `tx`, `events` — the session's stream paths (the guard's evidence dict), derived from `session_output` when no session is open. |
| `records` | `directory` (`workdir/n2l-console-owners` of the main repository), `guest_guard` and `native_owner`: `path`, `exists`, redacted `content` or `error`. |
| `settings` | every setup key (`port`, `transport`, `windows_python`, `host_directory`, `sdk_manifest`, `prompt`, `helper`, `console_input`, `quartus_bin`, `wsl_distro`, `boot_dir`, `loader_profile`, `loader_profile_sha256`, `loader_binding`, `doctor_harness`), token-like keys redacted. |
| `workbench` | `manifest`, `remote`, `child_state`, `message`. |
| `quartus` | `sof` (the strip's cached scan: path, name, mtime, sha256, `stale`, detail), `last` (`fpga`, `sof`, `programmed` history entries), `runs` (newest three `workdir/console/quartus/*/result.json`). |
| `history[]` | the last 20 pipeline history entries (`step`, `ok`, `when`, `seconds`, `detail`, extras), newest first. |
| `transcript[]`, `output_tail[]` | the last 60 controller log lines and command-output lines. |

`doctor_harness` (`codex` default, `claude`) is saved with the other settings
in `workdir/launchers/n2l_tui.json` through the launcher schema. Tests
([test_n2l_console_doctor.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor.py),
the app suite, [test_n2l_console_setup.py](../../../src/nand2linux/tools/tests/test_n2l_console_setup.py),
the launcher suite) cover the bundle content and redaction on fake states, the
summary, the prompt, the exact argv of both harnesses, `launch` with a
recording fake `run` and a fake clock (pane found by tab id or by cwd; a pane
busy once and then a shell gets the agent; a pane that never becomes a shell,
or stays `agent_pane_busy`, ends with the created tab closed and one line; a
failed close names the tab and pane; the first failing step stops the plan),
the button/Ctrl-D/`/doctor` paths with a mocked launch and the settings key; no
test spawns a process or writes the repository's settings.

#### Script Doctor

**Run Script Doctor** in the Doctor review popup and `/doctor script`
([n2l_console_script_doctor.py](../../../src/nand2linux/tools/n2l_console_script_doctor.py))
run a deterministic doctor inside the TUI, with no AI. They need TUI control.
A checklist dialog shows every stage as `pending`, `running`, `pass`, `fixed`
(a repair succeeded), `skipped` or `failed`, with its observation. **Close**
hides it and the run continues; pressing the action again shows it. **Stop
run** ends the run. Each finished stage is also one `Script Doctor: …`
transcript line.

The stages are checked in this order. Each check reads the app's live objects
only; when it fails, it names one repair:

| # | Stage | Pass when | Repair |
| --- | --- | --- | --- |
| 1 | Serial ownership | No guest guard record, no unresolved native owner record, no in-memory guest block | Probe (read-only): `bin/n2l_doctor`'s `gather` + `classify`. A native record whose release that classifier plans, with the PID proven gone and the FTDI device free, is moved (software). Otherwise the stage fails with the CLI recovery: quarantine (owner-only), `close-unknown` or the in-memory block (`bin/n2l_doctor recover`, TUI restart), a live session with the block (Run AI Doctor). |
| 2 | FPGA (USB-Blaster) | The last cable detection succeeded, or the design is running (Linux answered) | Detect (probe, `pipeline.detect`). |
| 3 | SOF fresh | The newest SOF exists, is not stale, and the boot ROM directory is not stale | Re-synthesize (board, `pipeline.synth`; a stale boot ROM directory is rebuilt first). |
| 4 | Programmed | The design runs (Linux answered), or the last programming succeeded after the SOF's mtime, or this run programmed; a re-synth in this run needs a new Program | Disconnect a non-live UART (software), then Program SOF (board, `pipeline.program`). A live mirror fails the stage: it ends only with its graceful STOP. |
| 5 | UART connected | Connected, not passive, no PING noise | Connect & sync (software, `pipeline.connect`); right after a Program in this run, Connect without sync (`console.connect`); passive: Disconnect + Connect & sync; noise: Ctrl-C, Listen 0.5 s, Sync. No port or `close-unknown` fails. |
| 6 | Linux booted | Mode `linux`, `live`, `bridge` or `files`, health ok | `unknown`/`boot-pending`: Sync (software). A shell-exchange fault: Disconnect + Connect & sync. A loader fault or mode (`cli.fault_kind` = `not-linux`), or a Program in this run: load Linux (board, `console.command.dma-load` of the production payload; a faulted session reconnects first). Without the payload: the monitor (board) when it can run, else the stage fails with the reason. Monitor mode and other faults fail. |
| 7 | Synced shell and bridge | Linux prompt synced; bridge presence known | PING noise: Ctrl-C, Listen 0.5 s, Sync; not probed: Probe bridge (software). |
| 8 | VGA mirror | The mirror is live (not stale) | Start screen through the bridge (software); through the relay when the bitstream has no bridge (board: build and upload over UART). |

The production payload is read from `workdir/console/linux-payload/` of the
main repository: `fw_jump.bin`, `Image` and `nand2linux_2m.dtb`. They are
checked against [console_dma.json](../../../src/nand2linux/cfg/console_dma.json)
by the same check as `bin/n2l_doctor recover --payload-dir`.

Authority, as the owner fixed it:

- **Probes and software repairs** run at once.
- **Board actions** are asked first in a TUI dialog with **Yes**, **Skip** and
  **Stop**. Esc is Stop. They are re-synthesize, program SOF, load Linux, the
  monitor run and the relay upload. Only Yes runs the action. Its existing
  action runs as a tracked job, and that job's own confirmation (the Program
  dialog, the `/dma-load` plan digest) is confirmed by that Yes; a software
  step that asks for a confirmation is rejected and fails. Skip records the
  stage `skipped` and the run continues, except at Linux booted, where nothing
  later could pass. Stop ends the run. The answer buttons and **Stop run**
  have no attached action: a CLI can start the run (`app.script-doctor`) but
  never approve its board actions.
- The Script Doctor does not do STOP handbacks, warm resets, TUI restarts or
  guard releases. Those stages fail and name the CLI or AI Doctor path.

Rules of the run:

- One repair is never repeated within a stage. When a check names the same
  repair again, or a repair's job ends anything but `succeeded`, the stage
  fails.
- The first failed stage ends the run; the later stages stay `pending`.
- A busy console is waited for up to 60 s per stage, then the stage fails.
- Repairs reuse the app's control actions and job tracker. **Stop run** during
  a repair cancels its job through `app.cancel-job`, the existing cancel path.
- The serial ownership probe runs on a worker thread, from a snapshot this TUI
  takes of itself. Discovery lists the other consoles. The Windows device
  probe runs only when this TUI is the only console, has no session, is idle
  and is disconnected (`gather(..., quiet_instance=…)`). The record move is
  `bin/n2l_doctor`'s (`retire_native_record`). It rechecks the SHA256 and that
  no other console started, right before the move. It moves the record to
  `workdir/console/doctor/<stamp>/retired-native-owner/` beside
  `RESOLUTION.json` and never deletes it.

At the end, a background job writes `script.json` (schema 1, `kind`
`script-doctor`) and `SUMMARY.md` to a new
`<checkout>/workdir/console/doctor/<stamp>/`, beside the AI Doctor's bundles.
`script.json` holds `outcome` (`healthy`, `failed`, `stopped` or `incomplete`,
with the stage) and `outcome_text`. It also holds `repo` and every stage:
`key`, `title`, `result`, `observed`, and `steps` (action, authority, label,
args, observation, answer, outcome, detail). It ends with the final `status`,
the `chips` and `settings`, redacted like the bundle. The transcript names the
outcome and both paths. When the run is not healthy, SUMMARY.md points at Run
AI Doctor.

Tests ([test_n2l_console_doctor.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor.py),
the app suite) drive the run with fake states:

- everything healthy: no question, every stage passes;
- a stale SOF: Yes runs Synthesize, Skip records `skipped`;
- not programmed: the Program and Linux-load questions;
- faulted with a proven-stale native record: released automatically, then
  Connect; without the proof nothing moves;
- a guard record;
- Linux not booted: the load question, Skip ends the run, the monitor fallback;
- Stop with later stages pending;
- a busy wait bound, no repeated repair, a failed job, cancel on Stop;
- no board action without Yes;
- the bundle and its redaction.

The app test presses the group button and types `/doctor script` against
patched Quartus and serial fakes. Skip and Stop run nothing. Yes runs
Synthesize and Program once each, through their existing actions. The run
stops at a failed Connect, and both bundles are written.

#### Doctor CLI

`bin/n2l_doctor` ([n2l_console_doctor_cli.py](../../../src/nand2linux/tools/n2l_console_doctor_cli.py))
is the Doctor without the TUI: it works when the app is faulted, has quit or
left a native owner record behind. The owner either runs it or asks it to
spawn the Doctor crewmate. It reads the main repository's `workdir/` (the
owner records' repository; `--repo-root` overrides) and its launcher
settings (`port`, `windows_python`, `doctor_harness`).

```sh
bin/n2l_doctor diagnose [--json] [--save]
bin/n2l_doctor recover [--yes] [--restart-tui] [--board --payload-dir DIR] [--json]
bin/n2l_doctor agent [codex|claude] [--dry-run] [--json]
# global: --instance ID  --port COMn  --windows-python PY  --repo-root DIR
```

**`diagnose`** is read-only and exits 1 when any finding is a fault. It
writes nothing unless `--save` is given; `--save` writes `diagnose.json` and
`SUMMARY.txt` below `workdir/console/doctor/<stamp>/`. No private session
directory is created at all, so none is left at exit: every subcommand
holds its attachment in memory. The TUI's own control audit still records
the Inspect reads. It reports:

- the running console instances ([control discovery](CONTROL.md)). With one
  instance, or the `--instance` given, it attaches with `MemoryClient`: the
  `n2l_console_cli.Client` attach/call protocol with the attachment held in
  memory, so no session file is written. It reads `state`: connection,
  mode, health, fault, busy, running jobs and the Program chip;
- each native owner record `workdir/n2l-console-owners/COMn.json`. A record
  is **held** when it says `open` while a console process runs. Any other
  record is **native ownership unknown**, including `open` with no console
  running. A release is planned only when the TUI state agrees that
  ownership is unresolved: no console runs, or the attached console
  reports `close-unknown`, or it is `disconnected`/`closed` and idle (not
  busy, no running job). Otherwise the record is **transient**: an
  ordinary connect writes `starting; ownership unknown`, with no PID, for
  about 5 s. That is reported as info, with no plan, and also applies when
  no console could be attached. An unknown record with no
  `native_pid_start_token` is never planned for release. It cannot be
  proven by this tool (plan `native-manual`, owner only);
- each guest guard `guest-*.json`: **quarantine**;
- a Windows check run by the native `python.exe`. It reads the FTDIBUS
  `LatencyTimer` and serial of the port from the registry, read-only. For an
  unknown record it also checks the recorded native PID
  (`native_pid_start_token`). The PID is **gone** only on positive
  evidence:
  - `OpenProcess` fails with `ERROR_INVALID_PARAMETER` (87, no such
    process);
  - or the process opens and `GetExitCodeProcess` succeeds with an exit
    code other than `STILL_ACTIVE` (259);
  - or `GetProcessTimes` succeeds with a creation time other than the
    recorded one (the PID was reused).

  Both return values are checked. Any other `OpenProcess` error (for
  example access denied), a failed read, a missing recorded start time, or
  a running process with the recorded start time leaves the PID unproven. Only when no console runs and the PID is proven gone, it checks
  that the FTDI device is free: a D2XX `FT_OpenEx` followed at once by
  `FT_Close`, with no UART bytes. This read-only diagnostic uses the
  `ftd2xx.dll` that ships with the FTDI driver; it is not a serial backend
  (there is no D2XX serial backend);
- the TUI's **in-memory guest block** (`Controller.live_blocked`). A failed
  bridge, live, workbench or Files operation that faults the session sets
  it, and it writes no `guest-*.json`. Connect then answers `Guest state
  unresolved; read-only observation only` and Disconnect answers `Native
  close only; guest quarantine remains`; only a new TUI clears it. Evidence
  is read without control:
  - the TUI's own words in the retained transcript messages (every
    `view.transcript-page`): `guest state unresolved, no reconnect/sync`,
    `live state unresolved: no reconnect/sync`, and the two refusals above;
  - the VGA sample state `guest quarantine possible` (`view.vga`);
  - when this client already owns control, a refused `console.connect`
    while the console is disconnected and idle. A non-owner's capabilities
    report only `not_owner`, so they are not asked;
  - a VGA frame fault on its own, since it always faults the session inside
    the bridge operation;
- the last `fault` event of the newest session `events.jsonl` (below
  `workdir/console/*/` and `workdir/console-control/*/`). It is cleared by a
  later `mode linux` event. With a TUI attached, it is history only.

Each finding has a status (`ok`, `info`, `fault`), the observation and one
recommended plan with its authority. `--json` prints `{schema: 1, findings,
recommended, facts}`, redacted like the bundle: owner tokens are never
printed.

| Finding | Plan | Authority |
| --- | --- | --- |
| In-memory guest block with no guard record on disk, including VGA `frame decode failed: payload CRC mismatch` | TUI restart: `app.quit`, a new TUI, then Connect + Sync | software |
| Bridge VGA readout faults (kind `vga-readout`), which remain faults after readout loss became a drop: `frame auxiliary response missing`, `frame auxiliary sequence/deadline mismatch`, `frame cancellation unproven`, `frame terminated: X`, `identity/address/order mismatch`, `rejected cancellation without complete matching DONE`, `bridge readout resync failed` (probe bound), `… consecutive frames; link unusable`, and any other `… no frame published`; the hunt bound arrives as `frame decode failed` | Raised inside the bridge operation, so the TUI latches `live_blocked`: TUI restart, then Connect + Sync; with no console running, start it first | software |
| The same block while a `live`, `bridge` or `files` session is still connected | `bin/n2l_doctor agent`; the session ends only with the graceful STOP | board (offered by the Doctor) |
| Known shell-exchange fault texts: `status/prompt mismatch`, `deadline waiting for`, `echo mismatch`, `unconsumed bytes`, `sync body not empty`, `shell echo …`, `reply completed after deadline` | Ctrl-C where admitted, Disconnect, Connect, Listen 0.5 s, Sync | software |
| Program chip running | Wait for it to exit; or Ctrl-C, Return (bridge), Sync | software |
| Disconnected, no fault / connected, prompt not verified | Connect + Sync / Sync | software |
| Native ownership unknown with a PID token, and the TUI agrees (none running, `close-unknown`, or idle and disconnected) | Verified release (below) | software, with proof; the TUI quit needs a typed `yes` or `--restart-tui` |
| Native ownership unknown with no PID token | Verified by hand (`native-manual`) | owner only |
| Unknown record while the TUI does not agree (connected, busy, running a job, or not attached) | None: diagnose again when idle | — |
| Known loader, DMA or monitor fault texts (`post-DMA …`, `post-G strict Linux synchronization failed`, `Linux sync forbidden`, `loader`, `boot DMA …`, DMA deadline/short-write/read/guard faults, `reset/reidentify`, `monitor halted`, `monitor report …`), `loader`/`monitor` mode | `pipeline.program`, Connect, `console.command.dma-load` of the production profile, Sync | **board** |
| Guest guard record on disk (with or without the in-memory block) | The owner-only procedure of the [console-doctor skill](../../../.agents/skills/console-doctor/SKILL.md), printed only | owner only |
| No console running | Start `bin/n2l_app`, rerun | software |
| Any other fault text (a bare `failed` or `status` is not enough) | `bin/n2l_doctor agent` | software |
| LatencyTimer ≠ 1 ms | Optional owner setting (Device Manager, admin) | owner only |

**`recover`** runs one plan: the recommended plan of the first blocking
finding. The order is quarantine, then native ownership, then the TUI state,
then a running program, then the last event. It acts only through the
attached TUI CLI (`take-control`, finite actions, `confirm`, `job`,
`app.release-control`) and never opens a COM port.

- **Confirmation.** Every step, and every TUI confirmation token a step
  returns, is asked first. A declined prompt stops the plan; a declined
  token is rejected with `app.reject-confirmation`. Prompts have three
  levels:
  - **software** (`[y/N]`): `--yes` skips it;
  - **TUI**: quitting the owner's TUI (`app.quit`, for a TUI restart or a
    native release) and typing the relaunch line into its Herdr pane. It
    needs a typed `yes`, or the separate `--restart-tui` flag. `--yes` never
    implies it;
  - **board**: needs a typed `yes`, always.

  With no terminal, an unskipped prompt is refused, so `recover --yes` run
  non-interactively never quits the TUI or types into its pane.
- **Board steps.** They run only with `--board`. `--payload-dir` must hold
  `fw_jump.bin`, `Image` and `nand2linux_2m.dtb`, each matching the byte
  count and SHA256 of
  [console_dma.json](../../../src/nand2linux/cfg/console_dma.json); this is
  checked before any action. Each board step and its TUI token needs a typed
  `yes`, even with `--yes`.
- **Jobs.** Each job is waited for with a bounded timeout. Anything but
  `succeeded` stops the plan, with no retry or replay. A job still active at
  its timeout is reported, not repeated. Control is released at the end.
- **Ctrl-C.** It is sent only where the console admits it: `input.enter`,
  `input.send 03`, `input.leave` in keyboard mode of a live mirror, or
  `/key 03` on a verified, healthy Linux shell. A faulted or unsynced
  session refuses input, so the step is then skipped with that reason.
- **Verified release.** A record with no PID token is refused before
  anything is quit. A running console is quit only when a fresh `state`
  shows it idle (not busy, no running job) with its connection
  `close-unknown`, `disconnected` or `closed`; otherwise the refusal names
  the reason. The quit is a TUI-level `app.quit`, and discovery must show no
  instance within 10 s. Then the facts are gathered again. The record is
  released only when the PID is proven gone, the device is free, the
  record's SHA256 is unchanged since the check, and discovery just before
  the move still shows no console. It is renamed, never deleted, to
  `workdir/console/doctor/<stamp>/retired-native-owner/COMn.json`, beside a
  `RESOLUTION.json`: `moved_at`, `from`, `sha256`, `reason`,
  `verification` (PID state, device probe, serial) and `authority`. It
  carries no token.
- **TUI restart.** It is refused while a guard record is on disk, a live
  session is connected, or a fresh `state` shows the console busy or
  running a job. The TUI's Herdr pane is the pane whose foreground
  process is the instance PID (`herdr pane list`, then `herdr pane
  process-info`). Its argv and cwd come from there, or from `/proc/<pid>/`
  when no pane runs it. The relaunch line is `cd CWD && ARGV`, with every
  flag kept except `--output`: that gets a fresh sibling,
  `<old>-restart-<stamp>`, because the old directory already holds
  `session-0000`. After a TUI-level `app.quit`, discovery must show that
  instance gone within 10 s. Then the line is typed with `herdr pane run`,
  but only after a second TUI-level confirmation and only when the pane's
  foreground is a shell. The Doctor waits up to 60 s for a new instance at the same
  checkout. Otherwise the line is printed, with `bin/n2l_tui` (saved
  settings) as the alternative. Connect + Sync is never sent in the same
  run; the next `recover` does it. A step refused with one of the block's
  refusal texts names this plan.
- **Quarantine.** This command only reads guest guard records; it never
  moves, edits or deletes them. A quarantine finding stops `recover` before
  any step.

**`agent`** writes a schema-1 bundle with `write_bundle`. The fields come
from files and the attached `state` when a TUI runs: chips, status and
records. The evidence paths of the newest session, `source: bin/n2l_doctor
agent` and the diagnose report under `doctor_cli` are added. Screen,
bridge, history and transcript are empty because there are no TUI objects.
It then starts the Doctor crewmate with the same
`workspace_id`/`launch_plan`/`launch` as Run AI Doctor (including the shell
wait and closing the created tab on failure). The harness is
`codex` or `claude`, defaulting to the `doctor_harness` setting. The prompt
adds that the bundle came from this command. `--dry-run` prints the herdr
plan without running it; a failed launch prints the manual command.

Tests
([test_n2l_console_doctor_cli.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor_cli.py))
use fakes for discovery, the attached CLI, the Windows check and git. They
cover every classification (including `failed`/`status` texts that are not
known faults), PID-gone evidence and PID reuse, and the embedded Windows
script itself. That script runs under fake `kernel32`/`ftd2xx`/`winreg`:
error 87 against access denied, failed reads, reuse, and no device probe
before the PID is proven gone. They also cover the device probe only with
no console, the confirmation levels (`--yes` with no terminal never quits
or types into the pane; `--restart-tui` is the explicit consent; typed
`yes`), `--board` gating, native release refused for a PID-less record and
for a busy, job-running or connected console, both running-console guards
in the release, write-free `diagnose` and `--save`, the in-memory client,
production payload checks, no retry after a failed job, TUI token
rejection, the Ctrl-C path, the verified release (it moves the record,
never deletes it, and leaves quarantine byte- and mtime-identical), every
refusal, `--json` redaction and the agent bundle and plan. For the in-memory
block they cover each evidence source (including a marker on the second
transcript page, and owner-only capabilities), the rule that a guard on disk
wins, the live-session refusal, relaunch in the TUI's pane with a fresh
`--output`, the printed command when no pane runs it, no typing into a pane
that is not at a shell, a declined quit or relaunch, and a TUI that does not
exit.

### Local file preview and Build backend

#### Explicit local Preview

Preview on one checked Host file opens that ordinary file in a local modal.
Preview on one checked FPGA file performs a bounded verified read and opens
that result in the same modal. Missing, cancelled or failed reads do not create
preview eligibility. Preview never builds, uploads or runs a program.

[The viewer](../../../src/nand2linux/tools/n2l_workbench_preview.py) reads at most
65536 display bytes. Generic HOST preview uses
`regular_slice(path,offset,length)` with a leaf-nofollow/nonblocking descriptor
reader; the UI requests offset0. Files workspace reads use their rooted safe
store. Build source snapshots and C preview use the separate `source_bytes`
reader with nofollow traversal of every directory component.
The reader rejects nonregular files, invalid range bounds, leaf replacement and
detected size/mtime/ctime changes across the read. Large ordinary files yield a
bounded prefix, labelled TRUNCATED with exact local range and total file size.
These are coherent descriptor snapshots, not a sandbox or prevention of later
changes to the file after Preview has loaded.

Completed downloads retain guest path/range with their existing local size/SHA
receipt; no wire contract changes. Preview rereads the entire <=256KiB saved
download, checks exact size/SHA, then displays at most65536 bytes. Only a matching
current-controller receipt earns the `Verified guest download` origin label;
opening the same path through HOST labels it merely HOST. No sidecar import or
historical-session artifact injection supplies a receipt.

`T`/`H` select UTF-8 text/hex. Invalid UTF-8 bytes and Unicode/terminal controls
are escaped in text; hex shows byte offsets and printable-ASCII gutters. Empty
files are explicit. Long lines wrap within the local bounded snapshot. Arrows,
PgUp/PgDn and Home/End scroll locally; Esc/Q/Enter/Ctrl-C close. Even while the
read is loading or failed, all other keys—including mouse, F2..F5/F10,
connection commands and Run/Build shortcuts—are consumed by the modal. Closing a pending read cancels/discards its eventual result, not any
existing Build or guest process. Preview errors/cancellation do not invalidate
the selected source, plan, build artifact or saved build diagnostics.

The existing host worker performs the bounded local read while the single live
UART worker continues. Preview requires that host worker idle; it cannot steal
an active Build job. The current actual VGA grid remains unchanged beneath the
local view. No auto-read on selection or reopening, and no auto-execution.

Verification: [preview tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_preview.py)
cover empty/UTF-8/invalid/control data, bounds/truncation/long lines, range errors,
special files/symlinks/replacement/mutation, receipt hash mismatch, failed/cancelled
reads, preserved Build state and modal key isolation; the Textual app's
`PreviewScreen` tests cover the rendered modal without a device.

#### Tab actions

[n2l_workbench_ui.py](../../../src/nand2linux/tools/n2l_workbench_ui.py) supplies
the local tab controller (`Workbench`) consumed by the Textual app through
`action`, `remote_command`, `poll` and `lines`; its curses-era `key` router is
kept only by its unit tests; it is not an active product interface.
`--host-directory` redirects the drop-box listing (default
`src/nand2linux/sw/dropbox`, or the saved setting), and `--sdk-manifest` supplies an explicit local manifest. Startup
does not scan, validate, connect or build automatically. The Linux tab and its
sections are selected with `2`-`7` or the mouse; every key there is consumed
locally.

The Textual Files tab uses the [two-pane workspace](FILES.md) and the Build
tab selects a catalog program or explicitly browsed `.c` source for automatic planning and compilation.
The Workbench model retains its low-level command grammar for diagnostics and
regression tests; the visible Files actions do not expose the old Send as is,
Compile and send, `/host` or child-reservation controls. Source editing
remains external. The app never executes a copied file during Copy.

The local worker has no Session/transport reference. The app's 50 ms tick
continues polling the existing UART owner on every tab. Switching tabs neither cancels
jobs nor sends guest input, sync, STOP or disconnect. C/Ctrl-C on a local tab
cancels only the HOST job; a late result after cancellation is discarded. A busy
job accepts no queued build actions. Errors and filenames are escaped before
rendering. On application exit the local worker is cancelled and joined with a
35-second bound before existing console cleanup. Compiler execution retains the
backend's 30-second limit; SDK inventory verification does not execute tools.

The disconnected
[UI tests](../../../src/nand2linux/tools/tests/test_n2l_workbench_ui.py) cover
explicit plan/build, one-use outputs, browser paging, invalid selection, missing
SDK, cancellation of late success, plan scrolling and control escaping.
[Data-upload tests](../../../src/nand2linux/tools/tests/test_n2l_hostfile_upload.py)
cover snapshot bounds (0,262144,262145 bytes), link/directory refusal, `.c` as
data, the `:upload-data` refusals, 8KiB and empty round trips at window1 and3
with SHA256 on both ends, and frame-sequence identity between an ELF and a data
upload of equal length. The Textual app's pilot tests prove the UART owner is
still polled on every tab and local keys never reach live guest input. These
tests inject fake builders; they do not establish real libc or FPGA execution.

### Isolated file/control service components

[n2l_file_service.py](../../../src/nand2linux/tools/n2l_file_service.py) and
[n2l_child_service.py](../../../src/nand2linux/tools/n2l_child_service.py) are
transport-independent components. They allocate no wire kinds and are not wired
to the live Pump, scheduler or guest relay. The Python syscall adapter runs only
in offline host tests; no Python availability on the guest is assumed.

`Upload` binds a nonzero session/transfer identity, length0..256KiB and canonical
SHA256. One outstanding chunk is allowed, with increasing sequence/offset and
at most128 bytes, derived within the existing `n2l_live.PAYLOAD` budget. It grants
the next credit only after a complete chunk write; short writes advance a private
cursor and emit no premature ACK. Uncredited/out-of-order/oversized chunks fail
the transfer. A stale session is rejected without affecting the active transfer.
Seal requires exact length/hash and successful temporary-file fsync. Publication
is a separate call; no upload operation launches a child or sets executable mode.

`AtomicFile` creates an O_EXCL mode0600 temporary under a held directory fd.
Publication uses same-directory link then temporary unlink and directory fsync.
Fsync supports consistency within the current session/runtime filesystem;
the FPGA RAM filesystem is not power-persistent and this is no reboot guarantee.
An existing destination yields CONFLICT without replacing any bytes. This version
offers no overwrite operation; a different name requires a new explicit transfer.
Other publication failures yield UNKNOWN because the link may already exist.
UNKNOWN/PUBLISHING/COMPLETE cannot be cancelled or replayed. Before publication,
cancel closes/unlinks only the owned temporary. Worker fd cleanup never removes
the published destination. Pending temporary cleanup after lost worker ownership
requires reconciliation; the host may not invent success or replay the request.

`ReadFile` reads a bounded range of at most256KiB in128-byte chunks, with sequence,
absolute offset and final SHA256 of bytes actually read. Larger files require
further explicit ranges. Short reads are not assumed EOF; zero read or completed
range ends the operation. Reads are not restricted to /host and do not promise
a coherent snapshot of a concurrently changing file. Directory browsing through
guest syscalls, wire envelopes and live Upload UI remain separate integration
work.

### Host mailbox: `/host`

`/host` is the one directory users see: the host writes into it, Linux only
reads it. Before the relay takes the console, the `/workbench` launch
(`n2l_live_session._run`, after the relay identity probe) runs the checked
shell steps of `host_area_commands` (`n2l_file_service.py`): mount a 4 MiB
tmpfs at the hidden path `/.host-rw`, bind it at `/host`, remount that bind
`ro,noexec`, then verify both mounts in `/proc/mounts`, directory identity with BusyBox
`test -ef`, and a real exclusive temporary write visible through `/host` plus
a refused write through that readonly view. The probe uses `mktemp` in the
reserved namespace and removes only its own temporary. Each step must exit 0 with its exact expected output, so
a BusyBox without bind/remount support or a pre-existing plain `/host` or
`/.host-rw` directory faults the activation before any relay exists (fail
closed); re-activation on a boot that already holds exactly those mounts is
accepted, and a `host-area-ready` event is recorded. Fresh images establish
this pair before starting hostd; the shared writer, capacity, no-replace and
non-UART logging contract is owned by
[hostbridge Linux](../../src/nand2linux/hostbridge/LINUX.md). The UI offers
`/host/NAME` (`offered_write`) while the wire PATH of every upload or delete is
`write_path`, the same name below `/.host-rw`, where the worker's temp/seal/link
publication runs unchanged. LIST, STAT and downloads use `visible_path`: they
address `/host/NAME`, refuse `/.host-rw`, and the root listing hides that entry.
Linux sees every published file read-only and non-executable and copies it out
wherever it likes before editing or running it (for example an explicit Run of
`/bin/cp /host/NAME /tmp/NAME`, then a Run of `/tmp/NAME`). The mount prevents
accidental Linux writes to host files, including a child whose `cwd` is
`/host`; root can still remount deliberately, so this is not confinement
against a hostile root.

These syscalls may block, even with O_NONBLOCK. They must NEVER run in the Pump
or relay event loop. Future guest integration requires a separate owned worker,
bounded nonblocking IPC, one outstanding operation, deadline/termination and
no replacement until the previous worker is reaped. Cooperative lease/input/video
progress and actual transfer throughput are not proven by these offline helpers.
Root owns the shared scheduler/relay integration and protocol allocation.

`ChildSlot` is an inert reservation model for an explicitly NEW idle workbench
session with exact proposed service revision/capability match. Its service
revision is not an allocation of the existing transport header version. Open
Shell and Run reserve the same IDLE slot with monotonically increasing IDs.
Launch holds an immutable literal argv tuple (1..32 strings,4096 encoded bytes)
with explicit absolute executable path and cwd. There is no PATH lookup, prompt
inference, shell injection, implicit launch or foreground interruption.
RESERVED becomes RUNNING only on matching confirmation; launch errno or exact
exit-code/signal becomes EXITED and requires matching host acknowledgement before
IDLE. Lost session becomes UNKNOWN, never permission to launch or retry.

[Offline tests](../../../src/nand2linux/tools/tests/test_n2l_file_service.py)
exercise real Linux file syscalls only within temporary workdir fixtures and
injected failure points. They cover partial-write credits, binary SHA/length/
sequence faults, conflict races, old-file preservation, cancellation, empty files,
uncertain post-link failure, bounded reads, reservation exclusivity and exact
status/argument preservation. They are neither guest execution nor scheduler,
wire, syscall-worker-supervision or physical acceptance.

### Isolated C guardian/worker prototype

[workbench/service.c](../../../src/nand2linux/sw/workbench/service.c) exposes
fresh-session child reservation, literal execve, CLOEXEC exec-error reporting,
one filesystem worker, bounded nonblocking IPC and separate cleanup state.
Its [README](../../../src/nand2linux/sw/workbench/README.md) owns API/dependency
details and the explicit host fixture command. It uses Linux/POSIX C and requires
qualified musl/libc/syscall support for RV32; it is not a freestanding adapter or
a claim of guest Python availability.

Only the worker executes filesystem calls. The guardian closes inherited device
descriptors in both children, retains a child-leader identity until cleanup, and
uses subreaper/WNOHANG observation. Stub lease/input/video callbacks run before
bounded polling. The CONFIG_NET-disabled target requires two anonymous IPC pipes, not AF_UNIX.
Fixed-record accumulation retains partial read/write offsets with one credit;
nonblocking guardian progress is bounded to one write/read per tick. Partial EOF
or a broken pipe makes pending work UNKNOWN, never a replay. Worker acceptance
samples CLOCK_MONOTONIC internally after read;
time at or beyond the deadline yields UNKNOWN, never success or automatic replay.
Caller snapshots cannot authorize late completion. Targeted and catch-all reaping
both clear worker identity, credit and IPC ownership. No UART client, wire kind, shared scheduler edit, PTY creation,
termios restoration or final handoff codec is introduced. Ordinary pipes stand
in for child stdio in host tests; an actual PTY adapter remains integration work.

Whole-component cleanup is an explicit terminal operation. It stops the worker
as well as the child group and must not be used as normal Run-exit acknowledgement.
The child remains EXITED until matching acknowledgement with child-family proof,
consumed output and per-reservation reaper exit permits re-arm. Surviving escaped descendants make cleanup incomplete; ECHILD and
output EOF are required for complete process/fd cleanup, which alone does not
authorize UART handoff. Child status, launch errno, operation UNKNOWN and cleanup
INCOMPLETE are distinct; success in one field never overwrites failure in another.

The selected NEW-session product boundary preserves the original shell waiting
for the guardian. Surviving-guardian failures retain input ownership; guardian
death may return framed bytes to that original shell. It is UNKNOWN, not guaranteed
quarantine or permission to send STOP/reconnect/probes. No exec replacement or
getty policy change is authorized. Live owner02 is not retrofitted.

[host_test.c](../../../src/nand2linux/sw/workbench/host_test.c) supplies actual
host fork/exec/worker/child/guardian-death vectors, literal arguments/cwd, fd
inheritance, exec errno, stalled/cancelled workers, late replies and surviving
descendants. Its [runner](../../../src/nand2linux/tools/n2l_workbench_guest_test.py)
uses fresh workdir output, one owned subprocess tree at a time,20s compilation,
25s fixture and60s campaign limits. It records exact source/compiler hashes,
argv/return codes and teardown even on assertion failure. It neither builds a
target executable/SDK nor establishes RTL, target syscall timing, fairness,
final handoff or physical acceptance.

### Worker filesystem implementation boundary

The C [file worker](../../../src/nand2linux/sw/workbench/worker_files.c) implements
browse/stat/read and explicit upload/seal/mode/no-replace publication behind two
pipes. Its [API documentation](../../../src/nand2linux/sw/workbench/README.md)
owns record/event shapes. One job,128-byte credit,256KiB upload/range bound,
4095-byte pathname plus NUL,8192-byte aggregate descriptor storage, immutable30s
assembly deadline and separate <=5s ordinary worker-operation deadline apply.
Only the exact [hash capability](LIVE.md#selective-hash-operation-deadline-capability)
grants the four hash operations 55s guest/60s receipt; all identity checks,
assembly/cleanup bounds and no-replay rules remain unchanged. Names remain
bytes, including non-UTF8; UI must escape them. No automatic replay or overwrite.

Publication mode0600/0700 is an explicit prepublish metadata operation, never an
implicit Run. Existing-name conflict permits explicit new basename/cancel only.
Temporary cleanup verifies source fd/device/inode/path/size/content SHA; replaced
or uncertain paths are retained and reported UNKNOWN. The check and unlink are
not atomic against root races and are not a write sandbox. Published-name
uncertainty never authorizes deletion. RAM fsync is not power persistence.

The guardian exposes matched session/job/request events with operation outcome,
errno/syscall phase and independent cleanup state; event consumption releases
credit but never implies retransmission. Actual source tests cover filesystem
syscalls in host workdir fixtures; root codec/Pump/PTY integration, repeated child
re-arm, qualified RV32 execution and the complete hello/VGA path remain separate
gates. The Python service is a reference, not a guest runtime requirement.

An active file job outlives its individual IPC requests. Worker loss between
acknowledged steps must emit matching UNKNOWN/filesystem-cleanup-INCOMPLETE even
with no pending pipe record. Preserve the first unconsumed UNKNOWN through
reaping; distinguish successful DONE/CANCELLED terminal jobs, which remain final.
Process reaping does not imply orphan-temp removal or authorize a child signal.

### Per-reservation child release

[child_reaper.c](../../../src/nand2linux/sw/workbench/child_reaper.c) separates R's
child-family reaping from G's independent filesystem worker. Normal child exit
keeps G/W/video/file service alive and never implicitly kills descendants. A
matching exit acknowledgement requires exact status, drained/consumed output,
R's family-ECHILD record and actual successful R reaping before IDLE. Missing or
failed R proof means UNKNOWN, never a guessed release. Explicit group SIGTERM
may request cleanup; escaped/ignoring descendants stay incomplete. Bounded output
backpressures the child instead of silently dropping bytes. The child supports pipe and PTY launch boundaries; root owns Linux-console/VGA
framing and final handoff.

### Transport-independent file envelope translation

The [C adapter](../../../src/nand2linux/sw/workbench/wire_adapter.c) consumes root's
matched revision2 file envelopes through generated constants; it does not replace
CRC/COBS or own UART. BEGIN/MODE/STAT scalar data use explicit big-endian conversion,
with raw byte paths/data and no native-struct wire copies. External session/job/
contiguous request identities are retained separately from internal IPC request IDs.
Event generation increases globally within a session without wrap. Only the exact
current session/job/request/generation ACK consumes the internal event; the one
remembered consumed tuple is inert on repetition. A late UNKNOWN after an earlier
OK uses a new generation; old receipts cannot erase it. Malformed or mismatched
traffic faults before new service admission; no retry/sequence repair is implied.
Matched capability/initial-IDLE authority, actual sends and their deadlines, Pump,
video/PTY/child actions and final handoff remain owned by root integration.

A FILE receipt must match the adapter's previously exposed current tuple before
refreshing service state. If refresh finds that worker loss replaced the event,
the new UNKNOWN generation remains unconsumed and the old receipt faults.
A guessed next generation cannot cause refresh to create and consume an event
that was never exposed. An exact last-consumed receipt remains inert.

The workbench's reserved child supports a real Linux PTY boundary. Its
reservation reaper is the controlling session leader and subreaper; child
stdio uses a cooked 80x30 slave with TERM=linux. The guardian holds nonblocking
master references and feeds PTY output through bounded peek/consume delivery
to the existing Linux VGA terminal sink. Input is an explicit session/reservation
operation of at most 128 bytes with partial-write accounting, never command
injection. Output EOF (including Linux PTY EIO) is separate from family proof.
Re-arm requires consumed output, exact child status and receipt, and the reaper's
successful full-family proof. The file worker survives child exit. Escaped
survivors prevent proof; normal exit does not kill them. Reaper death remains
UNKNOWN. The host tests cover controlling tty, terminal signals, fd isolation,
backpressure, exec failure, descendants and repeated reservations; they do not
establish target execution or physical VGA acceptance.


The child adapter stages bounded literal descriptors under an immutable30s
assembly deadline. COMMIT only reserves; separate RUN launches the real PTY.
Cancellation is restricted to proven unlaunched reservations. Child controls
have separate contiguous request IDs and increasing event generations. The
transport owns the7s control-through-ACK deadline and lease, with no short
running-child lifetime timeout. Exposed ordinary outcomes remain stable until
ACK; fast EXITED follows acknowledged RUNNING as a new generation. UNKNOWN
replacement cannot be consumed by stale or guessed receipts. Terminal receipt
requires all output consumed and successful full-family/reaper proof before
re-arm. Root owns child input reservation binding and must prevent old queued
input from entering a new reservation.


### Files UI and remote mailbox composition

The standalone `/mailbox-hello` console diagnostic runs only from checked idle
Linux at the explicit owner baud, after the daemon readiness check. It claims
the hardware bridge, records the mailbox SEQ and STATUS before the request,
and sends exactly one guarded HELLO record. The reply must have the matching
opcode, transaction and nonce, the ready daemon's epoch, status OK and the
exact Files capability. It records the reply SHA256, committed SEQ, cleared
STATUS, elapsed time and successful bridge release before clearing the durable
guest guard. It does not OPEN Files, transfer data, or retry a request whose
commit is uncertain. The host cannot read the core-only ACK register: a
matched HELLO reply and cleared pending STATUS establish the ACK through the
hardware contract; the diagnostic does not report a direct ACK observation.
Readiness refusal leaves the checked shell intact; malformed reply, changed
epoch, timeout or unproven release quarantine the session and preserve the
guard for explicit recovery.

[Mailbox Files](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service) owns the shared-window
transport and Linux daemon contract. Its host adapter exposes the same typed
file/child completion interface described here. Relay-specific lease, shell
launch and interactive child behavior apply only to the explicitly selected
legacy backend; mailbox uses its own guarded session and checked close.
The [Files workspace](FILES.md) owns modern Inbox/Dropbox copy semantics; the
`/host` upload and reserve commands below are retained legacy operations.


The HOST/Build workbench accepts an explicitly injected fresh WorkbenchControls
and matched FILE/child codecs. Its Files tab never owns a Session, serial handle
or reader. It submits one typed file/child request at a time and advances only
on published `file-complete`/`child-complete` events, after full on-time ACK.
Earlier `file-event`/`child-event` UNKNOWN may only latch/display uncertainty,
never grant credit. Session uncertainty disables further operations without replay.

A validated build artifact is reread and checked for static RV32 ELF, exact
SHA256 and size before explicit upload (maximum256KiB). Upload offers only
canonical paths below /host, explicitly selects0600/0700 and uses seal/no-replace
publication. EEXIST offers a new basename or Cancel, never overwrite. The wire
path is the matching name below the hidden `/.host-rw`; Linux sees the published
file read-only and noexec under `/host` (see "Host mailbox") and copies it out
before editing or running it; Reserve examples use `/tmp`.
`:rm /host/NAME` is the host-only delete: a BEGIN of kind 5 (no length or
offset) whose COMMIT makes the worker unlink exactly one regular file through
`/.host-rw`, refusing directories and symlinks, with `fsync` of the parent; a
failure after the name is gone is UNKNOWN. Publish stays no-replace, so replacing
a file is an explicit delete followed by a new upload. The host sends kind 5 only
to a relay whose READY advertises `file-delete-v1` (exact
`file-v1;idle-child-v1;no-replace-publish-v1;file-burst-v1/4;file-hash-v1/55/60;file-delete-v1`,
`DELETE_READY`); on any other READY `:rm` is refused locally with nothing sent,
because an older relay treats an unknown BEGIN kind as a protocol fault and
quarantines the session. Basenames starting with `.n2l-` are reserved for worker
temporaries and the activation probe and are never offered for upload. Copies
Linux made elsewhere are never touched by the host.

`:upload-data /host/NAME [0600]` uploads the HOST data snapshot selected with D.
The file is reread and must still match the snapshot's SHA256 and size
(`data snapshot changed since selection`); mode is fixed at0600
(`0700 is reserved for validated ELF uploads`); destinations are offered below
/host only; the snapshot is never validated as an ELF and never reserved or run.
Zero-length content is legitimate: BEGIN carries length0 and the empty-file
SHA256, no CHUNK is sent, and SEAL/MODE/PUBLISH complete the job. The same
BEGIN/PATH/COMMIT/CHUNK/SEAL/MODE/PUBLISH frames, fragment size, pacing, window
rules and guest service are used as for ELF uploads; only the CHUNK payload
bytes differ, which the guest never interprets. `:upload PATH MODE` keeps
requiring a validated Build result and the static RV32 ELF check. When the
publication completes, the controller writes one `data-upload` record into the
session `events.jsonl` (live owner, job, snapshot path/SHA256/size, mode,
requested destination, published path/SHA256/size); a refused command writes
nothing. The `file-event-received` timing record follows the channel validator
(identity and generation); a later stream rejection faults the job and the
offline report rejects that job's claim. Reserve accepts literal
JSON argv/cwd and stages/commits without execution; a separate Run action launches.
An occupied child cannot be replaced. Exit status, exit signal, launch errno and
UNKNOWN are displayed separately. The Terminal tab remains the actual VGA mirror.

Child lifecycle observations are persisted in the existing session event sink,
not inferred from earlier input ACKs. `child-request-sent` records a completely
written request's owner, reservation, request ID, operation and host write times;
it contains no descriptor/argv/cwd bytes. `child-event-received` records only a
channel-validated event, including generation, operation, state, errno, exit code
and signal, with the same owner/reservation/request identity. It includes clean
asynchronous exit even when no keyboard input was pending. Invalid frames do not
produce accepted-event records. `child-receipt-sent` follows the exact event ACK's
complete timely write and local acknowledgement; it repeats the event identity
and status, write times and resulting `input_active` boolean. Short/late writes
never produce this receipt record. RUNNING alone is insufficient: a CLEANUP
receipt can retain RUNNING while input is disabled. These are observations, not
new authority, delivery guarantees or wire messages. An offline probe requires
a matching settled RUNNING/input-active receipt and rejects subsequent pending
requests, terminal events, faults or reservation changes before further input;
missing telemetry is not replaced by historical guesses. The existing protocol,
credit rules, guest behavior and failure handling remain unchanged.

Guest listing/reading uses Linux service permissions outside /host as well.
Directory byte names are escaped for display; each listing is bounded to256
entries and explicitly closed if truncated. Downloads select a range of at most
256KiB and validate offset/sequence, size bound and terminal SHA before creating
a new local destination with no replacement. No automatic sync, shell input,
foreground interruption or guest compiler is introduced. Root owns fresh session
entry, matched codec/Pump integration, native guest composition and physical
hello upload/Run/download acceptance.


The TUI `/workbench ELF SHA GUEST` uses root's workbench-specific immutable plan
and distinct `/confirm` digest, then calls `Session.workbench` through the same
existing owner worker. It injects WorkbenchControls and codecs into Files only
for that explicit new session; missing matched modules refuse entry. It never
upgrades an existing live session or launches a child. The entry depends on
root's reviewed session/Pump integration; planning is not deployment authority.


Service and reservation reaper share the full-fd `wb_close_from` helper. Prefer
SYS_close_range; missing libc definitions permit only a Linux RV32 syscall436
mapping, derived from pinned Linux6.12.109 UAPI. Unsupported architectures fail
ENOSYS. Closure still covers first..UINT_MAX with flags0 and propagates errors;
no finite-fd ceiling or ignored syscall failure may weaken child isolation.


Both `/workbench` and `/upload-workbench` read the runtime through the explicit
workbench262144-byte profile, never the legacy32KiB program/helper reader.
`/upload-workbench` has its own immutable confirmation and dispatches only
Session.upload_workbench; it never enters a session or runs a child. `/workbench`
uses a distinct confirmation and enters a new matched IDLE session. Existing
legacy commands keep their existing bounds and validation. Bootstrap planning
with the actual packaged ELF is required before physical handoff; plan success
alone neither uploads nor authorizes device takeover.


Mailbox Files negotiates the [block service](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service)
before setting its one-credit block capability. Files, Build Copy and CLI use the
same Pump and supervised worker, with one CHUNK/NEXT per up-to65400-byte block.
Legacy relay keeps its existing fragment sizes and credits. Single native
bridge writes send either one16-byte header or one admitted payload+CRC (up
to258 bytes), with one IPC per write; binary reads accept up to4096 bytes
(`READ_BINARY_MAX`, the adapter's `R` bound).
Mailbox requests over the Windows adapter group the same packets into native
`P` sequences (see "Private Windows serial adapter"). Each bridge phase
has an immutable deadline across write and reply and does not replay mutations.

File progress counts acknowledged payload bytes, excluding framing/padding and
polls. It records setup_seconds, payload_seconds, elapsed_seconds,
payload_rate_bps, elapsed_rate_bps and payload eta_seconds. Rates/ETA remain
unknown until payload has been acknowledged over a positive measured interval;
ETA excludes seal/publication and is suppressed for cancellation. A received
block or pending-clear does not replace the final hash/publication receipt.


### Shared-window probe

`/window-probe OFFSET BYTES SEED` (`console.command.window-probe`) is a bounded
raw read/write proof of the shared window, independent of Files and the
mailbox daemon. OFFSET is window-relative, and BYTES is 4..4096. Both are word
aligned, decimal or `0x` hex, and OFFSET+BYTES is at most 65536. SEED is a 32-bit
decimal or `0x` value. Parsing rejects anything else before any wire traffic.
The probe runs only from checked idle Linux at the explicit owner baud (not
Files, bridge or live), with no unresolved guest guard.

In one Session operation it:

1. Creates the durable guest guard and claims the bridge.
2. Proves the window idle under the [HAS ownership rule](../../src/nand2linux/hostbridge/HAS.md#shared-window):
   mailbox CAPABILITY `0x4d420100` and STATUS.pending clear. Otherwise it
   releases, clears the guard and refuses. There is no window traffic, and the
   checked shell and a healthy Session remain.
3. Saves the range with version-2 READ_BURST, then durably records the saved
   bytes and both digests in the guard before the first write.
4. Writes the pattern with WRITE_BURST (256-byte bursts) and reads it back
   exactly with READ_BURST.
5. Writes the saved bytes back and reads them back exactly.
6. Rereads STATUS and SEQ. They must be unchanged (pending clear, same SEQ).
7. Releases the bridge, then clears the guard.

The pattern is the concatenation of
`SHA256("n2l-window-probe" || SEED as u32 LE || block as u32 LE)` for
blocks 0, 1, …, truncated to BYTES. Any 4-byte word equal to the saved word is
inverted (each byte XOR `0xff`), so every word changes.

The whole operation has a 20 s deadline, checked between bursts, and each
packet keeps its bridge deadline. After the first write, any failure faults
the Session and sets mode `unknown`. Failures include a lost or late
completion, a pattern or restore mismatch, a deadline, a mailbox change and an
unproven release. The guard stays with the saved bytes, and the controller is
blocked. A failed restore is a fault, never a pass. Nothing is retried or
replayed.

The success receipt (`window-probe-verified` event and job result) records:

- the address, offset, bytes, seed and burst count;
- the original and pattern SHA256;
- save, write, read and restore (write plus verify) seconds;
- the mailbox SEQ and STATUS before and after, and request packets;
- elapsed seconds and the verified release.

The core-only UART diagnostic words (`0x10000008`, `0x1000000c`,
[platform HAS](../../src/nand2linux/platform/HAS.md#uart-receive-diagnostics))
are not bridge-readable. A board receipt pairs the probe with checked
`console.command.exec` reads before and after.
