# Attached console actions

[CONTROL](CONTROL.md) owns envelopes, authorization, confirmations, jobs,
errors and event/state retention. This page owns the finite action surface.
No wildcard names are callable; each row names one action. The application
registry exposes these names and validates arguments before dispatch.

## Argument conventions

The argument object contains exactly the fields listed below; all listed fields
are required. An empty object is written `{}`. Strings are UTF-8 JSON strings;
integers exclude booleans. Every action returns the CONTROL invocation envelope;
reads put their result in `value`, asynchronous actions identify their job, and
confirmation actions return a preview/token without executing its effect.

`arguments` is the remaining single-line argument string for the named existing
slash or colon command. Its established quoting and domain grammar are owned
by [SPEC](SPEC.md); it cannot select a different command, contain CR/LF/NUL,
or invoke an unknown dispatcher method. Domain argument errors reject before
side effects. `console.command.exec` intentionally executes an authorized guest
shell line; it is not a host-shell execution facility.

Buttons and pipeline aliases use current application selections/settings. At
admission, the backend captures the exact inputs. Later navigation, editable
presentation fields or another client's selection changes cannot substitute
inputs to a running job or a confirmation. Confirmation binds the target,
arguments and relevant device/session identity, then rechecks preconditions.

`Control` below means current operational control is required. `Inspect` means
available to either interface, subject to the listed action's state predicates.
Neither classification bypasses resource conflicts or domain validation.

## Finite registry

