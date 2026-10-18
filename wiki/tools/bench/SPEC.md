# Board bench

The bench is one clean, unified program on the lab host for working with the
FPGA boards. One daemon serves two views of the same state: a browser GUI on
the LAN and a terminal TUI. From either view, the owner can:

- choose a project and an image;
- program the board;
- load the program;
- play or type with the host keyboard;
- watch the screen.

Each view has one tab per board, the DE2-115 and the DE10-Lite, and both
boards can be live at the same time. The views differ only in what a
terminal can draw (see [Views](#views)).

Every project is handled the same way, through two common hardware endpoints
that each project's board top instantiates:

| Endpoint | Cable | Jobs |
| --- | --- | --- |
| [JTAG keyboard](#keyboard) | USB-Blaster | Input |
| [UART memory endpoint](#uart-memory-endpoint) | UART | Loading and screen readback |

Projects contribute data, not code paths. That data is:

- which boards they run on;
- the memory map;
- the load map;
- the screen format.

The bench does not call the projects' own host tools. Those tools, including
the [n2l console](../n2l-console/SPEC.md), remain independent and are left
unchanged.

Delivery is tracked by issue #611. Physical acceptance is a board run
scheduled by the firstmate. No unit test, plan or simulation in this page
counts as physical evidence.

## Outcomes

1. The owner opens the bench from another LAN machine in a browser, or in
   a terminal on the host, and logs in. They see
   one tab per registered board, each with the real presence of its cable,
   device, UART and camera.
2. In a board tab the owner:
   - picks a project supported on that board;
   - picks an admitted image for that device;
   - confirms programming;
   - loads the program through the UART memory endpoint.

   Each step reports the real result.
3. In keyboard mode, held host keys reach the running design over JTAG
   exactly as a PS/2 keyboard's make and break codes would, for every
   project.
4. The tab shows the project's exact screen, read through the UART memory
   endpoint without pausing the CPU. The DE2-115 tab also shows a live
   webcam view of the board and its VGA monitor.
5. The owner queues a Quartus build. It runs as one host-wide job under the
   host memory gates. Only an image that passes its project's build gates
   becomes programmable.

Not in scope:

- internet exposure;
- multiple users or roles;
- VGA capture cards;
- a DE10-Lite camera;
- a Node or SPA toolchain;
- parallel fits;
- the n2l console's file transfer, Doctor and SDK builds;
- retiring any existing project tool.

## Boards and projects

| Project | DE2-115 | DE10-Lite | Input to the design | Screen |
| --- | --- | --- | --- | --- |
| n2t | yes | no | PS/2 | 512x256, 1 bpp |
| n2m | yes | yes | joypad, mapped from PS/2 keys in RTL | 160x144, 2 bpp |
| n2d | yes | yes | PS/2 | 320x200 indexed |
| n2l | yes | no ([platform](../../src/nand2linux/platform/HAS.md)) | PS/2 | 80x30 text |

The table states which boards each project's RTL supports. It does not mean
the bench flow is available there. A project and board pair becomes usable
in the bench only once that board top instantiates both endpoints and its
`cfg/bench.json` entry is present. Until then the tab lists the pair as not
adopted.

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

`workdir/bench/actions.jsonl` (`0600`) records allowlisted metadata only:

- time;
- action name, from a closed list;
- board, project and image SHA-256;
- the result or rejection category, from a closed list.

A value outside its list or format is refused, not written. The log never
records any of these, including inside a rejection or error text:

- passwords, password hashes, session cookies or confirmation tokens;
- key events or typed text;
- screen or memory contents;
- file contents or loaded data;
- free-form arguments.

Negative tests prove that each excluded class is absent.

## Programming

The catalog for a project on a board lists Quartus images together with
their bench receipt. Each image is
`workdir/bench/images/<project>/<board>/<sha256>/<name>.sof`, with its
`receipt.json` beside it. The [synthesis queue](#synthesis) writes the
receipt only after the project's own build flow passes its gates. The
receipt (`schema_version` 1) records:

- project, board and device;
- source commit (full SHA);
- the image file name and its SHA-256;
- the gate verdict, with the flow's exit status and the checks applied;
- the flow arguments and the job id.

Admission rules:

- An image is programmable only when its receipt validates: it exists, its
  hash matches the file, its device and board match the tab, and its verdict
  is pass.
- An image without a valid receipt is listed as unverified and cannot be
  programmed from the bench.

Programming runs `quartus_pgm -c <registered cable> -m jtag` on the admitted
file and streams its output. Its exit status is the result.

## UART memory endpoint

A new common RTL block, `src/common/rtl/`, owns its own HAS and DV (#617).
Each project's board top instantiates it and connects it to the project's
bus as a bus master. The block offers these commands:

| Command | Effect |
| --- | --- |
| hold / release | Holds the CPU in reset, or releases it. Memory and VGA scanout keep running. |
| write | Writes a block of memory. Loading uses this while the CPU is held. |
| read | Reads a block of memory while the CPU runs, by arbitrating for bus cycles without stalling it beyond the project's stated limits. Screen readback uses this. |
| identify | Returns the project, endpoint version and window map, so the bench can refuse a mismatched image. |

The common block owns the framing, integrity check and arbitration contract.
It shares the UART with the project's other traffic as defined there.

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

One queue serves the whole host, and at most one job runs. A per-user host
lock (`/tmp/n2a-bench-synthesis-<uid>.lock`) also serializes independent
daemon instances; a waiting instance shows why and rechecks the start gate
after acquiring the slot. The lock is held through process cleanup. The
bench also holds `/tmp/n2l-quartus.lock` unless the flow declares
`quartus_lock: "flow"` and owns that lock itself (n2t); this avoids nested
lock deadlock while coordinating existing command-line builds.
`tools/bench/synthesis.py` implements it.

- **Jobs.** A job names a project, a board and a commit. The commit is a SHA
  or ref name that the bench's repository resolves to a full SHA. The
  confirmation text names the project, board, device and that SHA. A job
  runs the pair's declared flow, the project's own Quartus build, unchanged.
  It runs in `workdir/bench/jobs/<id>/tree`, a shared clone of that commit.
  The tree is a git checkout because some flows record `git rev-parse HEAD`
  and refuse a dirty tree. The job's log is `workdir/bench/jobs/<id>/job.log`.
- **Flows.** The `synthesis` entry of a project and board pair in
  `cfg/bench.json` is data, not code:
  - `argv`: the project's build script below `src/`, run with the bench's
    Python from the tree root, and its arguments;
  - `sof`: the image path below `workdir/`;
  - `checks` (optional): evidence values the flow writes, each a JSON file
    below `workdir/`, a key and the value it must equal.

  | Pair | Flow |
  | --- | --- |
  | n2t, DE2-115 | `n2t_quartus.py build`, then `compile.json` `timing_met` and `family_override_applied` must be true, because this flow exits 0 when timing fails. |
  | n2m, both boards | `n2m_quartus.py --board <board>`. |
  | n2d, both boards | `quartus.py --board <board>`. |
  | n2l, DE2-115 | None. n2l has no gated command-line build yet (#634). The tab shows "no bench synthesis flow". |

- **Start gate.** A job starts only when the host start gate in
  `cfg/bench.json` passes. Defaults: 2 GiB `MemAvailable`, 4 GiB free swap,
  15 GiB free disk below `workdir/bench/`. Until then the job waits and
  shows the observed values. It re-reads them every 15 s. The gate is
  checked before the export, and nothing is ever killed to pass it.
- **Limits.** The flow's own timeouts, locks and timing gates apply
  unchanged. The bench adds no timeout.
- **Tools.** A flow inherits the daemon's environment, so it finds Quartus
  the way it does from a shell: through `PATH`, `QUARTUS_SH` or
  `QUARTUS_BIN`. A flow that cannot find Quartus exits nonzero, and the job
  fails.
- **Progress.** Every tab shows the host-wide queue: each job's state
  (`queued`, `waiting`, `exporting`, `running`, `checking`, `passed`,
  `failed` or `cancelled`) with its reason, the elapsed time, and the
  Quartus stages finished so far. Finished stages are read from the
  `output_files/*.{map,fit,asm,sta}.rpt` reports the flow has written. The
  flow's output streams to the tab live. A newly opened tab receives the
  latest jobs' recent lines, and `GET /api/synthesis/<id>/log` returns a
  whole log.
- **Results.** A job passes only when all of these hold:
  - the flow exited 0;
  - its SOF exists;
  - every declared check holds.

  Only then does the bench copy the SOF to the [catalog](#programming) and
  write its receipt, receipt last, and remove the exported tree. Any failed
  gate leaves the tree and the log but writes no receipt, so it produces no
  programmable image.
- **Cancel.** Every process a job starts carries the job's random tag in its
  environment (`N2A_BENCH_JOB`). The flow's tools inherit it, even when
  they start their own process groups. Cancel stops exactly this user's
  processes that carry the tag:
  1. SIGSTOP, repeated until a scan of `/proc` finds no new process, so
     none can start an untracked child;
  2. then SIGKILL.

  The bench never signals any other process. Stopping the daemon cancels
  the running job the same way. Cancelling a queued or waiting job only
  removes it from the queue.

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

These tests use no hardware:

- registry validation and the IDCODE re-check against recorded `jtagconfig`
  output;
- ownership and per-cable and per-UART serialization;
- login, logout and expiry closing sockets, `Origin` and rate-limit
  behavior, and local-socket permissions;
- both views against one fake daemon state, including the TUI's text-screen
  rendering and its pixel-screen fallback;
- action-log redaction negatives;
- receipt admission;
- key-to-Set-2 mapping and release-all, with a fake JTAG transport;
- the loader and readback against a fake endpoint, including a
  multi-segment load that sees no release before every segment verifies, and
  a later-segment failure that leaves the CPU held;
- decoders against recorded screen dumps;
- camera open and release against a fake capture device;
- queue ordering, gate waiting and cancellation, with fake processes: fake
  Quartus flows in a temporary repository, a gate failure that leaves no
  receipt, and a cancel that kills a tool in its own session while an
  untagged process survives.

The daemon's tests live in `tools/bench/tests/`: the standard-library core
(registry, presence, ownership, login primitives, action log) and the aiohttp
service. The endpoint itself has Verilator tests owned by its HAS and DV. Each
sub-issue of #611 adds its tests to `cfg/regression.json`. Physical
acceptance is one session with both boards live: program, load, keyboard and
screen on each, plus webcam evidence on the DE2-115.
