# nand2linux console — product requirements

Project: nand2linux on the DE2-115 (its only board). The [console specification](SPEC.md) owns
device-facing behavior; the [shared-control contract](CONTROL.md) owns attached
CLI interaction. The [live contract](LIVE.md) owns relay framing and lifecycle.

## Problem and intended outcome

People need a visible console for FPGA bring-up, a real Linux command line,
actual VGA text, program builds and file transfers. Agents need structured
access to those same capabilities without interpreting terminal drawings or
simulating focus traversal. Separate automation implementations can disagree
with the UI about availability, ownership and completion.

One running application provides two interfaces: a human Textual TUI and a
local attached CLI for people or agents. Both operate the same backend state,
action handlers, capability checks, jobs and single hardware connection. The
human sees operations and results as CLI commands run. Existing standalone
hardware CLI/API consumers remain compatible; attachment never creates a
second serial owner.

## Users and workflows

- At the bench, the owner connects explicitly, follows bring-up state, sees the
  actual 80x30 VGA text, and types at the FPGA Linux shell using keyboard mode.
- From a terminal, a person or agent discovers and attaches to the visible TUI,
  inspects structured state, takes CLI control and invokes its application actions.
- Human and agent collaborate in one running session: either explicitly takes
  control while both remain free to inspect and navigate.
- A developer selects a checked source or data file, builds with the qualified
  SDK if needed, confirms publication and verifies the guest result/download.
- A person browses the host drop box and FPGA Linux side by side, checks files
  or folders on one side, and copies them to the other side's fixed Inbox.
  Existing names are reviewed together with a per-file replace, rename or skip
  choice; progress remains visible while the board is working.
- After a problem, the owner inspects a common action history and existing raw
  evidence, including what was rejected, which interface requested it and why.

## Product requirements

### Shared capabilities

All current application actions are exposed through shared handlers with finite,
discoverable names and argument schemas. This includes connection/sync/recovery,
checked shell interaction, bridge/relay display and input, bring-up pipeline,
monitor/loader actions, host and guest file workflows, builds, diagnostics,
settings and safe shutdown. An unavailable capability reports its actual reason;
physical or transport limitations are not hidden by a generic success response.

The CLI supports both an interactive attached shell and one-shot commands with
JSON results and meaningful exit status. Callers inspect application data rather
than widget positions. Selected presentation controls expose tabs, selections,
sections and following without requiring pixel coordinates or focus traversal.

### Discovery and attachment

A single live TUI is discovered automatically. Multiple live TUIs are listed
with enough context to select the intended checkout/terminal. Every attachment
stays bound to the selected process lifetime. The user does not normally type
an instance ID. Each run still has an internal identity for endpoints, jobs,
events and its own log directory. A stale attachment never silently targets a
new process. Closing the TUI closes its endpoint; background persistence is not
part of this version.

### TUI and CLI control

A prominent Control: TUI/CLI group identifies ownership. Opening it inspects
state; its explicit Take control action and the equivalent CLI command change
control. Either interface can take control explicitly without waiting for the
previous owner. CLI ownership belongs to its attached session, not to all CLI
clients collectively. Takeover invalidates the previous controller's mutation
authority and pending confirmations. Rejected old-owner actions remain visible.

Inspection and navigation are available in either mode. Actions changing board,
files, builds, connection, settings or application lifetime require current
control. There is no automatic expiry: CLI mode persists until explicitly
changed, with controller identity and last activity available in Control details. A restart starts
in TUI mode and invalidates all previous attachments.

Running operations continue across takeover. The new controller can request
safe cancellation. A busy or uncertain resource remains blocked; takeover never
forces a serial reset, bypasses quarantine, duplicates execution or clears an
ownership guard.

### Jobs and confirmations

Long operations return a job ID promptly, with status, bounded waiting,
cancellation and event following. Progress and final outcome appear in both
interfaces. A job is not complete merely because a worker was launched or a
packet was written. Cancellation reflects the actual protocol/worker outcome.

