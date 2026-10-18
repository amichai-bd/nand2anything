# Board bench

One Python daemon serves a LAN browser GUI and Textual TUI, each with a
DE2-115 tab and a DE10-Lite tab that can be live simultaneously. The owner
selects a project and admitted image, confirms programming, loads a program,
uses the host keyboard, and watches the screen. Every step reports its result.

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

The TUI is a Textual app.

- On the host it connects through a local socket that only the owner's user
  can open.
- From another machine it connects over HTTPS with the same login as the
  GUI.

Held-key games need the GUI, because only browser key-up events give true
held keys.

## Daemon

`bin/bench` starts `tools/bench/`, a Python asyncio daemon on aiohttp 3.14
or later (pinned in `tools/bench/requirements.txt`). An older or missing
aiohttp re-executes once in `workdir/bench/venv`, else exits naming the
fix. It serves the plain HTML/JS GUI with one WebSocket per tab, and the TUI
through the same API. There is no build step.

| Command | Effect |
| --- | --- |
| `bin/bench` | Serve the GUI on the LAN and the local socket. |
| `bin/bench --set-password` | Store a new scrypt password hash. |
| `bin/bench --make-cert` | Create a self-signed P-256 certificate for the bind address and configured origins. |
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

- **Attach.** A board is attached explicitly from its tab. Attaching takes
  that board's cable, UART and camera, and fails without side effects if any
  other process holds one of them. That includes the project tools and the
  n2l console. The project tools refuse a device the bench holds through
  their own busy checks. The sessions that use a device own its handle
  (programming and keyboard the cable, loading and readback the UART, the
  webcam the camera); each registers its holder and close function with the
  board's attachment.
- **Detach.** Detaching closes every session on that board, waits for a
  physical step in progress to finish, and releases its devices.
- **One cable, one user at a time.** Programming and the JTAG keyboard share
  a cable, so the daemon serializes them per cable. Keyboard mode closes its
  session before programming and reopens it afterwards. Loading and readback
  share the UART endpoint and are serialized in the same way. The two boards
  never share a lock.
- **Never kill other work.** The daemon never kills a process it did not
  start.

### Login

The bench is reachable on the LAN only, and only over HTTPS (TLS 1.2 or
later).

- **Startup.** The daemon refuses to start until a password hash
  (`bin/bench --set-password`, scrypt N=2^15, r=8, p=1, at least 12
  characters) and a certificate exist in the local directory. It exits
  nonzero and names the setup commands.
- **Sessions.** One user. The session cookie `__Host-bench` is `HttpOnly`,
  `Secure` and `SameSite=Strict`, and expires after 12 hours. The server
  keeps only a digest of each token.
- **Logout and expiry.** Logout ends the session on the server. Logout or
  expiry also closes that session's open WebSockets with code 4401, and the
  page returns to login. An upgrade that completes after its session ended
  is closed with 4401 before any data, and a socket whose session has
  expired is closed instead of receiving the next status.
- **Failed logins.** Failed logins are rate limited: 5 per client and 20 in
  total within 5 minutes. One password check runs at a time.
- **Host and Origin.** Every request's `Host` must match the bind address or
  a configured origin. Every request other than `GET`, and every WebSocket
  upgrade, requires a matching `Origin`. WebSocket upgrades also require a
  valid session.
- **Physical actions.** Programming, loading, synthesis and attaching need a
  second confirmation in the page that names the board, the device and the
  image hash. The confirmation is a single-use token that lasts 60 s and is
  bound to the session, the board, the action and that exact text.
- **Local socket.** The TUI on the host uses `bench.sock` in the local
  directory. The socket is `0600`, and the daemon also checks that the peer
  is the same user. It needs no login.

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

Keyboard mode is a per-tab toggle. While it is off, the browser keeps its
shortcuts.

- **Events.** While it is on, each `keydown`/`keyup` `KeyboardEvent.code`
  becomes a Set-2 make or break code. These go out through the common
  [JTAG library](../jtag/SPEC.md), with one persistent bench session per
  board, into the [common Virtual JTAG endpoint](../../src/common/jtag/HAS.md).
- **Auto-repeat.** Browser auto-repeat is forwarded as repeated make codes,
  as a typematic keyboard does.
