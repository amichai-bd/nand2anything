# nand2linux console

The bring-up console for nand2linux on the DE2-115 (its only board): one
running application with a human Textual TUI and a local attached CLI for
people and agents, operating the same backend state, action handlers,
capability checks, jobs and single hardware connection. It covers FPGA
bring-up, a real Linux command line, actual VGA text, program builds and file
transfers. Agents start with the [agent CLI](#agent-cli). `bin/n2l_app` (alias
`bin/n2l_tui`) opens it disconnected; the [launcher](../launchers/SPEC.md)
owns preference validation and catalog discovery. The
[platform contract](../../src/nand2linux/platform/HAS.md) owns CPU, memory and
board integration; physical acceptance is firstmate-owned.

<!-- wiki-budget: single owner of the console device protocols, TUI, Build and attached-CLI contracts, merged from seven pages; every section is cited by code, tests or other specs -->

Implementation: [session and CLI](../../../src/nand2linux/tools/n2l_console.py),
[Controller and UI bridge](../../../src/nand2linux/tools/n2l_console_tui.py),
[Textual app](../../../src/nand2linux/tools/n2l_console_app.py),
[read-only VGA helper](../../../src/nand2linux/sw/vga_text/vga_text_read.c);
core tests [test_n2l_console.py](../../../src/nand2linux/tools/tests/test_n2l_console.py)
and [test_n2l_console_tui.py](../../../src/nand2linux/tools/tests/test_n2l_console_tui.py).
No source test, record, profile, plan or receipt in this page is physical
qualification or device authorization; each physical step needs separate
firstmate scheduling.

## Outcomes

1. At the bench the owner connects explicitly, follows bring-up state, sees
   the actual 80x30 VGA text and types at the Linux shell in keyboard mode.
2. A person or agent discovers and attaches to the visible TUI, inspects
   structured state, takes control and invokes the same finite actions; either
   side takes control explicitly while both keep inspecting.
3. A developer selects a source or data file, builds with the qualified SDK,
   confirms publication and verifies the guest result or download.
4. A person browses the drop box and FPGA Linux side by side and copies files
   or folders into the other side's fixed Inbox, reviewing existing names with
   a per-file replace, rename or skip, with progress visible.
5. After a problem the owner inspects one action history and raw evidence,
   including what was rejected, by which interface and why.

| Requirement | Contract |
| --- | --- |
| Shared capabilities | Every application action (connection, sync, recovery, shell, bridge/relay display and input, pipeline, monitor/loader, host and guest files, builds, diagnostics, settings, shutdown) has a finite discoverable name and schema; unavailable capabilities report their real reason, never a generic success. CLI offers an attached shell and one-shot JSON commands with meaningful exit status; callers read data, not widget positions. |
| Device guarantees | Setup performs no device access. Connecting does not mean an image is programmed, Linux runs or input works: state separates connection, verified mode, health, capability and historical provenance. Native and guest uncertainty persist. No automatic reset, blind retry or unverified recovery. |
| VGA and input | The UART bridge reads actual VGA character memory; independent persistent JTAG carries host keyboard input beside the real PS/2 keyboard; slow or unavailable JTAG never stalls VGA; unconfigured input is unavailable with no UART fallback. Only complete validated frames replace the display, with no backlog. |
| Frame target | Median ≤ 150 ms (aim 100 ms) over 100 consecutive frames at 500000 baud and unchanged 16 ms FTDI latency, reporting p95/max and boundaries; transport receipt, UI delivery and visible output are distinct. |
| Files | Files mode pauses the bridge, uses the selected mailbox or legacy relay service, and restores the bridge only after verified closure; `/host` is a read-only noexec view of verified publication; publication is no-replace and digest-checked, never inferred from mailbox consumption; upload, run, RAM loading and boot entry are distinct. |
| SDK | Local reproducible builds with the qualified compiler/sysroot; no silent toolchain install, no compiling on the FPGA; the checked-in drop box is the normal host directory, with the explicit scripting override. |
| Doctor | Bounded credential-free bundle and crewmate workflow; attached control adds no hardware owner or authority. |
| Non-goals | Network service, persistent daemon, general RPC, arbitrary host eval/exec, second UART owner, screen scraping, RTL/clock/kernel changes, new board protocols, automatic programming, synthetic VGA evidence. |

### Bring-up path rule

The bare-metal [monitor](../../src/nand2linux/monitor/HAS.md) runs before
Linux on a fresh bitstream or after RTL changes to devices, memory, interrupts
or the host bridge: fast SoC diagnostics with per-check PASS/FAIL and a
verified report digest, not a substitute for Linux, its drivers or end-to-end
acceptance. Monitor entry needs the existing loader admission, leaves mode
`monitor` and never returns to the boot ROM; a later Linux load needs an
explicit reset or reprogram.

### Host bridge and synthesize rules

When PING establishes bridge support, the bridge is the default for raw VGA
memory with separate JTAG keyboard input; the explicitly selected legacy relay
keeps its protocol. Filesystem semantics use the Linux protocol and its
verified file service. The console owns the bridge token and needs a checked
release before handing the wire to another protocol; mailbox consumption never
proves publication. A stale configured boot directory (recorded and current
input digests differ) is offered a rebuild into a fresh stamped directory with
the existing builder, then synthesis, keeping the old one; staging refuses
stale inputs.

### Acceptance

1. Every TUI capability is reachable through its CLI action or reports the
   same explicit unsupported condition.
2. Real CLI subprocesses attached to a live deterministic Textual app prove
   visible state changes, source-tagged history and shared ownership.
3. Takeover, stale attachments, restart, pending confirmations, long jobs,
   cancellation, rejected or busy operations and event-gap recovery are
   exercised.
4. Endpoint permissions, malformed or oversized requests, bounded storage,
   redaction, log failures and slow clients have failure tests.
5. Device, file, SDK, loader and UI regressions keep passing; a physical
   campaign names the exact code and artifacts and separates board
   observations from software evidence.
6. Headless mouse/keyboard tests prove every action reachable, read-only group
   opening, pinned Control and working arrows at narrow widths, three-row
   buttons, current disabled reasons and scrollable Files/VGA content.

## Host and command surface