Actions that already require confirmation expose the same exact preview and
confirmation requirement to both interfaces. The agent can confirm its own
requested operation through the CLI. The preview identifies the resource,
consequences and relevant byte counts/digests. A changed controller, connection
or payload invalidates the pending confirmation. Ordinary read operations do
not acquire extra confirmation steps.

### Human visibility

The TUI reflects CLI actions, progress, results, rejections and relevant state
changes promptly. A readable activity view complements existing device output.
Automatic view changes follow CLI work only when the human is idle. Explicit
Follow mode is available, and human navigation suspends automatic following.
These presentation choices never change operation ownership or execute work.

The Terminal tab remains the operator console; the VGA tab renders actual
80x30 character memory, including safe non-printable rendering and explicit
fresh/stale state. Keyboard mode sends keys to the active supported Linux input
path until Ctrl-]; outside it, TUI shortcuts remain host controls. A small
terminal scrolls the full grid rather than hiding unavailable rows as success.

### Compact human layout

Three shared regions contain a row of bordered buttons three cells tall, one-line RX/TX/status
and one-line tabs. Five related status groups (FPGA, UART, Linux, VGA, Build)
retain all existing facts and actions through inspection-first popups. Doctor,
Settings, Help and Quit have distinct scrollable buttons. Control remains pinned
and identifies TUI/CLI ownership; its popup owns Take control, Follow and
Activity. Fixed `<` and `>` arrows reveal every offscreen button, disable at
their endpoints and do no device work. Unavailable actions remain visible with
their current reason. Status uses text/glyphs as well as colour.

Remove redundant chrome and empty reserved rows. Terminal retains one compact
command line. VGA retains one-line freshness/FPS telemetry beside three-row
Start/Stop mirror and Keyboard on/off buttons, with details in its popup. All
visible action buttons, including Files, Build and popup buttons, use three rows.
The Terminal/Files/Build/VGA tab bar also uses three-row bordered targets with
a clear selected-tab highlight; existing mouse and keyboard navigation stays available.
Preserve the actual full VGA grid,
including blank rows. One context-sensitive shortcut line remains at the bottom.
Errors highlight the affected group and occupy the existing status line, with
full detail in the popup. These are layout/access changes only: existing device
behavior, Files/Build workflows, ownership, confirmations and CLI remain unchanged.

### Files and Build workflow

The Files tab is a two-pane browser: Host drop box on the left, FPGA Linux on
the right. A person navigates the source side and checks several files or
folders. Selecting in one pane clears selection in the other. Copy actions
point visibly toward the fixed destination: the drop-box root or a writable
FPGA Inbox. `/host` remains internal staging. The tab uses **Copy**, not
**Sync**: copying does not compare whole trees or delete destinations.
Separate Delete requires exact approval; bounded text/hex preview works on
either side.

Opening Files never pauses VGA. **Browse FPGA** explicitly starts the live
file service, pausing VGA until Files is left. If Linux is busy, it stops with
a plain instruction to return to the shell. A copy without name collisions
starts immediately. Collisions produce one review list with a replace, rename
or skip choice per file; changed inputs invalidate approval. A second copy
waits for the first. Leaving Files during a copy waits for its terminal result
and checked bridge handback.

Build offers **Sources / Ready to copy** as shortcuts in one identical,
navigable filesystem browser. Ready is a dedicated generated directory. Each
successful build preserves its dated, clearly named executable and all previous
versions, then selects the new executable in Ready. Existing saved artifacts
remain accessible. Any compatible static FPGA ELF can be selected without app
build history; its exact bytes and target compatibility must validate before
Copy. Editing unrelated source files does not invalidate an executable.
Selection and pre-Copy validation run in bounded background jobs. Rejected
selection preserves prior state; changed executable bytes invalidate stale
receipts. Copy and confirmed Run remain separate current-session operations.
Copy estimates remain unavailable until comparable completed uploads calibrate
them; they describe payload transfer only, excluding approvals and setup.

