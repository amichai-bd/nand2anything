# Board bench

One web application on the lab host. From a browser on the LAN, the owner can
run any nand2x project on either connected board:

- choose a project and an image;
- program the board and load the program;
- play or type with the host keyboard;
- watch the screen.

There is one browser tab per board, the DE2-115 and the DE10-Lite, and both
can be live at the same time. The bench is a front end over the projects'
existing tools and keeps their contracts intact. It owns only these:

- the board registry;
- device ownership;
- login;
- the browser protocol;
- the host-wide synthesis queue.

Delivery is tracked by issue #611. Physical acceptance is a board run
scheduled by the firstmate. No unit test, plan or simulation in this page
counts as physical evidence.

## Outcomes

1. The owner opens the bench from another LAN machine and logs in. They see
   one tab per registered board, each with the real presence of its cable,
   device, UART and camera.
2. In a board tab the owner:
   - picks a project supported on that board;
   - picks a SOF built for that device;
   - confirms programming;
   - loads the project's program.

   Each step reports the real exit result.
3. In keyboard mode, held host keys reach the running design over JTAG
   exactly as a PS/2 keyboard's make and break codes would, for every
   project.
4. The tab shows the project's exact screen, read back over UART without
   pausing the CPU. The DE2-115 tab also shows a live webcam view of the
   board and its VGA monitor.
5. The owner queues a Quartus build. It runs as one host-wide job under the
   host memory gates, streams progress, and adds its SOF to the catalog only
   when the project's own gates pass.
6. The n2l tab offers the n2l console's actions. The console's Textual TUI
   and its attached agent CLI keep working against the same single owner.

Not in scope:

- internet exposure;
- multiple users or roles;
- VGA capture cards;
- a DE10-Lite camera;
- a Node or SPA toolchain;
- parallel fits;
- project behavior beyond what the projects' own tools already expose.

## Boards and projects

| Project | DE2-115 | DE10-Lite | Program load | Input to the design | Screen |
| --- | --- | --- | --- | --- | --- |
| n2t | yes | no | none: the program is the ROM inside the SOF ([n2t console](../n2t-tui/SPEC.md)) | PS/2 via the common endpoint | 512x256 1 bpp |
| n2m | yes | yes | [n2m board](../n2m-board/SPEC.md) `load` | joypad, mapped from PS/2 keys by the existing translation | 160x144, 2 bpp |
| n2d | yes | yes | [n2d play](../n2d-play/SPEC.md) stream load | PS/2 ([n2d JTAG keyboard](../n2d-jtag-keyboard/SPEC.md)) | 320x200 indexed |
| n2l | yes | no ([platform](../../src/nand2linux/platform/HAS.md)) | the [n2l console](../n2l-console/SPEC.md) bring-up pipeline | PS/2 via the common endpoint | 80x30 text |

The owning tool pages define each project's baud rate, wire protocols and
board images. The bench calls those tools and does not copy their numbers.

## Daemon

`bin/bench` starts `tools/bench/`, a Python asyncio daemon that serves a
plain HTML/JS page and one WebSocket per browser tab. There is no build step.
It is the only process that opens a registered board's devices while that
board is attached.

### Registry

| Source | Holds |
| --- | --- |
| `cfg/bench.json` (committed) | The board kinds and their JTAG IDCODEs (DE2-115 `020F70DD`, DE10-Lite `031050DD`); which projects each board supports; the project adapter modules; the synthesis start gate. |
| `~/.config/nand2anything/bench/` (local, never committed) | Per-machine device identities for each board: the USB-Blaster bound by USB port path, the UART as a `/dev/serial/by-id` path, and the camera as a `/dev/v4l/by-id` path. Also the TLS key and certificate, the password hash, and the bind address and port. |

A device is never chosen by enumeration order or by discovery. Before every
physical action the daemon re-checks that the cable's `jtagconfig` chain
shows the registered IDCODE. A missing, busy or mismatched device leaves its
tab visible, shows the observed reason, and disables the dependent actions.

### Ownership

- **Attach.** A board is attached explicitly from its tab. Attaching takes
  that board's cable, UART and camera, and fails without side effects if any
  other process holds one of them.
- **Detach.** Detaching closes every session on that board. The project CLIs
  and agents can then use the board again.
- **One cable, one user at a time.** Programming and the JTAG keyboard share
  a cable, so the daemon serializes them per cable. Keyboard mode closes its
  session before programming and reopens it afterwards. The two boards never
  share a lock.
- **Never kill other work.** The daemon never kills a process it did not
  start.

### Login

The bench is reachable on the LAN only, and only over HTTPS.

- **Startup.** The daemon refuses to start until a password hash
  (`bin/bench --set-password`, scrypt) and a certificate exist in the local
  directory.
- **Sessions.** One user. Session cookies are `HttpOnly`, `Secure` and
  `SameSite=Strict`, and expire after 12 hours.
- **Logout.** Logout ends the session on the server.
- **Failed logins.** Failed logins are rate limited.
- **WebSockets.** WebSocket upgrades require a valid session and a matching
  `Origin`.
