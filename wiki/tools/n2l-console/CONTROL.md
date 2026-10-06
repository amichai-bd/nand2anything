# Shared TUI and attached CLI control

For command examples and human handoff, start with the
[agent CLI quick guide](AGENT-CLI.md).

## Contract and scope

The [console PRD](PRD.md) owns product requirements. This page owns local
application control; [SPEC](SPEC.md) continues to own the device protocols,
serial ownership, loader admission, relay lifecycle and file publication.
An attached client never opens a serial port or replaces those contracts.

The Textual application hosts the controller and local endpoint in its own
process. The TUI and attached CLI are peers above one action dispatcher,
one authoritative application state, and the existing device Session.
Closing the application ends its endpoint. There is no background daemon,
network listener, second hardware owner, arbitrary Python evaluation, or
general-purpose host command execution endpoint.

## Users and interaction

A person or agent can use an interactive attached shell or separate CLI
invocations. Discovery selects automatically only when exactly one live
instance exists. With multiple instances, discovery shows checkout, terminal
when known, process identity, start time and mode; the caller selects one.
A run identifier is internal bookkeeping and an optional disambiguator, not
something a caller must copy for ordinary single-instance use.

Attachment is bound to that exact process lifetime. A client never silently
retargets a restarted application or another checkout. Closing a CLI shell
neither quits the TUI nor cancels application jobs. Exiting the TUI follows
its existing safe shutdown rules, including refusing unresolved live owners.

## Shared actions and capability parity

Every user-facing application capability has a stable action name, structured
arguments and a common handler. Buttons, shortcuts, command input and CLI
requests use the same validation, availability checks and execution path.
Availability is checked again at execution; discovery is descriptive, not
permission to bypass a changed state. Unsupported actions are explicit and
include the existing hardware/transport limitation; they never fake success.

The action inventory covers:

| Area | Required capabilities |
| --- | --- |
| Connection | Configure, connect, disconnect, passive recovery, sync, listen and checked shell operations |
| Bring-up | FPGA detection, synthesis, programming, monitor, loader planning/loading/entry and supported reset planning |
| Display and input | Bridge probe/start/return, relay start/return, actual VGA state, bounded keyboard input and guest interrupt |
| Files | Start/finish Files, two-pane browse/selection, bounded preview, directional copy to fixed destinations, exact conflict choices, confirmed deletion, progress/receipts and cancellation |
| Local build | SDK configuration/validation, source selection, build plan, build, diagnostics, artifact identity, cancellation, explicit Copy to FPGA and confirmed checked-shell Run |
| Diagnostics | Pipeline state, current errors, Doctor bundle/action and existing evidence locations |
| Presentation | Tabs, file selection, activity/history, follow mode and control button |
| Lifecycle | Attachment, discovery, control takeover, confirmation/rejection, job status/wait/events and safe application quit |

The [action contract](ACTIONS.md) defines the finite names, arguments and UI
entry-point mapping. The runtime registry exposes that contract with current
availability through capability discovery. Tests compare actual
TUI entry points with registry coverage so a newly added button cannot silently
become unavailable through the CLI. Existing low-level device CLI commands
remain compatible but are distinct from attachment to a running application.

## Control ownership

The application starts in **TUI mode**. Both interfaces may inspect state and
navigate without taking control. Actions affecting the board, connection,
files, builds, settings or application lifetime require current control.
The pinned three-row Control: TUI/CLI button opens inspection only. Fixed
`<` and `>` buttons navigate other three-row controls without changing device
state, and Doctor's top button only opens its explicit-action review popup.
The Control popup's Take control action and the CLI control command use the
same takeover operation. Either side may explicitly take control without approval from the
previous controller. The UI always shows the mode; the Control popup shows the controller label
and last activity alongside Follow and Activity access. CLI ownership has no lease, expiry or heartbeat requirement.