Both shortcuts use one prominent full-width file browser, initially at repository
`src/nand2linux/sw/demos`, with the complete current directory path and
**Up / Browse** navigation above it. Directories, custom regular C sources and compatible executables
use this same browser independently of Files. Selecting an actual catalog
source retains Aquarium, Donut, Matrix, Snake or Tetris metadata and defaults;
a custom file with the same name does not inherit them. Selected description,
controls and source identity appear below the browser across the full width.
Compact **Source / Details** buttons open read-only previews that close with
Q, Esc or Close. Action buttons use natural widths and three-row click targets;
the browser grows with available height and the whole pane scrolls on narrow
or short terminals so all content and actions remain reachable. **Build** plans
the latest source and compiles in one action, with persistent progress, errors and diagnostics;
optional Details exposes the plan and artifact. Selecting a source or detecting
changed bytes invalidates previous build/copy eligibility. Catalog recommended
animation arguments use one-second frames for the sampled mirror; Snake uses 0.2 s ticks because it
applies a key only on its next tick, with 1500 frames so a game still lasts about five minutes. Game controls and arguments are
shown before execution.

A successful local compile offers **Copy to FPGA**
but never copies or runs automatically. Copy and Run each offer one confirmation:
pause active VGA, check Linux shell, perform the selected action, and restore
prior mirroring. A stopped mirror stays stopped. Prior keyboard activity does
not silently disable these actions. The dialog explains that a shell check may
reach a program still owning input; it never interrupts or retries that program.
Failure stops preparation, preserves actual receipts, and explains the next
step. Existing-file replacement remains a separate decision. Build Copy closes
its temporary Files interval automatically; Run closes an idle Files interval
before delivery. Independent Files browsing retains its explicit controls.
After a verified executable copy, Run shows the exact command and arguments for approval, then sends it and Enter
through the host keyboard only while the Linux shell route is checked ready.
The checked route is the existing UART `/key` input operation after exact
`/sync`; a VGA sample helper or bridge is not required. The receipt says
**command sent** only when that input operation returns the exact byte count;
program completion needs separate evidence.
The detailed Files contract is in [FILES](FILES.md).

### Action history

Action progress uses measured numeric counters where available, otherwise an
indeterminate bar and phase; estimates never become invented percentages.
Build, Copy/load, Run startup and pipeline actions expose honest completion,
failure and cancellation through the same CLI/TUI jobs.

Every running TUI has a separate structured log. Activity displays newest
commands first with stable sequence ordering and related details together.
The audit/event cursor stream remains chronological. Q, Esc and Close remain
visible exits. Record button/shortcut or CLI
command attempts, their common action, source and caller, acceptance/rejection
reason, confirmation lifecycle, job progress/outcome, control changes and
relevant state changes. Correlation distinguishes interaction from execution.

Logs have bounded size/retention and support readable TUI inspection and CLI
following. Missing retained history is explicit and recoverable through a fresh
snapshot. Never place credentials, confirmation secrets, arbitrary key/paste
content or file contents in the activity log. Reference safe metadata and
existing evidence artifacts instead. Logging must not stall serial processing
or hide a failure; its own failure is visible.

### Existing device guarantees

Setup performs no implicit device access. Connecting does not mean that an
image is programmed, Linux is running or display input works. State distinguishes
connection, verified protocol mode, health, capability and historical artifact
provenance. Native and guest uncertainty remain persistent where their existing
contracts require it.