The only human UI is the dashboard-styled Textual app
(`n2l_console_app.py`, [below](#textual-console-app-dashboard-styling)), run
in a WSL terminal; `n2l_console_tui.py` keeps the Model, the single-owner
Controller and the F2-F5 bridge, and `bin/n2l_tui` starts the same app (no
curses renderer). It starts disconnected and uses the same `Session` as
CLI/API callers. Serial is imported only for a direct port; an explicitly
selected native Windows Python with pyserial owns COM through the
[private adapter](#private-windows-serial-adapter). No dependency
installation, interpreter discovery, port scan or automatic connection;
inspecting installed modules is not native runtime validation.

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan
python3 -B src/nand2linux/tools/n2l_console.py decode WORDFILE
python3 -B src/nand2linux/tools/n2l_console_tui.py --smoke-test
python3 -B src/nand2linux/tools/n2l_console_tui.py --interactive
# Device recipes, for separately authorized use only:
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --output workdir/console/cli1 \
  --mode linux --prompt 'Pe10911fa> ' --nonce 87ca0002 --json exec pwd
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --output workdir/console/text1 \
  --mode linux --prompt 'Pe10911fa> ' --text-output uart-ttyS0 \
  readtext /tmp/n2l87-87ca0201/vga_text_read
```

`WINDOWS_PYTHON` is an explicit WSL path to the approved native `python.exe`;
omit `--windows-python` only for a directly accessible device (WSL cannot open
a Windows COM name). `--prompt` must match the actual shell; opening a port
establishes no prompt, image identity or idle state. A CLI device sequence
opens once, optionally listens (default 0.5 s), explicitly syncs for
`--mode linux`, executes and closes once; `status` opens and closes without
I/O. Output directories are fresh, below this worktree's `workdir/`, with no
symlink components; `rx.raw`, `tx.raw`, `events.jsonl` and CLI `result.json`
are retained. A failed close fails the CLI. Exit: 0 success, 1 failure, 2
usage, 3 unsupported, 4 wrong mode. Never run a CLI beside a connected TUI or
another UART owner.

| Operation | Contract |
| --- | --- |
| `status` | Connection, mode, health, port, baud; identity defaults to `none`. |
| `listen [seconds]` | Passive window (0,60], no mode inference ([listen](#interactive-terminal-behavior)). |
| `sync` | Explicit Linux `:` command with exact echo/status/prompt verification; after DMA CPU release, first resumes the boot transcript ([DMA](#boot-dma-transfer)). |
| `exec LINE` | Verified Linux only; one nonempty printable ASCII line ≤ 2048 characters; returns the normalized body. |
| `input BYTES` | API sends exact bytes; CLI appends a newline; makes mode unknown. |
| `retrieve [/tmp/PATH]` | Retrieves an earlier word file, never labelled live. |
| `readtext /tmp/NAME/vga_text_read` | Runs a deployed helper with `--text-output stdout` (default) or the guarded `uart-ttyS0` profile; validates the complete frame ([text memory](#text-memory-and-helper)). |
| `upload HELPER_ELF APPROVED_SHA256` | VGA helper only ([helper upload](#text-memory-and-helper)); never executes. |
| `upload-program`, `run-program` | [Small program profile](#small-linux-program-profile). |
| `live ELF SHA GUEST` | Confirmed foreground relay ([live terminal](#live-linux-terminal-and-vga-mirror)). |
| `decode FILE` | Offline 600-word file decode; no serial import. |
| `load`, `go`, `monitor` | [Explicit Session loader operations](#explicit-session-loader-operations). |
| `run`, `peek`, `poke`, `reboot` | Unsupported with precise reasons, exit 3, no device open. |

Loader commands need explicit external loader-ready admission and an exact
plan confirmation; normal connect and Linux commands never probe the loader or
send `P`. Generic reboot stays unsupported (the
[warm-reset consumer](#once-only-warm-reset-consumer) needs a matched
deployment); no guessed MMIO reset, JTAG, power or reconfiguration fallback.

`src/nand2linux/tools/n2l_dma_codec.py` is a pure first-version `W` frame
encoder: it reads the pinned memory-map limits, requires a nonzero generation,
u16 sequence, 4 KiB-aligned role offset, full intermediate chunk or exact
short tail, and emits the 16-byte little-endian header, payload and IEEE
CRC32 over both. It has no transport, credit, manifest, timeout, verification
or CPU-release authority (`test_n2l_dma_codec.py`: wire bytes, header CRC,
invalid boundaries).

### Headless board actions

`python3 -m src.nand2linux.tools.n2l_headless` gives agents two one-shot
commands without a TUI. Without `--yes` each validates inputs and prints the
offline plan (images and hashes, port and commands; or scan-code count and
cable/device) and opens nothing. With `--yes` it first fails closed while any
console control endpoint exists in the runtime directory (live, resetting,
malformed, failing its check or timing out), while any native ownership record
remains, or on any lookup error; a running TUI is driven through its
[control CLI](#agent-cli) instead.

| Command | Behavior |
| --- | --- |
| `boot --firmware FW --kernel IMAGE --dtb DTB [--run CMD]... [--port DEV] [--yes]` | Hashes the files and runs the TUI's `/dma-load` + `/confirm` path (`n2l_console_dma.read_plan`, then `Session.dma_load` with the plan's confirmation and loader-ready admission), then `sync_linux` and one `exec` per `--run` (default `uname -a`). The board must be freshly programmed and in its loader. The port is always released; plan, raw RX/TX, events and `result.json` go to `workdir/headless/<time>/`. |
| `type TEXT [--no-enter] [--cable NAME --device NAME --quartus-bin DIR] [--yes]` | Translates text plus Enter with `keys_to_scancodes`, refusing any key without a Set-2 code before opening anything; sends batches of up to four through the common [JTAG library](../jtag/SPEC.md), resubmitting only a proven refused suffix, no replay after uncertainty, bounded by `--seconds`. |

Port, JTAG cable/device and Quartus directory default to the console Settings
(`workdir/launchers/n2l_tui.json` of the main repository); nothing is
discovered. Blank JTAG names, or an explicitly empty `--cable`/`--device`,
exit 2 with or without `--yes` (never falling back to the saved name). Dry run
or success exits 0; a device failure or unconfirmed release exits 1 and is
recorded. Tests: `tests/test_n2l_headless.py` with fake sessions and
transports.

The [VGA readout recorder](../n2l-capture/SPEC.md#live-readout-recording)
(`n2l_vga_record session`) uses the same guard, DMA plan and Session with
`observe_boot=False`. It is the only caller that claims the bridge before a
checked prompt: its boot phase admits only a `boot-pending` Session at
2 Mbaud directly after its own DMA load; its `uart` boot recording only reads
passively; its typed-script phase uses normal admission (checked Linux) and
the JTAG keyboard with the `type` Settings. Console bridge admission otherwise
requires checked Linux, or an approved foreground Run with verified bridge
presence.

## Once-only warm-reset consumer

`Session.warm_reset` and TUI `/warm-reset DEPLOYMENT_JSON APPROVED_SHA256
HELPER_ELF`, then the displayed `/confirm DIGEST`. The source ships **no
reset-capable loaded profile**; ordinary `reboot`, connect and Linux commands
are unchanged, and nothing here uploads a helper, resets a device or
qualifies hardware.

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
production OPEN parser with fake process/packet boundaries and reject a
changed PID or creation time before any shell command. The approved file hash
and plan confirmation bind the whole record: a reviewed attestation, never
inferred from CAPABILITY or candidate files. Device deployment and helper
compile qualification precede its approval. Old console-loader hardware is
refused. Local helper bytes and source hash are rechecked at execution; ELF
magic/hash admission is not compiler/ABI qualification.

**Admission:** verified outer Linux shell; Session and transport at the
attested Linux baud; exact native owner identity, token and port; no pending
input or unresolved guest guard. A framed relay must already have completed
STOP/END, original shell status/prompt and livesync; reset never performs
hidden cleanup or injects into a live child. Exclusive Session ownership
covers all phases. The cooperative shell, exclusive input owner, pinned helper
and truthful deployment are explicit assumptions (N2L1 is not cryptographic
image authentication).

**Sequence** (45 s aggregate cap):

1. Nonce/echo/status/prompt sync (5 s); guest helper SHA identity (10 s);
   helper `--check` (5 s) printing exactly `N2L_RESET_READY 57520100
   00000040`; empty pending input and 100 ms recorded quiescence (any byte is
   retained and refuses dispatch).
2. The fsynced, exclusive, port-scoped [guest quarantine](#persistent-guest-quarantine)
   is created as UNKNOWN **before the first reset-command byte**, binding
   deployment, native owner, operation identity, raw evidence paths, and (v3,
   v4) the exact request and nonce. Persistence failure prevents dispatch; any
   possible delivery leaves uncertainty across Session, restart and close. No
   write or reset is ever replayed.
3. Request: v1/v2 `/tmp/n2lr --request\n`; v3/v4 `/tmp/n2lr --request-ack
   NONCE\n` with a fresh 128-bit nonce (32 lowercase hex). Both use 20 ms
   character pacing plus margin and a 2 s absolute dispatch deadline.
4. The helper rechecks capability and STATUS `0x40`, emits
   `N2L_RESET_ARMING 57520100 00000040` (v3/v4 append ` NONCE`), drains the
   guest tty, then waits 10 ms more: the 8250 drain can exclude the 1024-byte
   mux queue, 16-byte PHY FIFO and one shifter character (1041 characters,
   at most 5.205 ms at 2 Mbaud). A failed marker, drain or wait prevents the
   store. v3/v4 first disable echo and clear stale input, then wait at most
   10 s for exactly `N2L_RESET_COMMIT NONCE\n`; timeout, mismatch or tty
   failure exits without a store. The store is one aligned fullword key store
   to `0x20000108`, fenced, after restoring tty settings. No generic
   address/value, retry, register poll or FENCE.I.
5. Host, v3/v4: after the request, confirm native TX queue and shifter drained,
   then require the exact echo followed by the complete marker at 2 Mbaud
   within the 10 s ROM deadline (echo alone is not permission: the shell may
   still be starting the helper); extra or prequeued bytes fault. Send the one
   commit line, drain TX (v3 then switches to 500000; v4 keeps 2000000), wait
   250 ms (tail wait, scheduling, rearm), send exactly one `I` and require a
   fresh `N2DMA\x01\x02\n` within the same deadline. No banner, no `P`.
6. Host, v1/v2: baud never changes; within one 10 s ROM deadline retain all RX,
   require the complete fresh `\r\nn2l-boot N2L1\r\n` banner, no residual
   input, another quiet boundary, then exactly one `P` answered by exactly
   `06 N2L1`.

The marker proves the helper reached its checked request path, not that reset
was accepted; helper status or output may be truncated, and the host never
relies on output after commit. `--probe-arming` runs the same check, marker,
drain and tail wait without a store: evidence that the arming path ran, never
a substitute for the request or fresh ROM identity, and never clears a failed
request's quarantine. Old buffers, prequeued, partial, wrong or late frames and
silence are not proof. A missing or wrong identifier leaves state uncertain and
never resends `I` or the request. Success completes the quarantine and changes
mode to loader; any failure stays faulted/UNKNOWN with no second store, retry,
baud guess, reopen or Linux reload; recovery is a separate firstmate action.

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
map at its current digest, and its UART, deadline/chunk limits and codec
prototype digest must equal `src/nand2linux/cfg/console_uart.json`. Roles are
exactly one of the two [loader payload sets](../n2l-linux/SPEC.md#loader-payload-sets):
the Linux tuple, or the single `monitor` role. Every payload hash is an actual
approved SHA-256 (missing or pending kernel, DTB or rootfs refuses). Rootfs is
provenance-only for the embedded initramfs, not a segment.

A profile's `hardware.binding_form` is either the retained-replay form below
or `console-synth-v1`, binding a bitstream the console's own Synthesize flow
produced (its `binding` names the run's `result.json` and `stage`). The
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
its nonempty error. This is explicit reviewed adjudication, not a waiver.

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
| `verify_binding(ROOT)` | Explicit root; reads retained `project/inputs.json` and `acceptance-run-record.json`, verifies pinned hashes, input closure (with the exact recorded compiled-QSF exception, represented by exact bytes), selected ROM MIF, MIF-hex-binary identity, compiled SOF/report binding; authenticates the boot manifest (N2L1 protocol, exact input path/hash, current DTS as input, loaded DTB equal to the one built with that ROM). No discovery, native invocation or mutation; returns provenance only. |
| `prepare_hardware_image(paths, binding_root)` | Exactly the profile's payload keys; bounded immutable bytes checked against profile hashes before segments. Raw boot artifacts are not Linux ELFs; unrecognized bytes rejected. `prepare_image` validates caller-hashed synthetic bytes for fake tests only. |
| Codec | P/B/W/Z/R/G framing, little-endian fields, CRC32, full padded-byte R verification. `N2L1(..., profile=)` and `prepare_image(..., profile=)` are required. The bounded transport owns neither port nor lock: the caller serializes under Session, jointly poisons uncertainty, keeps raw I/O and bounds native calls. Partial logical progress is allowed for bounded views; a short driver write faults at the byte adapter without retry; an empty read is not progress; exceptions, clock regression or deadlines poison the codec. |
| `identify(current_baud)` | Only profile control/fast baud after external admission; P at fast baud supports reconnect. P verifies identity and never discovers mode in unknown/Linux. |
| `verify_existing` | Full R comparison before entry when continuity was lost. |
| `load_verified` | W/Z then R for every chunk. |
| `go` | Requires fully verified bytes; sends G exactly once, `G <entry> <dtb>` from the profile reservations (`dtb` 0 for the monitor set); reports **boot-pending** after ACK, never Linux-ready; consumes nothing after the ACK. |

Readback means CPU/cache-visible, not isolated SDRAM persistence or coherence.
These identities are not equivalent firmware: current observed-OE terminal
parking does not imply it was loaded into older qualified hardware. JSON holds
no approval, device identity or physical eligibility.

### Boot DMA transfer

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

**Boot drain.** After CPU release the operation keeps reading passively and
sends nothing, because the native RX queue is bounded (COM requests 64 KiB and
reports the effective size; 4096 bytes if a driver keeps pyserial's default).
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
the 12.5 MHz clock, cumulative write and scan SDRAM wait cycles (the `v` reply;
32-bit, may wrap), full elapsed time. Credit stalls, timed with the transport
clock in the result and `dma-boot-pending` event: `zero_credit_seconds` sums
intervals from a write leaving no free credit until reply handling (`a`, or
`Q/q` recovery) returns one; a credit wait is such an interval while another
`W` is ready; `credit_wait_count`, `credit_wait_seconds`,
`credit_wait_max_seconds`, `credit_wait_fraction` =
`credit_wait_seconds / payload_write_seconds`, with `credit_wait_max_seconds
<= credit_wait_seconds <= zero_credit_seconds <= payload_write_seconds`.
Timing adds clock reads only.

**Probes.** `/dma-probe BAD_CRC_RETRY|WRONG_DIGEST FW SHA KERNEL SHA DTB SHA
LOADER_READY [READBACK]`, separately confirmed, with separately named
diagnostic images; never a production load. `BAD_CRC_RETRY` sends one bad
CRC32 write, requires an uncommitted `a` and `Q/q` cursor zero, resends the
chunk and completes verification and boot. `WRONG_DIGEST` changes one manifest
digest with a valid CRC, loads the real bytes, requires a stored-SDRAM mismatch
with the real digests, sends a boot request and requires no reply (never the
commit token), leaving the session reset-required.

Fake tests cover adapter framing, CRC, immutable images, guard, NAK, partial,
deadline, clock and lost-G cases, profile/linkage failures, map-derived entry,
fast admission, full existing-image verification and boot-pending tail
retention. The drain test drops RX beyond 4,410 unread bytes with a boot log
over 6 KB and starts Sync 45 s after release, requiring zero loss, a
successful Sync and a raw log with the clocksource line and the prompt; others
cover a missing prompt (nothing sent, transcript kept, later prompt accepted),
a post-prompt byte restarting quiet, and the transcript cap.

### Explicit Session loader operations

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
candidate prompt are kept pending and fault before shell input; only then the
nonce-tagged `:` sync establishes Linux. Wrong or missing prompt, status,
deadline or response faults codec and Session; no G retry, purge or reset.
`--prompt` names the initial shell.

**Monitor after G** ([monitor](../../src/nand2linux/monitor/HAS.md)): the
byte `0x21` is written once right after the ACK (`echo` reports whether the
monitor saw it in its 20 ms window, mostly consumed by ACK latency); CR LF
lines are collected passively, each logged as `MONITOR <line>`, until
`REPORT`, within 60 s (`MONITOR_SECONDS`), 64 lines and 4 KiB of unterminated
text. The shared oracle
[`n2l_monitor_report.parse`](../../../src/nand2linux/tools/n2l_monitor_report.py)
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
wrong-mode, `exec`/`input`/programs need `linux`, bridge entry is refused, and
new loader admissions are refused; Linux after a monitor run needs a reset or
reprogram (a new `unknown` connection). See the
[bring-up path rule](#bring-up-path-rule).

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
(monitor shapes, `G <monitor> 0`, one-rate transaction with no B or baud change
on a baud-aware transport, the echo byte, canned PASS/FAIL/missing-echo/idle
reports, foreign-banner/TRAP/silence faults, mode-`monitor` refusals). Offline
tests prove bounds and failures, not loader capacity, throughput or a hardware
load.

## Small Linux program profile

`program_plan(op, data, sha, guest, argv=(), budget=30)` is offline. Profile
`rv32-clang-static-v1` reuses the reviewed Clang ELF checks of
`validate_helper_elf` (not a general ELF parser): static ELF32 LE RV32IMA
ILP32 EXEC, exact supported Clang attributes, non-executable stack, no
interpreter, dynamic, WX or RVC; additionally disjoint load pages within
virtual `0x10000..0x10000000` (below RV32 Linux 6.12.109 TASK_SIZE
`0x9fc00000`), at most 1 MiB load memory, no unknown program-header types, no
ambiguous executable data. This is a conservative subset, not a RAM map or a
safety proof.

| Item | Contract |
| --- | --- |
| Guest path | Exactly `/tmp/NAME/FILE`, components 1..24 alphanumeric/underscore/hyphen starting alphanumeric; no nesting, dots or shell syntax. Upload checks `/tmp` is a real writable directory and the parent is absent (dangling symlinks included), creates it mode 700 without `-p`, and repeats all checks before publication and run. Never overwrites a parent or final path. |
| Publication | Staging `.program.b64` and `.program.part`; same-directory `ln -T` without force (BusyBox 1.37.0 `coreutils/ln.c`: no directory following, link without unlink), then unlink the part name on success. This atomically refuses an existing file, symlink or directory; no fallback or cleanup after failure. Concurrent privileged guest mutation is out of scope. |
| Upload size | 52..32768 bytes, 192 raw bytes per chunk, at most 171 chunks. |
| Upload commands | Three base64/wc/SHA capability commands, one ancestor/absence/tool check, one mkdir/staging/ln-no-replace probe in the new directory, the chunks, decode, wc, SHA, publish: **chunks + 9**, at most 180 (plus CLI sync). Each command 30 s including paced input, echo and reply (the publish echo needs it); whole upload 2700 s. Impossible plans fail before port open. Exact decoded length and SHA are checked before chmod 500 and publication. No execute, resume or retry. |
| Run | Re-verifies local artifact and profile, all guest components, a regular non-symlink executable, exact length and SHA in the final shell command just before single-quoted argv. At most 16 printable ASCII arguments of ≤ 128 characters; whole command with marker ≤ 1024 bytes. `--run-seconds` (0,60], default 30, must exceed paced transmit time and covers identity checks, execution and status/prompt. Missing or uncertain prompt, nonzero exit, changed bytes or timeout fail with a sticky fault; no interrupt, kill or retry. Terminating text-console programs only. |

`upload_program`/`run_program` require confirmation of the exact plan digest
and recheck Linux mode under the operation lock. CLI `--plan upload-program
ELF SHA GUEST` / `--plan run-program ELF SHA GUEST -- ARG...` reads only the
local artifact; repeat with `--confirm DIGEST` and Linux/port/output options.
TUI `/upload-program ELF SHA GUEST` and `/run-program ELF SHA GUEST [ARG ...]`
(shell-like local quoting) show the plan; `/confirm DIGEST` submits once; any
other command invalidates it. Busy input is refused, never queued. Source bytes
and plan are retained. Confirmation is intent, not eligibility or a safety
certification. The profile does not build the ELF.

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  upload-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --mode linux \
  --prompt 'Pe10911fa> ' --nonce 87ca0601 --output workdir/console/program-upload1 \
  --confirm "$UPLOAD_PLAN_DIGEST" upload-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  run-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello -- 'hello world'
```

Offline checks: malformed/oversized ELF, maximum-size exact 180-command
success, one-over limits before I/O, existing/symlink destinations,
corruption/truncation, cancel/partial/late transfers, mode races, changed run
identity, quoted argv, strict prompt failure, CLI/TUI dispatch, unchanged
helper/text behavior.

## Interactive terminal behavior

| Command | Contract |
| --- | --- |
| `/connect`, `/listen`, `/sync` | Sync only after firstmate has established an idle Linux shell. Plain lines (`pwd`, `ls`, `cd /tmp/example`, ...) use `Session.exec`; a persistent session keeps directory changes. `/help` lists controls and unsupported reasons; F1 the key legend. |
| `/readtext`, `/refresh N` | One sample; or 1..30 samples, 5 s between completed reads. Keyboard activity or any failure stops the series; no unbounded refresh and none during a command. |
| `/input LINE`, `/key HEX` | Raw UART line or bytes (for example `03`), not PS/2. Mode becomes unknown: listen, establish target state, then sync. |
| `/cancel`, Ctrl-C | Host cancel only; never a guest interrupt. |
| `/disconnect`, `/quit`, Ctrl-Q | Cancel and join before closing. |

**Listen** stops starting reads at the window end; a read started inside it
has a separate 2 s completion bound and all its bytes are kept, so listen takes
at most window + 2 s. Events record the window, elapsed time and bound. A
stuck read, native timeout or cancel faults. Listen is observation, not reply
acceptance or mode verification; late active replies still fault.

One worker owns the Session and transport; busy submissions are refused and
cleared, never replayed. Reconnect requires the worker exited and the previous
transport closed; each connect makes a fresh `session-NNNN` directory. The view
shows connection, verified mode, busy, fault, port, baud, identity and text
provenance, UART transcript and shell input; `/status` logs long fields. No
"FPGA loaded" inference.

A close that raises sets connection `close-unknown` and health `faulted`; the
controller keeps that Session and transport, shows the failure and refuses
reconnect, and repeated disconnect reports the original uncertainty without
retrying. Closed evidence files do not imply port release. No UI clears this
latch: firstmate must establish handle/process release before restarting.

The VGA pane holds only decoded memory samples; UART data and results are a
separate transcript; guest controls and escapes are escaped (`visible`). A
failed sample or disconnect keeps the previous cells labelled stale; no cells
are synthesized from a transcript.

### UART qualification job

`/uart-qual /tmp/NAME/uart_qual SHA256 rx|tx|duplex COUNT SEED` is one
TUI-owned Linux console-path byte job, separate from bridge and Files traffic;
the console daemon stays the sole `ttyS0` reader/writer and forwards through
the foreground PTY. It needs a verified idle shell and an exact 2,000,000-baud
session.

| Phase | Contract |
| --- | --- |
| Identity | Framed SHA check whose normalized reply is exactly digest, two spaces, path, newline. |
| Setup | Helper saves PTY termios, switches raw/no-echo, emits exact `N2Q_READY`. |
| Transfer | 1..65536 seeded bytes. TX and duplex in 32-byte bursts; RX-only ≤ 8 bytes per credit (below the 16-byte RX FIFO). The guest checks every host byte and sends one `0x06` credit per verified burst. Duplex: the guest verifies four incoming bytes and emits exactly the matching four before the host sends the next four (no prequeued burst); its guest-to-host oracle maps each low byte to printable `32 + (byte % 95)` from the same xorshift state, because binary output containing `ESC Z` makes the VT synthesize a terminal-ID reply into the PTY input. TX and RX modes keep the full byte range. |
| Host | One native request per 32-byte burst alternating ≤ 4 TX bytes with ≤ 4 RX bytes; after native Q returns exactly the burst data, the ACK is read and checked separately before the next Q. `host_unsent_guest_bytes` (guest bytes arriving before all host bytes were sent) is a scheduling diagnostic, not proof of simultaneous bit edges. A failed duplex request reports short-send, short-receive and deadline bits, last byte, counts and overlap; the host keeps the accepted TX prefix and exact RX with the first mismatch; nothing is replayed. |
| Bounds | Guest deadline `40 s + 40 ms per byte`; host `45 s + 40 ms per byte` (≤ 2,666.44 s for 65,536 bytes). Q allows 1500 ms for interleaved data and 100 ms for its framed receipt (a first Q once received only 24 of 32 bytes in 500 ms); other native operations keep 500 ms; native read receipts keep their 2 s cap. |
| Completion | Exact `N2Q_DONE` counts/result (only an optional CR before LF), restored tty, checked status and prompt, no retained suffix, 100 ms quiet. Any mismatch, short/late write, missing credit or prompt, cancel or timeout latches a fault and keeps the guest quarantine. |

The job records wire baud, helper digest, per-direction counts, the scheduling
diagnostic, elapsed time and useful bytes/s. It does not expose PHY framing or
16550 overrun counts; those and an induced bad-rate recovery are separate
physical qualification before 2 Mbaud runtime acceptance.

## Session ownership, parsing, and failure

`Session` keeps its method signatures (`cancel`, `readtext` additive). A
nonblocking operation lock rejects concurrent or reentrant callers;
`health=busy` is visible. Cancellation is a thread-safe event checked before
and after bounded I/O and before each byte. Close waits for the owner and
closes once; `closed` is set only after a successful transport close, and close
events carry `outcome` `closed` or `close-unknown`. A closed session's mode is
the last verified mode; every new session starts `unknown`.

Transport exceptions, short/late writes, late reads (empty included),
unexpected echo/control/status/prompt, deadlines and interrupted I/O latch
`faulted`, with no later write or retry. Every received byte is logged before
parsing (late and residual included); a pre-command read detects arrived
residual data without writing; pending bytes are never purged. A decode error
after a framed command rejects that sample only.

| Budget | Seconds |
| --- | --- |
| listen | 2 |
| sync | 5 |
| exec | 30 |
| input | 5 |
| retrieve, readtext | 20 |

API overrides must be in (0,60]; deadlines include transmission. Echo, body,
status and prompt share a 1 MiB reply cap. A transport's own bounded call may
return after the deadline; that result is rejected and kept. The relay's
prelaunch probe uses its own [allowances](#relay-identity-probe-timing).

**Echo credit.** At 2 Mbaud every checked shell line (sync, exec,
helper/program upload, the mailbox readiness command, and the approved Build
Run line from its fresh prompt) is typed in exact echo-credit windows of at
most eight bytes without per-byte sleep: the Windows adapter's `F` sends one
window and returns its native echo in one exchange; other transports write
the window unpaced and read exactly its echo. At 115200 and 500000, ordinary
commands keep 20 ms per-byte pacing; sync and the readiness command use echo
credit, and `Session.exec(..., echo_credit=True)` opts in. Each window must
match exactly, including 80-column wraps, so at most eight typed bytes are
unechoed; Enter keeps its pacing. Divergence faults at the first byte without
retry or Enter. Echo credit never proves completion: nonce, zero status and
final prompt remain mandatory. The readiness command keeps its healthy
`NotReady` refusal and [identity/epoch checks](FILES.md#backend-and-authority).

**Echo profile.** BusyBox 80-column `CR CR LF` wraps counting the prompt; a
nonempty line ending exactly at the margin has already wrapped, so Enter adds
no newline; otherwise Enter emits `CR LF` (BusyBox 1.37.0 `libbb/lineedit.c`
`put_cur_glyph_and_inc_cursor`, `goto_new_line`). The receiver consumes the
complete echo before seeking the nonce-tagged status marker (wrapping may put
the marker's literal text at an echo line start), then waits for the marker
before the final prompt (output may contain a prompt-like line). The marker's
leading newline belongs to the reply. Only supported SGR colours and CRLF are
normalized; this is not a VT emulator. Changed prompts or columns, non-ASCII,
background output, interactive programs or nonzero status fail; no fallback,
retry, prompt guess or reset. A closed host port does not prove an idle guest.
Live/workbench takeover and receiver bootstrap persist uncertainty across
restart ([guest quarantine](#persistent-guest-quarantine)); CLI listen/status
and TUI `/connect-passive` grant no shell-write authority.

## Private Windows serial adapter

`WindowsSerial` launches one explicitly named native interpreter with literal
argv and one fixed embedded serial loop: no shell, server, socket, daemon,
generic RPC, second Session, or loader/shell protocol in the child. Host and
native adapter come from the same embedded source.

### Native link

The child reaches the UART only through the pyserial COM port: no D2XX
backend, `serial_backend` setting or `--serial-backend` option, and
`ftd2xx.dll` is never loaded.

| Item | Contract |
| --- | --- |
| Old settings | A saved `serial_backend` key still loads and is ignored; on the first `bin/n2l_app` start `setup.retire_serial_backend()` removes it, logging one note naming the value and COM port for `d2xx`, `auto` or unknown (silent for `com`). The Doctor's relaunch drops `--serial-backend VALUE` / `=VALUE` from the recorded argv. |
| Latency timer | The FTDI VCP applies the registry LatencyTimer at every open (default 16 ms, about 15.7 ms per bridge exchange); 1 ms is required and needs admin rights (Device Manager > Ports > COMn > Port Settings > Advanced). The console cannot read or set it through COM; the Doctor reports the registry value read-only. |
| DMA at 1 ms | Supported only with the 20 ms host handoff guard after the hello and after `b` ([`n2l_dma_transfer.py`](../../../src/nand2linux/tools/n2l_dma_transfer.py)); without it sub-millisecond `I`/`B`/`M` gaps lost the first frame. With it, 20/20 cold COM loads passed. |
| VGA at 1 ms | On image v3-009, COM bridge mirrors lost contiguous board-to-host runs of 63–357 bytes (once the last 88 bytes of a frame including `DONE`) while every read drained the queue; the cause lies below `read()` and is unidentified. The mirror tolerates readout loss; a board soak ran 6553 frames, 10 dropped, 0 faults, 60/60 keys in order. |
| Driver queues | After open the child calls kernel32 `SetupComm(handle, 65536, 4096)` through its own ctypes binding (not pyserial 3.5 `set_buffer_size`, which ignores the BOOL), then `GetCommProperties` for `dwCurrentRxQueue`/`dwCurrentTxQueue`; either FALSE fails the open with the Windows error. Read-back sizes are reported, not required (the soak reported `[65536, 0]`). The 64 KiB input queue holds 0.33 s of 2 Mbaud receive. The 4096-byte output queue (firstmate decision) is smaller than every 4116-byte DMA `D` frame, so each chunk write blocks until drained (the second in-flight chunk waits about 20 ms); the 20/20 qualification ran with that pacing, and a larger queue would need its own physical load. |
| OPEN | The child accepts backend `com` and refuses anything else (including `d2xx`, `auto`) unopened; without a backend argument (legacy harness) it replies `OPEN <identity>`. Otherwise `OPEN <identity> com queues=<rx>/<tx>`, parsed strictly by the host (decimal sizes, its own token, nothing else). Any other reply, including removed `d2xx latency=1` and `REFUSED … d2xx …` forms, is an identity mismatch keeping the ownership record. The host records `backend` and `com_queues` in the `native-owner` event and logs "Serial link: COM port, driver queues rx N / tx M bytes". |

[`test_n2l_console_com.py`](../../../src/nand2linux/tools/tests/test_n2l_console_com.py)
covers: no D2XX code, setting, key or flag; `SetupComm` 65536/4096, FALSE
failing and closing, read-back in the reply; COM without a DLL, refusal of
other backends unopened, failed opens sending no reply, the 4096-byte `R`
bound; host refusal of non-COM forms keeping the record; settings retirement
(note once for `d2xx`/`auto`/unknown, other values kept, keyless file
untouched, no serial-link radio, COM from every entry point); the Doctor
relaunch dropping the flag. Simulated host evidence only.

### Adapter loop

| Request | Contract |
| --- | --- |
| Normal | At most 256 RX bytes or exactly one checked-mode TX byte. |
| `R` | Reply `R` (admitted), `D` (driver read returned), u16 length, 0..256 bytes; every stage uses the caller's one absolute deadline. Live Pump issues one nonblocking `R/256` at a time with one 2.0 s IPC budget for admission, marker and reply, clamped to its lease or STOP/END authority (direct-serial Pump reads keep 1.0 s); a timeout is unknown target state, latches the no-replay fault and records one `live-read-fault` event with timing and the previous successful read. Timeout errors name the phase and count partial bytes; a zero-time readiness check is diagnostic only; a full body after the deadline goes to the caller, which keeps and faults it. The 2.0 s bound matches the non-Y cap and extends no lease. |
| `X` (live) | 1..256 bytes, completion budget ≤ 500 ms, returns the u16 count; requests 0.5 ms gaps between bytes; no retry of short writes. Per-byte write bound `min(0.1 s, remaining)`, assigned to pyserial `write_timeout` only when it changes (each assignment reconfigures the port). Pacing changes spacing only, not the 128-byte frame, 85-byte fragment, one-credit policy, timeouts or no-replay. |
| `L`, `S` | Loader writes and baud ([native support](#explicit-session-loader-operations)). |
| `D`, `T`, `F`, `Q` | DMA pieces and drain ([DMA](#boot-dma-transfer)); echo-credit windows ([echo credit](#session-ownership-parsing-and-failure)); duplex qualification ([UART job](#uart-qualification-job)). |
| `Y` | Console-frame writes ([live](#live-linux-terminal-and-vga-mirror)): a maximum 2 s combined pipe admission/receipt allowance plus the unchanged 500 ms + 20 ms per encoded A5 wire budget; admission cannot consume the wire interval; the host receipt deadline is capped by the six-second lease; both budgets must fit the remaining lease with 5.06 s headroom plus 50 ms dispatch margin. A missing, truncated or late receipt leaves delivery unknown; a full count with the fault flag is rejected; nothing is replayed. |
| `P` (mailbox) | Below. |

**`P` packet batch.** One ordered host-bridge packet sequence per exchange:
`P`, u16 length (24..4096), u16 budget (1..1500 ms), 1..64 items. Each item
is one CRC-valid 16-byte READ, WRITE, READ_BURST (1..64 words) or version-2
WRITE_BURST header (followed by its CRC-valid payload), then big-endian u32
mask and u32 expected. The child validates the whole request before writing
(malformed exits the child: unknown ownership). Items run in order, each header
or payload one driver write, each phase its own immutable 1 s deadline capped
by the budget. The child reads RX with the host splitter's framing and escape
rules, takes the first reply with the item's sequence number (discarding
others; late replies not accepted), and requires status OK, same address,
burst 0 (READ_BURST: the requested burst), WRITE's echoed data; WRITE_BURST
sends its payload only after exact BULK_READY (status `0C`, same address,
burst 0, byte_en 15) and then needs an OK completion. After each item
`data & mask == expected`. Reply: u16 completed count, u8 code, every RX byte
read (≤ 16384, console text included).

| Code | Meaning | Item at the completed count |
| --- | --- | --- |
| 0 | All completed. | None. |
| 1 | Mask condition not met; stopped. | Sent and answered. |
| 2 | Reply refused or mismatched. | Sent and answered. |
| 3 | No reply before the phase deadline. | Sent; outcome unknown. |
| 4 | Short or late write. | Partly sent; close-only wire fault. |
| 5 | RX bound reached before the reply. | Sent; outcome unknown. |

Nothing after the stopping item is sent or retried. The host allows 100 ms
beyond the budget, rejects a count above the items, an unknown code or a code
0 without a full count (unknown ownership), keeps all RX, rechecks every reply
with its own splitter, logs only sent bytes and returns unsent sequence
numbers. Codes 3–5 and any host/native disagreement fault without replay.
[`test_n2l_mailbox_batch.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_batch.py)
runs the source against the bridge packet model and the full embedded script
once for framing.

### Rates, pipes and ownership

TUI and CLI open at 2000000 8N1 by default: the selected N2DMA image
identifies, loads, runs Linux and serves the host bridge at exact 2 Mbaud.
`--baud 500000` or `--baud 115200` selects a legacy N2L1/PMON rate; nothing
discovers or negotiates. Frozen N2L1 and the qualified PMON 500 kbaud profile
are explicit rollback inputs needing their own SOF, ROM and images; a failed
high-rate exchange never falls back. Opening the 2 Mbaud-only DMA fit at a
wrong rate, or any failed identification, leaves the handoff in sticky
`FAILED` (no reply, engine never released); recovery is a remote SOF reprogram
through `pipeline.program` then a fresh 2 Mbaud `I` (no KEY0 or power cycle),
stated in the `/dma-load` plan's `recovery` field and the failed status note.
After strict sync the same 2 Mbaud session may enter bridge and Files modes,
each with its checked claim, bounded operation, checked release and no replay.

Shared with direct serial: DTR/RTS false before open, zero read timeout,
0.1 s write timeout; POSIX requests exclusive open, Windows uses the driver's
exclusive handle. Pipe I/O is nonblocking with a 2 s exchange and 5 s startup
bound. A write response is emitted only after pyserial returns its count.

Startup returns the Windows PID, `GetProcessTimes` creation time and a
per-launch random token, recorded in a per-COM exclusive ownership file under
the shared ignored `workdir/n2l-console-owners` (so another worktree cannot
bypass it); evidence stays in the active worktree. Close sends a private
request and requires `CLOSED` with the same identity, emitted after native
`Serial.close()` returns, then bounded child/proxy exit; only then is the
guard released. A WSL interop PID, its exit or a kill is not release evidence.
Missing startup, I/O timeout, wrong identity, missing acknowledgement or exit
timeout leave ownership unknown and the record intact; later invocations
refuse to launch. EOF encourages exit but clears nothing; there is no
automatic native kill. Only firstmate's native PID/start-time and port-release
verification resolves a record.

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

## Text memory and helper

The [memory map](../../../src/nand2linux/cfg/memory_map.yaml) owns the text
address: `0x30001000`, 2400 cells / 600 little-endian words, 80x30
row-major (the legacy `0x20001000` aperture is not selected). The
[helper](../../../src/nand2linux/sw/vga_text/vga_text_read.c) maps one
4096-byte page `PROT_READ`, reads the first 2400 bytes as 600 volatile
`uint32_t`, unmaps and closes (both attempted); no writes or font reads. It
emits `VGA-TEXT-BEGIN 600`, exactly 600 `0x%08X` lines, `VGA-TEXT-END`;
acquisition errors emit no frame and truncated output is rejected. `grid_hex`
keeps every code (cell `4i+k` is bits `8k..8k+7` of word `i`); `sha256`
covers all 2400 bytes; `rows_grid` shows `·` per nonprintable code;
`rows_escaped` keeps `\xNN`. A sequential sample, not atomic capture, font
reconstruction or raster proof. Ordinary `/dev/mem` read/dd is not validated;
the helper uses mmap.

UART shell output and VGA memory can differ: the rootfs inittab requests
`script -qfc "/bin/sh -l" /dev/tty1` but falls back to a serial-only shell if
PTY/script setup fails, and kernel messages on VGA do not prove mirroring.
Firstmate establishes the image's inittab, PTY and script applicability and
witnesses a harmless command in actual cells. The TUI needs no exporter or
rootfs rebuild.

### Text output profiles

`Session.readtext(helper, budget=20, *, text_output='stdout')`; CLI and TUI
expose `--text-output {stdout,uart-ttyS0}` (unknown refused before I/O; the
CLI applies it to `readtext` only, the TUI to `/readtext` and `/refresh`);
results keep `text_output`. `stdout` uses the shell's stdout, which on a
VGA-mirrored script PTY pollutes later samples. `uart-ttyS0` runs exactly:

```sh
test -c /dev/ttyS0 && test -w /dev/ttyS0 && /tmp/NAME/vga_text_read > /dev/ttyS0
```

The guards fail the checked command if the node is absent, not a character
device or not writable; the status marker stays outside the redirection; echo,
stderr, status and prompt still use the PTY. No termios change, reader, ELF or
kernel change. This is a current-platform profile, not discovery: the rootfs
runs the script wrapper on ttyS0, whose DTB selects serial0/ns16550a at
`0x10000000` (8250 ttyS0, major 4, minor 64); root establishes that it still
applies. BusyBox script puts the UART in raw mode, so the frame may use LF
while echo/status keep CRLF. Payload and echo travel different paths: payload
overtaking echo, nonzero status, missing prompt or timeout faults without
retry; a malformed frame after a successful exchange rejects the sample (the
TUI keeps its grid and stops refresh). Echo/status still alter VGA: no claim
of nonpolluting observation.

### Helper build and upload

No compiled helper is distributed or deployed automatically; `readtext` never
builds, uploads or chooses one. `upload HELPER_ELF APPROVED_SHA256`
(`Session.upload_helper(data, expected_sha256)`) is limited to an
independently reviewed VGA helper. Before opening a port the CLI reads at most
32769 bytes and checks the approved SHA-256 and static ELF32 LE RV32 ILP32
applicability: flags 0, bounded tables, executable aligned entry, no dynamic
segment, interpreter or writable executable segment, 4096-byte load
alignment, non-executable stack, uncompressed code, the exact reviewed Clang
RV32IMA/Zicsr/Zifencei/16-byte-stack attribute profile. It retains
`helper.elf` and `helper-provenance.json` (source path, size, SHA-256, entry,
profile, chunk count, destination); invalid artifacts exit 2 unopened. The
same bytes are revalidated by Session.

The [build document](../../../src/nand2linux/sw/vga_text/README.md) owns tool
hashes, command, ABI sources and ELF checks: pinned local Clang/LLD with a
minimal freestanding backend in the same source (no libc, sysroot or
bare-metal `riscv64-unknown-elf-gcc`), matching the
[Buildroot defconfig](../../../src/nand2linux/sw/linux/buildroot/configs/nand2linux_defconfig)
RV32IMA, ILP32, no RVC or FP, static. RV32 mmap2 takes `0x30001` pages; libc
mmap takes `0x30001000`. Short writes complete with bounded progress. Compiler
commands are bounded to 30 s. Historical reference: load001 recipe
`a0478285106edccd33c9292e45f33a6a458541fc31e5ed575fea9ae2b8043ad7`, rootfs
`cffd240ebd742c3e6a962104eb8c4723b4e6e8bcc01bd225c60aeb3d7eece1ac`, BusyBox
`4dc4f0b1025c0d14da9b39a5a17f657676786b6d29d230925b96dfd46c477af3` (ELF32 LE
RISC-V machine 243, flags 0), ABI evidence only.

**Upload** uses the healthy verified Session and a fresh `/tmp/n2l87-NONCE`
(an existing directory refuses; never resumes or overwrites). Three checked
commands verify BusyBox `base64`, `sha256sum`, `wc` on a known string, then
`mkdir -m 700 ... && : > .../helper.b64`; at most 32768 bytes in ≤ 171 chunks
of 192 bytes (≤ 256 base64 characters), each one checked `printf '%s'
'BASE64' >> .../helper.b64` with a unique marker and ≤ 15 s; decode into
`helper.part`, exact `wc -c` and `sha256sum`, then a separately checked
`chmod 500` and rename to `vga_text_read`. At maximum size 171 + 8 = 179
commands (180 with the CLI sync), whole sequence ≤ 2700 s; excess refuses the
plan. One Session operation holds the lock throughout. `exec`, `input` and
`upload_helper` recheck verified mode after taking the lock and before any
event or I/O; a mode change there refuses and faults. Any unexpected body,
status, mismatch, transport error, deadline or cancel faults and stops all
writes; partial files remain as evidence; no retry, resume, execution or
cleanup.

```sh
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 \
  --prompt 'Pe10911fa> ' --nonce 87ca0102 --mode linux \
  --output workdir/console-helper-87ca0102 \
  upload "$HELPER_ELF" "$APPROVED_SHA256"
```

## Core tests

```sh
timeout 30s python3 -B -m unittest \
  src.nand2linux.tools.tests.test_n2l_console \
  src.nand2linux.tools.tests.test_n2l_console_upload \
  src.nand2linux.tools.tests.test_n2l_console_text_output \
  src.nand2linux.tools.tests.test_n2l_console_tui -v
python3 -B src/nand2linux/tools/n2l_console_tui.py --plan
workdir/dashboard/venv/bin/python -B -W error -m unittest src.nand2linux.tools.tests.test_n2l_console_app
```

| Area | Coverage |
| --- | --- |
| Session | Strict echo/colour, all 2400 cells, malformed/truncated samples, wrong mode, short/late/empty I/O, residual bytes, fault stickiness, concurrent owner refusal, cancel between bytes, close waiting for the owner, failed direct close keeping its owner and refusing reopen, connect cancel, reconnect without replay, bounded refresh, stale cells, control escaping, native ownership acknowledgement/timeout/orphan simulation. |
| Upload | Maximum-size chunk/command bounds, helper bytes on fake transport, corrupt/truncated/interrupted transfers, absent capability, occupied directory, cancel, deadline, sticky no-later-write; CLI invalid ELF/hash/size before port open. |
| Text output | Profile dispatch through CLI/TUI, invalid profiles before I/O, missing/nonwritable nodes, nonzero status, payload overtaking echo, truncated/reordered frames, stale grid and refresh stop. |
| Guest guard | `test_n2l_guest_guard`: restart after native close, durable pre-write creation, malformed/concurrent guards, passive-only reconnect, exact live/receiver clearance. Other fixtures are portless and create no physical-port guards. |
| TUI | F2-F5 bridge permissions (quarantine opens read-only first, listening never clears it, an unresolved native owner blocks everything); `n2l_tui` delegating to the Textual app; the launcher PTY test opening the disconnected app through `bin/n2l_tui`. |

The embedded adapter loop runs only under Linux with a fake serial class.
Helper host/fake tests and target ELF checks are in its build document. Target
mmap, native serial lifecycle, mirroring, upload and physical readback have
separate bounded firstmate evidence. Current
[live limitations](#acceptance-evidence) include long-session resync and
callable quarantine recovery.

## Live Linux terminal and VGA mirror

Protocol authority: [n2l_live.py](../../../src/nand2linux/tools/n2l_live.py)
(the C peer consumes its generated `c_definitions()` header); the
[Pump](../../../src/nand2linux/tools/n2l_live_session.py) runs under the
Session lock; the [relay](../../../src/nand2linux/sw/live/relay.c) is
foreground Linux userspace (no board, kernel or baud change). The app's
[bridge mode](#bridge-mode) replaces this relay for mirroring and typing when
the bitstream answers `PING`; the relay remains the fallback and the legacy
Files backend.

### Routing and display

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
child only in the app's [keyboard mode](#textual-console-app-dashboard-styling)
(there Ctrl-] only leaves the mode and `0x1d` is never sent); outside it Ctrl-]
or Return requests STOP.

### Bounded wire/state contract

2000000 8N1 is the default (2 Mbaud-only DMA image); explicit 500000 and
115200 legacy sessions remain. Live and workbench plans declare
`keep-explicit-owner` with rates 500000, 115200 and 2000000, and entry checks
the actual owner rate against the Session rate.

| Item | Contract |
| --- | --- |
| Frame | COBS with zero delimiter: `NV`, version, type, 64-bit session owner, 32-bit sequence/base, 16-bit offset/total, ≤ 192 payload bytes, CRC32; ≤ 222 wire bytes. The decoder allows 4096 consecutive bytes without a valid frame; byte 4097 faults. Owner identity is a discriminator, not authentication; CRC catches printk corruption, not forgery. |
| Revisions | Revision 1 for the deployed relay and all existing callers; revision 2 reserved for the workbench and selected explicitly (`Frame`, `Decoder`, video and input senders/receivers, default 1). Decoders never learn revision from traffic; a wrong revision is corruption, never a capability handshake. Fragments and receipts keep their revision for life; cross-revision input faults stay sticky; a cross-revision video fragment invalidates assembly without publishing. Revision 2 framing grants no service by itself. |
| Downlink cap | Every outgoing Pump frame ≤ 128 encoded bytes, checked before any write-uncertainty change or I/O. The host UI emits ≤ 85 data bytes per FILE PATH/CHUNK/RETARGET and CHILD DATA fragment (a pacing policy: codecs and guest accept ≤ 128): a full FILE fragment frame is exactly 128 bytes (BEGIN 99), CHILD DATA 124, ordinary INPUT 62. Per 85 payload bytes a one-credit cycle costs 162 paced downlink bytes against 141 per 64 (107 request, 34 ACK), about 16% more payload per downlink byte. |
| A5 gap | Console-framed writes wait 20 ms after each encoded `0xA5` so the UART mux candidate expires. Windows sends one console-only `Y` RPC per 1..128-byte frame and paces inside the native process: request `Y + length:u16be + budget_ms:u16be + frame` with a 1..3060 ms native budget from admission; reply `accepted_count:u16be + fault:u8`. Native budget 500 ms + 20 ms per encoded A5, plus ≤ 2 s host pipe admission/receipt (bounds 3.06 s wire, 5.06 s with receipt, plus 50 ms dispatch margin; see [adapter loop](#adapter-loop)). Other transports split after each A5 with 500 ms per segment; direct serial keeps one whole-frame deadline of 500 ms + 20 ms per A5. Native byte timeouts ≤ 100 ms; requested 0.5 ms byte pacing. Frames are never resumed; accepted prefixes are kept; a lost receipt leaves delivery unknown. All byte values allowed. Bridge, checked-shell, loader and receiver-bootstrap traffic keep their own paths. |
| Headroom | Before consuming queued application requests or file/child credit, the host waits for 5.06 s + 50 ms headroom within the six-second lease, renewing if needed; control records and receipts for already received events use their own frame's budget or fault before writing. |

**Workbench file envelopes** (revision 2 only, not yet deployed; codec
[n2l_workbench_wire.py](../../../src/nand2linux/tools/n2l_workbench_wire.py),
whose `c_definitions()` owns the constants; golden byte tests bind layouts):

| Item | Contract |
| --- | --- |
| Kinds | 14 FILE_REQUEST, 15 FILE_EVENT, 16 FILE_EVENT_ACK; revision 1 rejects them. Owner is the session, `base` the nonzero job ID, `seq` the nonzero request ID, `offset` 0, `total` the envelope length. Parsers require all three identities and grant no credit, retry, renewal or capability. |
| Request | Big-endian `u8 operation, u32 fragment_sequence, u64 file_offset` + ≤ 128 data bytes (≤ 141 payload). Operations 1..11: BEGIN, PATH, COMMIT, CHUNK, SEAL, MODE, PUBLISH, RETARGET, NEXT, CLOSE, CANCEL; the guest maps by name, never casts. |
| Event | `u32 generation, u8 operation, outcome, state, cleanup, phase, i32 errno, count, u32 fragment_sequence, u64 file_offset` + ≤ 128 bytes (≤ 157). Outcome 1..3 OK/FAILED/UNKNOWN; state 0..10; cleanup 0..3; phase 0..14; errno 0..4095; count signed 32-bit. |
| ACK | Exactly big-endian `u32 generation`. |
| BEGIN | 56 bytes: `u32 kind, path_bytes, length, reserved=0`, `u64 offset`, 32 raw SHA-256 bytes. Kinds 1..4 upload/read/list/stat (5 delete, see [`:rm`](#files-ui-and-remote-mailbox-composition)); `path_bytes` 2..4096 including NUL via PATH fragments; length 0..256 KiB; READ needs positive length and a signed-64-safe end. |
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
the three-credit `BURST_WINDOW` is exercised only in isolated tests, because a
three-credit physical upload stopped receiving events and lease ACKs after
2,125 staged bytes; more credits need physical executable-size upload and
readback qualification. Frames, revision, the 128-byte bound, pacing, 7 s,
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

### Selective hash-operation deadline capability

Exactly two READY strings carry it:
`N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1;file-burst-v1/4;file-hash-v1/55/60\0IDLE`
(`HASH_READY`) and the same with `;file-delete-v1` before `\0IDLE`
(`DELETE_READY`, adding the [host-only delete](#files-ui-and-remote-mailbox-composition)).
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

### Workbench child records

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

### Video and input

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

### Entry, lease and return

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
key writes. The native `R`/`D` phase markers (one 2.0 s deadline) were added
because physical Files sessions faulted on the read: once with a generic
deadline at the former 0.25 s bound, once on `R/256` at 1.0 s after 8064
download bytes, once on a late `D` at 1.0 s; none distinguishes driver latency
from host scheduling, so physical Copy/Finish acceptance remains required. For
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

### Persistent guest quarantine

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

### Canonical receiver bootstrap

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

### Relay from the app

Start screen builds the relay from checked-in sources with the default SDK
(the argv and `--strip-debug` of the qualified `slot108hostfsrelaycompile02`
build; bit-identical, sha256 `e06804f0…`), caches it in
`<repo>/workdir/console/relay/`, checks the guest copy and follows the
`/workbench` plan and `/confirm DIGEST` with one click, or offers
`/upload-workbench` (~25 min) when missing ([Start screen](#start-screen)). The
image ships the same relay: the `n2l-relay` Buildroot package builds the staged
sources with the identical argv ([Linux software](../n2l-linux/SPEC.md)) and
`/etc/inittab` copies `/usr/bin/n2l-relay` to `/tmp/n2lwb06/relay` at boot.
Physical acceptance copies a validated executable into the Inbox with a
complete SHA/size receipt before any reviewed keyboard Run.

### Opt-in relay diagnostics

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

### Live tests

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

### Acceptance evidence

Firstmate's physical smoke established sampled command output, normal
STOP/END, checked sync and native close; owner use demonstrated interactive
shells and apps in actual cells; the 2.818 s smoke figure is whole-command
enqueue to validated grid, not per-key latency. These are bounded observations,
not latency, paste or long-session guarantees. Long-session robustness is
unresolved: one owner session failed after 829.299 s with `video resync budget
exhausted` (230 images completed, then three RESYNCs exhausted the
consecutive budget on the fourth timeout, under the former fixed two-second
image deadlines, with CRC-valid fragments and lease ACKs still flowing; cause
not established); an exact-owner STOP recovery is not a reusable command and
not a PASS. Reusable loader integration and live failure recovery are not
established.

## Standalone HOST browser and build backend

[n2l_workbench.py](../../../src/nand2linux/tools/n2l_workbench.py)
([tests](../../../src/nand2linux/tools/tests/test_n2l_workbench.py)) imports
no console or transport code; the TUI uses it through a separate local
worker. Guest transfers and Run are separate gates.

| API | Contract |
| --- | --- |
| `browse(path, offset=0, limit=100)` | Sorted HOST entries and total; pages ≤ 200 entries; directories over 4096 entries rejected; kinds distinguish files, directories, symlinks, special files; display names escape controls, filenames stay literal. |
| `HostBrowser` | Navigation and single `.c` selection; a failed selection clears the previous candidate; never opens special files or follows selected leaf symlinks; reads ≤ 1 MiB with nonblocking no-follow open and descriptor checks. Trusted HOST operations, not a sandbox. |
| `plan_build(source, sdk_manifest, output)` | Inert: validates inputs, returns exact argv and source/SDK identities; creates nothing, invokes nothing. |
| `build(plan, cancel=threading.Event())` | Revalidates identities, creates a fresh canonical directory under this worktree's `workdir/` (existing refused), snapshots source as `hello.c`, writes `plan.json`, bounded `diagnostics.log`, `hello`, `result.json`. One translation unit with SDK headers; no header trees, build scripts or custom flags. No stale artifact after failure. |

### Local SDK manifest

| Field | Contract |
| --- | --- |
| `schema` | Integer 1 (normalized SDK) or 2 (pinned internal links); booleans invalid. |
| `target`, `abi`, `isa`, `compiler_kind` | `riscv32-linux-musl` (schema 2 also `riscv32-buildroot-linux-musl`), `ilp32`, `rv32ima_zicsr_zifencei`, `gcc`. |
| `root` | Canonical absolute provisioned SDK path; local manifests and machine paths stay in `workdir/`. |
| `sysroot` | Canonical relative directory below root. |
| `files` | Every SDK regular file's relative path to SHA-256 (the manifest itself excluded); ≤ 50000 files, each ≤ 512 MiB. |
| `symlinks` | Schema 2: relative link name to literal relative target, ≤ 50000; schema 1 rejects links. |
| `roles` | Pinned files for `compiler`, `linker`, `assembler`, `cc1`, `stdio`, `libc`, `libgcc`, `crt1`, `crti`, `crtn`, `crtbegin`, `crtend`; tools executable; stdio/libc/crt1 below sysroot (schema 1 also crti/crtn; schema 2 permits GCC runtime copies in the SDK). |
| `provenance` | Nonempty record naming source/config identities and real compile validation evidence. |

Every file is hashed before use; missing, extra, changed or special files
reject the SDK. Schema 2 verifies a raw Buildroot host tree unmodified:
directory links are inventoried, never traversed; each literal target must
match and resolve inside the root (absolute, escaping and looping links
reject); dangling guest links may stay inventoried but no role may resolve to
one. The compiler keeps its alias path (Buildroot's wrapper uses argv[0]). A
manifest is trusted provenance plus integrity, not authentication or proof of
a working C toolchain; no eligible SDK ships with the backend.

### SDK qualification

Owns the upstream build-warning dispositions for the fixed
[build profile](#compilation-and-elf-profile), consumed by the single-file C
build adapter and the workbench runtime. Exceptions apply only to the exact
subjects and pins below; they suppress no diagnostic and qualify neither the
whole SDK, user programs nor FPGA execution. A changed pin, subject, compiler
profile or enabling condition needs a fresh disposition. Original logs,
inventories and artifacts are kept unmodified outside the repository; their
identities, not a warning-free summary, are retained.

Profile: GCC 13.4.0, binutils 2.43.1, musl 1.2.6, static
RV32IMA_Zicsr_Zifencei/ILP32, multilib disabled; Buildroot commit
`d030e36bbc9669230c015be971b14b6e062cfdde`.

| Input | SHA-256 |
| --- | --- |
| GCC 13.4.0 source archive | `9c4ce6dbb040568fdc545588ac03c5cbc95a8dbf0c7aa490170843afb59ca8f5` |
| musl 1.2.6 source archive | `d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a` |
| SDK adapter manifest | `d42bf094617ec7208421f5ec079bfee43c5afed9d7b56344e726de5244adb739` |
| Original SDK build log | `9c582c7c1dd3f533439615143d0f373c2253918f908de0086262ffbfd0ec7ccb` |
| Original warning inventory | `b1122fe66c116f62c535bcbbb5b7a5cbadf2c50cecbfc520646eb78272833d33` |

The inventory holds 322 warning records (records, not distinct defects;
initial and final compiler copies repeat), all dispositioned: 113 below, 181
in [HOST181](SDK_WARNING_HOST181.json) (reviewed input
`37b023cf38e25c4d20985311e2cd5ade4d2f91230d6c7dd86546f7f34c439d7a`, 25 source
hashes) and 28 in [HOST28](SDK_WARNING_HOST28.json) (reviewed input
`3995c2f1d5c5c6966b3d494d36a06bc3f35f10322f95391e3b16b0598d04dbc4`, nine more
hashes); the three sets are disjoint. Line numbers are in the original log.

| Subject, records | Log lines | Accepted scope and limit |
| --- | --- | --- |
| Missing/old Makeinfo, 7 | 2388, 8890, 8947, 11509, 17688, 18192, 20585 (full bodies) | Info manuals omitted; not other configure notices. |
| GCC expmed guarded mode, 2 | 12466, 21655; expmed.cc:1838 | `imode` use is guarded by `op0_mode.exists(&imode)`; this maybe-uninitialized false positive only. |
| musl getcwd return, 1 | 16943; getcwd.c:25 | Generated path branches to strdup before returning; source finding, not syscall or allocation evidence. |
| GCC call-address mode heuristic, 8 | 12310–12313, 21502–21505; riscv.md:2803/2825/2848/2871 | Mode-independent call predicates; expanders call `riscv_legitimize_call_address` with VOIDmode or materialize Pmode; j/l and S/U constraints select forms. Relies on GCC's call-address invariant. |
| GCC frflags profile exclusion, 2 | 12314, 21506; riscv.md:2941 | Guarded by TARGET_HARD_FLOAT or TARGET_ZFINX, unselected; no F/D/Zfinx exception. |
| Duplicate all-multi recipes, 12 | 23235/23236, 23238/23239, 23242/23243, 23595/23596, 23600/23601, 23603/23604 | libatomic Makefile rules 900/901 and 909/910 identical; prerequisites combine keeping `libatomic_la_LIBADD` order; MULTIDO/MULTICLEAN true, multilib disabled (log 23370, 23602, 23605). No libatomic runtime or multilib claim. |
| Reproducible date notices, 4 | 2969, 3576, 3963, 4286 | Pinned fakedate wrapper substituting SOURCE_DATE_EPOCH via `-d @epoch`; no guest clock or determinism claim. |
| Generated lexer shared actions, 8 | 12015, 12018, 13024, 13027, 21211, 21214, 22213, 22216 | Intentional flex fallthrough (CXX_KEYWORD/~/^/& to IGNORABLE_CXX_KEYWORD, cases 12–15; IWORD/ENUM_BITFIELD to SCALAR, cases 26–27); YY_DO_BEFORE_ACTION restores boundaries. |
| Inactive LTO reads, 8 | 12989, 12992, 12995, 13018, 22179, 22182, 22185, 22206 | Adapter takes one C snapshot, C11, clean environment, no LTO inputs or flags; pinned libc/libgcc have no `.gnu.lto` sections across 1496 members. LTO use unqualified. |
| Inactive gcov-tool, 2 | 13003, 22192 | libgcov-util.c:455; no gcov-tool or coverage flags used. |
| Inactive C++ module server, 2 | 22433, 22437 | server.cc:620/490; C11 adapter never launches it. |
| Atomic-helper pointer declarations, 56 | 13318+9k and 22567+9k, k=0..27; atomic.c:36/63/70/96 | Calling representation agrees on RV32 ILP32; explicit volatile word asm keeps volatility; final object keeps neighboring lanes, LR.W.aqrl/SC.W.rl retry, narrow returns. Requires LE RV32, naturally aligned byte/halfword in ordinary RAM, the A-extension contract, non-LTO callers; not MMIO, unaligned, reservation loss or hardware atomicity. |
| Signal-unwind frame adaptation, 1 | 22823; md-unwind-support.h:67 | Exact headers and final object agree: 32 registers stride 4, mcontext at 160 in ucontext/288 in rt_sigframe, SP register 2, return column 64, saved PC at 288(cfa), rt_sigreturn 139. Depends on the object pin; a recompiled object needs renewed readback. |

| HOST181 group, records | Accepted scope and limit |
| --- | --- |
| configure-compatibility, 101 | Pinned Autoconf/GMP aliases and legacy wrappers keep checks, arguments, outputs and settings; two quoting warnings concern unused `none-*-*` text. Not changed generators, other macros, failed checks or GMP arithmetic. |
| configure-generic-options, 14 | Extra generic Buildroot switches tolerated; an ignored disable switch proves nothing; artifact identities and role checks still required. |
| configure-optional-features, 5 | Debuginfod, Automake Fortran self-tests, target fixed-point C extensions are outside the profile. |
| constant-diagnostic-formats, 32 | libcpp formats select literals; SCCVN names stringify enums; constant ICE prefix; LC_ALL=C bounds localization. ICE still fails. |
| analyzer-tree-formats, 26 | Call-summary/sm-malloc paths install GCC's tree decoder; `%qE` consumes a tree. |
| libtool-convenience-version, 3 | Log 1867/2478/2480: convenience archives with empty dlname/libdir; no installed shared ABI change. |

| HOST28 group, records | Accepted scope and limit |
| --- | --- |
| genhooks documentation, 8 | fscanf sites only in `emit_documentation` (selected with -d and tm.texi.in); generation failures remain failures. |
| driver ICE reports, 8 | Ignored writes follow an ICE; failing status is kept, so no adapter success. |
| driver compare-debug entropy, 2 | Only under compare-debug options; the adapter admits none and sets no GCC_COMPARE_DEBUG. |
| analyzer dot formatter, 4 | `default_tree_printer` via graphviz_out; `%qE` is a tree. |
| GORI prefix, 2 | Sole in-tree `range_def_chain::dump` call passes nine spaces; no dump flags. |
| libtool paths, 4 | libdep static archive; LTO-plugin reminders concern build-tree install, final install in log 23387–23390 with matching plugin directory, SONAME, libc-only dependency and fixed RUNPATH. |

| Disposition source pin | SHA-256 |
| --- | --- |
| gcc/expmed.cc | `74758e300212207712ca2465e71fa7172d5d36c1a0782948eecb20fabcc7a9ac` |
| musl src/unistd/getcwd.c | `7101e9ce4e6f16a313deab6196ce8f04ca70a0a060d40a7c5b79733e03c2bf23` |
| gcc/config/riscv/riscv.md | `de60979b8598d19ce89f568ea7aab892b6e9c9c5a9e8f021ab593fbdc48f22dd` |
| gcc/genrecog.cc | `392e8df4caf8bd8863d08fbcb5be355b1e7dd710fa586d3817fcce8ea5e4ebd9` |
| gcc/config/riscv/riscv.h | `7d6b476fb36e3f666d851d770e91d83e7b49c29f9b9cf374bb11ef4d5d8e88f9` |
| gcc/config/riscv/predicates.md | `26a7946e20246cf18b018c1bb605254b5975546b7f87ee14046307ec90fb6bdb` |
| gcc/config/riscv/constraints.md | `28575b12816596d4272282661bb9dd5af0ad488d406ae7364d67de72f4e73505` |
| gcc/config/riscv/riscv.cc | `47a17101398aab4c745425a85a1fd988f9d799891c7df37c4f7ac7d228e513e2` |
| generated gcc/insn-preds.cc | `277484d264fab0b884ee5a375fcb27c51844728981cd3985f63e5b81423a06cd` |
| generated target libatomic/Makefile | `f375d8735c1056f2df81efcbebb3b41e0ed1de4a34f1097ff97b422af026046c` |
| gcc/gengtype-lex.l | `3c1f06676468fd7faf6d516600631fe0772d4cbe81fa9d6b9053aa793af31abe` |
| gcc/gengtype-lex.cc | `8284462659d73542736d999b437866158f274456db4b3d1fb2ac546a5a617076` |
| gcc/lto/lto-common.cc | `dd2ce32730227c0fe7b64c1c0d5b339803cc5ff0929f85147ec1f1be934326fd` |
| gcc/lto-wrapper.cc | `a27c186f86748c589c0eff923b546bb4eb543a8b3af426bb4c95ada2a6555b51` |
| libgcc/libgcov-util.c | `c69d1cf7cdc7d56c360e793b58db019b80aa422a6c66333c214dce12612c261c` |
| c++tools/server.cc | `e4839af2ec8a17378a7a28d3052f7055d85f8948f45733a114dc117785f14a0d` |
| Buildroot fakedate and installed host/bin/date | `f082ec35b8c90e06e45726438e79942acb49bbca1a81a15a743376952423c8ae` |
| libgcc/config/riscv/atomic.c | `3568832bcaa2266280bd4dd73fce429cc483388ac206380d39dbce19ec7750da` |
| libgcc/config/riscv/linux-unwind.h | `7972708f810e267a96d683738fcf82be82080f6c187589a1cbb5db3cddb5f0cd` |
| musl arch/riscv32/bits/signal.h | `2575352b7991c33cf72341353ddf4f55761c68eb3d46a7963aa6f4a2c70805f5` |
| Linux RISC-V UAPI asm/sigcontext.h | `5f97012f9b055f7debc8b78c6fbdf7d3e709048b5bcf525396edb75a8bc70491` |
| Linux RISC-V UAPI asm/ucontext.h | `9475dba9004dbeb08a2c1924ab815154916dc3888f3f2ed19036547bc9cee6ef` |
| Linux RISC-V UAPI asm/ptrace.h | `f623b1a5dd0250b78f856c1a7d1fc59885e67f62c332aa1863eaccb26626ccbe` |
| final target libgcc/atomic.o | `63aa0f929c79d175393f67e1d9f9e2161ce03f9d322f899cd5b9ddfb4567d3f6` |
| final target libgcc/unwind-dw2.o | `2e48c192450479a0857e7089bd0da332c3c701b99d3a5733065b5e9f506e8c97` |
| gcc/graphviz.cc (HOST28 supplement) | `299f3966a80e37a1de16960c9e20490d597d9b2f87a4ea8e646516dd6087f4db` |
| src/nand2linux/tools/n2l_workbench.py (HOST28 supplement) | `510898bd0df0cb129631dab0e5b9fabac92231a406937489e8f6841b0d2dd2dd` |

Boundary: only these subjects are disposed; optional-feature non-use or a
successful compile qualifies nothing else; host-tool diagnostics need source
and profile review, not FPGA tests. An artifact's lack of out-of-line atomic,
unwind or getcwd members narrows that artifact only. Musl inline atomics,
target syscall/PTY/signal/clock/filesystem behavior and compile, upload, Run,
VGA and download acceptance remain separate gates.

### Compilation and ELF profile

The fixed GCC argv selects RV32IMA_Zicsr_Zifencei, ILP32, C11, static
non-PIE, no relaxation, `--strip-debug` (debug sections from pinned static
libraries are not transferred; not `--strip-all`, not an ABI change),
warnings as errors and a non-executable stack, visible in CLI and TUI plans;
no custom flag or artifact replacement. Qualification compares fresh stripped
and unstripped builds: entry, program headers, allocated section layouts and
content and LOAD bytes match except `e_shoff`, `e_shnum`, `e_shstrndx` (bytes
32..35 and 48..51); non-debug symbols remain.

The compiler runs with explicit sysroot and tool search directories, literal
argv (`shell=False`), a clean minimal environment (no include, library,
prefix or preload overrides), `SOURCE_DATE_EPOCH=0`, TMPDIR inside its fresh
output, its own process group, 30 s and 64 KiB combined diagnostics (kept as
bytes; consumers escape them). Cancel, timeout, excess diagnostics and nonzero
exit fail and terminate only that group. Success needs a final
cancel/deadline check after EOF, polling and cleanup; finishing exactly at
the deadline fails.

ELF validation: ELF32 LE RISC-V EXEC, flags 0 soft-float ILP32, bounded
consistent tables, no PT_INTERP/PT_DYNAMIC, readable nonoverlapping LOAD
ranges with matching file/virtual offsets within 4096-byte pages (also for
`p_align` 0 or 1), no W+X, a four-byte-aligned entry in file-backed executable
memory, explicit non-executable GNU stack, file ≤ 256 KiB, LOAD memory sum ≤
1 MiB. Exactly one RISC-V attribute section declaring RV32IMA with optional
Zicsr/Zifencei, also accepting binutils' implied labels Zmmul1.0, Zaamo1.0,
Zalrsc1.0 in canonical order (M and A still mandatory, no added requirement);
attributes for arch, 16-byte stack alignment and unaligned access only;
unknown extensions or attributes fail. Attributes do not prove every
instruction; toolchain provenance and target acceptance are also needed. A
source change before or during compilation rejects the result; failed jobs
keep a failed record and diagnostics. No build grants upload or run.

```sh
python3 -B src/nand2linux/tools/n2l_workbench.py --help
python3 -B src/nand2linux/tools/n2l_workbench.py browse src/nand2linux/sw
python3 -B src/nand2linux/tools/n2l_workbench.py plan /absolute/path/hello.c \
  --sdk workdir/sdk.json --output workdir/hello-plan-001
python3 -B src/nand2linux/tools/n2l_workbench.py build /absolute/path/hello.c \
  --sdk workdir/sdk.json --output workdir/hello-build-001
timeout 60s python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_workbench -v
```

Plan and build need a provisioned SDK; help, browse and tests need none.
Errors return nonzero JSON. Tests (Python fixtures only, fake compilers):
paging, types, control characters, navigation, selection invalidation, SDK
hash/inventory/path/profile rejection, internal-link preservation and
mutation/escape/loop rejection, implied-ISA labels, literal argv with the
debug-only strip, clean environment, source staleness, compiler
failure/timeout/cancel/log bounds, invalid ELF.

## Textual console app (dashboard styling)

[n2l_console_app.py](../../../src/nand2linux/tools/n2l_console_app.py) is the
human UI: Textual 0.89.1 (pinned with the
[dashboard requirements](../../../tools/dashboard/requirements.txt)), palette in
`n2l_console_app.tcss` copied from
[dashboard.tcss](../../../tools/dashboard/dashboard.tcss) with a comment naming
it (the dashboard has no Python palette module). It is presentation only: it
polls the `Controller` and local `Workbench` every 50 ms, never touches the
transport, and forwards `/` lines to `Controller.command` and `:` lines to
`Workbench.remote_command`. `--plan` and `--smoke-test` need no device
(`--plan` not even Textual). Without Textual it re-executes once through
`workdir/dashboard/venv/bin/python` (checkout or common git dir), else fails
with one actionable line; it installs nothing. `bin/n2l_app` (alias
`bin/n2l_tui`) launches it through the [launcher](../launchers/SPEC.md);
`n2l_console_tui.py --interactive`/`--port` starts it. The interactive
launcher clears an inherited `NO_COLOR` before construction and restores it on
exit (plan and CLI invocations do not touch the environment). While the
attached CLI owns control the screen renders grayscale; returning control
restores colours (presentation only).

### Layout

| Region | Contract |
| --- | --- |
| Button row | One row of bordered three-row buttons with centered labels: five status groups (FPGA, UART, Linux, VGA, Build), distinct Doctor, Settings, Help, Quit, and pinned Control. Fixed `<` and `>` reveal offscreen buttons without wrapping or a menu, disable at their endpoints and do no device work. |
| Status line | One borderless line: RX/TX and current status. Faults or UI errors highlight the group and replace the summary with a bounded short message; full text in the group popup. Colour is always paired with text or a glyph. No alert row. |
| Tab bar | Three-row bordered targets Terminal, Files, Build, VGA; the active tab has a distinct border, fill and bold label, focus a separate highlight; no underline row. Keys `1`/`2`/`3`/`4` (or clicks) select Terminal, Files, VGA, Build. |
| Content | Remaining height above one context-sensitive shortcut line (the only footer; no second binding-aware footer). No masthead, control row, bottom bar or reserved rows; padding reserves none. Dialogs and the VGA frame keep borders. |

Opening any top button only inspects its popup (Doctor included); actions are
separate selections inside it with unchanged admission, confirmations and
dispatch. Unavailable actions stay visible and disabled with a short reason
from the shared gate. UART holds connection actions; Linux Sync and shell
actions; VGA mirror controls; Control holds Take control, Follow and Activity
and its button always names TUI/CLI mode. View is the presentation-reset
action. F2–F5, F6, F9 (Settings) and other shortcuts keep their behavior.
**Sync** (also Ctrl-S) issues exactly `/sync`, enabled only on a connected,
idle, non-live, healthy (`ok`) session that is not `live_blocked`. `/` and `:`
focus the command box outside keyboard mode. Terminal starts unfocused.
Ctrl-] outside keyboard mode requests the graceful relay STOP (bridge: token
release) in live mode.

**Activity** opens a centered window: the bounded event snapshot grouped
newest command first by sequence, details chronological within a group; each
repeated interaction starts a group; CLI request identities correlate
interleaved details; audit storage and cursors stay chronological. The
snapshot scrolls independently of title, `Q or Esc to close` and a three-row
Close. Exit conventions: inspection windows Q/Esc/Close; confirmation-only
dialogs Q/Esc/Cancel; Settings and conflict forms Esc/Cancel (`q` stays text);
initial setup labels its exit Quit. Exit controls stay outside scrolling
content; button rows fit narrow terminals.

| Tab | Contract |
| --- | --- |
| Terminal (1) | Bounded controller log and a persistent one-line command input; no VGA card, action bar, mirror or Linux keyboard input. |
| Files (2) | [Files workspace](FILES.md). |
| VGA (3) | All 80×30 cells at 1:1 including blank rows; bordered 82×32 Mirror in a scrolling pane (never trimmed or rescaled). Above it one line of Live/Stale and FPS beside three-row Start/Stop mirror and Keyboard on/off buttons: Start is the Start screen action (F6), Stop is the Return action with its confirmation and checked STOP/release; Keyboard uses the input-mode gate. Entering the tab touches no device. Mirror title ACTUAL VGA TEXT, LAST VGA / STALE, or KEYBOARD → FPGA · Ctrl-] leaves. The VGA popup has path, frame age/count, provenance, viewport, input count, bridge token/PING, prerequisites (FPS over the last three seconds; counters per mirror session; input counts queued scancode source bytes). |
| Build (4) | [Build tab](#build-tab). |

**Keyboard mode** is the only path for host keys into Linux. Enter by
clicking the mirror or `K` on the VGA tab; it needs a running mirror whose
Linux program accepts input (`Controls.active` on a writable, non-passive
session; a live relay with an IDLE child refuses with the `:reserve` hint).
The focused mirror stops every key event, so no App binding, digit, F-key,
`/`, `:`, Tab or Ctrl-Q fires: every key (printables, Enter `\r`, Backspace
`\x7f`, Tab, Escape, arrows, Home/End, PgUp/PgDn, Insert/Delete, Ctrl-A..Z
including Ctrl-C/Q/S, F1-F12 as TERM=linux sequences) becomes `live_bytes`
queued through `Controls.put` (the bridge translates to scancodes; the relay
forwards bytes). A key without a sequence (Shift-PgUp) transmits nothing and
is reported; a paste is one submission of ≤ 2048 bytes. Ctrl-C reaches Linux
through the App's priority binding, which checks the mode first. The mode
shows as the cyan border, the `KEYBOARD → FPGA` title and the VGA line; hints
omit host-only shortcuts. Only Ctrl-] leaves it by key; a tab click, a click
elsewhere or the program ending also leave it; the mirror keeps running.
Outside the mode no key reaches Linux: Ctrl-C while a mirror runs only reports
that it reaches Linux in keyboard mode (never cancelling the live owner, which
would quarantine the guest), otherwise cancels the host operation, and never
quits. Quit and Disconnect are refused while a mirror runs. A forwarded key
clears a transient input error.

### Setup form

Started without `--port`, the app first shows the setup form (also F9 or
Settings), prefilled from saved settings
([n2l_console_setup.py](../../../src/nand2linux/tools/n2l_console_setup.py)):
transport radios `Native Windows Python (COM port)` / `Direct serial
(/dev/tty...)` / `Start disconnected`, port, Windows `python.exe`, optional
SDK manifest, and a collapsed Advanced section (read-only `host_directory`
whose hint names `--host-directory`, prompt, guest helper, relay keyboard
contract, Quartus bin directory, WSL distribution, boot ROM directory, and the
Monitor action's Linux loader profile, SHA-256 and binding root, optional as a
trio, existence and shape checked only), each with a label and one hint.
`python.exe` is prefilled when exactly one file exists at
`/mnt/c/Users/*/AppData/Local/Programs/Python/Python3*/python.exe` (nothing
executed). `host_directory` is always `src/nand2linux/sw/dropbox`
(`setup.DROPBOX`; a root without one falls back to the root). Validation is
the shared one (printable port, executable native Python, existing host
directory, manifest file/size/schema/root, prompt and helper contracts); a bad
answer stays with `✗ field: reason`.

| Button | Effect |
| --- | --- |
| Connect & sync | Saves, applies settings as the CLI flags would (`port`, `status.port`, `opener`, `windows_python`, `prompt`, `helper`, fresh `workdir/console/app-UUID` output, host directory, manifest), issues `/connect` once through bridge gating, then exactly one `/sync` after that connect lands connected and healthy; a refused, failed or faulted connect drops the sync, never retried or attached to a later connect. |
| Open disconnected | Saves and applies without connecting. |
| Quit (first screen) | Exits. |
| Save (Settings) | Persists and applies; port changes take effect at the next Connect. |
| Esc/Cancel | Closes the form; the app keeps running. |

Enter in a field moves to the primary button. Nothing opens before Connect &
sync. With no port, Connect (button, F2, `/connect`) opens the form instead of
`/connect requires --port and --output`; `/connect-passive` opens it with
**Connect read-only** (passive, no sync).

### Build tab

One full-width `SourceBrowser` with **Sources / Ready to copy** shortcuts
(identical navigation): Sources opens `src/nand2linux/sw/demos`, Ready the
checkout's `workdir/ready`; either browses anywhere. The full directory path
wraps above it; Up goes to the parent; Browse shows an inline
absolute-directory input (Q stays text; success hides it); Enter opens a
directory or selects a regular `.c` or compatible static ELF (any filename);
Previous/Next page. Listings ≤ 4096 entries, 100 per page. Below, across the
width: description, controls, selected-source identity and full selected path,
then compact Source/Details (read-only previews, 64 KiB bounded with explicit
truncation, closing with Q/Esc/Close), Build/Cancel/Copy, and arguments/Run.
The browser takes available height (ten-row minimum); everything else keeps
natural height, buttons natural width and three rows; below 64 columns
arguments and Run stack; the pane scrolls on short terminals. Build focus lands
on the browser, or the Sources button while the list is disabled. CLI
selection reveals the parent, page and row in the same browser. Files
selection is independent.

| Rule | Contract |
| --- | --- |
| Catalog | [`console_programs.json`](../../../src/nand2linux/cfg/console_programs.json) supplies descriptions, controls and recommended argv for the [demos](../../../src/nand2linux/sw/demos/README.md) (Aquarium, Donut, Matrix, Snake, Tetris); only an actual catalog path inherits them, a custom namesake stays custom. Recommended animations use one-second frames; Snake uses 0.2 s ticks and 1500 frames (about five minutes). Controls and arguments show before execution. |
| Source reads | ≤ 1 MiB; components opened descriptor-relative without following symlinks; identity, size and timestamps checked around each snapshot; no Files depth limit. |
| Selection | Preflights the parent listing and source snapshot (or ELF validation) in a background job before replacing the selection; refusal or cancel keeps the previous selection, arguments, browser and receipt and says so. Success increments the revision and clears guest receipts; changed bytes invalidate eligibility; unrelated source edits do not invalidate a selected executable. |
| Build | Requires C and an SDK. One cancellable host job plans and compiles (also after same-path edits); no automatic copy or run. Diagnostics and progress persist across Files browsing. Details and `build.inspect` show plan, output and artifact; an immutable plan summary (source/SDK identities, argv, output) is kept apart from the consumable legacy plan and cleared by new selection. Selection, replan and failure invalidate plan/result/copy eligibility. CLI actions: [build program actions](#build-program-actions). |
| Ready | Every successful build publishes an independent snapshot named sanitized program name plus the first eight hex of the ELF SHA-256 (`donut-ee59becc.elf`), written and fsynced privately then linked without replacement; identical rebuilds reuse it; a different file with that name keeps its bytes and the new one takes a numeric suffix (`donut-ee59becc-1.elf`). `workdir/host-builds/<id>/result.json` stays the provenance owner. Browser and selection commit together on the UI thread; cancel or failure keeps the previous browser. Discovery scans ≤ 4096 legacy build directories (metadata reads ≤ 16 KiB, ELF ≤ 256 KiB), exposing every intact validated ELF and skipping malformed or moved records without deleting. Legacy `build.select-saved` keeps its stricter freshness contract. |
| External ELF | No build record or SDK: no-follow regular read and the static RV32 ILP32/ISA, load-memory, entry, stack, SHA-256 and length checks. Copy admission, collision confirmation, upload admission and Run offer and confirmation repeat exact-byte validation; continuations bind result, revision, control generation and Session/remote identity. Authorized Copy keeps its inputs across takeover; unconfirmed actions expire. |
| Copy | Needs a validated ELF and a guided handoff opportunity; feeds the unchanged ELF to the Files Copy engine with exact collision review and names the Inbox destination. Its one-file SHA-256 publication receipt enables Run on that Session. |
| Run | Needs its exact verified guest receipt, checked shell and command confirmation. |
| Progress | Build, Copy/load, Run startup and pipeline jobs share one progress object: measured `current`/`total` bytes, else null counters and a phase with an indeterminate bar; never a percentage from time. A compact global row appears during jobs; Build keeps its latest outcome. Outcomes come from consumed receipts; transfer completion proves neither publication nor exit. |
| Estimate | The last 16 successful upload payload measurements in memory, keyed by transport type, port and baud (never converted to speed): acknowledged bytes between first and last acknowledged progress, excluding setup, approval, SEAL, handback; admitted only after matching size/SHA receipts and a complete Host-to-FPGA copy (failed, cancelled, uncertain, empty and single-progress transfers excluded; helpers, other traffic and VGA never count). Comparable samples are within half to twice the payload size; the label reads **About … transfer only (measured copies)**, else **Transfer estimate unavailable**; restart resets. |

<a id="donut-performance-measurements"></a>
**Donut arithmetic and measurements.** The Donut demo keeps its 80x30 layout,
torus geometry, operands, rounding, lookup table, 32,768 surface samples per
frame, rotation increments and post-frame delay, using 32-bit Q12
multiplication, positive unsigned reciprocal division and signed projection
products (the compiler must give 32-bit `int` and arithmetic signed right
shifts, checked at compile time). Bounds rely only on table magnitudes ≤
4096: |x0|,|z0| ≤ 13516, |y0| ≤ 3686; |y1|,|z1| ≤ 17202; |x2|,|y2| ≤ 30718;
depth ≥ 9422, inverse depth ≤ 1780; column scale product ≤ 189562880, after
the Q12 shift times x2 ≤ 1421629040 < INT32_MAX; row scale half; largest Q12
input product 70459392; normals bounded by 1, 2, 3 Q12 units. Numerator
16777216 over positive depth makes unsigned division equal the signed 64-bit
quotient. Timing accumulators and counters stay 64-bit. All 256 reachable
orientations keep the original renderer's raw cell arrays before the HUD.

Rows 1, 2, 29 and 30 show frame/limit, completed count, average
wall/render/output ms, requested and measured average sleep ms, and hardware
render IPC (`CLOCK_MONOTONIC`; cumulative averages over completed frames,
truncated to 0.1 ms; IPC to two decimals). Frame N reports samples 1..N-1
(frame 1 `N/A`); zero frames keeps the empty stream. Wall spans counter
sampling, render, HUD, output and the full requested sleep; render brackets the
renderer; output brackets home/row writes through `fflush`; measured sleep runs
from that flush to the post-sleep read (scheduler delay included); components
may sum below wall. `period_ms` is an added sleep, not a deadline; 0 removes
it. A clock failure makes all timing `N/A` for the run.

IPC is retired instructions over cycles in coherent perf groups around
completed renders: Donut embeds the byte-identical
[perf helper](../../../src/nand2linux/sw/pmon/perf.h), opens one pinned
exclusive cycles/instructions group with `perf_event_open(pid=-1,cpu=0)`,
RESET/ENABLE before and DISABLE/read after each render. The HUD says `CPU0
perf; U+S+M`: hart-wide (other userspace, kernel, interrupts, firmware), no
privilege filter; renderer clock reads and perf boundaries are inside, health
reads, HUD, output and sleep outside. The
[PMON software contract](../../src/nand2linux/pmon/HAS.md#linux-software) owns
capability, permission, group and read validation; only complete unscaled
samples (`time_running > 0` and equal to `time_enabled`) with nonzero cycles
count. Missing capability, permission denial, contention,
start/stop/read/health failure, malformed or incomplete data or zero cycles
latch IPC `N/A` and close the descriptors; animation continues. Zero frames
opens none; normal and output-error exits close the group. No raw-CSR fallback
or sysctl, counter-enable, firmware, geometry or RTL change; hosts or older
guests show `N/A`. Program measurements do not measure mirror polling or
scanout. Native regressions verify frame bounds, all 256 poses against the
frozen original-renderer hash, UBSan ranges, zero/nonzero delay, known-clock
averages, cumulative IPC and denied-counter recovery.

### Guided Copy and Run

Copy and Run each offer one guided confirmation from a healthy Linux or
unknown shell, an active hardware bridge or an idle mailbox Files interval;
relay intervals, disconnected/passive/faulted/quarantined sessions, conflicting
workers or missing artifacts/receipts are unavailable with a reason. Approval
binds source revision, validated file identity, Session, controls, Files
interval and control generation, and permits `pause VGA → check Linux shell →
copy/Run → restore VGA` (Build Copy also does checked Files closure; Run closes
an idle Files interval first; actual collisions keep separate review). Copy's
preview shows host path, size, hash and Inbox destination; Run's the copied
path, hash and quoted command. Decline changes nothing; unconfirmed previews
expire on takeover; accepted jobs continue and the new owner may cancel
preparation; Run delivery cannot be cancelled or replayed. A later
Host→FPGA Copy or admitted guest Delete (legacy delete path included)
invalidates the copied candidate. Guided Copy supports the mailbox backend;
legacy relay keeps its separate workflow and explicit finish before Run.

After bridge pause, a fresh release result must match Session, operation,
controls, start time and claim token before one bounded shell sync. Old VGA
rows never prove no foreground program; approval permits the shell check even
when release leaves mode unknown (it may reach a running program); only the
exact echo/status/prompt contract establishes readiness. No synthetic mode,
Ctrl-C, retry or termination: unproven release or check stops before copy or
input, keeps fault/quarantine and tells the operator to finish the program and
re-establish the shell. Keyboard input and conflicting operations cannot race
preparation; queued input is discarded by release. Restoration uses ordinary
checked-shell bridge admission after Copy, and the approved Run observation
receipt after input; only fresh controls, readiness token and a new VGA frame
from the matching Session complete it. No frame within the startup wait is a
restoration failure followed by one release request, no retry. Copy and
command-sent receipts survive restoration failure; a job reports success only
after required restoration. `build.inspect.handoff` exposes action, phase and
whether mirroring must be restored. Build Cancel works through preparation and
Copy, and reports why it is unavailable once Run delivery starts.

**Already-present check.** With no Files interval active, Copy first sends one
short checked `Session.exec` after the shell check, before the Files preflight;
it never probes the guest to choose the check.

| Condition | Check typed |
| --- | --- |
| Session holds a v4 Files proof and file ≤ 1 MiB | `n2l-hostd --check NAME SIZE </dev/null;:` (the space before `<` is required: BusyBox ash reads `SIZE<` as a redirect of fd SIZE). Proves presence when its one line is `N2LCHECK:xxh32=` plus the xxHash32 of the validated ELF (host re-checks it against SHA-256 first), then inode, `ls` mode, link count 1, SIZE and the exact path ([Linux](../../src/nand2linux/hostbridge/LINUX.md#inbox-check-mode)). |
| Otherwise (v2, v3 or no proof), file ≤ 256 KiB | Legacy `d=/tmp/n2l-inbox;p="$d"/NAME;test -d "$d" -a ! -L "$d" -a ! -L "$p" -a -f "$p"&&test $(wc -c<"$p") -eq SIZE&&sha256sum<"$p"&&ls -ldni "$p";:` (always exits 0); presence when the output is exactly `<sha256>  -` equal to the ELF then one single-link regular-file line of that size and path. 256 KiB because the 12.5 MHz guest hashes at about 56 µs per byte within 30 s. |
| Larger | Ordinary Copy. |

The Files proof is recorded at every checked mailbox Files close (CLOSE OK and
bridge release verified), bound to the Session, transport and a guest
generation that DMA load, reset and loader operations advance; a reconnect is
another Session; a bridge claim keeps it; a new Files interval clears it until
its own checked close. So the first Copy of a Session, or after a load, uses
the legacy check. No probe: grepping `/usr/bin/n2l-hostd` overran the exec
budget because BusyBox `grep` (`EXTRA_COMPAT` unset) ends lines at every NUL
(v3-009's hostd has 16,052 such lines before the literal; stripping NULs still
took 12 s), and a read-only mailbox HELLO needs the roughly 7 s readiness
preflight and would quarantine on failure. Present: no transfer or interval;
the result reports `already_present` with `files_copied` 0 and progress
**Already present**; the receipt (marked `already_present`) enables Run like a
publication receipt and records the host SHA-256 plus `check` and `verified_by`
(`guest-xxh32` or `guest-sha256`). Anything else, including a different digest
or `N2LCHECK:absent`, keeps the ordinary Copy.

**Run full check.** One checked `Session.exec` of `n2l-run-check NAME
SHA256;:` calling [`/usr/bin/n2l-run-check`](../../../src/nand2linux/sw/linux/buildroot/rootfs_overlay/usr/bin/n2l-run-check),
which tests in order, stopping at the first failure: Inbox is a non-symlink
directory (`inbox`), file not a symlink (`link`), regular file (`file`),
`sha256sum` on stdin prints the receipt digest (`sha`), then `chmod 0700`
(`chmod`); it prints the digest and one `N2LRUN:<reason>` line and exits 0, and
reports `N2LRUN:usage` without touching files unless given one Inbox name
component and 64 lowercase hex digits. If the reply is exactly the shell's
`<shell>: n2l-run-check: not found` (older image), the host types the same
checks once as one inline program. Success requires exact echo, zero status,
prompt and exactly `<sha256>  -` then `N2LRUN:ok`, with the digest equal to the
receipt; anything else stops Run naming the condition, with no retry.

**Run receipt path.** A Build Copy receipt records the file's inode, `ls` mode
and size (from one hostd stat after publication or checked replace, or the
present check's `ls -ldni` line) and the Session's `guest_operations` count,
which every admitted non-passive operation increments (sync, exec, input,
bridge/VGA, Files, DMA, loader, reset, qualification; not passive listen or a
refused admission). Run uses it only when the receipt has an identity, belongs
to the current Session, the count is unchanged, no confirmed-Run output is
pending, the Session is healthy Linux, no Files interval is active and the
controller is idle: then it sends no Sync and types
`p=/tmp/n2l-inbox/NAME;ls -ldni "$p"&&chmod 700 "$p";:`, requiring exactly one
line with the recorded inode, mode and size, one link and regular type, else
stopping with "copied file is not the regular, non-symlink file with the inode,
mode and size of the Copy receipt" (never falling back after typing; `chmod`
may precede the comparison, launch never). Any failed condition takes Sync and
the full check. Accepted trade-off: it trusts no guest process rewrites the
file in place keeping inode and size (deletes, renames and hostd replacement
are caught). The result reports `check: receipt` or `check: full`. A Run's own
input breaks the receipt; a Copy started from the bridge restores VGA, so the
next Run takes the full check.

**Run delivery.** Each check command is printable ASCII ≤ 720 characters
before the status wrapper (the helper call is 81 characters plus the quoted
name). Arguments keep the 512-character input and 16-argument bounds; the final
quoted line plus Enter ≤ 1024 bytes and contains only executable and arguments
(so Up recalls it). It goes through checked `Session.input` (the `/key HEX`
writer), allowing 20 ms pacing plus 10 ms native overhead per byte and 3 s
margin, five-second minimum, 60 s ceiling (echo credit at 2 Mbaud). Success
means the exact byte count returned and mode becomes unknown; anything else is
unresolved and never retried. No shell command follows launch (including during
VGA restoration); exit is observed by the operator, who runs `/sync`. The next
shell command on that Session first drains program output passively (no bytes
sent) until 2 s of quiet within 10 s and 1 MiB, recording `run-output-drain`;
if output is still arriving it fails with "program output still arriving",
types nothing and leaves the Session healthy. A confirmed Run may grant only
foreground bridge observation, never relay, Files, shell commands or an exit
receipt.

**Build+Copy+Run** (`build.build-copy-run {"arguments":"..."}`) is one job
under one confirmation listing every effect (the Build of the exact source, the
destination pattern `<program>-<SHA-256 prefix>.elf` with Copy's guided steps,
Run's check and quoted invocation). It runs the three ordinary steps exactly as
their buttons would without further confirmation (collision review stays
separate); the one difference is that Copy pauses VGA without restoring and
Run restores once ("VGA stays stopped until Run restores it"), so Run takes the
receipt path. It stops at the first failed or cancelled phase with no retry;
each phase leaves its own button's state (a stop after Copy leaves VGA
stopped). The result, `build.inspect.flow` and the Build tab report each phase
`pending`, `running`, `succeeded`, `failed` or `cancelled` (Copy may report
`already present`). Other Build mutations are unavailable meanwhile; Cancel
applies until Run delivery starts.

### App tests

| Test | Coverage |
| --- | --- |
| [`test_n2l_saved_builds.py`](../../../src/nand2linux/tools/tests/test_n2l_saved_builds.py), [`_ui.py`](../../../src/nand2linux/tools/tests/test_n2l_saved_builds_ui.py) | Restart discovery, changed source/SDK/ELF/snapshot, symlinks and stale paths, failed-selection preservation, off-thread verification, cancel, Sources/Ready at 110×25 and 48×24, measured-only estimates. Host build acceptance also runs a real SDK with output in `workdir/`. |
| [`test_n2l_build_browser.py`](../../../src/nand2linux/tools/tests/test_n2l_build_browser.py) | Multi-version/collision publication, external validation, stale-byte Copy/Run refusal, selected-result reveal, measured/unknown and terminal progress, newest-first activity. |
| `test_n2l_console_programs.py`, `_ui.py` | Real/deep paths, bounded reads, symlink/FIFO refusal, same-path replan, cancel, stale Copy/Run rejection, CLI job completion, Files independence, layouts 110×40 and 48×24 with reachable controls, directory/row selection, CLI page and selection parity, popup exits, text-entry isolation; taller terminals grow only the browser. |
| `test_n2l_guided_build` | Mounted TUI and attached CLI against fake UART/bridge and the native mailbox worker: post-keyboard unknown state, exact publication, one command delivery, no-frame restoration failure, preserved receipts, stale approvals, cancel and takeover, Build+Copy+Run success and stops after failed Build or Copy with per-phase status; already-present via exactly one typed `sha256sum` and no `n2l-hostd` without or with a v2/v3 proof (`guest-sha256`), and exactly one `n2l-hostd --check`, no digest or `grep`, with v4 (`guest-xxh32`); receipt path typing no Sync or digest (`check: receipt`), the second Run taking the full check, and each break (missing identity, other Session, changed count, pending output, non-Linux or unhealthy, Files interval, busy, intervening sync, failed Copy touching the guest, bridge-started Copy) forcing it; a replaced file stopping before launch; Build+Copy+Run syncing once with `check: receipt` and VGA restored. Bounded with `try/finally finish(pilot)`; a mutant dropping any condition fails. |
| `test_n2l_build_run` | Real shell: legacy present check (identical, changed, longer, missing, directory, symlink, symlinked Inbox); the v4 hostd check with natively built `n2l-hostd` (also shorter, set-uid, hard-linked, nine malformed argument lists printing only usage); receipt line (same, replaced, longer, mode-changed, symlinked, two links, missing, extra line); installed helper and inline check giving identical output, status and modes for success and each failure (Inbox symlink, file symlink, missing or non-regular, changed hash, failed chmod), quoting, exact arguments, chmod only after a matching hash, `usage` refusals, exact not-found detection. `BusyboxProbeTests` builds BusyBox 1.37.0 `grep`, `tr` and ash from the pinned tarball (`EXTRA_COMPAT` unset) and counts allocator calls: the old probe over hostd must exceed 4 × 5,000 (made 53,554); neither typed check may read hostd and each stays under 5,000 (both 0). In ash on a PTY with soft `RLIMIT_NOFILE` 1,024, the v4 line for sizes 1, 33,632 and 1 MiB must give an argv recorder exactly `--check NAME SIZE` with `[ -t 0 ]` false; controls: the no-space line fails (sizes ≥ the fd limit print exactly `ash: dup2(N,SIZE): Bad file descriptor`, small sizes name an open fd) and without the redirect the stand-in sees the terminal. Skips when the tarball is unavailable. |
| `test_n2l_mailbox_host` | Proof recorded at checked close with the negotiated version, kept by a bridge operation, ended by another native owner, a guest-replacing operation (real DMA-load, warm-reset, loader entry) or another Session; failed intervals leave none. |
| `test_n2l_console` | Post-Run drain reaching quiet and refusing at its bound without typing or faulting; every admitted non-passive operation counting (including `preserve_foreground` and `invalidate_bridge`), passive listen and refused admissions not; native per-byte latency at the maximum line with excessive-delay rejection; 2 Mbaud echo-credit windows (≤ 8 unechoed bytes, no per-byte sleep), mismatch faulting with no further write, unchanged 115200/500000 pacing. |
| Attached CLI | Exact Run preview and confirmation, no bytes before approval, the single check, plain history line, chmod and changed-hash failures, stale selection/controls, unknown mode after send, short-write uncertainty, inline fallback typed once. |

**Frontend verification.** Headless checks measure widget geometry at wide,
80-column and narrow sizes: one three-row button strip, one-line status and
tabs, `<`/`>` reaching every button with disabled endpoints, pinned
ownership, three-row buttons in Files, Build, VGA and popups, one-line
Terminal input and VGA telemetry, the full 80×30 mirror; mouse/keyboard popup
access to every action, no device calls on menu opening, availability reasons,
nested confirmations, takeover invalidation; keyboard routing, tab/focus
transitions, Files/Build workflows and CLI parity; repeated binding updates,
both shortcuts and the disabled-list focus fallback. `IsolatedAsyncioTestCase`
debug timing may log `Executing <Task ... took ... seconds` over 0.1 s under
load: record durations, never suppress them or treat them as performance
evidence; acceptable only when every assertion passes with no timeouts,
unhandled exceptions, `RuntimeWarning`, leaked resources or unfinished tasks.
Polling must stop before shutdown prunes widgets; a missing-widget teardown
exception fails. A live merged-app inspection verifies the displayed layout.

### Bring-up pipeline strip

The five status groups summarize the ten pipeline facts of
[n2l_console_pipeline.py](../../../src/nand2linux/tools/n2l_console_pipeline.py)
without hiding a failed stage behind a successful one:

| Group | Facts and controls |
| --- | --- |
| FPGA | FPGA, SOF, Programmed, Monitor |
| UART | UART and Bridge; connection controls |
| Linux | Linux and shell readiness/actions |
| VGA | Screen and display/input controls |
| Build | SDK and Program |
| Control | Takeover, Follow, Activity |
| Doctor, Settings, Help, Quit | Review popups for their actions |

Clicking only opens a scrollable popup; nothing (detection, connect,
synthesis, programming, sync, takeover) runs until selected. At narrow widths
the button window moves one button per arrow press, never wraps, keeps Control
and both arrows reachable, and resizing clamps without resetting. Each stage is
`✔` ok, `✘` bad, `?` unknown or `…` running, with its source: **live** (from
the open session, settings or filesystem, never by probing a port), **last
known** with age, or **?**. A stage detail shows state, source, age, the
estimate for its one action (median of remembered durations in
`<repo>/workdir/console/pipeline.json`, else connect 20 s, sync 3 s, bridge
probe 2 s, Start screen 25 s, relay build 2 s, relay upload 1500 s, cable
detection 2 s, synthesis 152 s, programming 40 s, build 5 s, upload 60 s,
verify SDK 8 s, monitor 30 s), a progress bar (acknowledged bytes when
measured, else indeterminate with phase), the log tail while running, and
exactly **one** action:

| Stage | Action |
| --- | --- |
| UART | Connect & sync / Disconnect |
| Monitor | Run monitor |
| Linux | Sync / Recover |
| Bridge | Probe bridge: one `PING` without a claim, then "bridge vN present, mode M" (with the owner token while the mirror runs) or "no bridge in this bitstream: relay path"; forgotten on every connect and disconnect. |
| Screen | Start screen / Return to shell |
| SDK | Verify SDK (background `verify_sdk` with log) or Settings |
| Program | The Build tab |
| FPGA | Detect cable |
| SOF | Synthesize (or Rebuild boot dir and synthesize) |
| Programmed | Program FPGA |

Actions route to the existing explicit paths; programming and relay launch
keep their confirmations. Completed runs record duration and result; failures
record the reason and never enter the estimate. F7 (FPGA), F8 (SOF), F11
(Programmed) and F12 (Monitor) open the chip dialog whose primary button is
the action (Linux keys in keyboard mode).

### Board chips

[n2l_console_quartus.py](../../../src/nand2linux/tools/n2l_console_quartus.py)
never probes on its own and never touches the UART.

| Chip | Contract |
| --- | --- |
| FPGA | Last `jtagconfig` result with age (cable, device, IDCODE, or the tool's text). Detect cable runs `jtagconfig` once in the background (≈0.4 s, 15 s cap). Success needs exactly one cable with exactly one device; more cables (duplicate names included) or a multi-device chain are refused as ambiguous; enumeration order never chooses. Starting a detection invalidates the remembered cable and IDCODE. |
| SOF | Newest `n2l_de2_115.sof` below `workdir/` of the main and the console's checkout (`workdir/console/quartus/<run>/stage/src/nand2linux/fpga/output_files/`, imported copies in the run tree, retained `workdir/*/project/output_files/`), rescanned every 5 s, with age. **Stale** when any `src/` input hash in the staged `inputs.json` differs from the console's working tree (ignoring the generated QSF, QPF, `audit.tcl` and ROM MIF); no recorded snapshot is unverifiable, not stale. Other projects' bitstreams are ignored. |
| Programmed | Verified live by a synced Linux prompt or the monitor's report ("design running: … answered"), else the last programming result with age. |
| Monitor | See [Run monitor](#run-monitor). |

**Synthesize** first builds the boot ROM directory from current sources
([n2l_boot_build.py](../n2l-boot/SPEC.md), into `<run>/boot`, ≈1 s) unless one
is configured, stages (`n2l_quartus.py --stage --board de2_115 --boot DIR
--output workdir/console/quartus/<run>/stage`) and runs `quartus_sh --flow
compile <board project>` in the staged QSF directory, streaming the log into
the modal, capped by `SYNTH_TIMEOUTS` (5400 s for the DE2-115, about 45–60 min
on 4 cores); log and `result.json` stay in the run directory and a failure
names the log. A configured boot directory is checked on every SOF rescan
(`boot_dir_status` re-hashes every `manifest.json` input;
`n2l_quartus.stale_boot_inputs` returns changed inputs with both digests, and
staging fails closed with `stale cached boot input: NAME (old → new), …`).
While stale, the SOF chip is bad with `boot inputs stale: memory_map.h
(cae536bce62a → …) — bootNNN-01 was built before they changed`, and its action
is **Rebuild boot dir and synthesize**: one confirmation (F8) naming the stale
inputs, with a secondary Close. Confirming runs as the `sof` step:
`rebuild_boot_dir` builds a fresh sibling `boot<YYYYMMDD>-NN` (first free NN;
under `workdir/console/boot/` when the configured directory is outside the
checkout's `workdir/`; never reusing a path, so the old one stays), moves
`boot_dir` through `n2l_console_setup.save`, logs `settings boot_dir OLD →
NEW`, then synthesizes. A directory without `boot_loader.bin`/`manifest.json`
is unverifiable and refused; a blank setting is never stale. There is no
separate CLI; `n2l_quartus.py --stage --boot DIR` keeps failing closed on a
stale directory.

A successful, unmodified Synthesize run directory is **bindable**: the root of
a `console-synth-v1` loader profile that
[`n2l_console_binding.py`](../n2l-linux/SPEC.md#loader-binding-forms) derives
from `result.json`, the staged snapshot, boot ROM and fitter/timing
summaries, so the SOF chip, "design running" and the loader profile name the
same `sof_sha256`; `/load` and `/go` take that profile, its SHA-256 and the run
directory as `BINDING_ROOT`. The verifier proves byte identity with the
approved profile and internal consistency, not origin. Programming is no
loader admission, and the profile confers no live identity: the loader's
P/readback path is the only proof of what runs.

**Program FPGA** is offered only while the UART is disconnected (programming
resets the CPU), with a detected cable and known SOF; one confirmation names
the SOF, its SHA-256 prefix, cable and estimate; it runs exactly one
`quartus_pgm -c CABLE -m jtag -o "p;<SOF path>@1"` (120 s cap) and needs exit
0 and the programmer's own success line. Before the confirmation and again
before `quartus_pgm`, the last IDCODE must be the selected board's FPGA and the
SOF that board's bitstream; immediately before `quartus_pgm` it reruns
`jtagconfig` and requires the same single cable, its one device at the
programmed position and the confirmed IDCODE (a swapped board, replugged cable
or added board refuses). The result records board and IDCODE.

**Board**: setting `board` (Settings → Advanced), `auto` by default, taken
from the last successful detection's IDCODE, which must be `020F70DD`
(EP4CE115, `de2_115`); nand2linux supports only the DE2-115
([owner decision](../../project/architecture.md#nand2linux-board)), so any
other IDCODE (a DE10-Lite MAX 10 included) leaves it unresolved; `de2_115`
fixes it; a `de10_lite` setting or `N2L_BOARD` value is refused. `N2L_BOARD`
overrides the setting per process. Unresolved, the SOF chip says so and
Synthesize and Program refuse, naming the fix.

Runners kill their whole WSL process group on cancel or deadline and never
retry; a Windows tool started through interop may outlive that kill, which the
log records and the next action reports. On a native Linux host they run
`jtagconfig`, `quartus_sh`, `quartus_pgm` with Linux paths; `.exe` names and
Windows paths apply only when the configured directory holds Windows tools.
Settings → Advanced holds the Quartus bin directory (blank: the machine
default `~/intelFPGA_lite/25.1/quartus/bin` when present, else the WSL
install, checked only when an action runs), the WSL distribution for
`\\wsl.localhost` paths and the boot ROM directory (blank: build it).

### Run monitor

The Monitor chip sits between UART and Linux and explains *monitor = fast
SoC-level check before loading Linux; Linux = the real flow* (see the
[bring-up path rule](#bring-up-path-rule)). It shows `connect first`, `not
run` (connected, ROM listening), the last verdict with age (`9/9 PASS
<digest8>` or `<n> FAIL: <names> <digest8>` from `pipeline.json`), `…` in
flight, or in mode `monitor` the live verdict with "monitor idling; Linux needs
the boot ROM again (reset or reprogram)". **Run monitor** is offered only on a
connected, idle, healthy session in mode `unknown` or `loader`. It needs
`loader_profile`, `loader_profile_sha256` and `loader_binding` from Settings
(blank ones are named; `/monitor PROFILE SHA BINDING MONITOR_BIN BAUD
LOADER_READY` stays the typed form). It builds the monitor in the background
(`n2l_monitor_build.cached_build` under `<repo>/workdir/console/monitor/<source
key>`, one build per source closure), derives the monitor profile with
`profile_for` (written as `profile-<sha256 prefix>.json`, named by its digest),
issues the exact `/monitor` plan at the current baud and asks one confirmation
naming image size, build digest, estimate and plan digest, then `/confirm
DIGEST`; Cancel drops the plan. The verdict, `seconds`, digest, failed checks
and echo are recorded (FAIL never feeds the estimate); afterwards Sync is
disabled and Start screen and the bridge are unavailable. Pilot tests cover the
F12 dialog, gating in every mode, the unconfigured error, the exact `/monitor`
and `/confirm` lines, Cancel, the recorded result and the mode-`monitor`
strip.

### Bridge mode

[Hostbridge HAS](../../src/nand2linux/hostbridge/HAS.md). On a synced Linux
prompt the first Start screen sends one `/bridge-probe`: a `PING` without a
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

### Temporary Files mode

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

### Start screen

Start screen (VGA popup, Start mirror or F6; enabled on a connected, synced,
healthy, non-live prompt) builds the relay from checked-in sources with the
default SDK ([n2l_console_relay.py](../../../src/nand2linux/tools/n2l_console_relay.py):
generated wire headers, fixed qualified RV32 musl argv, `--strip-debug`,
`validate_elf`; cached in `<repo>/workdir/console/relay/<key>/` by source,
header, argv and SDK hash, reproducing the qualified relay bit for bit), runs
one checked presence command (`test -f GUEST && sha256sum GUEST`), then issues
`/workbench ELF SHA GUEST` with **one** confirmation showing the plan digest
before the exact `/confirm DIGEST`; or, without a matching guest relay, offers
`/upload-workbench` with its estimate (~25 min at 115200). An image with the
persistent console recipe ships the relay at that path ([relay from the
app](#relay-from-the-app)). The keyboard contract (`legacy` default or
`persistent-v1`) is in Settings → Advanced. Cancel launches nothing. Quit and
Disconnect are refused while live (Return or Ctrl-] first). The default SDK is
the qualified toolchain relocated to
`<repo>/workdir/sdk/riscv32-buildroot-linux-musl/`
([n2l_console_sdk.py](../../../src/nand2linux/tools/n2l_console_sdk.py)
`relocate`: copy, re-root, re-hash, `verify_sdk`), prefilled when no manifest
is saved. Status texts say what to do (`screen not mirrored — press Start
screen`, `No Linux session yet: Connect & sync, then press Start screen`).

**Help** (F1, `?`, Help button) opens the local key legend (`HELP_TEXT`, also
in `--plan`): global keys, command boxes, quitting (Ctrl-Q or Quit; Ctrl-C
never quits), VGA and keyboard-mode rules, HOST/Build/Files letters, modal
keys. Presentation only; Esc, Enter, Q, F1, `?` or Close dismiss it; one modal
at a time; while open no key reaches tabs, command box or child. In a focused
text box every key is text; Esc or Tab leaves it.

### Bridge tests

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

### Doctor

The Doctor popup offers **Run AI Doctor** (`app.doctor`, below) and **Run
Script Doctor** (`app.script-doctor`, `/doctor script`,
[Script Doctor](#script-doctor)). The [console-doctor skill](../../../.agents/skills/console-doctor/SKILL.md)
owns the crewmate procedure.

**Run AI Doctor** (popup, **Ctrl-D** since every F-key is taken, or `/doctor`;
[n2l_console_doctor.py](../../../src/nand2linux/tools/n2l_console_doctor.py))
is always enabled, even disconnected, faulted, quarantined or live, because it
reads state and files only. One press, each step reported in the transcript:

1. **Bundle.** `bundle(controller, workbench, settings, repo_root)` and
   `write_bundle` write `<checkout>/workdir/console/doctor/<stamp>/bundle.json`
   (stamp UTC `YYYYMMDD-HHMMSS`, `-N` suffix within one second, never
   overwritten) and `SUMMARY.md` (one line per chip `✔/✘/? key — detail
   [source, age]`, the fault, guard/native/Quartus records, settings, evidence
   paths, transcript tail). Any key containing `token`, `identity`, `password`
   or `secret` becomes `<redacted>` at every depth; evidence files are named by
   path, never copied.
2. **Launch.** `workspace_id()` takes the `herdr workspace list` workspace
   labelled `nand2anything` (the focused one when several);
   `launch_plan`/`launch` run the
   [herdr-orchestration](../../../.agents/skills/herdr-orchestration/SKILL.md)
   lines: `herdr pane list --workspace WS`, `herdr tab create --workspace WS
   --cwd <checkout> --label doctor-<stamp>`, `herdr pane list` again (the new
   pane is the one with the created tab's `tab_id`, else the one new pane whose
   `cwd` is the checkout), `herdr pane process-info --pane <pane>` every 0.5 s
   for at most 20 s (`PANE_READY_SECONDS`) until the foreground is only a shell
   (`bash`, `zsh`, `sh`, `dash`, `fish`), then `herdr agent start
   doctor-<stamp> --kind codex --pane <pane> --timeout 30000 -- --yolo` (or,
   with Settings → Advanced **Doctor crewmate harness** `claude`, `--kind claude
   … -- --model claude-opus-5-5 --permission-mode auto`), retried after
   `agent_pane_busy` until the same deadline, and `herdr agent prompt
   doctor-<stamp> '<prompt>'`. `doctor-<stamp>` (`agent_name`) obeys herdr's
   rule (lowercase letter first, then lowercase letters, digits, `-`, `_`,
   1–32 characters), hence no `T`/`Z` in the stamp.
3. **Report.** `Doctor: bundle <path> (summary <path>)` and `Doctor: tab <id>
   pane <id> agent doctor-<stamp> (<harness>)`. A failed step (no `herdr`, no
   workspace, no shell within the bound, nonzero exit) gives one `ERROR Doctor:
   crewmate not launched (<reason>); run manually: herdr tab create … && herdr
   agent start … && herdr agent prompt …` line; the bundle stays. A created tab
   is closed first (`herdr tab close <tab>`) and the reason ends `tab w4:t2B
   (label doctor-…) closed`; only if that close fails does it name the tab,
   pane and label (`… already exist — reuse or close them`) with the manual
   command starting at `herdr agent start` on that pane.

The prompt names the bundle, the console-doctor skill, the goal (a stable
console with Linux running and the VGA mirror live) and `AUTHORITY_RULE`
verbatim: software repairs (connect, sync, Ctrl-C + listen + sync after PING
noise, relay or boot-dir rebuild, guard archive with a release note when the
evidence proves the guest is at its prompt, settings fixes) run on the
Doctor's authority; every **board action** (STOP handback to a quarantined
relay, program SOF, load/go Linux, monitor run, warm reset, disconnecting a
live relay) is offered only as a numbered multiple-choice question in the
Doctor's pane with one `(recommended)` option, waits for the owner's digit, is
restated, then runs; never a default. The AI Doctor has no TUI dialog; it is a
crewmate spawned for the owner that never widens its job.

| Bundle key (`schema` 1, JSON-plain) | Content |
| --- | --- |
| `schema`, `timestamp` | `1`; UTC `YYYY-MM-DDTHH:MM:SSZ`. |
| `repo` | `root`, `head`, `branch`, `worktree` (`unknown` without git), `dirty` (bool or `null`). |
| `chips[]` | `key`, `state`, `label`, `detail`, `source`, `age`, `action`. |
| `status` | `connection`, `mode`, `health`, `fault`, `port`, `baud`, `busy`, `live_blocked`, `passive_only`, `console_input`, `live_owner`. |
| `bridge` | `present` (`null` = not probed), `prompt_noise`, `info` (version, mode; token redacted). |
| `screen` | `sample_state`, `sample_time`, `frame_updates`. |
| `evidence` | `output`, `session_output`, `rx`, `tx`, `events` (derived from `session_output` with no session). |
| `records` | `directory` (main repository `workdir/n2l-console-owners`), `guest_guard`, `native_owner`: `path`, `exists`, redacted `content` or `error`. |
| `settings` | `port`, `transport`, `windows_python`, `host_directory`, `sdk_manifest`, `prompt`, `helper`, `console_input`, `quartus_bin`, `wsl_distro`, `boot_dir`, `loader_profile`, `loader_profile_sha256`, `loader_binding`, `doctor_harness` (token-like keys redacted). |
| `workbench` | `manifest`, `remote`, `child_state`, `message`. |
| `quartus` | `sof` (cached scan: path, name, mtime, sha256, `stale`, detail), `last` (`fpga`, `sof`, `programmed`), `runs` (newest three `workdir/console/quartus/*/result.json`). |
| `history[]` | Last 20 pipeline entries, newest first. |
| `transcript[]`, `output_tail[]` | Last 60 controller log and command-output lines. |

`doctor_harness` (`codex` default, `claude`) is saved in
`workdir/launchers/n2l_tui.json`. Tests
([test_n2l_console_doctor.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor.py),
the app suite, [test_n2l_console_setup.py](../../../src/nand2linux/tools/tests/test_n2l_console_setup.py),
the launcher suite): bundle content and redaction, summary, prompt, exact argv
of both harnesses, `launch` with a recording fake `run` and fake clock (pane by
tab id or cwd; busy once then a shell; never a shell or stays busy, ending with
the tab closed and one line; failed close naming tab and pane; first failing
step stops), the button/Ctrl-D/`/doctor` paths, the settings key. No test
spawns a process or writes repository settings.

### Script Doctor

**Run Script Doctor** and `/doctor script`
([n2l_console_script_doctor.py](../../../src/nand2linux/tools/n2l_console_script_doctor.py))
run a deterministic in-TUI doctor with no AI; they need TUI control. A
checklist dialog shows each stage `pending`, `running`, `pass`, `fixed`,
`skipped` or `failed` with its observation; Close hides it (the run
continues); **Stop run** ends it; each finished stage is one `Script Doctor:
…` transcript line. Checks read only the app's live objects; each failure names
one repair.

| # | Stage | Pass when | Repair |
| --- | --- | --- | --- |
| 1 | Serial ownership | No guest guard record, no unresolved native owner record, no in-memory guest block | Read-only probe with `bin/n2l_doctor`'s `gather` + `classify`; a native record whose release that classifier plans, with PID proven gone and device free, is moved (software). Otherwise fails naming the CLI path: quarantine (owner-only), `close-unknown` or the block (`bin/n2l_doctor recover`, TUI restart), a live session with the block (Run AI Doctor). |
| 2 | FPGA (USB-Blaster) | Last detection succeeded, or Linux answered | Detect (probe, `pipeline.detect`). |
| 3 | SOF fresh | Newest SOF exists, not stale, boot ROM directory not stale | Re-synthesize (board, `pipeline.synth`; a stale boot directory is rebuilt first). |
| 4 | Programmed | Linux answered, or the last programming succeeded after the SOF mtime, or this run programmed (a re-synth in this run needs a new Program) | Disconnect a non-live UART (software), Program SOF (board, `pipeline.program`); a live mirror fails the stage. |
| 5 | UART connected | Connected, not passive, no PING noise | Connect & sync (`pipeline.connect`); right after a Program in this run Connect without sync (`console.connect`); passive: Disconnect + Connect & sync; noise: Ctrl-C, Listen 0.5 s, Sync. No port or `close-unknown` fails. |
| 6 | Linux booted | Mode `linux`, `live`, `bridge` or `files`, health ok | `unknown`/`boot-pending`: Sync. Shell-exchange fault: Disconnect + Connect & sync. Loader fault or mode (`cli.fault_kind` `not-linux`), or a Program in this run: load Linux (board, `console.command.dma-load` of the production payload; a faulted session reconnects first); without the payload the monitor (board) when it can run, else fail. Monitor mode and other faults fail. |
| 7 | Synced shell and bridge | Prompt synced, bridge presence known | Noise: Ctrl-C, Listen 0.5 s, Sync; not probed: Probe bridge. |
| 8 | VGA mirror | Mirror live | Start screen through the bridge (software), or the relay when the bitstream has no bridge (board: build and upload). |

The production payload is `fw_jump.bin`, `Image`, `nand2linux_2m.dtb` in the
main repository's `workdir/console/linux-payload/`, checked against
[console_dma.json](../../../src/nand2linux/cfg/console_dma.json) as `bin/n2l_doctor
recover --payload-dir` does.

| Rule | Contract |
| --- | --- |
| Authority | Probes and software repairs run at once. Board actions (re-synthesize, program, load Linux, monitor, relay upload) are asked in a TUI dialog **Yes** / **Skip** / **Stop** (Esc is Stop); only Yes runs the existing action as a tracked job, and that Yes confirms the job's own confirmation (Program dialog, `/dma-load` digest); a software step that asks for confirmation fails. Skip records `skipped` and continues, except at Linux booted. Answer buttons and Stop run have no attached action: a CLI can start the run but never approve board actions. No STOP handbacks, warm resets, TUI restarts or guard releases: those stages fail naming the CLI or AI path. |
| Run | A repair is never repeated within a stage (a repeated repair or a job not `succeeded` fails it); the first failed stage ends the run, later ones stay `pending`; a busy console is waited for ≤ 60 s per stage; repairs reuse control actions and the job tracker, and Stop run cancels through `app.cancel-job`. |
| Ownership probe | Worker thread, from a snapshot of this TUI; the Windows device probe runs only when this TUI is the only console, has no session, is idle and disconnected (`gather(..., quiet_instance=…)`); the move is `retire_native_record`, rechecking SHA-256 and that no other console started, to `workdir/console/doctor/<stamp>/retired-native-owner/` beside `RESOLUTION.json`; never deleted. |
| Result | A background job writes `script.json` (schema 1, `kind` `script-doctor`: `outcome` `healthy`/`failed`/`stopped`/`incomplete` with the stage, `outcome_text`, `repo`, every stage's `key`, `title`, `result`, `observed`, `steps` (action, authority, label, args, observation, answer, outcome, detail), final `status`, `chips`, `settings`, redacted) and `SUMMARY.md` (pointing at Run AI Doctor when unhealthy) to a new `<checkout>/workdir/console/doctor/<stamp>/`; the transcript names outcome and paths. |

Tests ([test_n2l_console_doctor.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor.py),
the app suite) with fake states: all healthy (no question); stale SOF (Yes
synthesizes, Skip records); not programmed (Program and load questions);
faulted with a proven-stale native record released then Connect, nothing moved
without proof; a guard record; Linux not booted (load question, Skip ends,
monitor fallback); Stop with later stages pending; busy bound, no repeated
repair, failed job, cancel on Stop; no board action without Yes; bundle
redaction. The app test presses the button and types `/doctor script` against
patched Quartus and serial fakes: Skip and Stop run nothing, Yes runs
Synthesize and Program once each, the run stops at a failed Connect, both
bundles are written.

### Doctor CLI

`bin/n2l_doctor` ([n2l_console_doctor_cli.py](../../../src/nand2linux/tools/n2l_console_doctor_cli.py))
works when the app is faulted, has quit or left a native owner record. It
reads the main repository's `workdir/` (`--repo-root` overrides) and launcher
settings (`port`, `windows_python`, `doctor_harness`). Every subcommand holds
its attachment in memory (`MemoryClient`: the `n2l_console_cli.Client`
protocol without a session file); the TUI's audit still records its reads.

```sh
bin/n2l_doctor diagnose [--json] [--save]
bin/n2l_doctor recover [--yes] [--restart-tui] [--board --payload-dir DIR] [--json]
bin/n2l_doctor agent [codex|claude] [--dry-run] [--json]
# global: --instance ID  --port COMn  --windows-python PY  --repo-root DIR
```

**`diagnose`** is read-only, exits 1 on any fault finding, and writes only with
`--save` (`diagnose.json`, `SUMMARY.txt` under
`workdir/console/doctor/<stamp>/`). It inspects:

| Source | Rule |
| --- | --- |
| Console instances | [Discovery](#discovery-and-attachment); with one instance or `--instance` it reads `state` (connection, mode, health, fault, busy, jobs, Program chip). |
| Native owner records `workdir/n2l-console-owners/COMn.json` | **Held** when `open` while a console runs; anything else is **native ownership unknown** (including `open` with none running). A release is planned only when the TUI agrees ownership is unresolved: none running, or `close-unknown`, or `disconnected`/`closed` and idle with no job. Otherwise **transient** (an ordinary connect writes `starting; ownership unknown` without a PID for about 5 s): info, no plan, also when nothing could be attached. A record without `native_pid_start_token` is never planned for release (`native-manual`, owner only). |
| Guest guards `guest-*.json` | **Quarantine**. |
| Windows check (native `python.exe`) | Reads the FTDIBUS `LatencyTimer` and port serial from the registry. For an unknown record the recorded PID is **gone** only on positive evidence: `OpenProcess` fails with `ERROR_INVALID_PARAMETER` (87); or `GetExitCodeProcess` succeeds with a code other than `STILL_ACTIVE` (259); or `GetProcessTimes` succeeds with another creation time (reuse); both return values checked. Access denied, failed reads, missing start time or a running matching process leave it unproven. Only with no console running and the PID gone, a D2XX `FT_OpenEx` then `FT_Close` (no UART bytes, the driver's `ftd2xx.dll`, a read-only diagnostic) proves the device free. |
| In-memory guest block (`Controller.live_blocked`) | Set by a failed bridge, live, workbench or Files operation that faults the session; writes no guard file; Connect answers `Guest state unresolved; read-only observation only`, Disconnect `Native close only; guest quarantine remains`; only a new TUI clears it. Evidence without control: transcript messages in every `view.transcript-page` (`guest state unresolved, no reconnect/sync`, `live state unresolved: no reconnect/sync`, the two refusals); VGA sample state `guest quarantine possible`; with control already owned, a refused `console.connect` while disconnected and idle (non-owners see only `not_owner`); a VGA frame fault alone. |
| Last `fault` event | Newest `events.jsonl` under `workdir/console/*/` and `workdir/console-control/*/`, cleared by a later `mode linux`; history only with a TUI attached. |

Each finding has status `ok`/`info`/`fault`, the observation and one plan with
its authority; `--json` prints `{schema: 1, findings, recommended, facts}`,
redacted (owner tokens never printed).

| Finding | Plan | Authority |
| --- | --- | --- |
| In-memory block without a guard file, including VGA `frame decode failed: payload CRC mismatch` | TUI restart (`app.quit`, new TUI), then Connect + Sync | software |
| Bridge VGA readout faults (kind `vga-readout`, still faults after drops): `frame auxiliary response missing`, `frame auxiliary sequence/deadline mismatch`, `frame cancellation unproven`, `frame terminated: X`, `identity/address/order mismatch`, `rejected cancellation without complete matching DONE`, `bridge readout resync failed`, `… consecutive frames; link unusable`, any other `… no frame published`; the hunt bound as `frame decode failed` | TUI restart then Connect + Sync (start a console first if none runs) | software |
| The block while a `live`, `bridge` or `files` session is connected | `bin/n2l_doctor agent` (ends only with graceful STOP) | board (offered by the Doctor) |
| Shell-exchange fault texts: `status/prompt mismatch`, `deadline waiting for`, `echo mismatch`, `unconsumed bytes`, `sync body not empty`, `shell echo …`, `reply completed after deadline` | Ctrl-C where admitted, Disconnect, Connect, Listen 0.5 s, Sync | software |
| Program chip running | Wait; or Ctrl-C, Return (bridge), Sync | software |
| Disconnected, no fault / prompt not verified | Connect + Sync / Sync | software |
| Native ownership unknown with a PID token, TUI agreeing | Verified release | software with proof; quitting the TUI needs typed `yes` or `--restart-tui` |
| Native ownership unknown without a PID token | `native-manual` | owner only |
| Unknown record, TUI not agreeing | None; diagnose again when idle | — |
| Loader, DMA or monitor faults (`post-DMA …`, `post-G strict Linux synchronization failed`, `Linux sync forbidden`, `loader`, `boot DMA …`, DMA deadline/short-write/read/guard, `reset/reidentify`, `monitor halted`, `monitor report …`), `loader`/`monitor` mode | `pipeline.program`, Connect, `console.command.dma-load` of the production profile, Sync | **board** |
| Guest guard on disk | The skill's owner-only procedure, printed | owner only |
| No console running | Start `bin/n2l_app`, rerun | software |
| Other fault text (a bare `failed` or `status` is not enough) | `bin/n2l_doctor agent` | software |
| LatencyTimer ≠ 1 ms | Optional owner setting (Device Manager, admin) | owner only |

**`recover`** runs the recommended plan of the first blocking finding (order:
quarantine, native ownership, TUI state, running program, last event), only
through the attached TUI CLI (`take-control`, finite actions, `confirm`,
`job`, `app.release-control`); it never opens a COM port.

| Rule | Contract |
| --- | --- |
| Prompts | Every step and returned TUI token is asked first; a decline stops (a token is rejected with `app.reject-confirmation`). Software `[y/N]`, skipped by `--yes`; TUI level (quitting the owner's TUI, typing the relaunch line into its pane) needs typed `yes` or `--restart-tui`, never `--yes`; board needs typed `yes` always. Without a terminal an unskipped prompt is refused. |
| Board steps | Only with `--board`; `--payload-dir` must hold `fw_jump.bin`, `Image`, `nand2linux_2m.dtb` matching size and SHA-256 in `console_dma.json`, checked first. |
| Jobs | Bounded waits; anything but `succeeded` stops with no retry; a job active at timeout is reported, not repeated; control released at the end. |
| Ctrl-C | Only where admitted: `input.enter`, `input.send 03`, `input.leave` in a live mirror's keyboard mode, or `/key 03` on a verified healthy shell; otherwise skipped with the reason. |
| Verified release | Refused for a PID-less record before anything is quit. A running console is quit (`app.quit`) only when a fresh `state` shows it idle with connection `close-unknown`, `disconnected` or `closed`, and discovery must show no instance within 10 s. Facts are regathered; the record is released only when the PID is gone, the device free, its SHA-256 unchanged and discovery just before the move still empty. It is renamed to `workdir/console/doctor/<stamp>/retired-native-owner/COMn.json` beside `RESOLUTION.json` (`moved_at`, `from`, `sha256`, `reason`, `verification`, `authority`; no token), never deleted. |
| TUI restart | Refused with a guard on disk, a connected live session, or a busy or job-running console. The TUI's pane is the one whose foreground process is the instance PID (`herdr pane list`, `herdr pane process-info`); argv and cwd from there or `/proc/<pid>/`. The relaunch line is `cd CWD && ARGV` keeping every flag except `--output`, which becomes `<old>-restart-<stamp>`. After `app.quit` the instance must vanish within 10 s; the line is typed with `herdr pane run` only after a second TUI-level confirmation and only at a shell foreground; it waits ≤ 60 s for a new instance, else prints the line (and `bin/n2l_tui` as the alternative). Connect + Sync is left to the next `recover`. |
| Quarantine | Guard records are only read, never moved or edited; a quarantine finding stops `recover` before any step. |

**`agent`** writes a schema-1 bundle from files and the attached `state`
(chips, status, records, newest-session evidence, `source: bin/n2l_doctor
agent`, the diagnose report under `doctor_cli`; screen, bridge, history and
transcript empty) and starts the crewmate with the same
`workspace_id`/`launch_plan`/`launch` (harness `codex` or `claude`, default the
setting; the prompt says where the bundle came from). `--dry-run` prints the
plan; a failed launch prints the manual command.

Tests ([test_n2l_console_doctor_cli.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor_cli.py))
fake discovery, the attached CLI, the Windows check and git: every
classification (including non-fault `failed`/`status` texts), PID-gone and
reuse evidence, the embedded Windows script under fake
`kernel32`/`ftd2xx`/`winreg` (87 against access denied, failed reads, reuse, no
device probe before PID proof), the device probe only without a console,
prompt levels (`--yes` without a terminal never quits or types; `--restart-tui`;
typed `yes`), `--board` gating, release refused for PID-less records and busy,
job-running or connected consoles, write-free `diagnose` and `--save`, the
in-memory client, payload checks, no retry, token rejection, the Ctrl-C path,
the verified release (moved never deleted, quarantine byte- and mtime-
identical), every refusal, `--json` redaction, the agent bundle and plan; for
the block each evidence source (a marker on the second transcript page,
owner-only capabilities), a guard on disk winning, the live refusal, relaunch
with a fresh `--output`, the printed command without a pane, no typing at a
non-shell pane, declined quit or relaunch, a TUI that does not exit.

## Files workspace

The two-pane Files workspace, its planning, collision, backend, progress and
receipt contract and its tests are owned by [FILES](FILES.md).

## Workbench components

### Local preview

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

### Tab actions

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

### File and child service models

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

### Host mailbox: `/host`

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

### C guardian and worker

[workbench/service.c](../../../src/nand2linux/sw/workbench/service.c) and its
[README](../../../src/nand2linux/sw/workbench/README.md) (API, records,
dependencies, fixture command) implement fresh-session child reservation,
literal execve, CLOEXEC exec-error reporting, one filesystem worker, bounded
nonblocking IPC and separate cleanup state in Linux/POSIX C (qualified RV32
musl/syscall support required).

| Part | Contract |
| --- | --- |
| Guardian | Closes inherited device descriptors in both children; keeps a child-leader identity until cleanup; subreaper/WNOHANG observation; stub lease/input/video callbacks run before bounded polling. Two anonymous pipes (the target has no CONFIG_NET, so no AF_UNIX); fixed records keep partial offsets with one credit; one write/read per tick. Partial EOF or broken pipe makes pending work UNKNOWN. Worker acceptance samples CLOCK_MONOTONIC after read; at or past the deadline is UNKNOWN (caller snapshots cannot authorize late completion). Targeted and catch-all reaping clear worker identity, credit and IPC ownership. Whole-component cleanup is an explicit terminal operation stopping worker and child group, never Run-exit acknowledgement. Child status, launch errno, UNKNOWN and cleanup INCOMPLETE are distinct fields. The NEW-session boundary keeps the original shell waiting for the guardian; guardian death may return framed bytes to it (UNKNOWN, not permission to STOP, reconnect or probe). No exec replacement or getty change. |
| [File worker](../../../src/nand2linux/sw/workbench/worker_files.c) | Browse/stat/read and upload/seal/mode/no-replace publish behind two pipes: one job, 128-byte credit, 256 KiB upload/range, 4095-byte path plus NUL, 8192-byte descriptor storage, immutable 30 s assembly and ≤ 5 s operation deadlines; only the [hash capability](#selective-hash-operation-deadline-capability) grants hash operations 55 s guest / 60 s receipt. Names stay bytes (UI escapes). Mode 0600/0700 is an explicit prepublish operation, never a Run. Conflicts permit a new basename or cancel only. Temporary cleanup verifies fd/device/inode/path/size/SHA (not atomic against root races); replaced or uncertain paths are kept and reported UNKNOWN; published-name uncertainty never authorizes deletion. Events carry outcome, errno/phase and independent cleanup state; consumption releases credit, never retransmission. Worker loss between acknowledged steps emits matching UNKNOWN/cleanup-INCOMPLETE; the first unconsumed UNKNOWN survives reaping; DONE/CANCELLED stay final; reaping does not remove orphan temporaries. |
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

### Files UI and remote mailbox composition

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

### Shared-window probe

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

## Shared TUI and attached CLI control

The Textual application hosts the controller and a local endpoint in its own
process. The TUI and the attached CLI are peers above one action dispatcher,
one authoritative application state and the existing device Session; an
attached client never opens a serial port or replaces the device contracts
above. Closing the application ends its endpoint. No background daemon,
network listener, second hardware owner, arbitrary Python evaluation or host
command endpoint; local OS permissions identify the user (not a sandbox
against another process of that user). Existing standalone device CLI
commands remain compatible and distinct from attachment.

### Agent CLI

Agents drive a running TUI through the attached CLI from the repository root;
the TUI keeps sole ownership of UART/FPGA. With no TUI running, use the
one-shot [headless commands](#headless-board-actions).

```bash
mkdir -p workdir/console-cli
n2l_client_dir=$(mktemp -d workdir/console-cli/client-XXXXXX)
n2lc() {
  python3 -m src.nand2linux.tools.n2l_console_cli \
    --session-file "$n2l_client_dir/session.json" "$@"
}
n2lc discover
n2lc --instance INSTANCE_FROM_DISCOVER attach
n2lc state
n2lc capabilities
# Individual examples; inspect each reply before the next:
n2lc take-control
n2lc action build.select-program '{"id":"snake"}'
n2lc action build.build
n2lc job JOB_FROM_REPLY --wait --timeout 30
n2lc action build.inspect
n2lc action build.copy-to-fpga
n2lc confirm TOKEN_FROM_REVIEWED_PREVIEW
n2lc action view.vga
n2lc action view.transcript-page '{"kind":"messages","offset":0,"limit":32}'
n2lc events --after 0
n2lc action app.cancel-job '{"job":"JOB_FROM_REPLY"}'
n2lc action app.reject-confirmation '{"token":"TOKEN_FROM_REPLY"}'
n2lc action app.release-control
```

| Rule | |
| --- | --- |
| Attachment | Attach once and reuse the session file (it holds credentials: never print or commit it); one file per independent client; serialize commands sharing a file; after a TUI restart discover and attach again. Never open another device CLI or COM/UART beside the TUI. |
| Courtesy | Inspection needs no takeover. If the human is playing or testing, leave their control, keyboard and view alone; navigation is read-only to the device but changes their screen. Take control only for the authorized task; on stale ownership inspect, never automatically take control back. |
| Results | Check top-level `ok` and the exit status. An accepted action is not completion: `result` holds `value`, `job`, `confirmations`; `state` data is under `result`. Only `succeeded` plus the operation's receipt proves the result; Run's "command sent" does **not** prove the program ran or exited. |
| Waiting | `job --wait` timing out leaves the operation running: read `state`, `jobs` and confirmations; never repeat the mutation. |
| Confirmations | Inspect each preview's exact effect, paths, hash and arguments before confirming; a job may ask again mid-workflow. Takeover invalidates old confirmations and disables keyboard mode. |
| Refusals | `capabilities` gives finite names, fields, availability and refusal reasons; never guess a lower-level command to bypass one. Zero-write bridge refusals are ordinary failed jobs; claim/write/reply/release uncertainty faults and blocks; never clear quarantine or replay to make progress. |
| Keyboard | Select the VGA tab, `input.enter`, `input.send {"hex":"71"}` (**q**; only to a known running game), `input.leave`; input is queued, so inspect fresh VGA. `app.release-control` also disables keyboard mode (the human re-enables with a mirror click or **K**). |
| Views | `view.vga` rows carry freshness and provenance (stale rows prove nothing); transcript pages use `kind` `lines`/`messages`, `limit` 1–64 and `next`; events are the action audit; `view.preview-close` closes previews, `view.close` the top popup. Follow may move the view on takeover; use Herdr to check the rendered TUI, never as a second controller. |
| Build | Copy, Run and `build.build-copy-run` follow plan → confirm → job; the job pauses VGA, checks the shell where needed, acts and restores prior mirroring (stopped stays stopped); manual Return, Sync, Finish Files and Start screen are unnecessary; collisions stay separate decisions; read `result.phases` for a composite stop. A published Copy or sent Run stays valid if restoration later fails: inspect, never repeat. |
| Unknown foreground | A verified mailbox Files close proves bridge presence even if VGA never started; a same-session Run receipt may allow an explicit `console.screen` or `console.command.bridge` to observe the program (check capabilities). `console.return` then reports `bridge_released: true`, `shell_mode: unknown`, `program_exit: not observed` and sends no probe: establish exit by deliberate input and output before `console.sync`. |
| Shell | `n2lc shell` offers the same commands interactively; its `exit` ends only the CLI; `action app.quit` closes the TUI. |
| Timing | Benchmark through the sole TUI with its explicit baud and Windows settings using the [bridge timing events](#bridge-mode); join `input-enqueued` offset ranges with `bridge-input-ack` and its `batch_complete`; report dropped or unsupported input separately. |

### Discovery and attachment

Entry point `python3 -m src.nand2linux.tools.n2l_console_cli`: `discover`,
`attach`, `state`, `capabilities`, `take-control`, `action NAME JSON`,
`confirm TOKEN`, `jobs`, `job ID [--wait]`, `events`, `shell`;
`--instance` disambiguates; `--session-file` keeps private attachment state
for one-shot calls (default runtime `client.json`, mode 0600). Discovery
probes each endpoint with a 2 s deadline (a timeout returns `timeout`, never
treated as absent) and selects automatically only for exactly one live
instance; otherwise it lists checkout, terminal when known, process identity,
start time and mode (`ambiguous_instance`; zero matches `not_found`). The run
identifier is internal. Attachment is bound to that process lifetime and never
retargets a restarted or other instance. Closing a CLI shell neither quits the
TUI nor cancels jobs; TUI exit follows its safe shutdown (refusing unresolved
live owners). JSON output is the automation contract; `job --wait` polls
without blocking the application.

**Endpoint.** Runtime directory `N2L_CONSOLE_RUNTIME`, else
`$XDG_RUNTIME_DIR/n2l-console`, else `/tmp/n2l-console-UID`, verified private
and owned (unsafe ownership, symlinks or permissive paths rejected). Socket
`<runtime>/<32-hex instance>.sock`; AF_UNIX limits the path to 107 bytes, so the
runtime path is ≤ 69 bytes or `unsafe_path` before anything is bound. Discovery
validates run/process identity with a handshake (no unvalidated socket path is
trusted). Run logs go to `workdir/console-control/instances/UUID/`. Shutdown
unregisters only the current endpoint, keeps logs and follows the device close
contract; stale cleanup never kills a process, closes another instance or
removes serial guards. A stalled client cannot occupy the UI loop.

### Control ownership

The application starts in **TUI mode**; restart creates a new run identity in
TUI mode and invalidates all attachments, generations and tokens (native and
guest quarantine records persist independently). Both interfaces inspect and
navigate freely; board, connection, file, build, settings and lifetime actions
need current control. The Control popup's Take control and the CLI
`take-control` are the same operation; either side takes control without the
previous owner's approval; CLI ownership belongs to one attachment, with no
lease, expiry or heartbeat; the popup shows controller label and last
activity. Each takeover advances the ownership generation: old attachments
can inspect but not mutate until they take control again (ordinary commands
never reacquire it); unexecuted confirmations awaiting the old owner are
cancelled (`control_changed`) and old callbacks invalidated. Release to TUI is
explicit and recorded. Active operations belong to the application:
takeover never interrupts, replays or restarts them; admitted continuations
keep their original context; a continuation needing a new confirmation routes
its preview to the current controller. No implicit device command queue; a
cancelled job is not stopped until its worker acknowledges.

### State and concurrency

State is application data (connection, mode, health, capabilities, pipeline
and provenance, jobs, confirmations, selections and receipts, display
freshness, control, presentation), not a widget tree. Requests run on the
event-loop thread; socket I/O never touches widgets or the transport; workers
report back to the controller. Return and Finish stay active until the matching
handback receipt; bridge Return syncs only if idle-shell provenance survived
without keyboard input; Files requires the user to reach the prompt (no
automatic interrupt). Async events keep the admitting caller across takeover.
Snapshots publish atomically; each change advances a revision. Optional
`expected_revision` rejects stale writes; generation and confirmation checks
are always mandatory; frequent VGA refreshes do not cause control conflicts
(resource-specific preconditions).

### Protocol v1

One newline-terminated UTF-8 JSON object per request and response, ≤ 64 KiB
each. Malformed, unknown or oversized requests are rejected without dispatch;
argument validation precedes side effects; unknown fields are rejected;
integers exclude booleans. Request: `v: 1`, positive integer `id`, `op`; after
attachment `instance` and `session`; mutations add the observed integer
`generation` (except `take-control`); optional nonnegative
`expected_revision`. Reply: `v`, `id`, `ok`, `instance`, `revision`, `result`
or `error`.

| Operation | Required | Optional | Result |
| --- | --- | --- | --- |
| `discover` | — | — | Identity `{instance, checkout, pid, started_at, mode}` (terminal optional; the client adds its verified endpoint path) |
| `attach` | `instance` | `label` | `instance`, `session`, `generation`, `next_id` |
| `state` | — | — | Snapshot |
| `capabilities` | — | — | Action name → `{description, mutating, arguments, available, reason}` (`arguments` maps fields to `{type, required}` plus allowed values; `reason` null or code and text) |
| `take-control` | `mode: "tui" or "cli"` | — | Control `{mode, generation, controller, last_activity, activity}` (`controller` a public label, never a credential; snapshot adds `is_owner`) |
| `action` | `name`, `args` | `expected_revision` | Invocation `{job, value, confirmations}` |
| `confirm` | `token` | `expected_revision` | Invocation |
| `jobs` | — | — | Retained jobs |
| `job` | `job` | — | Job, or `not_found` |
| `events` | `after` ≥ 0 | `limit` 1..128 | Page `{events, gap, oldest, next, revision}` |

| Object | Fields |
| --- | --- |
| Confirmation | `{token, action, description, generation, digest, preview}`; the opaque token goes only to the originating attachment; preview holds exact public input/effect metadata. |
| Job | `{id, action, source, controller, state, progress, started_at, ended_at, result, error}`; states `awaiting_confirmation`, `running`, `cancelling`, `succeeded`, `failed`, `cancelled`, `unresolved`; progress null or `{current, total, unit, message, state}` plus Copy fields. |
| Snapshot | `{instance, revision, event_cursor, control, status, busy, view, host, files, build, pipeline, jobs, confirmations, limits}`: `status` the connection/mode/health/fault/port/baud structure; `view` active tab, section/selection, keyboard, follow; host/files a first page with `total` and `next`; the last 16 jobs; pipeline chips with provenance; `build` as in [Build program actions](#build-program-actions); `limits` the bounds. Details via `view.vga`, `view.transcript`, `view.transcript-page`, `build.inspect`, `pipeline.inspect`. |
| Event | `{v, seq, instance, at, source, caller, kind, revision, request_id, job, action, outcome, data}`; `data` an allowlisted summary. |
| Error | `{code, message}` plus optional safe `details`, never arbitrary exception text with credentials or payloads. |

Error codes: `invalid_request`, `unsupported_version`, `too_large`,
`invalid_arguments`, `unknown_action`, `unknown_operation`, `stale_instance`,
`invalid_session`, `not_owner`, `stale_generation`, `stale_revision`, `busy`,
`unavailable`, `stale_confirmation`, `request_conflict`, `outcome_expired`,
`capacity`, `not_found`, `audit_unavailable`, `rejected`, `operation_failed`,
`unsafe_path`, `unsafe_endpoint`, `disconnected` (CLI transport failure),
`ambiguous_instance`, `timeout` (bounded client waits); job terminal errors add
`cancelled` and `unresolved`.

| Bound | Value |
| --- | --- |
| Attachments | 64; more get `capacity`, never evicting an owner. |
| Jobs | 128; admission refused if all are nonterminal, else the oldest terminal job is evicted (never running jobs, continuations or pending confirmations). |
| Request history | Per attachment a high-water mark and the last 128 payload digests/replies. IDs increase per attachment (separate session files or serialized allocation). An identical cached request returns its reply without redispatch; different contents `request_conflict`; an ID at or below the mark but uncached `outcome_expired` (executes nothing); a greater ID is admitted once and advances the mark, even if rejected. Lost outcomes are resolved by inspecting state, jobs and events. Attaching has no device effect. |
| Events | Ring of 1024; JSONL rotates at 1 MiB keeping four segments per instance; a cursor older than retained history returns `gap` with the oldest sequence and current revision (resynchronize from a snapshot). |
| Follow | Human-idle interval 5 s. |

These bounds are tested and exposed in state and capabilities.
`app.cancel-job {job}` and `app.reject-confirmation {token}` need control.

### Jobs and confirmations

Long operations return a job ID at once; a job completes only when the
operation does (not when work is queued, bytes written or a dialog shown);
status, waits and events never need control or block the TUI. A Files job's
progress and receipt belong to its own operation (download returns its
download receipt, upload its upload receipt; a later command never inherits
them); a missing expected receipt fails the job. If a Files Copy fails while
its review is pending, only that job's confirmations expire (the review closes,
the token goes stale, the audit records a system-source invalidation). A Copy
result describes the copied files; later relay handback metadata cannot replace
their size or digest, though handback errors affect the final state.
`build.copy-to-fpga` holds its job until publication is verified, and only its
one-file Inbox receipt enables `build.run`, whose result is the exact line,
digest and bytes **sent**, `check` (`receipt` or `full`) and program exit
unobserved; unknown or failed input has no receipt and is never replayed.

Actions that already need confirmation need it in both interfaces: an
immutable preview of exact inputs, resource/session identity, byte counts,
digests and consequences, with an opaque one-use token returned to the
requester; the log records the pending confirmation's safe summary, never the
token. The TUI shows the same preview and progress (no agent-only modal traps
the human). A changed owner, connection, payload or relevant state invalidates
it; confirming executes that exact preview once; cancelling sends nothing.
Ordinary reads never gain confirmation steps.

### Visible cooperation and event log

CLI activity appears promptly in the TUI (action, controller, status,
progress, result or rejection). Automatic following switches views only after
the human-idle interval; explicit Follow follows immediately; human navigation
suspends it; following never takes control or acts. A CLI view selection is
presentation only: explicit arguments are never replaced by the human's later
row selection.

Each TUI run appends its own JSONL event stream (schema version, UTC time,
monotonic order, sequence, run identity, source TUI/CLI/system, caller,
interaction/action, request/job correlation, outcome, state delta/revision). An
interaction record (button, shortcut, command) and its action record are one
execution. Attempts, acceptances, rejections (argument, ownership, busy),
failures, takeover, confirmation lifecycle, job progress and completion,
connection changes and faults are recorded; automatic updates use system source
with their origin. Fields are allowlisted: never credentials, tokens,
passwords, arbitrary command bodies, key/paste payloads or file contents (names,
sizes, digests and artifact references instead); raw UART evidence stays a
separate artifact. Frame updates are coalesced. Rotation keeps sequence
monotonic. Logging failures are visible; a failure that cannot record intent
blocks new mutations but never safe cancellation or an operation's outcome. A
slow client cannot stall the TUI or buffer without bound.

### Action registry

Every capability has a stable name, structured arguments and one handler shared
by buttons, shortcuts, command input and CLI, with availability rechecked at
execution (discovery is descriptive). Unsupported actions state the real
limitation and never fake success. The argument object contains exactly the
listed fields, all required (`{}` when none); strings are UTF-8, integers not
booleans. Every action returns the invocation envelope (reads in `value`, async
actions a job, confirmation actions a preview/token). `arguments` is the
remaining single-line argument string of the named slash or colon command,
whose grammar this page owns; it cannot select another command or contain
CR/LF/NUL; domain errors reject before side effects. `console.command.exec`
executes an authorized guest shell line, not a host shell. At admission the
backend captures exact inputs from current selections and settings; later
navigation, field edits or another client's selection cannot change a running
job or confirmation. **Control** needs current operational control;
**Inspect** is available to either side subject to state predicates; neither
bypasses resource conflicts.

Plain-handler actions (same handler and admission as their TUI entry point):

| Authority, arguments | Actions |
| --- | --- |
| Control, `{}` | `app.doctor`, `app.quit`, `app.release-control`, `build.cancel`, `build.select-source`, `console.connect`, `console.disconnect`, `console.recover`, `console.return`, `console.screen`, `console.stop`, `console.sync`, `files.cancel`, `files.copy`, `files.copy-to-fpga`, `files.copy-to-host`, `files.delete`, `files.delete-selected`, `files.download`, `files.finish`, `files.run`, `files.run-copy`, `files.start`, `files.upload`, `files.upload-data`, `host.compile`, `host.select-data`, `host.select-source`, `host.send`, `input.enter`, `input.interrupt`, `pipeline.connect`, `pipeline.detect`, `pipeline.disconnect`, `pipeline.monitor`, `pipeline.program`, `pipeline.recover`, `pipeline.return`, `pipeline.screen`, `pipeline.sync`, `pipeline.synth`, `pipeline.verify-sdk` |
| Inspect, `{}` | `build.browse`, `build.browse-state`, `build.browse-up`, `build.catalog`, `build.details`, `build.preview`, `files.open`, `files.preview`, `files.preview-source`, `files.refresh`, `files.up`, `host.open`, `host.preview`, `host.refresh`, `host.up`, `input.leave`, `pipeline.build`, `pipeline.files`, `pipeline.settings`, `settings.get`, `view.activity`, `view.close`, `view.help`, `view.preview-close`, `view.settings` |
| Inspect, arguments | `build.browse-enter {name}`, `build.browse-page {offset}`, `build.browse-path {path}`, `files.entries {offset, limit}`, `host.entries {offset, limit}`, `files.select-item {side: string, index: integer}`, `view.follow {mode}`, `view.preview {mode, delta}`, `view.preview-edge {where}`, `view.section {name}`, `view.stage {key}`, `view.tab {pane}` |
| Control, arguments | `files.copy-options {decisions: object}` |

Actions with specific behavior:

| Action | Arguments | Authority | Purpose |
| --- | --- | --- | --- |
| `app.cancel-job` | `{job}` | Control | Safe cancellation of an exact retained job; completes on domain acknowledgement. |
| `app.confirm` | `{token}` | Control | Confirm an exact current preview. |
| `app.reject-confirmation` | `{token}` | Control | Discard the owned preview unexecuted. |
| `app.script-doctor` | `{}` | Control | Start (or show) the Script Doctor; its board questions are TUI dialogs only. |
| `build.*` program actions | see [Build program actions](#build-program-actions) | | |
| `console.command.bridge`, `bridge-probe`, `cancel`, `connect`, `connect-passive`, `disconnect`, `readtext`, `sync` | `{}` | Control | Start the bridge; bounded presence probe; cancel the console worker; configured open; read-only open; safe disconnect; sample with the configured helper; verify the prompt. |
| `console.command.help`, `status` | `{}` | Inspect | Supported commands; status. |
| `console.command.console-input` | `{arguments}` | Control | `legacy` or `persistent-v1`, matching the deployed console contract. |
| `console.command.exec` | `{arguments}` | Control | One printable ASCII shell line ≤ 2048 characters. |
| `console.command.input` | `{arguments}` | Control | ASCII line plus newline; invalidates verified mode. |
| `console.command.key` | `{arguments}` | Control | Hex bytes. |
| `console.command.listen` | `{arguments}` | Control | SECONDS in (0,60]. |
| `console.command.refresh` | `{arguments}` | Control | COUNT 1..30. |
| `console.command.load`, `go` | `{arguments}` | Control | PROFILE SHA BINDING FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY; creates a plan. |
| `console.command.monitor` | `{arguments}` | Control | PROFILE SHA BINDING MONITOR_BIN BAUD LOADER_READY; creates a plan. |
| `console.command.live`, `upload-program`, `upload-workbench`, `workbench` | `{arguments}` | Control | ELF SHA GUEST: relay plan, upload-only plan, bounded workbench upload plan, new capability-matched Files session plan. |
| `console.command.run-program` | `{arguments}` | Control | ELF SHA GUEST [ARG ...]; execution plan. |
| `console.command.warm-reset` | `{arguments}` | Control | DEPLOYMENT_JSON APPROVED_SHA256 HELPER_ELF; confirmation preview. |
| `console.command.window-probe` | `{arguments}` | Control | OFFSET BYTES SEED ([shared-window probe](#shared-window-probe)). |
| `console.restart` | `{}` | Inspect | Presentation reset only; no connection, process, device or FPGA restart. |
| `files.command.cancel-child`, `cancel-file`, `cleanup-child`, `run` | `{}` | Control | Cancel an unlaunched reservation; cooperative file cancel; explicit child-family cleanup; exact reserved-child run confirmation. |
| `files.command.delete-guest` | `{arguments}` | Control | GUEST: exact reviewed regular-file delete. |
| `files.command.download` | `{arguments}` | Control | GUEST LOCAL [OFFSET LENGTH]: bounded verified no-replace download. |
| `files.command.inspect`, `list` | `{arguments}` | Control | GUEST without following links; [DIR] bounded listing. |
| `files.command.rename` | `{arguments}` | Control | New basename after a publication conflict. |
| `files.command.reserve` | `{arguments}` | Control | JSON `{argv: string[], cwd: string}`; reserve without execution. |
| `files.command.rm` | `{arguments}` | Control | `/host/NAME` with exact delete confirmation. |
| `files.command.upload`, `upload-data` | `{arguments}` | Control | PATH [0700] validated build artifact; PATH [0600] data snapshot; never executed. |
| `input.send` | `{hex}` | Control | 1..2048 hex-encoded bytes to the active live input queue; no implicit mode change. |
| `pipeline.inspect` | `{}` | Inspect | Chip states, actions, provenance, reasons. |
| `settings.save` | `{data: object, connect: boolean, passive: boolean}` | Control | Validate and save exact settings (existing schema); requires disconnected idle state; optional explicit connect. |
| `view.field` | `{name, value}` | Inspect | Edit a presentation field; actions capture the value at admission. |
| `view.select` | `{area, index}` | Inspect | Select a row for later actions; never changes admitted inputs. |
| `view.preview-state` | `{}` | Inspect | Null, or `{mode, top, lines}` (bounded). |
| `view.transcript` | `{}` | Inspect | First pages of the last 100 checked output lines and messages (separate from the audit). |
| `view.transcript-page` | `{kind, offset, limit}` | Inspect | A page within the current last-100 window (which may advance). |
| `view.vga` | `{}` | Inspect | `{rows, sample_state, provenance}`: the actual 30 rows. |

| Field | Values |
| --- | --- |
| `view.tab.pane` | `terminal`, `linux`, `vga`, `host`, `build`, `files` |
| `view.section.name` | `fs`, `host`, `drop`, `elf` |
| `view.stage.key` | `fpga`, `sof`, `programmed`, `monitor`, `linux`, `screen`, `sdk`, `uart` |
| `view.select` | `area` `host` or `files`; `index` a nonnegative in-range row of the current snapshot (stale rejects) |
| `view.field.name` | `fs-path`, `files-name`, `files-copydir` (changes the field only) |
| `view.preview` | `mode` `text` or `hex`; `delta` in `[-100000, 100000]`, clamped |
| `view.preview-edge.where` | `top`, `bottom` |
| `view.follow.mode` | `auto`, `on`, `off` |
| `view.transcript-page` | `kind` `lines` or `messages`; `offset` ≥ 0; `limit` 1..64 |
| `host.entries`, `files.entries` | `offset` ≥ 0, `limit` 1..64; result `{entries, offset, total, next}`, end when `next >= total`; summaries, never contents |

| UI entry point | Registry mapping |
| --- | --- |
| Connect/disconnect/recover/sync, screen/return buttons | `console.*` |
| Restart presentation | `console.restart` |
| Settings, help, Doctor, quit | `view.settings`, `view.help`, `app.doctor` (Run AI Doctor, Ctrl-D), `app.script-doctor`, `app.quit` |
| File, Host, Build toolbars | `files.*`, `host.*`, `build.*` |
| Inline Build browser (Browse, directory input, rows, Up, Previous/Next) | `build.browse`, `build.browse-path`, `build.browse-enter`, `build.select-file`, `build.browse-up`, `build.browse-page`; CLI `build.select-program` reveals the demo row |
| Slash command input | Exact `console.command.NAME`; `/doctor`, `/doctor script`, `/quit` map to application actions |
| Plain command input | `console.command.exec` |
| Colon command input | Exact `files.command.NAME` |
| `/confirm` digest input | Resolves the TUI-owned preview to `app.confirm`; never an old controller's token |
| Function keys | The same named action as the corresponding button |
| Pipeline chip, modal actions | `view.stage`; `pipeline.*` |
| Tabs, sections, table selection, editable fields | `view.tab`, `view.section`, `view.select`, `view.field` |
| Host source/data selection | `host.select-source`, `host.select-data` |
| Preview scroll/mode/close | `view.preview`, `view.preview-close` |
| Keyboard enter/leave, interrupt, live input | `input.enter`, `input.leave`, `input.interrupt`, `input.send` |
| Live stop/return | `console.stop` |
| Settings save/connect | `settings.save` |
| Confirmation accept/reject | `app.confirm`, `app.reject-confirmation` (ownership, generation, token validated) |
| Control button | `take-control`; explicit release `app.release-control` |
| Activity, follow | `view.activity`, `view.follow` |
| Automatic workflow continuation | The original admitted job context, never a fresh UI action; cannot bypass a newly required confirmation |

Bridge keyboard input uses the independently configured JTAG session shared by
CLI and TUI: `input.enter`, `input.send` and `input.interrupt` are unavailable
until that worker is ready; blank cable/device settings leave the mirror
read-only with no UART fallback; takeover discards queued and held old-owner
bytes; partial or unknown Set-2 delivery disables input and is never replayed.

### Build program actions

All `build.*` activity follows the Build tab. Inspection and navigation need no
control; selection, Build, Copy and Run do. Source selection and its revision
participate in confirmation invalidation; a rejected source or listing
preflight preserves source, revision, arguments, browser, artifact and receipt.
Browser clicks, row selections and path submissions record their widget
identity once before the shared action. `state.build` holds program metadata,
selected path, plan, artifact, output directory, copy receipt, progress
message and bounded diagnostics; saved-build inspection adds `view`,
`saved_id`, `validation_pending`, `copy_estimate`.

| Action | Arguments | Authority | Effect |
| --- | --- | --- | --- |
| `build.sources` | `{}` | Inspect | Open the demos directory in the browser. |
| `build.ready` | `{}` | Inspect | Populate Ready off-thread (job) and open it. |
| `build.saved-refresh` | `{}` | Inspect | Bounded off-thread saved discovery and validation (job). |
| `build.saved-list` | `{offset, limit}` | Inspect | Cached rows (limit 1..100), total, pending flag. |
| `build.saved-page` | `{offset}` | Inspect | Legacy cached page ≤ 100 rows (filesystem paging is `build.browse-page`). |
| `build.select-saved` | `{id}` | Control | Off-thread validation then atomic selection (job); never compiles or restores guest receipts; failure preserves state; success clears Run eligibility. |
| `build.catalog` | `{}` | Inspect | Five programs with descriptions, controls, paths, recommended arguments. |
| `build.select-program` | `{id}` | Control | Select a catalog program, reveal its row, set arguments, invalidate build/copy state. |
| `build.select-file` | `{path}` | Control | Bounded regular `.c`, or a compatible static ELF validated off-thread (job); symlinks refused at every component; catalog paths keep metadata. |
| `build.browse`, `browse-path {path}`, `browse-enter {name}`, `browse-up`, `browse-page {offset}`, `browse-state` | | Inspect | Inline directory input; absolute navigation independent of Files; open a child; parent; page ≤ 100 of ≤ 4096; current directory, page, kinds, sizes. |
| `build.preview`, `build.details` | `{}` | Inspect | Read-only source / build-information popups sharing `view.preview*`. |
| `build.inspect` | `{}` | Inspect | Metadata, plan, artifact, output, receipt, job progress (`build.inspect.progress`), `handoff`, `flow`, last 16000 diagnostic characters. |
| `build.build` | `{}` | Control | One cancellable job: fresh plan (even if unchanged or a legacy plan exists), compile, digest-named publication; Ready selects the result; never Copy or Run. |
| `build.copy-to-fpga` | `{}` | Control | Guided confirmation: pause/check/copy/close/restore for the exact ELF; collisions separate; no Run. |
| `build.run` | `{arguments}` | Control | Guided confirmation: pause/check/Run/restore with exact quoted arguments; reports command sent, `check` and restoration, never exit. |
| `build.build-copy-run` | `{arguments}` | Control | One confirmation chaining Build, Copy, Run; `result.phases` and `build.inspect.flow`. |
| `build.plan` | `{}` | Control | Legacy inert one-use plan; no compile. |
| `build.select-source` | `{}` | Control | Legacy selection of the checked root-level Host `.c`. |
| `build.cancel` | `{}` | Control | Cooperatively cancel the host worker. |

The immutable inspection summary (source/SDK digests, argv, output) survives
consumption of the execution plan and is cleared by new selection or planning;
a compile failure may keep its plan for diagnosis without granting Copy.
Copy/Run entry and confirmation recheck exact bytes and ELF compatibility
off-thread (no per-frame hashing). Guided jobs expose pause, shell check, copy,
preparation/start, Files closure and VGA restore phases; `vga_restored` and
`phase` report restoration; `build.inspect.handoff` exposes `action`, `phase`,
`restore_vga`. Build Cancel, `files.cancel` and `/cancel` route to
`app.cancel-job`.

Copy progress adds `phase`, `rate_bps`, `eta_seconds`, `basis` and `payload:
{current, total, sent, staged, percent}` (null before a payload exists).
Top-level counters measure active transfer (`basis: staged` during mailbox
Sending, else `acknowledged`); awaiting acknowledgement and
Verifying/Finishing have null counters and no ETA but keep payload counts.
`payload.current`/`percent` are guest-acknowledged bytes, `sent` complete
written requests, `staged` mailbox-accepted payload (null otherwise); none
means completion. `files.copy.progress`, job progress and
`build.inspect.progress` share this view.

```sh
python -m src.nand2linux.tools.n2l_console_cli action build.select-program '{"id":"donut"}'
python -m src.nand2linux.tools.n2l_console_cli action build.preview
python -m src.nand2linux.tools.n2l_console_cli action view.preview-close
python -m src.nand2linux.tools.n2l_console_cli action build.build
```

### Control tests

Deterministic model and live Textual tests with real local client processes:
inventory parity (UI and CLI share validation and handlers, disabled reasons
agree, no alternate serial connection; tests compare buttons, bindings, command
parsers and modal completions with the registry, and availability comes from
backend predicates, never widget state); attach and discovery with zero, one
and many instances, binding surviving unrelated instances, restart rejecting
old sessions in TUI mode; takeover races, stale generation, confirmation
invalidation, job continuity, new-owner cancellation, busy rejection; a Files
fault during CLI or mounted review expiring only that job's token with a
terminal failed job and no reviewed write; exact single confirmation, altered
inputs invalidating previews, no mutation before confirmation or on invalid
arguments, unchanged inputs between preview and confirmation, a fresh
confirmation for a composite continuation; immediate job IDs,
status/wait/events, true asynchronous completion and cancellation, slow clients
and event gaps; sequential upload, list and download jobs with their own
progress and receipts and a checksum-verified download; correlated
source-tagged events including rejections, rotation, redaction and log
failure; visible TUI changes, idle-following suppression and Follow. Existing
regressions keep their guarantees; fake transports are not physical proof.