Each takeover advances an ownership generation. CLI ownership belongs to a
specific attachment, not every terminal knowing the endpoint. Old attachments
can still inspect but cannot mutate until they explicitly take control again.
Repeated ordinary commands never reacquire control implicitly. Taking control
invalidates all unexecuted confirmations and stale callbacks from the old
owner. Safe ownership release to TUI is also explicit and recorded.

An active operation belongs to the application. Takeover does not interrupt,
replay or restart it; the new controller can request cancellation through its
existing safe mechanism. Conflicting operations remain rejected while the
resource is busy. There is no implicit queue of device commands. A cancelled
job is not reported stopped until the underlying worker acknowledges stopping;
uncertain handback remains faulted or quarantined exactly as before.

Restart creates a new run identity, starts in TUI mode, and invalidates all old
attachments, generations and confirmation tokens. Native and guest quarantine
records retain their existing independent persistence and are never cleared by
a UI restart or control takeover.

## State and concurrency

State is application data rather than a serialized widget tree: connection,
mode, health, device/transport capability, pipeline status and provenance,
active jobs, pending confirmations, file/build selections and receipts,
actual display freshness, control state and presentation state.

Requests affecting state execute on the application's event-loop thread.
Socket I/O runs separately and never directly touches Textual widgets or the
serial transport. Existing bounded workers perform long operations and report
completion back to the same controller. Return and Finish remain active until
the original bridge/relay worker supplies a matching handback receipt. Bridge
Return runs a bounded sync only if checked idle-shell provenance survived the
bridge interval without keyboard input. Foreground Run or any transmitted bridge
input leaves shell mode unknown: Return reports released ownership and unobserved
program exit, with no automatic shell probe. The operator must observe a prompt
before explicitly requesting Sync. A failed authorized sync preserves the
successful bridge-release evidence. Files requires the user to exit
foreground programs to the shell prompt before starting; no automatic interrupt
or retry is sent. Async job events retain the admitting caller across takeover. Snapshot publication is atomic with
respect to dispatch. Each observable state change advances a revision.

A snapshot includes protocol version, run identity, revision, latest event
sequence, control, state, jobs and available actions. Optional expected-revision
preconditions reject stale writes explicitly. Generation and confirmation
checks remain mandatory regardless of an expected-revision argument. Frequent
VGA frame refreshes must not create an unusable stream of control conflicts;
resource-specific preconditions identify the state an action actually relies on.

## CLI and protocol surface

The client entry point is `python3 -m src.nand2linux.tools.n2l_console_cli`.
Discovery probes each private endpoint with a two-second deadline. A timeout
returns `timeout` rather than silently treating a potentially live instance as
absent or selecting another instance. Retry is explicit.
Its commands are `discover`, `attach`, `state`, `capabilities`, `take-control`,
`action NAME JSON`, `confirm TOKEN`, `jobs`, `job ID`, `events`, and `shell`.
`--instance` selects among ambiguous live instances; `--session-file` selects
private saved attachment state for successive one-shot calls. `job ID --wait`
waits without blocking the application. The shell holds one attachment for its
lifetime and uses these same operations. JSON output is the automation contract.

Protocol v1 uses one newline-terminated JSON object per request and response,
limited to 64 KiB each. The request envelope contains `v: 1`, `id`, `op`, and
where needed `instance`, `session`, `generation`, and operation-specific fields.
Operations are `discover`, `attach`, `state`, `capabilities`, `take-control`,
`action`, `confirm`, `jobs`, `job`, and `events`. Actions belong to the finite
families `console.*`, `files.*`, `host.*`, `build.*`, `pipeline.*`, `view.*`,
`settings.*`, `input.*`, and `app.*`; runtime capabilities supply the exact
schemas, descriptions and support conditions.

Replies use `v`, `id`, `ok`, `instance`, `revision`, and `result` or `error`.
Stable error categories distinguish malformed/version/size/argument failures,
unknown action, missing or stale attachment, not-current-controller, stale
state, busy/unsupported capability, invalid confirmation, operation failure,
and unavailable endpoint. Error detail must not serialize arbitrary exceptions
containing credentials or submitted payloads.

