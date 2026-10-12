# Shared TUI and attached CLI control

The Textual application hosts the controller and a local endpoint in its own
process. TUI and attached CLI are peers above one action dispatcher, one
authoritative application state and the existing device Session; an attached
client never opens a serial port or replaces the [device contracts](SPEC.md).
Closing the application ends its endpoint. No background daemon, network
listener, second hardware owner, arbitrary Python evaluation or host command
endpoint; local OS permissions identify the user (not a sandbox against that
user's other processes). Standalone device CLI commands stay compatible and
distinct from attachment.

<!-- wiki-budget: single schema owner for attached control: protocol v1, ownership and the complete action registry the parity tests compare against -->

## Agent CLI

Agents drive a running TUI through the attached CLI from the repository root;
the TUI keeps sole ownership of UART/FPGA. With no TUI running, use the
one-shot [headless commands](SPEC.md#headless-board-actions).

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
| Results | Check top-level `ok` and the exit status. Accepted is not complete: `result` holds `value`, `job`, `confirmations`; `state` data is under `result`. Only `succeeded` plus the operation's receipt proves the result; Run's "command sent" does **not** prove the program ran or exited. |
| Waiting | `job --wait` timing out leaves the operation running: read `state`, `jobs` and confirmations; never repeat the mutation. |
| Confirmations | Inspect each preview's exact effect, paths, hash and arguments before confirming; a job may ask again mid-workflow. Takeover invalidates old confirmations and disables keyboard mode. |
| Refusals | `capabilities` gives finite names, fields, availability and refusal reasons; never guess a lower-level command to bypass one. Zero-write bridge refusals are ordinary failed jobs; claim/write/reply/release uncertainty faults and blocks; never clear quarantine or replay to make progress. |
| Keyboard | Select the VGA tab, `input.enter`, `input.send {"hex":"71"}` (**q**; only to a known running game), `input.leave`; input is queued, so inspect fresh VGA. `app.release-control` also disables keyboard mode (the human re-enables with a mirror click or **K**). |
| Views | `view.vga` rows carry freshness and provenance (stale rows prove nothing); transcript pages use `kind` `lines`/`messages`, `limit` 1–64 and `next`; events are the action audit; `view.preview-close` closes previews, `view.close` the top popup. Follow may move the view on takeover; use Herdr to check the rendered TUI, never as a second controller. |
| Build | Copy, Run and `build.build-copy-run` follow plan → confirm → job; the job pauses VGA, checks the shell where needed, acts and restores prior mirroring (stopped stays stopped); manual Return, Sync, Finish Files and Start screen are unnecessary; collisions stay separate decisions; read `result.phases` for a composite stop. A published Copy or sent Run stays valid if restoration later fails: inspect, never repeat. |
| Unknown foreground | A verified mailbox Files close proves bridge presence even if VGA never started; a same-session Run receipt may allow an explicit `console.screen` or `console.command.bridge` to observe the program (check capabilities). `console.return` then reports `bridge_released: true`, `shell_mode: unknown`, `program_exit: not observed` and sends no probe: establish exit by deliberate input and output before `console.sync`. |
| Shell | `n2lc shell` offers the same commands interactively; its `exit` ends only the CLI; `action app.quit` closes the TUI. |
| Timing | Benchmark through the sole TUI with its explicit baud and Windows settings using the [bridge timing events](BRIDGE.md#bridge-mode); join `input-enqueued` offset ranges with `bridge-input-ack` and its `batch_complete`; report dropped or unsupported input separately. |

## Discovery and attachment

Entry point `python3 -m src.nand2linux.tools.n2l_console_cli`: `discover`,
`attach`, `state`, `capabilities`, `take-control`, `action NAME JSON`,
`confirm TOKEN`, `jobs`, `job ID [--wait]`, `events`, `shell`; `--instance`
disambiguates; `--session-file` keeps private attachment state for one-shot
calls (default runtime `client.json`, mode 0600). Discovery probes each
endpoint with a 2 s deadline (a timeout returns `timeout`, never treated as
absent) and selects automatically only for exactly one live instance;
otherwise it lists checkout, terminal when known, process identity, start time
and mode (`ambiguous_instance`; zero matches `not_found`). The run identifier
is internal. Attachment is bound to that process lifetime and never retargets a
restarted or other instance. Closing a CLI shell neither quits the TUI nor
cancels jobs; TUI exit follows its safe shutdown (refusing unresolved live
owners). JSON output is the automation contract; `job --wait` polls without
blocking the application.

**Endpoint.** Runtime directory `N2L_CONSOLE_RUNTIME`, else
`$XDG_RUNTIME_DIR/n2l-console`, else `/tmp/n2l-console-UID`, verified private
and owned (unsafe ownership, symlinks or permissive paths rejected). Socket
`<runtime>/<32-hex instance>.sock`; AF_UNIX limits the path to 107 bytes, so
the runtime path is ≤ 69 bytes or `unsafe_path` before anything is bound.
Discovery validates run/process identity with a handshake (no unvalidated
socket path is trusted). Run logs go to
`workdir/console-control/instances/UUID/`. Shutdown unregisters only the
current endpoint, keeps logs and follows the device close contract; stale
cleanup never kills a process, closes another instance or removes serial
guards. A stalled client cannot occupy the UI loop.

## Control ownership

The application starts in **TUI mode**; restart creates a new run identity in
TUI mode and invalidates all attachments, generations and tokens (native and
guest quarantine records persist independently). Both interfaces inspect and
navigate freely; board, connection, file, build, settings and lifetime actions
need current control. The Control popup's Take control and CLI `take-control`
are one operation; either side takes control without the previous owner's
approval; CLI ownership belongs to one attachment, with no lease, expiry or
heartbeat; the popup shows controller label and last activity. Each takeover
advances the ownership generation: old attachments can inspect but not mutate
until they take control again (ordinary commands never reacquire it);
unexecuted confirmations awaiting the old owner are cancelled
(`control_changed`) and old callbacks invalidated. Release to TUI is explicit
and recorded. Active operations belong to the application: takeover never
interrupts, replays or restarts them; admitted continuations keep their
original context; a continuation needing a new confirmation routes its preview
to the current controller. No implicit device command queue; a cancelled job
is not stopped until its worker acknowledges.

## State and concurrency

State is application data (connection, mode, health, capabilities, pipeline
and provenance, jobs, confirmations, selections and receipts, display
freshness, control, presentation), not a widget tree. Requests run on the
event-loop thread; socket I/O never touches widgets or the transport; workers
report back to the controller. Return and Finish stay active until the
matching handback receipt; bridge Return syncs only if idle-shell provenance
survived without keyboard input; Files requires the user to reach the prompt
(no automatic interrupt). Async events keep the admitting caller across
takeover. Snapshots publish atomically and each change advances a revision.
Optional `expected_revision` rejects stale writes; generation and confirmation
checks are always mandatory; VGA refreshes cause no control conflicts
(resource-specific preconditions).

## Protocol v1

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
| Snapshot | `{instance, revision, event_cursor, control, status, busy, view, host, files, build, pipeline, jobs, confirmations, limits}`: `status` the connection/mode/health/fault/port/baud structure; `view` active tab, section/selection, keyboard, follow; host/files a first page with `total` and `next`; the last 16 jobs; pipeline chips with provenance; `build` as in [Build program actions](BUILD.md#build-program-actions); `limits` the bounds. Details via `view.vga`, `view.transcript`, `view.transcript-page`, `build.inspect`, `pipeline.inspect`. |
| Event | `{v, seq, instance, at, source, caller, kind, revision, request_id, job, action, outcome, data}`; `data` an allowlisted summary. |
| Error | `{code, message}` plus optional safe `details`, never arbitrary exception text with credentials or payloads. |

Error codes: `invalid_request`, `unsupported_version`, `too_large`,
`invalid_arguments`, `unknown_action`, `unknown_operation`, `stale_instance`,
`invalid_session`, `not_owner`, `stale_generation`, `stale_revision`, `busy`,
`unavailable`, `stale_confirmation`, `request_conflict`, `outcome_expired`,
`capacity`, `not_found`, `audit_unavailable`, `rejected`, `operation_failed`,
`unsafe_path`, `unsafe_endpoint`, `disconnected` (CLI transport failure),
`ambiguous_instance`, `timeout` (bounded client waits); job terminal errors
add `cancelled` and `unresolved`.

| Bound | Value |
| --- | --- |
| Attachments | 64; more get `capacity`, never evicting an owner. |
| Jobs | 128; admission refused if all are nonterminal, else the oldest terminal job is evicted (never running jobs, continuations or pending confirmations). |
| Request history | Per attachment a high-water mark and the last 128 payload digests/replies. IDs increase per attachment (separate session files or serialized allocation). An identical cached request returns its reply without redispatch; different contents `request_conflict`; an ID at or below the mark but uncached `outcome_expired` (executes nothing); a greater ID is admitted once and advances the mark, even if rejected. Lost outcomes are resolved from state, jobs and events. Attaching has no device effect. |
| Events | Ring of 1024; JSONL rotates at 1 MiB keeping four segments per instance; a cursor older than retained history returns `gap` with the oldest sequence and current revision (resynchronize from a snapshot). |
| Follow | Human-idle interval 5 s. |

These bounds are tested and exposed in state and capabilities.
`app.cancel-job {job}` and `app.reject-confirmation {token}` need control.

## Jobs and confirmations

Long operations return a job ID at once; a job completes only when the
operation does (not when work is queued, bytes written or a dialog shown);
status, waits and events never need control or block the TUI. A Files job's
progress and receipt belong to its own operation (download returns its
download receipt, upload its upload receipt; a later command never inherits
them); a missing expected receipt fails the job. If a Files Copy fails while
its review is pending, only that job's confirmations expire (review closes,
token goes stale, the audit records a system-source invalidation). A Copy
result describes the copied files; later relay handback metadata cannot
replace their size or digest, though handback errors affect the final state.
`build.copy-to-fpga` holds its job until publication is verified, and only its
one-file Inbox receipt enables `build.run`, whose result is the exact line,
digest and bytes **sent**, `check` (`receipt` or `full`) and program exit
unobserved; unknown or failed input has no receipt and is never replayed.

Actions needing confirmation need it in both interfaces: an immutable preview
of exact inputs, resource/session identity, byte counts, digests and
consequences, with an opaque one-use token returned to the requester; the log
records the pending confirmation's safe summary, never the token. The TUI
shows the same preview and progress (no agent-only modal traps the human). A
changed owner, connection, payload or relevant state invalidates it;
confirming executes that exact preview once; cancelling sends nothing.
Ordinary reads never gain confirmation steps.

## Visible cooperation and event log

CLI activity appears promptly in the TUI (action, controller, status,
progress, result or rejection). Automatic following switches views only after
the human-idle interval; explicit Follow follows immediately; human navigation
suspends it; following never takes control or acts. A CLI view selection is
presentation only: explicit arguments are never replaced by the human's later
row selection.

Each TUI run appends its own JSONL event stream (schema version, UTC time,
monotonic order, sequence, run identity, source TUI/CLI/system, caller,
interaction/action, request/job correlation, outcome, state delta/revision).
An interaction record (button, shortcut, command) and its action record are
one execution. Attempts, acceptances, rejections (argument, ownership, busy),
failures, takeover, confirmation lifecycle, job progress and completion,
connection changes and faults are recorded; automatic updates use system
source with their origin. Fields are allowlisted: never credentials, tokens,
passwords, arbitrary command bodies, key/paste payloads or file contents
(names, sizes, digests and artifact references instead); raw UART evidence
stays a separate artifact. Frame updates are coalesced; rotation keeps
sequence monotonic. Logging failures are visible; a failure that cannot record
intent blocks new mutations but never safe cancellation or an operation's
outcome. A slow client cannot stall the TUI or buffer without bound.

## Action registry

Every capability has a stable name, structured arguments and one handler
shared by buttons, shortcuts, command input and CLI, with availability
rechecked at execution (discovery is descriptive). Unsupported actions state
the real limitation and never fake success. The argument object contains
exactly the listed fields, all required (`{}` when none); strings are UTF-8,
integers not booleans. Every action returns the invocation envelope (reads in
`value`, async actions a job, confirmation actions a preview/token).
`arguments` is the remaining single-line argument string of the named slash or
colon command, whose grammar these pages own; it cannot select another command
or contain CR/LF/NUL; domain errors reject before side effects.
`console.command.exec` executes an authorized guest shell line, not a host
shell. At admission the backend captures exact inputs from current selections
and settings; later navigation, field edits or another client's selection
cannot change a running job or confirmation. **Control** needs current
operational control; **Inspect** is available to either side subject to state
predicates; neither bypasses resource conflicts.

Plain-handler actions (same handler and admission as their TUI entry point):

| Authority, arguments | Actions |
| --- | --- |
| Control, `{}` | `app.doctor`, `app.quit`, `app.release-control`, `build.cancel`, `build.select-source`, `console.connect`, `console.disconnect`, `console.recover`, `console.return`, `console.screen`, `console.stop`, `console.sync`, `files.cancel`, `files.copy`, `files.copy-to-fpga`, `files.copy-to-host`, `files.delete`, `files.delete-selected`, `files.download`, `files.finish`, `files.run`, `files.run-copy`, `files.start`, `files.upload`, `files.upload-data`, `host.compile`, `host.select-data`, `host.select-source`, `host.send`, `input.enter`, `input.interrupt`, `pipeline.connect`, `pipeline.detect`, `pipeline.disconnect`, `pipeline.monitor`, `pipeline.program`, `pipeline.recover`, `pipeline.return`, `pipeline.screen`, `pipeline.sync`, `pipeline.synth`, `pipeline.verify-sdk` |
| Inspect, `{}` | `build.browse`, `build.browse-state`, `build.browse-up`, `build.catalog`, `build.details`, `build.preview`, `files.open`, `files.preview`, `files.preview-source`, `files.refresh`, `files.up`, `host.open`, `host.preview`, `host.refresh`, `host.up`, `input.leave`, `pipeline.build`, `pipeline.files`, `pipeline.settings`, `settings.get`, `view.activity`, `view.close`, `view.help`, `view.preview-close`, `view.settings` |
| Inspect, arguments | `build.browse-enter {name}`, `build.browse-page {offset}`, `build.browse-path {path}`, `files.entries {offset, limit}`, `host.entries {offset, limit}`, `files.select-item {side: string, index: integer}`, `view.follow {mode}`, `view.preview {mode, delta}`, `view.preview-edge {where}`, `view.section {name}`, `view.stage {key}`, `view.tab {pane}` |
| Control, arguments | `files.copy-options {decisions: object}` |

Actions with specific behavior (all `console.command.*` and `files.command.*`
need Control except `help`, `status`):

| Action | Arguments | Purpose |
| --- | --- | --- |
| `app.cancel-job` | `{job}` | Safe cancellation of an exact retained job; completes on domain acknowledgement. |
| `app.confirm`, `app.reject-confirmation` | `{token}` | Confirm an exact current preview; discard the owned preview unexecuted. |
| `app.script-doctor` | `{}` | Start (or show) the Script Doctor; its board questions are TUI dialogs only. |
| `build.*` program actions | | [Build program actions](BUILD.md#build-program-actions). |
| `console.command.bridge`, `bridge-probe`, `cancel`, `connect`, `connect-passive`, `disconnect`, `readtext`, `sync` | `{}` | Start the bridge; bounded presence probe; cancel the console worker; configured open; read-only open; safe disconnect; sample with the configured helper; verify the prompt. |
| `console.command.help`, `status` | `{}` | Inspect: supported commands; status. |
| `console.command.console-input` | `{arguments}` | `legacy` or `persistent-v1`, matching the deployed console contract. |
| `console.command.exec` | `{arguments}` | One printable ASCII shell line ≤ 2048 characters. |
| `console.command.input`, `console.command.key` | `{arguments}` | ASCII line plus newline (invalidates verified mode); hex bytes. |
| `console.command.listen`, `console.command.refresh` | `{arguments}` | SECONDS in (0,60]; COUNT 1..30. |
| `console.command.load`, `go` | `{arguments}` | PROFILE SHA BINDING FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY; creates a plan. |
| `console.command.monitor` | `{arguments}` | PROFILE SHA BINDING MONITOR_BIN BAUD LOADER_READY; creates a plan. |
| `console.command.live`, `upload-program`, `upload-workbench`, `workbench` | `{arguments}` | ELF SHA GUEST: relay plan, upload-only plan, bounded workbench upload plan, new capability-matched Files session plan. |
| `console.command.run-program` | `{arguments}` | ELF SHA GUEST [ARG ...]; execution plan. |
| `console.command.warm-reset` | `{arguments}` | DEPLOYMENT_JSON APPROVED_SHA256 HELPER_ELF; confirmation preview. |
| `console.command.window-probe` | `{arguments}` | OFFSET BYTES SEED ([shared-window probe](WORKBENCH.md#shared-window-probe)). |
| `console.restart` | `{}` | Inspect: presentation reset only; no connection, process, device or FPGA restart. |
| `files.command.cancel-child`, `cancel-file`, `cleanup-child`, `run` | `{}` | Cancel an unlaunched reservation; cooperative file cancel; explicit child-family cleanup; exact reserved-child run confirmation. |
| `files.command.delete-guest` | `{arguments}` | GUEST: exact reviewed regular-file delete. |
| `files.command.download` | `{arguments}` | GUEST LOCAL [OFFSET LENGTH]: bounded verified no-replace download. |
| `files.command.inspect`, `list` | `{arguments}` | GUEST without following links; [DIR] bounded listing. |
| `files.command.rename` | `{arguments}` | New basename after a publication conflict. |
| `files.command.reserve` | `{arguments}` | JSON `{argv: string[], cwd: string}`; reserve without execution. |
| `files.command.rm` | `{arguments}` | `/host/NAME` with exact delete confirmation. |
| `files.command.upload`, `upload-data` | `{arguments}` | PATH [0700] validated build artifact; PATH [0600] data snapshot; never executed. |
| `input.send` | `{hex}` | Control: 1..2048 hex-encoded bytes to the active live input queue; no implicit mode change. |
| `pipeline.inspect` | `{}` | Inspect: chip states, actions, provenance, reasons. |
| `settings.save` | `{data: object, connect: boolean, passive: boolean}` | Control: validate and save exact settings (existing schema); requires disconnected idle state; optional explicit connect. |
| `view.field` | `{name, value}` | Inspect: edit a presentation field; actions capture the value at admission. |
| `view.select` | `{area, index}` | Inspect: select a row for later actions; never changes admitted inputs. |
| `view.preview-state` | `{}` | Inspect: null, or `{mode, top, lines}` (bounded). |
| `view.transcript` | `{}` | Inspect: first pages of the last 100 checked output lines and messages (separate from the audit). |
| `view.transcript-page` | `{kind, offset, limit}` | Inspect: a page within the current last-100 window (which may advance). |
| `view.vga` | `{}` | Inspect: `{rows, sample_state, provenance}`, the actual 30 rows. |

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
| Connect/disconnect/recover/sync, screen/return buttons; live stop/return | `console.*`; `console.stop` |
| Restart presentation | `console.restart` |
| Settings, help, Doctor, quit | `view.settings`, `view.help`, `app.doctor` (Run AI Doctor, Ctrl-D), `app.script-doctor`, `app.quit` |
| File, Host, Build toolbars | `files.*`, `host.*`, `build.*` |
| Inline Build browser (Browse, directory input, rows, Up, Previous/Next) | `build.browse`, `build.browse-path`, `build.browse-enter`, `build.select-file`, `build.browse-up`, `build.browse-page`; CLI `build.select-program` reveals the demo row |
| Slash / plain / colon command input | Exact `console.command.NAME` (`/doctor`, `/doctor script`, `/quit` map to application actions) / `console.command.exec` / exact `files.command.NAME` |
| `/confirm` digest input | Resolves the TUI-owned preview to `app.confirm`; never an old controller's token |
| Function keys | The same named action as the corresponding button |
| Pipeline chip, modal actions | `view.stage`; `pipeline.*` |
| Tabs, sections, table selection, editable fields | `view.tab`, `view.section`, `view.select`, `view.field` |
| Host source/data selection | `host.select-source`, `host.select-data` |
| Preview scroll/mode/close | `view.preview`, `view.preview-close` |
| Keyboard enter/leave, interrupt, live input | `input.enter`, `input.leave`, `input.interrupt`, `input.send` |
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

## Control tests

Deterministic model and live Textual tests with real local client processes:
inventory parity (UI and CLI share validation and handlers, disabled reasons
agree, no alternate serial connection; tests compare buttons, bindings,
command parsers and modal completions with the registry, and availability
comes from backend predicates, never widget state); attach and discovery with
zero, one and many instances, binding surviving unrelated instances, restart
rejecting old sessions in TUI mode; takeover races, stale generation,
confirmation invalidation, job continuity, new-owner cancellation, busy
rejection; a Files fault during CLI or mounted review expiring only that job's
token with a terminal failed job and no reviewed write; exact single
confirmation, altered inputs invalidating previews, no mutation before
confirmation or on invalid arguments, unchanged inputs between preview and
confirmation, a fresh confirmation for a composite continuation; immediate job
IDs, status/wait/events, true asynchronous completion and cancellation, slow
clients and event gaps; sequential upload, list and download jobs with their
own progress and receipts and a checksum-verified download; correlated
source-tagged events including rejections, rotation, redaction and log
failure; visible TUI changes, idle-following suppression and Follow. Existing
regressions keep their guarantees; fake transports are not physical proof.
