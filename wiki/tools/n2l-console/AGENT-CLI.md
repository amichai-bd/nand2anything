# Agent quick guide: control the running TUI

Use the attached CLI; the TUI keeps sole ownership of UART/FPGA resources.
Run from the repository root. The [control contract](CONTROL.md) and
[action reference](ACTIONS.md) own the full behavior and argument schemas.
When no TUI is running, boot Linux or type one line with the one-shot
[headless commands](SPEC.md#headless-board-actions). They print a plan
unless given `--yes`, and refuse while any console endpoint or ownership
record exists.

## Attach once, inspect first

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
```

Replace `INSTANCE_FROM_DISCOVER` with the intended checkout/process from
discovery. Keep this directory for subsequent commands; do not attach again
for each call. The session file contains credentials: never print or commit
it. Use a separate file for each independent client, and serialize commands
sharing one file. After a TUI restart, discover and explicitly attach again.
Do not launch another device CLI or open COM/UART beside the TUI.

Inspection needs no takeover. If the human is playing or testing, leave their
control, keyboard and view alone. Navigation is read-only to the device but
still changes the human's screen.

## Act, confirm, wait, hand back

These are individual examples, not a batch to run blindly. Inspect each reply
before choosing the next command. Take control only for the authorized task.

```bash
n2lc take-control
n2lc action build.select-program '{"id":"snake"}'
n2lc action build.build
n2lc job JOB_FROM_REPLY --wait --timeout 30
n2lc action build.inspect
n2lc action build.copy-to-fpga
n2lc confirm TOKEN_FROM_REVIEWED_PREVIEW
n2lc jobs
n2lc job JOB_FROM_REPLY
n2lc action app.release-control
```

- Check top-level `ok` and process exit status. An accepted action is not proof
  of completion: its `result` contains `value`, `job` and `confirmations`.
  Read-only action data is under `result.value`; `state` data is under `result`.
- Inspect each confirmation's exact effect, paths, hash and arguments before
  confirming its token. A job may need another confirmation during its workflow.
- `job --wait` timing out leaves the operation running. Read `state`, `jobs`
  and confirmations; do not repeat the original mutation. Only `succeeded`
  plus the operation's receipt proves the reported result. Run's “command
  sent” receipt does **not** prove that the program ran or exited.
- `capabilities` gives finite action names, required fields, availability and
  refusal reasons. Do not guess a lower-level command to bypass a refusal.
- A takeover invalidates old confirmations and disables keyboard mode.
  On stale ownership, inspect first; do not automatically take control back
  from the human. `app.release-control` returns ownership to TUI and also
  disables keyboard mode; the human clicks the VGA mirror or presses **K**
  on the VGA tab to enable it again.

## Common inspection and UI actions

```bash
n2lc action view.vga
n2lc action view.transcript-page '{"kind":"messages","offset":0,"limit":32}'
n2lc action view.tab '{"pane":"build"}'
n2lc action build.preview
n2lc action view.preview-close
n2lc action view.close
n2lc events --after 0
n2lc action app.cancel-job '{"job":"JOB_FROM_REPLY"}'
n2lc action app.reject-confirmation '{"token":"TOKEN_FROM_REPLY"}'
```

`view.vga` returns actual rows plus freshness/provenance; stale rows do not
prove current execution. Transcript pages use `kind: lines` or `messages`,
`limit` 1–64, and `next` for further pages. Events are the action audit.
`view.preview-close` closes the source/file preview; `view.close` dismisses
the top popup. **Q/Esc/Close** exits the visible source/activity popup.
`app.cancel-job` requests safe cancellation; wait for its final outcome.

For deliberate keyboard input, select the VGA tab, use `input.enter`, then
`input.send` with `{"hex":"71"}` for **q**, and `input.leave` afterward.
Input is queued: inspect fresh VGA/output to establish the effect. Sending
**q** to a shell types a letter; send it only to a known running game.
**Ctrl-]** leaves keyboard mode. Taking/releasing control can move the view
when Follow is enabled; inspect the rendered TUI when validating human UX.
Herdr is useful for that visual check, not as a second device controller.

Build Copy and Run each use the same plan → confirm → job flow. Review the
exact file, byte count and hash, plus the exact command and arguments for Run.
The approved job pauses active VGA, checks the Linux shell where needed,
performs Copy or Run, and restores prior mirroring. It also finishes file
browsing after Copy, or before checking the shell for Run. Routine manual
Return, Sync, Finish Files and Start screen actions are unnecessary. Existing
file collisions still require their separate decision. If VGA was stopped,
it stays stopped, including after Run.

`build.build-copy-run {"arguments":"..."}` chains Build, Copy and Run under one
confirmation; wait for its job and read `result.phases` to see which phase
stopped it. The individual actions stay available for debugging one step.

An unknown foreground program may receive the explicitly approved shell check;
a failed check stops Copy/Run. Never infer readiness from old VGA rows or
interrupt a program automatically. Wait for the composite job: a published
Copy or sent Run command can remain valid even if later closure/restoration
fails. Inspect its actual receipt and error instead of repeating the action.

A successfully closed mailbox Files interval verifies bridge presence on the
current connection, including when VGA has never been started. A subsequent
approved Run can use that evidence; no preliminary manual probe is needed.
When VGA was stopped, the same-session completed Run receipt may allow an
explicit `console.screen` (or `console.command.bridge`) to observe the running
program. Check capabilities first. This does not replay Run or prove program
completion; ordinary raw input does not grant this exception. The current
owner and existing session/bridge identity guards still apply. The legacy
relay requires a checked idle shell and cannot observe an unknown foreground.

`console.return` releases the hardware bridge. With an unknown foreground its
successful job reports `bridge_released: true`, `shell_mode: unknown` and
`program_exit: not observed`; it sends no automatic shell probe. The program
may still be running. Use deliberate game input and observed output to establish
exit before explicitly requesting `console.sync`. Independent Files entry
remains unavailable until idle-shell readiness is established. Guided Build
Copy/Run may instead offer the explicit shell-check plan described above;
that approval does not change ordinary Return's no-probe behavior. Zero-write bridge admission refusals are
ordinary failed jobs; actual claim/write/reply/release uncertainty still faults
and blocks the session. Preserve that evidence; never clear quarantine or
replay an uncertain command merely to make progress.

`n2lc shell` provides the same commands interactively. Its `exit`/`quit`
ends only that CLI shell; `action app.quit` closes the TUI itself.

## Bridge frame and input timing

The bridge negotiates streaming, 64-word reads or legacy 16-word reads from PING
capabilities. Benchmark through the sole attached TUI; preserve its explicit baud
and Windows settings. The [console SPEC](SPEC.md) owns telemetry boundaries.
Use `bridge-frame` request/receipt/publication timestamps for acquisition;
`bridge-frame-ui-delivery`, `bridge-frame-widget-updated` and
`bridge-frame-ui-refresh` identify separate host UI stages. A Textual refresh
callback is not evidence of remote-phone display or network latency.
For supported keys, join `input-enqueued` byte-offset ranges with
`bridge-input-ack` and its final `batch_complete` ACK; this isolates in-process
queue acceptance through device acknowledgment from CLI process/socket startup.
Report dropped or unsupported input separately and never replay an uncertain key.

Bridge keyboard input uses the independently configured JTAG session. The attached
CLI and TUI share its owner and bounded input queue; `input.enter`, `input.send`
and `input.interrupt` are unavailable until that worker is ready. Blank exact
cable/device settings leave the VGA mirror read-only, with no UART keyboard
fallback. Settings/launch flags and lifecycle are defined in [SPEC](SPEC.md).
A control takeover discards queued/held old-owner bytes. Partial or unknown Set-2
delivery disables input and is never replayed or automatically released.
The explicitly separate legacy relay terminal protocol is unchanged.