Runtime placement is `N2L_CONSOLE_RUNTIME` when explicitly set, otherwise
`$XDG_RUNTIME_DIR/n2l-console`, or `/tmp/n2l-console-UID` when no suitable XDG
runtime is configured. Every selected directory is verified private and owned
by the current user. The instance socket is `<runtime>/<32-hex instance>.sock`,
and AF_UNIX bounds its path to 107 bytes, so the runtime directory path is at
most 69 bytes. A longer path is refused as `unsafe_path` before anything is
created or bound. The default client attachment file is runtime `client.json`
with mode 0600; separate clients use separate explicit session files. Run logs
are `workdir/console-control/instances/UUID/` in the hosting checkout.
The event ring holds 1024 entries; JSONL rotates at 1 MiB with four retained
segments per instance. The default human-idle interval for automatic following
is five seconds. These bounds are tested and exposed in state/capabilities.

## Requests, results and errors

The local protocol uses UTF-8 JSON with a declared version and bounded framed
messages. Each request includes a correlation ID, operation, attachment where
required and a structured argument object. Replies include the same request ID,
run identity, revision and either a result or a structured error. Malformed,
unknown or oversized requests are rejected without dispatch or device I/O.
Argument validation precedes any side effect. Error records include a stable
code and a readable reason, with fields for retry eligibility or required
state only when known. A failure never instructs automatic replay of an
uncertain board operation.

Read operations include snapshot, action discovery, job status and event
retrieval. Mutations include takeover, action invocation, confirmation and
cancellation. The interactive shell and one-shot executable use this same
protocol. One-shot commands can reuse an explicitly saved attachment file;
credentials are private local data, not command-line or log content.

Transport loss after submission does not prove whether an action ran. Request
IDs support bounded deduplication for the same attachment and identical
payload; reusing an ID with different arguments is rejected. An expired or
unknown deduplication record requires inspection instead of blind replay.
Clients can inspect returned job IDs and event sequences to resolve outcomes.

## Normative message schemas

JSON objects reject unknown operation fields. Integers exclude booleans; strings
are bounded by the message limit. IDs and opaque tokens are strings except the
positive integer request `id`. The envelope always requires `v`, `id`, `op`.
After attachment it also requires `instance` and `session`. Mutating requests
require the observed integer `generation`, except explicit takeover, which
intentionally establishes a new generation. Read-only operations ignore no
session/instance checks. Optional `expected_revision` is a nonnegative integer.

| Operation | Additional required fields | Optional fields | Result |
| --- | --- | --- | --- |
| `discover` | None | None | Identity object |
| `attach` | `instance: string` | `label: string` | `instance`, `session`, `generation`, `next_id` |
| `state` | None | None | Snapshot object |
| `capabilities` | None | None | Map from action names to capability objects |
| `take-control` | `mode: "tui" or "cli"` | None | Control object with new generation |
| `action` | `name: string`, `args: object` | `expected_revision` | Invocation object |
| `confirm` | `token: string` | `expected_revision` | Invocation object |
| `jobs` | None | None | List of retained job objects |
| `job` | `job: string` | None | Job object, or `not_found` |
| `events` | `after: integer >= 0` | `limit: integer 1..128` | Event page |

Waiting and following are bounded client-side polling of `job`/`events`, not
an application-loop wait. `app.cancel-job` takes `{job: string}`;
`app.reject-confirmation` takes `{token: string}`. Both require current control.
The CLI supplies `action` for these actions as for all other registry entries.

- Identity: `{instance, checkout, pid, started_at, mode}`; terminal is an optional
  display hint. The client adds its verified endpoint path to discovery output.
- Control: `{mode, generation, controller, last_activity, activity}`. `controller` is a
  safe public label, never the attachment credential; `last_activity` is UTC
  text or null; `activity` is human-readable activity prose. Snapshot adds `is_owner` for the requesting attachment.
- Capability: `{description, mutating, arguments, available, reason}`.
  `arguments` maps field names to `{type, required}` plus any finite allowed
  values; `reason` is null or a stable rejection code and readable explanation.
