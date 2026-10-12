# nand2linux console

Bring-up console for nand2linux on the DE2-115 (its only board): one
application whose human Textual TUI and local attached CLI share backend
state, actions, capability checks, jobs and the single hardware connection,
covering FPGA bring-up, a Linux shell, actual VGA text, builds and file
transfer. Agents start with the [agent CLI](CONTROL.md#agent-cli).
`bin/n2l_app` (alias `bin/n2l_tui`) opens it disconnected; the
[launcher](../launchers/SPEC.md) owns preference validation and catalog
discovery, the [platform](../../src/nand2linux/platform/HAS.md) CPU, memory and
board integration. No source test, record, profile, plan or receipt in these
pages is physical qualification or device authorization; each physical step
needs separate firstmate scheduling.

| Page | Owns |
| --- | --- |
| This page | Outcomes, standalone CLI, headless actions, terminal, Session rules, core tests. |
| [LOADER](LOADER.md) | Warm reset, N2L1 loader backend, N2DMA boot, Session loader and monitor operations. |
| [SERIAL](SERIAL.md) | Windows serial adapter, VGA text helper, small program upload/run, UART qualification. |
| [LIVE](LIVE.md) | Relay terminal and VGA mirror, wire contract, video/input, lease, guest quarantine, relay diagnostics. |
| [WIRE](WIRE.md) | Workbench file and child envelopes, burst and hash capabilities, receiver bootstrap. |
| [WORKBENCH](WORKBENCH.md) | Preview, service models, `/host`, guest C services, remote mailbox commands, shared-window probe. |
| [APP](APP.md) | Textual layout, setup, pipeline and board chips, monitor, Start screen, frontend checks. |
| [BRIDGE](BRIDGE.md) | Hardware bridge mirror, JTAG keyboard, temporary Files mode, bridge tests. |
| [BUILD](BUILD.md) | Build tab, guided Copy and Run, Build actions, Donut measurements. |
| [SDK](SDK.md) | HOST build backend, SDK manifest, compile/ELF profile, SDK warning qualification. |
| [DOCTOR](DOCTOR.md) | AI Doctor, Script Doctor, `bin/n2l_doctor`. |
| [CONTROL](CONTROL.md) | Agent CLI, attachment, ownership, protocol v1, action registry. |
| [FILES](FILES.md) | Two-pane Files workspace. |

Implementation: [session and CLI](../../../src/nand2linux/tools/n2l_console.py),
[Controller and UI bridge](../../../src/nand2linux/tools/n2l_console_tui.py),
[Textual app](../../../src/nand2linux/tools/n2l_console_app.py),
[VGA helper](../../../src/nand2linux/sw/vga_text/vga_text_read.c).

## Outcomes

1. The owner connects explicitly, follows bring-up state, sees the actual
   80x30 VGA text and types at the Linux shell in keyboard mode.
2. A person or agent attaches to the visible TUI, inspects structured state,
   takes control explicitly and invokes the same finite actions; both sides
   keep inspecting.
3. A developer selects a source or data file, builds with the qualified SDK,
   confirms publication and verifies the guest result or download.
4. Drop box and FPGA Linux browse side by side; files or folders copy into the
   other side's fixed Inbox with per-file replace, rename or skip and visible
   progress.
5. After a problem one action history and raw evidence show what was
   rejected, by which interface and why.

| Requirement | Contract |
| --- | --- |
| Shared capabilities | Every action (connection, sync, recovery, shell, bridge/relay display and input, pipeline, monitor/loader, host and guest files, builds, diagnostics, settings, shutdown) has a finite discoverable name and schema; unavailable ones report their real reason, never generic success. CLI: attached shell and one-shot JSON commands with meaningful exit status; callers read data, not widgets. |
| Device guarantees | Setup touches no device. Connected does not mean programmed, Linux running or input working: state separates connection, verified mode, health, capability and historical provenance. Native and guest uncertainty persist. No automatic reset, blind retry or unverified recovery. |
| VGA and input | The UART bridge reads actual VGA character memory; independent persistent JTAG carries host keys beside the real PS/2 keyboard; slow or absent JTAG never stalls VGA; unconfigured input is unavailable, no UART fallback. Only complete validated frames replace the display, no backlog. |
| Frame target | Median ≤ 150 ms (aim 100 ms) over 100 consecutive frames at 500000 baud and unchanged 16 ms FTDI latency, reporting p95/max and boundaries; transport receipt, UI delivery and visible output are distinct. |
| Files | Files mode pauses the bridge, uses the selected mailbox or legacy relay service and restores the bridge only after verified closure; `/host` is a read-only noexec view; publication is no-replace and digest-checked, never inferred from mailbox consumption; upload, run, RAM loading and boot entry are distinct. |
| SDK | Local reproducible builds with the qualified compiler/sysroot; no silent install, no compiling on the FPGA; the checked-in drop box is the normal host directory, with an explicit scripting override. |
| Doctor | Bounded credential-free bundle and crewmate workflow; attached control adds no hardware owner or authority. |
| Non-goals | Network service, persistent daemon, general RPC, host eval/exec, second UART owner, screen scraping, RTL/clock/kernel changes, new board protocols, automatic programming, synthetic VGA evidence. |

### Bring-up path rule

The bare-metal [monitor](../../src/nand2linux/monitor/HAS.md) runs before
Linux on a fresh bitstream or after RTL changes to devices, memory, interrupts
or the host bridge: per-check PASS/FAIL with a verified report digest, not a
substitute for Linux, drivers or end-to-end acceptance. Entry needs loader
admission, leaves mode `monitor` and never returns to the boot ROM; Linux then
needs an explicit reset or reprogram.

### Host bridge and synthesize rules

When PING establishes bridge support, the bridge is the default for raw VGA
memory with separate JTAG keys; an explicitly selected legacy relay keeps its
protocol. Filesystem semantics use the Linux protocol and its verified file
service. The console owns the bridge token and needs a checked release before
another protocol uses the wire. A stale configured boot directory is offered a
rebuild into a fresh stamped directory, then synthesis, keeping the old one;
staging refuses stale inputs ([board chips](APP.md#board-chips)).

### Acceptance

1. Every TUI capability is reachable through its CLI action or reports the
   same explicit unsupported condition.
2. Real CLI subprocesses attached to a live deterministic Textual app prove
   visible state changes, source-tagged history and shared ownership.
3. Takeover, stale attachments, restart, pending confirmations, long jobs,
   cancellation, rejected or busy operations and event gaps are exercised.
4. Endpoint permissions, malformed or oversized requests, bounded storage,
   redaction, log failures and slow clients have failure tests.
5. Device, file, SDK, loader and UI regressions keep passing; a physical
   campaign names exact code and artifacts and separates board observations
   from software evidence.
6. Headless mouse/keyboard tests prove every action reachable, read-only group
   opening, pinned Control and working arrows at narrow widths, three-row
   buttons, current disabled reasons and scrollable Files/VGA content.

## Host and command surface

The only human UI is the [Textual app](APP.md) in a WSL terminal;
`n2l_console_tui.py` keeps the Model, single-owner Controller and F2-F5 bridge,
and `bin/n2l_tui` starts the same app (no curses renderer). It starts
disconnected and uses the CLI/API `Session`. Serial is imported only for a
direct port; an explicitly selected native Windows Python with pyserial owns
COM through the [private adapter](SERIAL.md#private-windows-serial-adapter).
No dependency installation, interpreter discovery, port scan or automatic
connection; inspecting installed modules is not native runtime validation.

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan
python3 -B src/nand2linux/tools/n2l_console.py decode WORDFILE
python3 -B src/nand2linux/tools/n2l_console_tui.py --smoke-test
python3 -B src/nand2linux/tools/n2l_console_tui.py --interactive
# Device recipes, separately authorized only:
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
a COM name). `--prompt` must match the actual shell; opening a port proves no
prompt, image or idle state. A CLI device sequence opens once, optionally
listens (default 0.5 s), syncs for `--mode linux`, executes and closes once;
`status` opens and closes without I/O. Output directories are fresh, below this
worktree's `workdir/`, with no symlink components, and keep `rx.raw`,
`tx.raw`, `events.jsonl` and `result.json`. A failed close fails the CLI.
Exit: 0 success, 1 failure, 2 usage, 3 unsupported, 4 wrong mode. Never run a
CLI beside a connected TUI or another UART owner.

| Operation | Contract |
| --- | --- |
| `status` | Connection, mode, health, port, baud; identity defaults to `none`. |
| `listen [seconds]` | Passive window (0,60], no mode inference. |
| `sync` | Linux `:` command with exact echo/status/prompt; after DMA CPU release first resumes the boot transcript ([DMA](LOADER.md#boot-dma-transfer)). |
| `exec LINE` | Verified Linux only; one nonempty printable ASCII line ≤ 2048 characters; returns the normalized body. |
| `input BYTES` | API sends exact bytes, CLI appends a newline; mode becomes unknown. |
| `retrieve [/tmp/PATH]` | Earlier word file, never labelled live. |
| `readtext /tmp/NAME/vga_text_read` | Deployed helper with `--text-output stdout` (default) or `uart-ttyS0`; complete frame validated. |
| `upload HELPER_ELF APPROVED_SHA256` | [VGA helper](SERIAL.md#helper-build-and-upload) only; never executes. |
| `upload-program`, `run-program` | [Small program profile](SERIAL.md#small-linux-program-profile). |
| `live ELF SHA GUEST` | Confirmed foreground [relay](LIVE.md). |
| `decode FILE` | Offline 600-word decode; no serial import. |
| `load`, `go`, `monitor` | [Loader operations](LOADER.md#explicit-session-loader-operations); need external loader-ready admission and exact plan confirmation. |
| `run`, `peek`, `poke`, `reboot` | Unsupported with precise reasons, exit 3, no device open. |

Connect and Linux commands never probe the loader or send `P`. Generic reboot
stays unsupported (the [warm-reset consumer](LOADER.md#once-only-warm-reset-consumer)
needs a matched deployment); no guessed MMIO reset, JTAG, power or
reconfiguration fallback.

`src/nand2linux/tools/n2l_dma_codec.py` is a pure first-version `W` frame encoder: pinned
memory-map limits, nonzero generation, u16 sequence, 4 KiB-aligned role offset,
full intermediate chunk or exact short tail; emits the 16-byte little-endian
header, payload and IEEE CRC32 over both. No transport, credit, manifest,
timeout, verification or CPU-release authority (`test_n2l_dma_codec.py`: wire
bytes, header CRC, invalid boundaries).

### Headless board actions

`python3 -m src.nand2linux.tools.n2l_headless` gives agents two one-shot
commands without a TUI. Without `--yes` each validates inputs, prints the
offline plan (images and hashes, port and commands; or scan-code count and
cable/device) and opens nothing. With `--yes` it fails closed while any
console control endpoint exists in the runtime directory (live, resetting,
malformed, failing its check or timing out), any native ownership record
remains, or on any lookup error; drive a running TUI through its
[control CLI](CONTROL.md#agent-cli).

| Command | Behavior |
| --- | --- |
| `boot --firmware FW --kernel IMAGE --dtb DTB [--run CMD]... [--port DEV] [--yes]` | Hashes the files, runs the TUI's `/dma-load` + `/confirm` path (`n2l_console_dma.read_plan`, `Session.dma_load` with the plan confirmation and loader-ready admission), then `sync_linux` and one `exec` per `--run` (default `uname -a`). Needs a freshly programmed board in its loader. Always releases the port; plan, raw RX/TX, events and `result.json` go to `workdir/headless/<time>/`. |
| `type TEXT [--no-enter] [--cable NAME --device NAME --quartus-bin DIR] [--yes]` | `keys_to_scancodes` translates text plus Enter, refusing any key without a Set-2 code before opening anything; batches of up to four go through the common [JTAG library](../jtag/SPEC.md), resubmitting only a proven refused suffix, no replay after uncertainty, bounded by `--seconds`. |

Port, JTAG cable/device and Quartus directory default to the console Settings
(`workdir/launchers/n2l_tui.json` of the main repository); nothing is
discovered. Blank JTAG names, or an explicitly empty `--cable`/`--device`,
exit 2 with or without `--yes` (never the saved name). Dry run or success
exits 0; a device failure or unconfirmed release exits 1 and is recorded.
Tests: `tests/test_n2l_headless.py` (fake sessions and transports).

The [VGA readout recorder](../n2l-capture/SPEC.md#live-readout-recording)
(`n2l_vga_record session`) uses the same guard, DMA plan and Session with
`observe_boot=False`, and is the only caller claiming the bridge before a
checked prompt: its boot phase admits only a `boot-pending` Session at 2 Mbaud
right after its own DMA load; `uart` boot recording only reads passively; its
typed-script phase uses checked-Linux admission and the JTAG keyboard with the
`type` Settings. Otherwise bridge admission requires checked Linux or an
approved foreground Run with verified bridge presence.

## Interactive terminal behavior

| Command | Contract |
| --- | --- |
| `/connect`, `/listen`, `/sync` | Sync only after firstmate establishes an idle Linux shell. Plain lines (`pwd`, `cd /tmp/example`, ...) use `Session.exec`; the session keeps directory changes. `/help` lists controls and unsupported reasons; F1 the key legend. |
| `/readtext`, `/refresh N` | One sample, or 1..30 samples 5 s apart; keyboard activity or failure stops the series; none during a command. |
| `/input LINE`, `/key HEX` | Raw UART bytes (for example `03`), not PS/2; mode becomes unknown (listen, establish state, sync). |
| `/cancel`, Ctrl-C | Host cancel only, never a guest interrupt. |
| `/disconnect`, `/quit`, Ctrl-Q | Cancel and join before closing. |
| `/uart-qual ...` | [UART qualification job](SERIAL.md#uart-qualification-job). |

**Listen** starts no read after the window; a read started inside it has a
separate 2 s completion bound and keeps all bytes (at most window + 2 s).
Events record window, elapsed and bound; a stuck read, native timeout or
cancel faults. Listen is observation, not reply acceptance or mode
verification.

One worker owns Session and transport; busy submissions are refused, never
replayed. Reconnect requires the worker exited and the transport closed; each
connect makes a fresh `session-NNNN` directory. The view shows connection,
verified mode, busy, fault, port, baud, identity, text provenance, transcript
and shell input; `/status` logs long fields; no "FPGA loaded" inference. A
raising close sets connection `close-unknown`, health `faulted`, keeps Session
and transport and refuses reconnect; repeated disconnect reports the original
uncertainty. Closed evidence files do not imply port release; no UI clears the
latch (firstmate proves handle/process release before restart). The VGA pane
holds only decoded memory samples (guest controls escaped, `visible`); a
failed sample or disconnect keeps cells labelled stale; no cells come from a
transcript.

## Session ownership, parsing, and failure

`Session` keeps its method signatures (`cancel`, `readtext` additive). A
nonblocking operation lock rejects concurrent or reentrant callers
(`health=busy`). Cancellation is a thread-safe event checked before and after
bounded I/O and before each byte. Close waits for the owner and closes once;
`closed` only after a successful transport close; close events carry `outcome`
`closed` or `close-unknown`. A closed session keeps its last verified mode;
new sessions start `unknown`.

Transport exceptions, short/late writes, late (including empty) reads,
unexpected echo/control/status/prompt, deadlines and interrupted I/O latch
`faulted`: no later write or retry. Every received byte is logged before
parsing; a pre-command read detects residual data without writing; pending
bytes are never purged. A decode error after a framed command rejects that
sample only.

| Budget | listen | sync | exec | input | retrieve, readtext |
| --- | --- | --- | --- | --- | --- |
| Seconds | 2 | 5 | 30 | 5 | 20 |

API overrides are in (0,60] and include transmission. Echo, body, status and
prompt share a 1 MiB reply cap. A transport result returned after the deadline
is rejected and kept. The relay prelaunch probe has its own
[allowances](LIVE.md#relay-identity-probe-timing).

**Echo credit.** At 2 Mbaud every checked shell line (sync, exec,
helper/program upload, mailbox readiness, the approved Build Run line) is typed
in exact echo windows of ≤ 8 bytes without per-byte sleep: Windows `F` sends a
window and returns its echo in one exchange; other transports write unpaced and
read exactly its echo. At 115200 and 500000 ordinary commands keep 20 ms
per-byte pacing; sync and readiness use echo credit and
`Session.exec(..., echo_credit=True)` opts in. Windows match exactly
(80-column wraps included); Enter keeps its pacing; divergence faults at the
first byte without retry or Enter. Echo credit never proves completion: nonce,
zero status and final prompt stay mandatory; readiness keeps its healthy
`NotReady` refusal and [identity/epoch checks](FILES.md#backend-and-authority).

**Echo profile.** BusyBox 80-column `CR CR LF` wraps count the prompt; a
nonempty line ending exactly at the margin has already wrapped, so Enter adds
no newline, else Enter emits `CR LF` (BusyBox 1.37.0 `libbb/lineedit.c`
`put_cur_glyph_and_inc_cursor`, `goto_new_line`). The receiver consumes the
whole echo before seeking the nonce-tagged status marker, then the marker
before the final prompt; the marker's leading newline belongs to the reply.
Only supported SGR colours and CRLF are normalized (not a VT emulator).
Changed prompts or columns, non-ASCII, background output, interactive programs
or nonzero status fail; no fallback, retry, prompt guess or reset. A closed
host port does not prove an idle guest. Live/workbench takeover and receiver
bootstrap persist uncertainty across restart
([guest quarantine](LIVE.md#persistent-guest-quarantine)); CLI listen/status
and TUI `/connect-passive` grant no shell-write authority.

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

| Test | Coverage |
| --- | --- |
| `test_n2l_console` | Strict echo/colour, 2400 cells, malformed/truncated samples, wrong mode, short/late/empty I/O, residual bytes, sticky faults, concurrent-owner refusal, cancel between bytes, close waiting for the owner, failed direct close keeping its owner and refusing reopen, connect cancel, reconnect without replay, bounded refresh, stale cells, escaping, native ownership ack/timeout/orphan. |
| `test_n2l_console_upload` | Maximum chunk/command bounds, helper bytes on fake transport, corrupt/truncated/interrupted transfers, absent capability, occupied directory, cancel, deadline, no later write; CLI invalid ELF/hash/size before port open. |
| `test_n2l_console_text_output` | Profile dispatch through CLI/TUI, invalid profiles before I/O, missing/unwritable nodes, nonzero status, payload overtaking echo, truncated/reordered frames, stale grid, refresh stop. |
| `test_n2l_guest_guard` | Restart after native close, durable pre-write creation, malformed/concurrent guards, passive-only reconnect, exact live/receiver clearance; other fixtures are portless. |
| `test_n2l_console_tui` | F2-F5 bridge permissions (quarantine opens read-only first, listening never clears it, an unresolved native owner blocks everything); `n2l_tui` delegating to the app; launcher PTY test through `bin/n2l_tui`. |

The embedded adapter loop runs only under Linux with a fake serial class;
helper tests are in its build document. Target mmap, native serial lifecycle,
mirroring, upload and physical readback have separate firstmate evidence;
[live limitations](LIVE.md#acceptance-evidence) include long-session resync and
callable quarantine recovery.