- **n2m.** n2m maps those codes to its joypad in RTL.
- **n2l.** The n2l console already drives this endpoint with its own
  persistent worker ([bridge mode](../n2l-console/SPEC.md#bridge-mode)). The
  bench uses its own session and never shares the cable with it.
- **Release.** Losing focus, hiding the tab, disconnecting or leaving
  keyboard mode sends a break code for every held key.
- **Errors.** A delivery error turns keyboard mode off, reports the library's
  error, and is never replayed.
- **RTL convergence.** Every project top takes input through the common
  endpoint and keeps no private JTAG keyboard tap. That RTL work is #616.

## Video

**Exact screen.** `tools/bench/decoders.py` decodes the configured project
`screen` format in `cfg/bench.json`. `video.py` uses #614's shared
`loader.session(board)` context, never a second UART owner. It reads only
live-readable windows, in aligned chunks no larger than 1024 bytes (and the
endpoint maximum), without hold/release. The loader checks identity and owns
transport poisoning/closure. Decoder support does not imply endpoint adoption.

- Formats: Hack LSB-first monochrome; Mario four LSB-first two-bit shades per
  byte; Doom byte indices plus the scanned RGB444 palette; Linux byte-per-cell
  text plus its downloaded 8x16 font and enable/IRGB controls. Format geometry
  and windows are validated before acquisition. Unsupported pairs stay disabled.
- These are live memory samples, not an atomic video-frame snapshot: a running
  design can change banks, palette, text or font during acquisition. No CPU hold
  is introduced to conceal tearing. Measured acquisition fps starts at zero
  until two samples exist; about 3 fps for n2d is accepted.
- One worker per board serves all subscribers. No frame queues accumulate;
  each socket has a one-second send bound, and a slow transport is disconnected.
  Last unsubscribe/disconnect cancels readback, draining outstanding synchronous
  UART I/O before returning the shared session. The boards remain independent.

The authenticated board WebSocket `/ws/boards/{board}` accepts:

| Request | Effect |
| --- | --- |
| `{"type":"screen-subscribe","enabled":true}` | Subscribe to text/metadata; send a current-generation cached sample if available, then live samples. `false` unsubscribes. |
| `{"type":"screen-refresh"}` | One acquisition; read-only, no confirmation. Existing `refresh` probes presence only. |
| Either request with `"frames":true` | GUI opts into RGB pixels; the TUI omits this flag. |

Text events are `{type:"screen",kind:"text",columns,rows,lines:[strings],fps}`;
pixel events are `{type:"screen",kind:"pixel",width,height,fps}`. Text contains
printable ASCII or spaces, with fixed rows/columns. For GUI requests, either
adds `frame:{width,height,encoding:"rgb24-base64",data}`. The canvas uses
RGB24 data, including actual font pixels; the TUI shows characters or pixel
fps and its GUI link, never images or webcam.

`{type:"screen-invalidated",reason}` clears display/cache; reasons are
`reprogram` (also project/image change), `detach`, `endpoint`, or `load`.
The loader awaits invalidation before reprogramming/loading. Generation checks
reject old in-flight reads. Subscriptions survive load/reprogram; detach cancels
them, so clients resubscribe on attach and socket reconnect. No cached screen
is replayed across invalidation. Callbacks never acquire or await the UART.
Errors are `{type:"error",action:"screen",category,error}`, with `unavailable`,
`busy`, or `read-failed`; they never disable keyboard mode. Failed endpoint
commands are not retried; only a new session transition permits acquisition.

**Webcam.** `camera.py` opens only the registered DE2-115 by-id device after
checking its sysfs name is `DV20 USB` and index is zero. There is no room-camera
fallback. `GET /api/boards/{board}/camera/stream` is authenticated MJPEG,
640x480 at at most 15 fps. One reader serves all viewers through single-frame
replacement queues; frames over 1 MiB or capture silence over two seconds fail.
Last viewer departure, detach, error and cancellation close and reap the owned
capture process; last-viewer release is within two seconds. Other holders are
refused, never stopped. Presence excludes only the live owned capture PID.

The daemon and [board-webcam](../../../.agents/skills/board-webcam/SKILL.md)
share a nonblocking per-user/device advisory lock, held through process reap.
While streaming, `GET /api/boards/de2-115/camera/snapshot` returns the latest JPEG
through the same authenticated API/local socket. Without an active frame it
returns HTTP 409; it never opens a second capture. Camera evidence is distinct
from exact memory readback. Physical acceptance remains firstmate-scheduled.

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