- Invocation: `{job, value, confirmations}`; `job` is null for a synchronous
  result or the exact retained job ID. `value` is a bounded JSON result.
- Confirmation: `{token, action, description, generation, digest, preview}`;
  only its originating current attachment receives the opaque token. Preview
  contains the exact bounded public input/effect metadata, with secrets omitted.
- Job: `{id, action, source, controller, state, progress, started_at, ended_at,
  result, error}`; unavailable values are null. Progress is either null or
  `{current, total, unit, message, state}` with the optional Copy fields below. Results may reference retained evidence.
  A completed Copy result describes copied files; later relay handback metadata
  cannot replace its size or digest with the helper ELF's identity. Handback
  errors still affect the composite job's final state.
  States are `awaiting_confirmation`, `running`, `cancelling`, `succeeded`,
  `failed`, `cancelled`, or `unresolved`.
  If an active Files Copy fails while its destination review is pending, only
  confirmations bound to that Copy job expire. A mounted review closes, its
  token becomes stale, and the job retains its failure result and terminal
  state. The audit records this automatic invalidation with system source;
  unrelated confirmations remain pending.
- Snapshot: `{instance, revision, event_cursor, control, status, busy, view,
  host, files, build, pipeline, jobs, confirmations, limits}`. `status` retains the
  existing connection/mode/health/fault/port/baud structure. `view` includes
  active tab, section/selection, keyboard and follow state. Host/files data
  contains the first bounded page of entry summaries and selections, with
  `total` and `next`; `host.entries` and `files.entries` page farther. The
  snapshot retains the last 16 jobs; `jobs` returns all retained jobs. Pipeline
  contains the same chip states and provenance as the TUI. `build` exposes the
  selected program and receipts described in [Build program actions](#build-program-actions). `limits` reports
  the documented bounds. Detailed VGA state is available through `view.vga`, while
  `view.transcript` gives first pages of checked output/messages and
  `view.transcript-page` reads subsequent pages, to keep the snapshot bounded.
- Event: `{v, seq, instance, at, source, caller, kind, revision, request_id,
  job, action, outcome, data}`. Optional correlations are null; `data` is a
  bounded allowlisted summary or delta, never a wholesale Python object.
- Event page: `{events, gap, oldest, next, revision}`. `gap` is boolean and
  `next` is the cursor after the returned events. Empty pages are valid.
- Error: `{code, message}` plus optional safe structured `details`. Codes are
  `invalid_request`, `unsupported_version`, `too_large`, `invalid_arguments`,
  `unknown_action`, `unknown_operation`, `stale_instance`, `invalid_session`, `not_owner`,
  `stale_generation`, `stale_revision`, `busy`, `unavailable`,
  `stale_confirmation`, `request_conflict`, `outcome_expired`, `capacity`,
  `not_found`, `audit_unavailable`, `rejected`, `operation_failed`,
  `unsafe_path`, `unsafe_endpoint`, `disconnected`, `ambiguous_instance`, and
  `timeout`. `ambiguous_instance` requires selecting one of the live instances;
  zero matching instances use `not_found`. CLI transport failures use
  `disconnected`, and bounded client waits use `timeout`. Job terminal errors additionally
  use `cancelled` for acknowledged cancellation and `unresolved` for unproven handback.

## Bounded ownership and request history

An instance accepts at most 64 attachments. It refuses further `attach` requests
with `capacity`; it never expires or evicts an owning attachment to make room.
The application can retain at most 128 jobs and refuses admission if all slots
are nonterminal. Otherwise it evicts the oldest terminal job only. The running
job, its continuation context and pending confirmation state are never evicted.
The UI exposes exhaustion rather than silently resetting control.

Each authenticated attachment stores a request high-water mark and the most
recent 128 request payload digests/replies. Requests use monotonically increasing
positive integer IDs per attachment; concurrent callers must use separate
session files or serialize allocation. An identical cached request returns its
prior reply without redispatch; different contents for that ID yield
`request_conflict`. An ID at or below the high-water mark but absent from the
cache yields `outcome_expired` and executes nothing. A greater ID is admitted
once and advances the mark, including a rejected request. This distinguishes
fresh requests from evicted retries without unbounded history. A client with a
lost outcome inspects state/jobs/events; no automatic replay follows an unknown
result. Attachment handshake is side-effect-free with respect to the device;
clients may abandon a lost attachment reply but cannot evade the attachment cap.

Takeover cancels jobs awaiting confirmation with reason `control_changed` and
invalidates old-owner modal callbacks. Admitted running job continuations retain
their original execution context across takeover, rather than impersonating the
new owner or repeating admission. If a continuation needs a new confirmation,
its exact preview is routed to the current controller and execution waits.

## Jobs and confirmations

Long operations return a job ID immediately. Jobs expose action, source,
controller label, state, progress, start/end time, result/error and evidence
references. States distinguish awaiting confirmation, running, cancellation
requested, succeeded, failed, cancelled and unresolved outcome where relevant.
A job completes only when the underlying operation completes; enqueueing work,
writing bytes or displaying a dialog is not completion. Status, bounded wait
and event following never require control and never block the TUI loop.
For a Files job, progress and the final receipt belong to that job's operation:
download returns its published download receipt, upload returns its upload
receipt, and list or other file commands return their current status. A later
file command must not inherit a previous transfer's progress or receipt. If an
expected transfer receipt is missing, the job fails rather than claiming success.
`build.copy-to-fpga` retains the Files Copy job until publication is verified;
only its matching one-file Inbox receipt enables `build.run`. The Run job
waits for its single checked preparation command and then the existing console
input worker. The final line is only the quoted executable and arguments, leaving it
recallable with Up; no post-launch shell command is sent. Preparation failure
stops the job before launch. Its successful result is the
exact line, digest and bytes **sent**, with program exit explicitly unobserved,
and `check` (`receipt` when it reused an unbroken Copy receipt, otherwise
`full`; see [SPEC](SPEC.md#textual-console-app-dashboard-styling)).
Unknown or failed input has no success receipt and is never replayed.

Actions already requiring confirmation retain that requirement in both
interfaces. The controller creates an immutable preview of exact inputs,
resource/session identity, byte counts/digests and consequences. It returns an
opaque one-use confirmation token to the requesting attachment. The log records
that confirmation is pending and its safe summary, not the token. The TUI shows
the same preview and progress during CLI activity; it must not trap the human
behind an agent-only modal. A changed owner, connection, payload or relevant
state invalidates confirmation. Confirming executes that exact preview once,
not a newly resolved path or current selection. Cancelling sends nothing.

## Visible cooperation

CLI activity appears promptly in the TUI: action, controller, status, progress,
result or rejection. Both interfaces read the same values. The activity panel
keeps operation history available without requiring terminal scrollback. It opens
as a bordered modal with a scrollable bounded event snapshot. The title, visible
`Q or Esc to close` hint and three-row Close button remain outside the scrolling
log. Q, Esc or Close returns to the prior view without changing control ownership
or sending device input.

Navigation remains usable by the human in CLI mode. Automatic following switches
to the relevant view only after a documented human-idle interval. An explicit
Follow control permits following agent activity immediately; human navigation
suspends automatic following. Follow behavior changes presentation only and
never takes operational control or starts a device action.

The CLI may explicitly select a view or item as a presentation action. Local
selection and mutation parameters are distinct: an explicit file argument is
not replaced by whichever row the human happens to select before execution.

## Per-instance event log

Each TUI run owns a separate append-only JSONL event stream under its ignored
workdir output. Events contain schema version, UTC time, monotonic ordering,
sequence, run identity, source (TUI/CLI/system), caller label, interaction/action,
request/job correlation, outcome and relevant state delta/revision.

An interaction record names a button/shortcut or submitted command. The linked
action record represents dispatch, so two records do not mean two executions.
Record attempted actions as well as accepted, rejected and failed actions,
including argument/ownership/busy rejection, takeover, pending/confirmed/cancelled
confirmation, job start/progress/completion, connection changes and faults.
Automatic updates use system source and preserve their originating job/source.

Use allowlisted fields. Do not log attachment credentials, confirmation tokens,
passwords, arbitrary command bodies, key/paste payloads or file contents. Record
the action name, safe argument fields, sizes, digests and artifact references
when useful. Existing raw UART evidence remains a separate sensitive local
artifact governed by the console contract; it is not copied into this log.

Logs rotate by bounded size and retain a documented number of segments per
instance. Rotation preserves monotonically increasing sequence numbers; it does
not turn an existing log segment into an editable database. Events are bounded
in size; repeated high-rate frame updates are coalesced rather than logging the
entire display on every sample. The UI and CLI expose logging failures visibly.
A logging failure prevents new mutation admission when its required intent
cannot be recorded; it never suppresses safe cancellation or hides the outcome
of an already-running operation.

Event retrieval supports an after-sequence cursor and bounded batches. If a
client's cursor predates retained history, return an explicit gap with the
oldest available sequence and current snapshot revision. Clients resynchronize
from a fresh snapshot; they do not silently assume missing events never happened.
CLI follow uses this same mechanism. A slow client cannot stall the TUI/device
worker or cause unbounded buffering.

## Local endpoint and lifecycle

Use a Unix-domain socket and discovery/session records restricted to the current
OS user. Parent runtime directories are private; reject unsafe ownership,
symlinks and overly permissive existing paths. Socket names fit the platform's
path-length limit regardless of checkout path. Discovery distinguishes stale
records from live endpoints using run/process identity and a protocol handshake.
No arbitrary socket path from a discovery file becomes an authenticated server
without validation. Attachment credentials are not written into activity logs.

A disconnected or stalled client cannot keep the UI event loop busy. Bound
message size, request duration, connection count, retained jobs, attachments and
event history. Shutdown unregisters only the current run's endpoint/record,
preserves logs, and follows the existing device/native close contract. Stale
cleanup never kills a process, closes another instance or removes serial guards.

## Verification

Use deterministic model and live Textual tests plus real local client processes:

- Inventory parity: UI actions and CLI actions share validation/handlers; disabled
  reasons agree and no alternate serial connection is opened.
- Attach/discovery with zero/one/multiple instances; explicit binding survives
  unrelated instances appearing; restart rejects old sessions and starts TUI mode.
- Takeover races, stale generation, pending confirmation invalidation and active
  job continuity; new controller cancellation and busy/conflicting rejection.
- A Files fault during CLI or mounted TUI collision review expires only that
  Copy job's token, leaves unrelated previews intact and reports a terminal
  failed job without issuing the reviewed write.
- Confirm exact inputs once; altered files/connection/owner invalidate previews;
  no mutation before confirmation and no execution on invalid arguments.
- Immediate job IDs, status/wait/events, true asynchronous completion and
  cancellation; slow clients and event gaps preserve UI responsiveness.
- Sequential upload, list and download jobs report their own progress and
  receipts, with a checksum-verified downloaded file.
- TUI buttons/shortcuts and CLI requests produce correlated source-tagged events,
  including rejection, errors and state changes; rotation/redaction and log failure.
- CLI activity visibly changes the real TUI; human navigation suppresses automatic
  following and explicit Follow works. Fake transport evidence is not physical proof.
- Existing console, bridge, loader, relay, files, SDK and launcher regressions
  preserve their current guarantees. Physical tests remain separately identified.

## Build program actions

Build uses the same finite action registry for its single inline C/ELF filesystem browser,
popups and attached CLI. All `build.*` activity follows the Build tab. Read-only
inspection and navigation do not take control; selection, Build, Copy and Run
require the current controller. Source selection and its revision participate
in confirmation invalidation. A rejected source or parent-listing preflight
preserves the previous source, revision, arguments, browser, artifact and copy
receipt. Browser navigation clicks, row selection and path submissions record their actual
widget identity once before invoking the shared action. `state` includes `build` with program metadata,
selected path, plan, artifact, output directory, copy receipt, progress message
and bounded compiler diagnostics. Saved-build inspection adds `view`, `saved_id`,
`validation_pending` and `copy_estimate`. Refresh and selection are background
jobs: wait for completion, then inspect/list. Failed saved selection preserves
prior state; successful selection clears session-bound copied-Run eligibility.
Copy/Run saved validation continues within the originally admitted job and
rechecks session/control identity before the existing operation can proceed.

| Action | Arguments | Effect |
| --- | --- | --- |
| `build.sources` | none | Open the demos directory in the shared browser. |
| `build.ready` | none | Populate the dedicated Ready directory off-thread and open it in the same browser. |
| `build.saved-refresh` | none | Refresh bounded saved-build metadata/validation off-thread; returns a job. |
| `build.saved-list` | `offset`, `limit` integers | Read cached saved entries (limit 1..100), total and pending flag. |
| `build.saved-page` | `offset` integer | Return a legacy cached saved page, up to 100 rows; filesystem paging uses build.browse-page. |
| `build.select-saved` | `id` string | Background validation, then atomic selection; returns a job. Never compiles or restores guest receipts. |
| `build.catalog` | none | Five repository programs, descriptions, controls, paths and recommended arguments. |
| `build.select-program` | `id` string | Select catalog program, reveal its directory/page/row, set arguments and invalidate prior build/copy state. |
| `build.select-file` | `path` string | Select a bounded regular `.c` source or validate a compatible static ELF off-thread (returns a job for ELF); reject symlinks at every component. Reveal its directory/page/row; actual catalog paths retain metadata/default arguments. |
| `build.browse` | none | Focus the inline directory input above the Build browser; submit with `build.browse-path`. |
| `build.browse-path` | `path` absolute directory | Navigate independently of Files and update the visible path/listing. |
| `build.browse-enter` | `name` child directory | Open one listed directory. |
| `build.browse-up` | none | Navigate to parent. |
| `build.browse-page` | `offset` nonnegative integer | Read a page of at most 100 entries, directory bound 4096. |
| `build.browse-state` | none | Current directory, page, entry kinds and sizes. |
| `build.preview` | none | Read-only source popup; `view.preview`, `view.preview-edge`, `view.preview-state`, `view.preview-close` share its state. |
| `build.details` | none | Read-only build information popup; same preview controls. |
| `build.inspect` | none | Selected metadata, plan, validated artifact, output, copy receipt, shared job progress and last 16000 diagnostic characters. |
| `build.build` | none | One cancellable job spans a fresh plan, compilation and digest-named publication; Ready selects the new executable. |
| `build.build-copy-run` | `arguments` string | One confirmation, then one job chaining the ordinary Build, Copy and Run steps; stops at the first failed phase; `result.phases` and `build.inspect.flow` give per-phase status. |
| `build.plan` | none | Retained legacy planning-only action; does not compile. The low-level Workbench displayed-plan build remains available to its legacy consumers. |
| `build.select-source` | none | Retained legacy selection from the checked root-level Host Files `.c`; catalog selection has no Files dependency. |
| `build.cancel` | none | Cooperatively cancel the current host worker. |

`build.build` replans even if the selected path is unchanged or a legacy plan
exists. Its immutable inspection summary is retained separately from the
consumable legacy plan. Details and `build.inspect.plan` show the selected
source/SDK digests, exact argv and output even after combined Build consumes
its execution plan. Returning an inspection value cannot change that retained
summary. A new selection or planning attempt clears the previous summary;
a compile failure may retain its plan for diagnosis without granting Copy. Successful selection, replan, build failure and cancellation invalidate old success and
copied-run eligibility. Copy/Run entry and confirmation recheck exact executable
bytes and ELF compatibility off-thread. Ready/external selections do not depend
on source/SDK freshness; legacy select-saved retains that stricter check.
No per-frame hashing occurs. Published executables are named by program plus a
short SHA-256 prefix, with immutable build metadata linked by that digest.
Existing-name collision review remains required. `build.copy-to-fpga` and confirmed
`build.run {"arguments":"..."}` retain their separate digest/session/ownership
gates and never run as a side effect of `build.build`; only the separately
confirmed `build.build-copy-run` chains them, as specified in
[SPEC](SPEC.md#textual-console-app-dashboard-styling).

Both actions offer one shared guided confirmation before pausing or writing.
The preview binds exact file identity and Run arguments to the current Session,
selection and control generation. It explains pause/check/action/restore and the
possibility that a shell check reaches a still-running program. Existing-file
collision review remains separate. The accepted job retains its authorization
through takeover; unconfirmed previews expire. A new owner may cancel preparation
before Run delivery. No command replay or inferred process exit is permitted.

Jobs expose pause, shell check, copy, program preparation/start, Files closure
and VGA restore phases.
Restoration requires a fresh VGA frame from the new bridge, not just a submitted
start or active token. A copy or command-sent receipt remains in `result` if later
closure/restoration fails; `vga_restored` reports the restoration outcome and
failure retains `phase`. `build.inspect.handoff` exposes `action`, `phase` and
`restore_vga` while running. TUI buttons and CLI availability use the same guided
admission; conflicting transport/input actions are unavailable during preparation.
Build Cancel, `files.cancel` and `/cancel` route to the same `app.cancel-job`
handler during a guided action. Build Cancel stays available through preparation
and Copy; once Run delivery starts its refusal reason directs the operator to
the receipt and FPGA screen. The [guided Build specification](SPEC.md) owns
release, sync and readiness checks.

For example, after attaching and taking control:

```sh
python -m src.nand2linux.tools.n2l_console_cli action build.select-program '{"id":"donut"}'
python -m src.nand2linux.tools.n2l_console_cli action build.preview
python -m src.nand2linux.tools.n2l_console_cli action view.preview-close
python -m src.nand2linux.tools.n2l_console_cli action build.build
```

Wait on the returned job identifier, then inspect `build.inspect`. SDK, compiler
or source failures remain visible; neither a plan nor a failed job grants Copy.

Job progress uses measured `current` and `total` counters with `unit: bytes`
when available. Unknown totals use null counters and a phase `message`; elapsed
time is never a fabricated percentage. Terminal `state`/message reflects the
consumed outcome. `build.inspect.progress` projects the same job progress.
Copy progress additionally exposes `phase`, `rate_bps`, `eta_seconds` and
`basis` and `payload: {current, total, sent, staged, percent}` (or null before a payload exists).
Top-level counters measure active payload transfer: `basis: staged` during
mailbox Sending, otherwise `basis: acknowledged`. Awaiting acknowledgement and Verifying/Finishing
have null top-level counters and no ETA while retaining payload counts.
`files.copy.progress`, job progress and `build.inspect.progress` use the same
presentation. `payload.current`/`percent` measure guest-acknowledged bytes; `sent` counts
complete written requests and `staged` counts payload accepted by mailbox bridge
bursts (null outside mailbox uploads). None means operation completion; a 100% payload still awaits checked publication and handback.
Recent measured rates need no previous transfer. Before sufficient samples, on
zero throughput, or after five seconds without a sample, rate/ETA are null.
The [Files contract](FILES.md) owns source timestamps, staging/ACK distinctions and sampling bounds.
Activity presentation groups newest commands first; `events --after` and durable
audit logs retain their chronological sequence/cursor contract.

Bridge keyboard input uses the independently configured JTAG session. The attached
CLI and TUI share its owner and bounded input queue; `input.enter`, `input.send`
and `input.interrupt` are unavailable until that worker is ready. Blank exact
cable/device settings leave the VGA mirror read-only, with no UART keyboard
fallback. Settings/launch flags and lifecycle are defined in [SPEC](SPEC.md).
A control takeover discards queued/held old-owner bytes. Partial or unknown Set-2
delivery disables input and is never replayed or automatically released.
The explicitly separate legacy relay terminal protocol is unchanged.
