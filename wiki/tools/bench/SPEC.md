# Board bench

One Python daemon serves LAN browser and Textual clients with simultaneous
DE2-115/DE10-Lite tabs. Project/image selection, confirmed programming, loading,
keyboard input and screen viewing each report their results.

All projects use two common hardware endpoints:

| Endpoint | Cable | Jobs |
| --- | --- | --- |
| [JTAG keyboard](#keyboard) | USB-Blaster | PS/2-compatible input |
| [UART memory endpoint](#uart-memory-endpoint) | UART | Loading and screen readback |

Projects contribute board support, memory/load maps and screen formats as
data. The bench never calls project host tools; those tools and the
[n2l console](../n2l-console/SPEC.md) remain independent and unchanged.

Delivery is #611. Only firstmate-scheduled board runs provide physical
acceptance; plans, unit tests and simulations do not.

## Outcomes

- LAN login and board tabs show actual cable, device, UART and camera presence.
- Programming accepts only build-gated images; loading uses the common endpoint.
- Host input reaches every design as PS/2 through the common JTAG endpoint.
- Screen readback never pauses the CPU; DE2-115 also offers its webcam.
- One host-wide Quartus queue obeys memory and project build gates.

Out of scope: internet exposure, multiple users/roles, VGA capture cards,
DE10-Lite camera, Node/SPA toolchains, parallel fits, retiring project tools,
and the n2l console's file transfer, Doctor or SDK builds.

## Boards and projects

| Project | DE2-115 | DE10-Lite | Input to the design | Screen |
| --- | --- | --- | --- | --- |
| n2t | yes | no | PS/2 | 512x256, 1 bpp |
| n2m | yes | yes | joypad, mapped from PS/2 keys in RTL | 160x144, 2 bpp |
| n2d | yes | yes | PS/2 | 320x200 indexed |
| n2l | yes | no ([platform](../../src/nand2linux/platform/HAS.md)) | PS/2 | 80x30 text |

RTL support alone does not enable a bench pair. Both endpoints and a
`cfg/bench.json` entry are required; otherwise the tab lists it as not adopted.

Project data (memory and load maps, screen format, endpoint presence) lives
in `cfg/bench.json` and is checked against the project's RTL by tests. It is
not copied into this page.

## Views

Both views are clients of the daemon's one action API. Neither owns a
device, and an action taken in one view shows in the other.

| Capability | GUI (`https://host:port`) | TUI (`bin/bench tui`) |
| --- | --- | --- |
| Board tabs, attach and detach, status | yes | yes |
| Image catalog, programming, loading | yes | yes |
| Keyboard mode | browser key events | terminal key events, sent as make followed by break, because terminals report no key-up |
| Text screen (n2l 80x30 VGA text) | yes | yes, as characters |
| Pixel screen (n2t, n2m, n2d) | canvas | no: shows the measured frame rate and points to the GUI |
| Webcam | yes | no |
| Synthesis queue and logs | yes | yes |

The Textual client (`tools/bench/tui.py`; pin in
`tools/bench/requirements.txt`) checks local socket/directory ownership,
permissions and symlinks before connecting. Remote `--url https://host:port`
uses GUI login, trusts `--cafile` or local `cert.pem`, keeps cookies only in
memory and exits on session expiry. Each board has one WebSocket; physical
actions show the daemon's exact confirmation subject.

TUI keyboard mode sends US-layout `KeyboardEvent.code` chords as
`{type:"key",code,down}`: makes in order, breaks in reverse. F12 exits;
other keys, including Ctrl+C and Ctrl+Q, reach the board. Enable sends
`{type:"keyboard",action:"start"}` and waits for a socket-local
`{type:"keyboard",active:true}` before sending keys. Disable/F12 sends `stop`;
focus loss sends `release` without leaving mode. Inactive/error acknowledgements
and disconnect disable mode; reconnect never restarts it or replays keys.
Each explicit start generates a fresh printable `session` token (1–64 ASCII
characters); key/release/stop messages retain it. Tokenless or mismatched
keyboard replies are ignored, including stale errors. While stopping, restart
is ignored until matching inactive/error; late active cannot reactivate.
Matching errors clear intent; active+error also sends same-session stop. Blur cancels pending
start; active blur releases held keys without leaving mode.
`{type:"screen",kind:"text",columns,rows,lines,fps}` renders exactly that
geometry with controls replaced by spaces. Pixel messages (`kind:"pixel"`,
`width,height,fps`) show size, measured rate and GUI URL.

The synthesis tab confirms project/board/commit, repeating the original ref
on submission; moved refs are refused. Only the first board socket supplies
host-wide queue/log updates, avoiding duplicates. Job selection supports
cancel and full-log fetch, displaying the latest 1,000 lines. Reconnection
`replace:true` replaces cached tails.

Catalog selectors use opaque immutable IDs from `/api/boards/{board}/catalog`,
show eligibility reasons, and never silently select a replacement. Program/load
repeat the selected ID through confirmation and execution. The exact daemon
subject is shown; eligibility is rechecked there. Full board `loader` pushes
show CPU state, phase, segment, measured current/total and retained errors.
HTTP/login timeouts report readable errors; cancellation propagates. Never retry
uncertain requests; refresh state/catalog instead. Actions remain disabled during
a local pending request or reported loader busy state.
Catalog teardown ends rendering ownership before removing children; late completions
never render or retry.

Each TUI socket sends `{type:"screen-subscribe",enabled:true}` without
`frames`; toggling off sends false. `screen-refresh` requests one read;
`refresh` remains presence-only. Reconnect and reattach resubscribe when
readback is enabled. `screen-invalidated` clears stale content on detach,
load, reprogram or endpoint changes. Errors with `action:"screen"` clear
only the screen panel, preserving keyboard mode. These client contracts
require the #614/#618 daemon implementations for end-to-end acceptance.

Held-key games need the GUI, because only browser key-up events give true
held keys.

## Daemon

`bin/bench` starts `tools/bench/`, a Python asyncio daemon on aiohttp 3.14
or later (pinned in `tools/bench/requirements.txt`). An older or missing
aiohttp, or missing Textual for `tui`, re-executes once in `workdir/bench/venv`, else exits naming the
fix. It serves the plain HTML/JS GUI with one WebSocket per tab, and the TUI
through the same API. There is no build step.

| Command | Effect |
| --- | --- |
| `bin/bench` | Serve the GUI on the LAN and the local socket. |
| `bin/bench --set-password` | Store a new scrypt password hash. |
| `bin/bench --make-cert` | Create a self-signed P-256 certificate for the bind address and configured origins. |
| `bin/bench tui [--url URL] [--cafile PEM]` | Open the [TUI](#views). |
| `bin/bench --status` | Print one read-only presence probe as JSON, and exit. |

`--config-dir` (or `N2A_BENCH_CONFIG`) selects the local directory.

### Registry

| Source | Holds |
| --- | --- |
| [`cfg/bench.json`](../../../cfg/bench.json) (committed) | The board kinds and their JTAG IDCODEs (DE2-115 `020F70DD`, DE10-Lite `031050DD`); the project data per board, including its [synthesis flow](#synthesis); the synthesis start gate. |
| `~/.config/nand2anything/bench/` (local, never committed) | `bench.json`: per-machine device identities for each board, plus the bind address, port and extra origins. `password.scrypt`, `cert.pem` and `key.pem`. The local socket `bench.sock`. |

The local `bench.json` names each device by identity:

- the USB-Blaster by its `jtagconfig` name, which carries the USB port path
  (`USB-Blaster [1-3.2]`);
- the UART by a `/dev/serial/by-id` path;
- the camera by a `/dev/v4l/by-id` path.

`bind` must be a loopback, private or link-local address literal, never
`0.0.0.0` or a public address. The directory must be `0700`, and its files
`0600`, owned by the user and not symlinks.

A device is never chosen by enumeration order or by discovery. Presence never
opens a device:

| Resource | Present | Busy |
| --- | --- | --- |
| Cable | `jtagconfig` lists its name. | Another process of a Quartus JTAG client (`quartus_pgm`, `quartus_stp`, `system-console` and similar) names this cable, or names no cable. |
| IDCODE | The registered IDCODE is on that cable's chain. | — (a different chain is a mismatch) |
| UART, camera | The by-id link exists. | Another of this user's processes holds the device open (from `/proc`). |

Before every physical action the daemon re-checks that the cable's
`jtagconfig` chain shows the registered IDCODE. A missing, unregistered,
busy or mismatched device leaves its tab visible, shows the observed reason,
and disables the dependent actions.

### Ownership

Explicit attach takes a board's cable/UART/camera, failing without side
effects if another process holds any, including project tools and the n2l
console. Project tools reciprocally refuse bench-held devices. Device
sessions own handles and register holders/close functions with the attachment:
programming/keyboard own cable, loading/readback own UART, webcam owns camera.
Detach waits for an active physical step, closes every session and releases
devices. Programming/keyboard serialize per cable; keyboard closes before
programming and reopens afterwards. Loading/readback serialize per UART.
Boards never share these locks. Never kill processes the bench did not start.

### Login

LAN access requires HTTPS, TLS >=1.2.

- **Startup:** require local certificate and password hash (`--set-password`,
  scrypt N=2^15, r=8, p=1; minimum 12 characters); otherwise exit nonzero,
  naming setup commands.
- **Sessions:** one user; `__Host-bench` cookie is HttpOnly, Secure,
  SameSite=Strict, expires after 12 hours; retain only token digests.
- **Logout/expiry:** invalidate session, close its WebSockets with 4401 and
  return to login. Reject late upgrades before sending data; check expiry
  before each status push.
- **Rate limit:** five failed logins/client and twenty globally per five
  minutes; serialize password checks.
- **Host/Origin:** every Host matches bind/configured origins; non-GET
  requests and WebSocket upgrades require matching Origin. Upgrades also
  require a valid session.
- **Confirmation:** programming/loading/synthesis/attach require a second
  confirmation naming board/device/image hash as applicable. Single-use
  tokens expire after 60 seconds and bind session, board, action and exact
  subject text.
- **Local:** `bench.sock` is 0600 in the local directory; verify same-user
  peers, without login.

### Action log

`workdir/bench/actions.jsonl` (`0600`) accepts only time, allowlisted action
and result/rejection categories, board, project and image SHA-256. Invalid
values are refused. Negative tests prove that passwords, hashes, cookies,
confirmation tokens, key events/typed text, screen/memory contents,
file/loaded data and free-form arguments never enter logs, including errors.

## Programming

Catalog images live at
`workdir/bench/images/<project>/<board>/<sha256>/<name>.sof`, beside
`receipt.json`. The [queue](#synthesis) writes schema-version-1 receipts
only after the flow passes. Receipts record project, board, device, full
source SHA, image filename/hash, gate verdict, exit status, applied checks,
flow arguments and job ID.

Programming requires a receipt with matching image hash, device and board,
and a pass verdict. Invalid/missing receipts leave images listed as
unverified and unprogrammable. Run
`quartus_pgm -c <registered cable> -m jtag` on admitted files, stream output
and report its exit status.

## UART memory endpoint

The common block [`n2a_uart_mem`](../../src/common/uart_mem/HAS.md) owns
its framing, integrity check, arbitration and UART sharing. Each project's
board top instantiates it as a bus master on the project's bus. The host
side is [`tools/bench/uart_mem.py`](../../../tools/bench/uart_mem.py). The
block offers these commands:

| Command | Effect |
| --- | --- |
| hold / release | Holds the CPU (in reset, or a project's maintained halt), or releases it. Memory and VGA scanout keep running. |
| entry | Sets the entry state while held. |
| write | Writes a block of memory. Loading uses this while the CPU is held. |
| read | Reads a block of memory while the CPU runs, by arbitrating for bus cycles without stalling it beyond the project's stated limits. Screen readback uses this. |
| identify | Returns the project, endpoint version and window map, so the bench can refuse a mismatched image. |

**Loading** is the same for every project and is one transaction:

1. Hold the CPU once.
2. Write each segment in the project's load map, then read it back to
   verify it.
3. Only after every segment has verified, set the entry state.
4. Release the CPU once.

The CPU is never released between segments. If any segment fails, the load
stops with the CPU still held.

Large images, such as Linux in SDRAM or the Doom WAD, stream at the
project's UART rate.

## Keyboard

Per-tab keyboard mode preserves browser shortcuts when off. When on,
`keydown`/`keyup` `KeyboardEvent.code` become Set-2 make/break codes through
the [JTAG library](../jtag/SPEC.md), one persistent bench session per board,
and the [common Virtual JTAG endpoint](../../src/common/jtag/HAS.md).
Browser auto-repeat forwards repeated makes. n2m maps codes to joypad in RTL.
The n2l console's independent
[bridge worker](../n2l-console/SPEC.md#bridge-mode) never shares the cable
with the bench. Focus loss, hidden tab, disconnect or leaving mode releases
held keys. Delivery errors disable mode and report the library error;
never replay keys. Every board top binds common `n2a_jtag_virtual` to the
common endpoint without private taps ([consumers](../../src/common/jtag/HAS.md)).

## Video

**Exact screen.** The bench reads the project's screen window through the
UART memory endpoint without involving or pausing the CPU.

- A decoder for the project's screen format turns each read into an RGB
  canvas frame, sent over the tab's WebSocket.
- The rate is whatever the link allows, and the measured rate is displayed.
  About 3 fps for n2d is accepted.

**Webcam.** The DE2-115 tab streams the registered camera (the `DV20 USB`
webcam) as MJPEG at no more than 640x480 and 15 fps.

- The device is opened only while at least one viewer watches, and is
  released within 2 s of the last viewer leaving.
- While the bench holds the camera, still frames for the
  [board-webcam skill](../../../.agents/skills/board-webcam/SKILL.md) come
  from the bench's snapshot endpoint instead of the device.
- Camera frames are visual evidence of the monitor. They are not the exact
  screen.

## Synthesis

`tools/bench/synthesis.py` runs one host-wide queue. A per-user lock,
`/tmp/n2a-bench-synthesis-<uid>.lock`, serializes independent daemon/config
instances through receipt publication and process cleanup. Waiting shows its
reason. The bench also holds `/tmp/n2l-quartus.lock` unless the flow owns it
itself, avoiding nested-lock deadlock with existing command-line builds.

- **Jobs.** Random job IDs prevent cross-daemon path collisions.
  Project, board and commit/ref resolve to a full SHA; confirmation
  binds project, board, device and SHA. The unchanged project flow runs in a
  shared clone at `workdir/bench/jobs/<id>/tree`, preserving git identity
  and clean-tree checks. Output goes to the adjacent `job.log`.
- **Flows.** Each pair's `cfg/bench.json` `synthesis` object declares `argv`
  (a `src/` Python script plus arguments, run from the tree root), `sof`
  (a `workdir/` image), optional `checks` (JSON evidence file, key and required
  value), and optional `quartus_lock` (`bench`, default, or `flow`).

  | Pair | Flow |
  | --- | --- |
  | n2t, DE2-115 | `n2t_quartus.py build`; owns its lock. Requires `compile.json` `timing_met` and `family_override_applied` true because exit 0 alone does not prove timing. |
  | n2m, both boards | `n2m_quartus.py --board <board>`. |
  | n2d, both boards | `quartus.py --board <board>`. |
  | n2l, DE2-115 | No gated CLI flow (#634); queueing is refused. |

- **Start gate.** Before export, after acquiring bench-owned locks, compare
  unrounded availability against `cfg/bench.json`: defaults 2 GiB
  `MemAvailable`, 4 GiB free swap and 15 GiB free disk below `workdir/bench/`.
  A blocked job shows observed values and polls every 15 s. Nothing is killed
  to pass the gate.
- **Limits/tools.** Existing flow timeouts, locks and timing gates remain;
  the bench adds no timeout. Flows inherit `PATH`, `QUARTUS_SH` and
  `QUARTUS_BIN`; missing tools fail the job.
- **Progress.** Every tab receives state (`queued`, `waiting`, `exporting`,
  `running`, `checking`, `passed`, `failed`, `cancelled`), reason, elapsed
  time, live output and stages from `output_files/*.{map,fit,asm,sta}.rpt`.
  New tabs receive recent log tails; `GET /api/synthesis/<id>/log` returns
  the whole log.
- **Results.** Exit 0, an existing SOF and every declared check must pass.
  Then copy the SOF to the [catalog](#programming), write the receipt last
  and remove the exported tree. Failure keeps tree/log and writes no receipt.
- **Cancel/cleanup.** Processes inherit `N2A_BENCH_JOB`, including detached
  tools. Before signalling, pin a pidfd and recheck start identity and tag;
  never signal bare PIDs. Stop discovered parents, rescan children, then kill.
  Poll pinned descriptors for exit and reap the direct child before reporting
  completion, publishing receipts or releasing locks. Missing Python pidfd
  support refuses synthesis before launch. Cancellation during subprocess
  creation retains its handle; one job task owns cleanup, including shutdown.
- **Unconfirmed exit.** Cleanup has a five-second total bound. Failure retains
  locks/pidfds, fails the job and halts this queue. A pre-spawn
  `/tmp/n2a-bench-synthesis-<uid>.lock.blocked` marker survives daemon exit;
  another daemon waits without launching. Remove it only after an operator
  verifies the recorded job's processes have exited. Successful cleanup removes
  it automatically. Never bypass quarantine to start another build.

## Failures

| Condition | Behavior |
| --- | --- |
| No password or certificate | The daemon exits nonzero with the setup command. |
| Device absent, busy or IDCODE mismatch | The tab shows the observed reason and its physical actions stay disabled. |
| Project and board pair not adopted | The pair is listed as not adopted, and its load and screen actions are disabled. |
| Image unverified, or for the wrong device | Listed but refused before programming. |
| Endpoint identify mismatch | Load and readback are refused, and the expected and observed identity are shown. |
| Endpoint integrity or verify failure | The load stops with the CPU held and the failing segment named. There is no silent retry. |
| JTAG delivery error | Keyboard mode turns off and the error is shown. Held keys are not replayed. |
| Camera unavailable | The camera pane shows the reason. The rest of the tab works. |
| Start gate blocked | The job waits and shows the gate values. Nothing is killed. |
| Flow fails, or a flow gate fails | The job fails with the first failed gate named. Its log and tree are kept, and it gets no receipt. |
| Pair without a synthesis flow | The tab shows "no bench synthesis flow", and queueing it is refused. |
| Session expired | The WebSockets close and the page returns to login. |

## Tests

Hardware-free tests cover:

- registry/recorded IDCODE checks; ownership and cable/UART serialization;
- login, logout/expiry, Origin, rate limits, socket permissions and action-log
  redaction;
- both views against fake state, TUI text rendering and pixel fallback;
- receipt admission, Set-2 mapping and release-all;
- fake-endpoint loading/readback: one hold/release transaction, verification
  of every segment, and CPU held after failure;
- recorded screen decoding and fake-camera acquisition/release;
- fake-flow queue ordering, memory gates, timing rejection, cross-daemon
  locks and unique identities; pidfd replacement, delayed exit, quarantine,
  spawn-time cancellation and detached-child cleanup with surviving bystanders.

Tests live in `tools/bench/tests/`; endpoint Verilator coverage belongs to its
HAS/DV. Each #611 sub-issue registers tests in `cfg/regression.json`.
Physical acceptance requires both boards live: program, load, keyboard and
screen on each, plus DE2-115 webcam evidence.
