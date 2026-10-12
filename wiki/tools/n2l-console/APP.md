# Textual console app (dashboard styling)

[n2l_console_app.py](../../../src/nand2linux/tools/n2l_console_app.py) is the
human UI of the [console](SPEC.md): Textual 0.89.1 (pinned with the
[dashboard requirements](../../../tools/dashboard/requirements.txt)), palette
`n2l_console_app.tcss` copied from
[dashboard.tcss](../../../tools/dashboard/dashboard.tcss) with a comment naming
it. Presentation only, it polls the `Controller` and local `Workbench` every 50 ms, never touches the
transport, and forwards `/` lines to `Controller.command` and `:` lines to
`Workbench.remote_command`. `--plan` and `--smoke-test` need no device
(`--plan` not even Textual). Without Textual it re-executes once through
`workdir/dashboard/venv/bin/python` (checkout or common git dir), else fails
with one actionable line; it installs nothing. `bin/n2l_app` (alias
`bin/n2l_tui`) launches it through the [launcher](../launchers/SPEC.md);
`n2l_console_tui.py --interactive`/`--port` starts it. The interactive
launcher clears an inherited `NO_COLOR` before construction and restores it on
exit (plan and CLI leave the environment alone). While the attached CLI owns
control the screen renders grayscale.

<!-- wiki-budget: whole Textual layout, setup, pipeline gates, board chips and monitor contract that the app pilots test; splitting would separate each gate from its chip -->

## Layout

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
| Build (4) | [Build tab](BUILD.md#build-tab). |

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

## Setup form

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

## Start screen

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
app](LIVE.md#relay-from-the-app)). The keyboard contract (`legacy` default or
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

## Bring-up pipeline strip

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

## Board chips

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

## Run monitor

The Monitor chip sits between UART and Linux and explains *monitor = fast
SoC-level check before loading Linux; Linux = the real flow* (see the
[bring-up path rule](SPEC.md#bring-up-path-rule)). It shows `connect first`, `not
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

## Frontend verification

Headless checks measure widget geometry at wide,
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