- **Physical actions.** Programming, loading, synthesis and attaching need a
  second confirmation in the page that names the board, the device and the
  file hash.
- **Action log.** Every action is logged to
  `workdir/bench/actions.jsonl`: the requester, arguments, result and
  rejection reason.

## Programming

The SOF catalog for a project on a board lists the images produced by that
project's own Quartus tool, with each image's device, commit and timing
status taken from the tool's receipt. Images are found in the main checkout's
and the worktrees' `workdir/`, and among saved builds.

- An image with no receipt is listed as unverified.
- An image for a different device is refused before `quartus_pgm` runs.
- Programming runs `quartus_pgm -c <registered cable> -m jtag` and streams
  its output. Its exit status is the result.

Program load runs the project adapter's documented load path (see the table
above) on the attached UART. Adapters live in `src/<project>/tools/` and
declare:

- the boards they support;
- catalog roots;
- the load command;
- the input mapping;
- the screen decoder and readback endpoint.

The bench never adds a load or wire protocol of its own.

## Keyboard

Keyboard mode is a per-tab toggle. While it is off, the browser keeps its
shortcuts.

- **Events.** While it is on, each `keydown`/`keyup` `KeyboardEvent.code`
  becomes a Set-2 make or break code. These go out through the common
  [JTAG library](../jtag/SPEC.md), with one persistent session per board,
  into the [common Virtual JTAG endpoint](../../src/common/jtag/HAS.md).
- **Auto-repeat.** Browser auto-repeat is forwarded as repeated make codes,
  as a typematic keyboard does.
- **n2m.** n2m receives its existing joypad translation.
- **n2l.** n2l moves its host keyboard path from the UART relay to this
  endpoint, so the shell sees ordinary PS/2 input.
- **Release.** Losing focus, hiding the tab, disconnecting or leaving
  keyboard mode sends a break code for every held key.
- **Errors.** A delivery error turns keyboard mode off, reports the library's
  error, and is never replayed.
- **RTL convergence.** Every project top takes input through the common
  endpoint and keeps no private JTAG keyboard tap. That RTL work is #616.

## Video

**Exact screen.** A common RTL reader (#617) returns the project's screen
memory over UART without involving or pausing the CPU.

- The adapter's decoder turns each read into an RGB canvas frame, sent over
  the tab's WebSocket.
- The rate is whatever the link allows, and the measured rate is displayed.
  About 3 fps for n2d is accepted.
- Until a project adopts the reader, its tab offers that project's existing
  snapshot path, marked as pausing where it pauses, or the camera only.
  Existing snapshot paths: [n2t screen](../n2t-tui/SPEC.md#screen),
  [n2m frame snapshot](../n2m-board/SPEC.md#frame-snapshot),
  [n2d capture](../n2d-capture/SPEC.md), and the n2l console's VGA text.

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

One queue serves the whole host, and at most one job runs.

- **Jobs.** A job names a project, a board and a commit. It runs that
  project's own Quartus tool in an exported tree below `workdir/bench/`.
- **Start gate.** A job starts only when the host start gate in
  `cfg/bench.json` passes. Defaults: 2 GiB `MemAvailable`, 4 GiB free swap,
  15 GiB free disk. Until then the job waits and shows why.
- **Limits.** The tool's own timeouts and timing gates apply unchanged.
- **Results.** Progress and logs stream to the tab. A failing timing gate
  produces a log but no catalog entry.
- **Cancel.** Cancel stops only the bench's own job's process group.

## n2l console

The daemon becomes the single owner of the
[n2l console](../n2l-console/SPEC.md) backend: its session, actions, jobs
and Doctor. The console's control contract stays the API.

- The Textual TUI and the attached agent CLI connect to the daemon-hosted
  backend and keep their behavior.
- The n2l tab shows the console's actions with their existing confirmations.
- The console specification is updated in the same PR (#619).

## Failures

| Condition | Behavior |
| --- | --- |
| No password or certificate | The daemon exits nonzero with the setup command. |
| Device absent, busy or IDCODE mismatch | The tab shows the observed reason and its physical actions stay disabled. |
| SOF for the wrong device | Refused before programming. |
| Programmer, loader or tool failure | The real exit status and log tail are shown, with no retry. |
| JTAG delivery error | Keyboard mode turns off and the error is shown. Held keys are not replayed. |
| Camera unavailable | The camera pane shows the reason. The rest of the tab works. |
| Start gate blocked | The job waits and shows the gate values. Nothing is killed. |
| Session expired | The WebSocket closes and the page returns to login. |

## Tests

These tests use no hardware:

- registry validation and the IDCODE re-check against recorded `jtagconfig`
  output;
- ownership and per-cable serialization;
- login, session, `Origin` and rate-limit behavior;
- catalog filtering by device and receipt;
- key-to-Set-2 mapping and release-all, with a fake JTAG transport;
- decoders against recorded screen dumps;
- camera open and release against a fake capture device;
- queue ordering, gate waiting and cancellation, with fake processes.

Each sub-issue of #611 adds its tests to `cfg/regression.json`. Physical
acceptance is one session with both boards live: program, load, keyboard and
screen on each, plus webcam evidence on the DE2-115.