| Action | Required arguments | Authority | Purpose / UI entry |
| --- | --- | --- | --- |
| `app.cancel-job` | `{job: string}` | Control | Request safe cancellation of the identified active job; completion waits for domain acknowledgement |
| `app.confirm` | `{token: string}` | Control | app confirm; same handler and admission as the TUI |
| `app.doctor` | `{}` | Control | app doctor; same handler and admission as the TUI; action-doctor |
| `app.script-doctor` | `{}` | Control | Start the in-TUI Script Doctor (or show the running one); its board questions are TUI dialogs only; Doctor group, `/doctor script` |
| `app.quit` | `{}` | Control | app quit; same handler and admission as the TUI; action-quit |
| `app.reject-confirmation` | `{token: string}` | Control | Discard the exact owned preview without executing its effect |
| `app.release-control` | `{}` | Control | app release control; same handler and admission as the TUI |
| `build.sources` | `{}` | Inspect | Show Sources; build-sources |
| `build.ready` | `{}` | Inspect | Show Ready to copy and refresh in a background job; build-ready |
| `build.saved-refresh` | `{}` | Inspect | Bounded off-thread discovery/validation; inspect job, then saved-list |
| `build.saved-list` | `{offset: integer, limit: integer}` | Inspect | Cached rows, total, pending; limit 1..100 |
| `build.saved-page` | `{offset: integer}` | Inspect | Show cached Ready page in the shared browser |
| `build.select-saved` | `{id: string}` | Control | Validate off-thread and select atomically; clears prior guest receipt |
| `build.browse` | `{}` | Inspect | build browse; same handler and admission as the TUI; build-browse |
| `build.browse-enter` | `{name: string}` | Inspect | build browse enter; same handler and admission as the TUI |
| `build.browse-page` | `{offset: integer}` | Inspect | build browse page; same handler and admission as the TUI |
| `build.browse-path` | `{path: string}` | Inspect | build browse path; same handler and admission as the TUI |
| `build.browse-state` | `{}` | Inspect | build browse state; same handler and admission as the TUI |
| `build.browse-up` | `{}` | Inspect | build browse up; same handler and admission as the TUI |
| `build.build` | `{}` | Control | Fresh plan and compile selected source in one cancellable job; never Copy or Run; build-build |
| `build.build-copy-run` | `{arguments: string}` | Control | One confirmation chains the ordinary Build, Copy and Run steps, restoring VGA once after Run; stops at the first failed phase and reports per-phase status; build-build-copy-run |
| `build.cancel` | `{}` | Control | build cancel; same handler and admission as the TUI; build-cancel |
| `build.catalog` | `{}` | Inspect | build catalog; same handler and admission as the TUI |
| `build.copy-to-fpga` | `{}` | Control | Confirm pause/check/copy/close/restore for the exact validated ELF; collision decisions remain separate; no Run; build-copy-to-fpga |
| `build.details` | `{}` | Inspect | build details; same handler and admission as the TUI; build-details |
| `build.inspect` | `{}` | Inspect | Selected source, validated artifact receipt, bounded diagnostics and build message |
| `build.plan` | `{}` | Control | Legacy inert planning only; prepares a one-use plan without compiling; build-plan |
| `build.preview` | `{}` | Inspect | build preview; same handler and admission as the TUI; build-preview |
| `build.run` | `{arguments: string}` | Control | Confirm pause/check/Run/restore with exact quoted arguments; directly after its Copy reuses the receipt (no Sync or rehash); report command sent, check and restoration, never program exit; build-run |
| `build.select-file` | `{path: string}` | Control | Select an explicit regular .c file with no symlinks; invalidate old plan/artifact/copy |
| `build.select-program` | `{id: string}` | Control | Select a repository catalog id and recommended arguments |
| `build.select-source` | `{}` | Control | build select source; same handler and admission as the TUI; build-select-source |
| `console.command.bridge` | `{}` | Control | No arguments; start hardware bridge on the existing connection |
| `console.command.bridge-probe` | `{}` | Control | No arguments; explicit bounded bridge presence probe |
| `console.command.cancel` | `{}` | Control | No arguments; cooperatively cancel the console worker |
| `console.command.connect` | `{}` | Control | No arguments; explicit configured transport open |
| `console.command.connect-passive` | `{}` | Control | No arguments; explicit read-only transport open |
| `console.command.console-input` | `{arguments: string}` | Control | legacy\|persistent-v1; must match the deployed console contract |
| `console.command.disconnect` | `{}` | Control | No arguments; existing safe disconnect rules |
| `console.command.exec` | `{arguments: string}` | Control | One printable ASCII Linux shell line, maximum 2048 characters; existing checked guest-shell operation |
| `console.command.go` | `{arguments: string}` | Control | [PROFILE SHA] BINDING FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY; creates a plan |
| `console.command.help` | `{}` | Inspect | No arguments; inspect supported commands |
| `console.command.input` | `{arguments: string}` | Control | ASCII LINE; appends newline, invalidates verified shell mode |
| `console.command.key` | `{arguments: string}` | Control | HEX encoded input bytes |
| `console.command.listen` | `{arguments: string}` | Control | SECONDS (0,60], passive bounded observation |
| `console.command.live` | `{arguments: string}` | Control | ELF SHA GUEST; creates a foreground relay plan |
| `console.command.load` | `{arguments: string}` | Control | [PROFILE SHA] BINDING FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY; creates a plan |
| `console.command.monitor` | `{arguments: string}` | Control | PROFILE SHA BINDING MONITOR_BIN BAUD LOADER_READY; creates a plan |
| `console.command.readtext` | `{}` | Control | No arguments; sample with the configured helper |
| `console.command.refresh` | `{arguments: string}` | Control | COUNT integer 1..30 |
| `console.command.run-program` | `{arguments: string}` | Control | ELF SHA GUEST [ARG ...]; creates an execution plan |
| `console.command.status` | `{}` | Inspect | No arguments; inspect status |
| `console.command.sync` | `{}` | Control | No arguments; verify the Linux prompt |
| `console.command.upload-program` | `{arguments: string}` | Control | ELF SHA GUEST; creates an upload-only plan |
| `console.command.upload-workbench` | `{arguments: string}` | Control | ELF SHA GUEST; creates a bounded workbench upload-only plan |
| `console.command.window-probe` | `{arguments: string}` | Control | OFFSET BYTES SEED; idle shared-window save, seeded WRITE_BURST/READ_BURST, verified restore and release; no replay ([SPEC](SPEC.md#shared-window-probe)) |
| `console.command.warm-reset` | `{arguments: string}` | Control | DEPLOYMENT_JSON APPROVED_SHA256 HELPER_ELF; creates a confirmation preview |
| `console.command.workbench` | `{arguments: string}` | Control | ELF SHA GUEST; creates a new capability-matched Files session plan |
| `console.connect` | `{}` | Control | console connect; same handler and admission as the TUI; action-connect |
| `console.disconnect` | `{}` | Control | console disconnect; same handler and admission as the TUI; action-disconnect |
| `console.recover` | `{}` | Control | console recover; same handler and admission as the TUI; action-recover |
| `console.restart` | `{}` | Inspect | Reset presentation only; no connection, process, device or FPGA restart; action-restart |
| `console.return` | `{}` | Control | console return; same handler and admission as the TUI; action-return, vga-return |
| `console.screen` | `{}` | Control | console screen; same handler and admission as the TUI; action-screen, vga-start |
| `console.stop` | `{}` | Control | console stop; same handler and admission as the TUI |
| `console.sync` | `{}` | Control | console sync; same handler and admission as the TUI; action-sync |
| `files.cancel` | `{}` | Control | files cancel; same handler and admission as the TUI; files-cancel |
| `files.command.cancel-child` | `{}` | Control | No arguments; cancel an unlaunched reservation |
| `files.command.cancel-file` | `{}` | Control | No arguments; cooperative file cancellation |
| `files.command.cleanup-child` | `{}` | Control | No arguments; explicit running child-family cleanup |
| `files.command.delete-guest` | `{arguments: string}` | Control | GUEST; exact reviewed regular-file delete through the guest worker |
| `files.command.download` | `{arguments: string}` | Control | GUEST LOCAL [OFFSET LENGTH]; bounded verified no-replace local download |
| `files.command.inspect` | `{arguments: string}` | Control | GUEST; inspect one canonical guest path without following links |
| `files.command.list` | `{arguments: string}` | Control | [DIR]; bounded guest directory listing |
| `files.command.rename` | `{arguments: string}` | Control | New basename after a no-replace publication conflict |
| `files.command.reserve` | `{arguments: string}` | Control | JSON object with argv:string[] and cwd:string; reserve without execution |
| `files.command.rm` | `{arguments: string}` | Control | /host/NAME; exact delete confirmation |
| `files.command.run` | `{}` | Control | No arguments; exact reserved-child execution confirmation |
| `files.command.upload` | `{arguments: string}` | Control | PATH [0700]; reread and verify the validated build artifact, no execution |
| `files.command.upload-data` | `{arguments: string}` | Control | PATH [0600]; reread and verify the selected data snapshot, no execution |
| `files.copy` | `{}` | Control | files copy; same handler and admission as the TUI; files-copy |
| `files.copy-options` | `{decisions: object}` | Control | files copy options; same handler and admission as the TUI |
| `files.copy-to-fpga` | `{}` | Control | files copy to fpga; same handler and admission as the TUI; files-copy-to-fpga |
| `files.copy-to-host` | `{}` | Control | files copy to host; same handler and admission as the TUI; files-copy-to-host |
| `files.delete` | `{}` | Control | files delete; same handler and admission as the TUI; files-delete |
| `files.delete-selected` | `{}` | Control | files delete selected; same handler and admission as the TUI; files-delete-selected |
| `files.download` | `{}` | Control | files download; same handler and admission as the TUI; files-download |
| `files.entries` | `{offset: integer, limit: integer}` | Inspect | files entries; same handler and admission as the TUI |
| `files.finish` | `{}` | Control | files finish; same handler and admission as the TUI; files-finish |
| `files.open` | `{}` | Inspect | files open; same handler and admission as the TUI; files-open |
| `files.preview` | `{}` | Inspect | files preview; same handler and admission as the TUI; files-preview |
| `files.preview-source` | `{}` | Inspect | files preview source; same handler and admission as the TUI; files-preview-source |
| `files.refresh` | `{}` | Inspect | files refresh; same handler and admission as the TUI; files-refresh |
| `files.run` | `{}` | Control | files run; same handler and admission as the TUI; files-run |
| `files.run-copy` | `{}` | Control | files run copy; same handler and admission as the TUI; files-run-copy |
| `files.select-item` | `{side: string, index: integer}` | Inspect | files select item; same handler and admission as the TUI |
| `files.start` | `{}` | Control | files start; same handler and admission as the TUI; files-start |
| `files.up` | `{}` | Inspect | files up; same handler and admission as the TUI; files-up |
| `files.upload` | `{}` | Control | files upload; same handler and admission as the TUI; files-upload |
| `files.upload-data` | `{}` | Control | files upload data; same handler and admission as the TUI; files-upload-data |
| `host.compile` | `{}` | Control | host compile; same handler and admission as the TUI; host-compile |
| `host.entries` | `{offset: integer, limit: integer}` | Inspect | host entries; same handler and admission as the TUI |
| `host.open` | `{}` | Inspect | host open; same handler and admission as the TUI; host-open |
| `host.preview` | `{}` | Inspect | host preview; same handler and admission as the TUI; host-preview |
| `host.refresh` | `{}` | Inspect | host refresh; same handler and admission as the TUI; host-refresh |
| `host.select-data` | `{}` | Control | host select data; same handler and admission as the TUI |
| `host.select-source` | `{}` | Control | host select source; same handler and admission as the TUI |
| `host.send` | `{}` | Control | host send; same handler and admission as the TUI; host-send |
| `host.up` | `{}` | Inspect | host up; same handler and admission as the TUI; host-up |
| `input.enter` | `{}` | Control | input enter; same handler and admission as the TUI |
| `input.interrupt` | `{}` | Control | input interrupt; same handler and admission as the TUI |
| `input.leave` | `{}` | Inspect | input leave; same handler and admission as the TUI |
| `input.send` | `{hex: string}` | Control | 1..2048 hex-encoded bytes to the active existing live input queue |
| `pipeline.build` | `{}` | Inspect | pipeline build; same handler and admission as the TUI |
| `pipeline.connect` | `{}` | Control | pipeline connect; same handler and admission as the TUI |
| `pipeline.detect` | `{}` | Control | pipeline detect; same handler and admission as the TUI |
| `pipeline.disconnect` | `{}` | Control | pipeline disconnect; same handler and admission as the TUI |
| `pipeline.files` | `{}` | Inspect | pipeline files; same handler and admission as the TUI |
| `pipeline.inspect` | `{}` | Inspect | Current chip states, actions, evidence provenance and reasons |
| `pipeline.monitor` | `{}` | Control | pipeline monitor; same handler and admission as the TUI |
| `pipeline.program` | `{}` | Control | pipeline program; same handler and admission as the TUI |
| `pipeline.recover` | `{}` | Control | pipeline recover; same handler and admission as the TUI |
| `pipeline.return` | `{}` | Control | pipeline return; same handler and admission as the TUI |
| `pipeline.screen` | `{}` | Control | pipeline screen; same handler and admission as the TUI |
| `pipeline.settings` | `{}` | Inspect | pipeline settings; same handler and admission as the TUI |
| `pipeline.sync` | `{}` | Control | pipeline sync; same handler and admission as the TUI |
| `pipeline.synth` | `{}` | Control | pipeline synth; same handler and admission as the TUI |
| `pipeline.verify-sdk` | `{}` | Control | pipeline verify sdk; same handler and admission as the TUI |
| `settings.get` | `{}` | Inspect | settings get; same handler and admission as the TUI |
| `settings.save` | `{data: object, connect: boolean, passive: boolean}` | Control | Validate and save exact settings; requires disconnected idle controller; optional explicit connect |
| `view.activity` | `{}` | Inspect | view activity; same handler and admission as the TUI |
| `view.close` | `{}` | Inspect | view close; same handler and admission as the TUI |
| `view.field` | `{name: string ∈ fs-path,files-name,files-copydir, value: string}` | Inspect | Edit a presentation field; executing an action captures the value before any asynchronous work |
| `view.follow` | `{mode: string ∈ auto,on,off}` | Inspect | view follow; same handler and admission as the TUI |
| `view.help` | `{}` | Inspect | view help; same handler and admission as the TUI; action-help |
| `view.preview` | `{mode: string ∈ text,hex, delta: integer}` | Inspect | view preview; same handler and admission as the TUI |
| `view.preview-close` | `{}` | Inspect | view preview close; same handler and admission as the TUI |
| `view.preview-edge` | `{where: string ∈ top,bottom}` | Inspect | view preview edge; same handler and admission as the TUI |
| `view.preview-state` | `{}` | Inspect | Bounded local preview lines and scroll/mode state |
| `view.section` | `{name: string ∈ fs,host,drop,elf}` | Inspect | view section; same handler and admission as the TUI |
| `view.select` | `{area: string ∈ host,files, index: integer}` | Inspect | Select a row for later explicit actions; never replaces already admitted inputs |
| `view.settings` | `{}` | Inspect | view settings; same handler and admission as the TUI; action-settings |
| `view.stage` | `{key: string}` | Inspect | view stage; same handler and admission as the TUI |
| `view.tab` | `{pane: string ∈ terminal,linux,vga,host,build,files}` | Inspect | view tab; same handler and admission as the TUI |
| `view.transcript` | `{}` | Inspect | Last 100 checked output lines and application messages; separate from redacted action audit |
| `view.transcript-page` | `{kind: string ∈ lines,messages, offset: integer, limit: integer}` | Inspect | Bounded page of the last 100 checked output lines or application messages; offsets refer to the current retained window |
| `view.vga` | `{}` | Inspect | Actual current 30 display rows, sample state and provenance, not a generated preview |

## UI entry-point mapping

| Existing entry point | Registry mapping |
| --- | --- |
| Connect/disconnect/recover/sync and screen/return buttons | Corresponding `console.*` action |
| Restart presentation button | `console.restart`; it must not restart a device or app process without operational control |
| Settings/help/Doctor/quit buttons and bindings | `view.settings`, `view.help`, `app.doctor` (Run AI Doctor, Ctrl-D), `app.script-doctor` (Run Script Doctor), `app.quit` |
| File toolbar and file button handler | Corresponding `files.*` action |
| Host toolbar | Corresponding `host.*` action |
| Build toolbar | Corresponding `build.*` action; [Build argument/result semantics](CONTROL.md#build-program-actions) |
| Inline Build browser: Browse, directory input, rows, Up and Previous/Next | `build.browse`, `build.browse-path`, `build.browse-enter`, `build.select-file`, `build.browse-up`, `build.browse-page`; CLI `build.select-program` reveals the matching demo row |
| Slash command input | Exact finite `console.command.NAME` action; `/doctor`, `/doctor script` and `/quit` map to application actions |
| Plain command input | `console.command.exec` |
| Colon command input | Exact finite `files.command.NAME` action |
| Existing `/confirm` digest input | Resolve the current TUI-owned preview to `app.confirm`; never accept an old controller's token |
| Function-key/screen/file/help/settings/quit actions | Same named action as the corresponding button, not a second handler |
| Pipeline chip selection | `view.stage` |
| Pipeline modal actions | Corresponding finite `pipeline.*` action |
| Tabs and file-area section bindings | `view.tab`, `view.section` |
| Table selection and editable presentation fields | `view.select`, `view.field`; input capture rule above applies |
| Host source/data selection bindings | `host.select-source`, `host.select-data` |
| Preview scroll/mode/close | `view.preview`, `view.preview-close` |
| Keyboard enter/leave, interrupt and live input | `input.enter`, `input.leave`, `input.interrupt`, `input.send` |
| Live stop/return binding | `console.stop` |
| Settings save/connect modal completion | `settings.save` |
| Confirmation accept/reject callbacks | `app.confirm`, `app.reject-confirmation`, with ownership/generation/token validation |
| TUI/CLI control button | Protocol `take-control`; explicit release maps to `app.release-control` |
| Activity/follow controls | `view.activity`, `view.follow` |
| Automatic workflow continuation | Continue the original admitted job context; it is not a fresh UI action and cannot bypass a newly required confirmation |

## Field constraints and read results

- `view.tab.pane`: `terminal`, `linux`, `vga`, `host`, `build`, `files`.
- `view.section.name`: `fs`, `host`, `drop`, `elf`.
- `view.stage.key`: `fpga`, `sof`, `programmed`, `monitor`, `linux`, `screen`, `sdk`, `uart`.
- `view.select`: `area` is `host` or `files`; `index` is a nonnegative,
  in-range row index in the current snapshot. A stale or missing row rejects.
- `view.field.name`: `fs-path`, `files-name`, `files-copydir`. `value` changes
  the visible field only; saving, browsing or operating remains a separate action.
- `view.preview`: `mode` is `text` or `hex`; `delta` is an integer in
  `[-100000, 100000]`, clamped to the preview's available lines.
- `view.preview-state`: null when absent, otherwise `{mode, top, lines}`;
  `top` is a nonnegative line index and `lines` is bounded display text.
- `view.follow.mode`: `auto`, `on`, `off`.
- `input.send.hex`: valid hexadecimal encoding of 1..2048 bytes. The active
  input transport must support sending these bytes; no implicit mode change.
- `settings.save`: `data` follows the existing settings schema/validation in
  SPEC; `connect` and `passive` are explicit booleans. Saving settings requires
  disconnected, idle state. `settings.get` returns the same public settings
  structure, excluding credentials.
- `app.cancel-job.job`: an exact retained job ID; cancellation only succeeds
  through that job's supported safe cancellation mechanism.
- `app.confirm.token` and `app.reject-confirmation.token`: exact current preview
  tokens, subject to CONTROL's ownership and generation rules.
- `view.activity` selects the retained application activity presentation; events
  remain available independently through the protocol event cursor.
- `host.entries` and `files.entries`: `offset` is nonnegative, `limit` is
  1..64. Results contain `{entries, offset, total, next}`; the end is reached
  when `next >= total`. Each entry is a bounded summary, never file contents.
- `view.vga`: `{rows, sample_state, provenance}` with the actual current
  30 display rows. `view.transcript` returns bounded `{lines, messages}`
  first pages. `view.transcript-page` accepts `kind` (`lines` or `messages`),
  nonnegative `offset`, and `limit` 1..64 to read farther within the current
  last-100 window; the window may advance while new output arrives.
  `build.inspect` and `pipeline.inspect` expose current receipts and
  chip provenance independently of the truncated snapshot.

## Verification

Inventory tests compare these finite capabilities with actual buttons, bindings,
command parsers and modal completion paths. They exercise authorization and
argument rejection through both UI and CLI, including unchanged selected inputs
between preview and confirmation, takeover while a job continues, and a fresh
confirmation required by a composite continuation. Availability comes from
backend predicates and is projected into widgets; widget enabled state is never
the source of authority.

Bridge keyboard input uses the independently configured JTAG session. The attached
CLI and TUI share its owner and bounded input queue; `input.enter`, `input.send`
and `input.interrupt` are unavailable until that worker is ready. Blank exact
cable/device settings leave the VGA mirror read-only, with no UART keyboard
fallback. Settings/launch flags and lifecycle are defined in [SPEC](SPEC.md).
A control takeover discards queued/held old-owner bytes. Partial or unknown Set-2
delivery disables input and is never replayed or automatically released.
The explicitly separate legacy relay terminal protocol is unchanged.