The UART bridge reads actual VGA character memory; independent persistent JTAG
carries supported host keyboard input alongside the real PS/2 keyboard. Slow or
unavailable JTAG must not stall read-only VGA acquisition. Unconfigured input is
clearly unavailable without a UART keyboard fallback. Full-frame acquisition targets a
median at most 150 ms over 100 consecutive frames at 500000 baud and unchanged
16 ms FTDI latency, with 100 ms as the aim. Report p95/max and measurement
boundaries; transport receipt, UI delivery and visible remote output are distinct.
Only complete validated frames replace the previous display, with no frame backlog.
Files mode pauses bridge activity,
uses the selected [mailbox or legacy relay service](../../src/nand2linux/hostbridge/HAS.md#mailbox-files-service),
and restores the bridge only after verified service closure. Both provide
browse, preview, copying and confirmed deletion through the same file handlers. Child execution is explicit. Host-owned `/host` remains a
readonly,noexec view of verified host publication; applications copy out before
execution. Publication is no-replace and checked by digest, not inferred from
mailbox consumption. Upload, run, RAM loading and boot entry remain distinct.

SDK builds are local and reproducible using the qualified compiler/sysroot.
The console does not install a toolchain silently or compile on the FPGA.
The checked-in drop box is the normal host selection directory; the documented
explicit scripting override remains available. Read-only local previews remain
bounded, with control bytes escaped and binary/truncated/stale content labelled.

Synthesis, programming, monitor, matched loader admission and once-only warm
reset retain their exact existing inputs, timing/ownership boundaries and
confirmation rules. Source tests are not physical qualification. No automatic
reset, blind retry or unverified recovery is introduced by attached control.

Doctor retains its bounded credential-free diagnostic bundle and existing
crewmate workflow. Attached control exposes the same diagnostic capability
without creating another hardware owner or silently expanding authority.

## Bring-up path rule

The bare-metal [monitor](../../src/nand2linux/monitor/HAS.md) runs before Linux
on a fresh bitstream or after RTL changes to devices, memory, interrupts or the
host bridge. It provides fast SoC diagnostics with per-check PASS/FAIL and a
verified report digest; it does not replace Linux, its drivers or end-to-end
acceptance. Monitor entry requires the existing unknown/loader admission,
leaves mode monitor and does not return to the boot ROM. A later Linux load
requires an explicit reset or reprogram, never a hidden transition.

## Host bridge path rule

When PING establishes bridge support, the bridge is the default for raw VGA
memory with separate JTAG keyboard input; the explicitly selected legacy terminal
relay retains its own protocol. Filesystem
semantics use the Linux protocol and its verified file service. The console
owns the bridge token and requires checked release before handing the same
wire to another protocol. Mailbox consumption alone never proves publication.

## Synthesize input rule

A stale configured boot directory is identified by the differing recorded and
current input digests. The console offers rebuilding a fresh stamped directory
with the existing builder, selecting it and synthesizing while preserving the
old directory. The staging owner refuses stale inputs; an obsolete setting
must not leave the user without this supported path forward.

## Non-goals

A network service, separate persistent daemon, general RPC framework, arbitrary
host eval/exec, second UART owner, agent screen scraping, RTL/clock/kernel changes,
new board protocols, automatic hardware programming and synthetic VGA evidence
are outside this interface change. Local OS permissions identify the user;
this is not a sandbox against another process already running as that same user.

## Acceptance

1. Every current TUI capability is inventoried and reachable through its common
   CLI action or reports the same explicit unsupported condition.
2. Real CLI subprocesses attached to a live deterministic Textual application
   prove visible state changes, source-tagged history and shared device ownership.
3. Takeover, stale attachments, restart, pending confirmations, long jobs,
   cancellation, rejected/busy operations and event-gap recovery are exercised.
4. Endpoint permissions, malformed/oversized requests, bounded storage, redaction,
   log failures and slow-client behavior have meaningful failure tests.
5. Existing device, file, SDK, loader and UI regressions remain passing. Any
   physical campaign identifies the exact running code/artifacts and distinguishes
   board observations from deterministic/software evidence.

6. Headless mouse/keyboard tests prove every existing action remains reachable,
   group opening is read-only, narrow layouts retain pinned Control and working
   endpoint arrows, every visible action button occupies three rows, disabled
   reasons reflect current gates, and Files/VGA content remains scrollable.
