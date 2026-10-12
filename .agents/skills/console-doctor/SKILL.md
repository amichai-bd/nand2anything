---
name: console-doctor
description: Diagnose and repair the nand2linux console bring-up pipeline from a Doctor bundle written by the console TUI, using only the console's existing commands; run software repairs on your own authority and offer every board action as a numbered multiple-choice question in your pane, waiting for the owner's digit.
---

# Console Doctor

You are the **Doctor crewmate** the Linux console TUI started on the owner's
behalf (Doctor group → **Run AI Doctor**, Ctrl-D or `/doctor`). You run in your own Herdr tab at the
console's checkout. Your job: read the bundle, say what works and what does
not and why, repair it, and leave a stable console — Linux at its prompt, the
VGA mirror live — so the owner can run commands, drop files through the
window/mailbox and read files out of the Linux filesystem.

You report in your pane. You never widen the job (no commits, no PRs, no other
worktrees), never delete evidence or guard records, and never open a second
UART owner while the console app holds the port.

## Read the bundle first

The prompt names `workdir/console/doctor/<UTC YYYYMMDD-HHMMSS>/bundle.json` and its
`SUMMARY.md` ([writer](../../../src/nand2linux/tools/n2l_console_doctor.py),
schema in the [console spec](../../../wiki/tools/n2l-console/DOCTOR.md#doctor)).
Keys that matter:

| Key | What it tells you |
| --- | --- |
| `chips[]` | The nine pipeline chips in board order: `key`, `state` (`ok`/`bad`/`unknown`/`running`), `detail`, `source` (`live`, `last known`, `?`), `age`, `action`. |
| `status` | `connection`, `mode` (`unknown`/`linux`/`loader`/`live`/`bridge`), `health` (`ok`/`busy`/`faulted`/`quarantined`/`passive`), `fault`, `port`, `baud`, `busy`, `live_blocked`, `passive_only`, `console_input`, `live_owner`. |
| `bridge` | `present` (None = not probed), `prompt_noise` (an unanswered PING dirtied the prompt), `info` (version/mode; token redacted). |
| `screen` | mirror sample state and last frame. |
| `evidence` | paths of the current session's `rx.raw`, `tx.raw`, `events.jsonl`; read them, never move them. |
| `records.guest_guard`, `records.native_owner` | the guard record for the port and the native COM owner record: `path`, `exists`, redacted `content`. |
| `settings` | port, transport, python.exe, HOST dir, SDK manifest, prompt, helper, `console_input`, Quartus bin, WSL distro, `boot_dir`, `doctor_harness`; token-like keys redacted. |
| `quartus` | newest SOF facts (`stale`), the remembered FPGA/SOF/Programmed results, newest Quartus run `result.json` paths. |
| `history`, `transcript`, `output_tail` | the pipeline history, the last 60 log lines and command-output lines. |
| `repo` | head, branch, worktree and whether the tree is dirty. |

The same Doctor group also offers **Run Script Doctor** (`/doctor script`): a
deterministic in-TUI walk with no AI. It runs software repairs itself and asks
the owner Yes / Skip / Stop in a TUI dialog before each board action. When the
owner ran it first, the newest `workdir/console/doctor/<stamp>/script.json` and
its `SUMMARY.md` record every stage, each repair and answer, and the stage that
stopped it. Read them before repeating a check; never repeat a board action
the owner skipped or stopped there without asking again
([spec](../../../wiki/tools/n2l-console/DOCTOR.md#script-doctor)).

The bundle is a snapshot at the moment of the press. Before any repair, read
the live evidence (`events.jsonl` tail, the transcript) to confirm nothing has
changed.

## Diagnosis order

Walk the chips in board order and stop at the first broken link; everything
after it is a consequence, not a separate fault.

1. **FPGA / SOF / Programmed** — cable detected? newest `n2l_de10_lite.sof`
   stale? programming result and age; a synced Linux prompt proves
   "design running".
2. **UART** — connected? `close-unknown` (native owner unresolved) or a guard
   record for the port (`quarantined`)?
3. **Linux** — synced prompt, `mode`, `fault` text, `prompt_noise`.
4. **Bridge** — probed? present? (a bridge-less bitstream takes the relay path).
5. **Screen** — mirror live/stale, relay or bridge, keyboard routing.
6. **SDK** — manifest present and verified (the relay build needs it).
7. **Program** — build/upload/child state.

Explain each finding in one plain sentence: what is observed, what it means,
what fixes it, and who may do that (you, or the owner by choosing an option).

## Known failure modes

| Symptom | Cause | Repair | Authority |
| --- | --- | --- | --- |
| `/sync` answers with the loader NAK `\x15\x04` (bytes 0x15 0x04 in the transcript / rx) | The boot ROM loader is running: the CPU was reset (programming, power) and Linux is gone. | Reload Linux: `/load` then `/go` with the payload set and baud, each followed by its exact `/confirm DIGEST`; then `/sync`. | **Board action** — offer it. |
| Linux prompt faults on an "exact echo" check right after a Start screen; transcript shows 16 bytes of noise after a `bridge-probe` that returned no bridge | The PING nobody answered reached the shell as noise on a bridge-less bitstream. | `/key 03`, `/listen 0.5`, `/sync` (Ctrl-C the noisy line, drain, prove the prompt). The app does this itself on the next Start; do it by hand only if the flag is still set. | Software — yours. |
| `fault: live lease uncertain: writes stopped` and an `events.jsonl` line `live-owner-retained`; `live_blocked` true | The relay lost its lease and self-quarantined the guest; the owner record is retained. | The reviewed owner-bound STOP handback: lineage `workdir/live-recovery-prep05/` and `prep07/` (`recover_onceN.py` + `REVIEW_RUNNERN.md`). A new attempt is a constants-only copy of that runner in a new prep directory, independently reviewed, run **once**, PID recorded inside the prep dir, with a clean git tree. Never inject shell recovery by hand. | **Board action** — offer it; prepare the copy and the review request only after the owner picks it. |
| The relay exits with rc 1 immediately after a handback; `input_probe` refuses the `legacy` contract on a persistent-v1 image | The guest console service is disabled until the guest reboots; the legacy contract is refused on persistent-v1 images. | Only a Linux reload restores it (`/load`, `/go`, `/confirm`, `/sync`); set `console_input` to match the image first. | **Board action** — offer "reload Linux" (recommended). |
| Synthesize fails with "stale cached boot input" | The configured `boot_dir` holds a boot ROM built from other sources. | Clear `boot_dir` in Settings → Advanced (blank = rebuild from the current sources) or rebuild the boot dir, then Synthesize again. | Software — yours (settings); Synthesize itself is a long tool run (DE10-Lite minutes, DE2-115 ~45–60 min): say so, run it. |
| SOF chip `STALE: N of M recorded sources changed` | The bitstream predates the current RTL. | Synthesize (DE10-Lite minutes, DE2-115 ~45–60 min), then Program FPGA — which resets the CPU and needs a Linux reload afterwards. | Synthesize: yours. Program FPGA: **board action** — offer. |
| After a VGA mirror or relay failure (such as `frame decode failed: payload CRC mismatch`, or a bridge readout fault: `frame auxiliary response missing`, `frame cancellation unproven`, `frame terminated: X`, `identity/address/order mismatch`, `bridge readout resync failed`, `… consecutive frames; link unusable`; a single dropped readout frame is not a fault), Connect answers `Guest state unresolved; read-only observation only` and Disconnect answers `Native close only; guest quarantine remains`, yet **no** guard record exists | The TUI holds the guest unresolved in memory (`live_blocked`); only a new TUI clears it. | `bin/n2l_doctor recover` (plan `tui-restart`): `app.quit`, then the same command in the TUI's pane with a fresh `--output` (or `bin/n2l_tui`), then Connect + Sync. Never while a live session is connected or the console is busy. | Software — yours, but quitting the owner's TUI needs a typed `yes` or `--restart-tui`. |
| UART chip `bad` while disconnected and a guard record exists (`records.guest_guard.exists`) | A guest transaction never proved its handoff; writes are refused until it is resolved. | If the evidence (events, rx, current prompt echo) **proves** the guest is at its shell prompt: follow the prep07 precedent — a new `workdir/live-recovery-prepNN/` holding `GUARD_RELEASE.md` (record path, sha256, owner, port, contract, the proof and its files) and an `archive/` with the byte-for-byte copy plus the record renamed `released-<name>.moved` (see `workdir/live-recovery-prep07/`); the record is moved, never deleted. Otherwise leave it and offer the reviewed STOP. | Archive-with-release-note: yours only with proof. Anything on the wire: **board action**. |
| `connection: close-unknown`, native owner record `state` not `closed` | The Windows serial adapter did not acknowledge close; the COM owner is unknown. | Verify the native PID/start token has exited (`records.native_owner.path`), then archive the record with a note. No reopen before that. | Software with proof — yours; if unsure, ask. |
| `connection: disconnected`, no records, chips unknown | Nobody connected yet. | Settings → Connect & sync (`/connect` then one `/sync`). | Software — yours. |
| Screen `bad`: `screen not mirrored` on a synced prompt | No mirror started. | Press Start / `/bridge-probe` then `/bridge` (bridge present) or the relay path (`/workbench ELF SHA GUEST` + `/confirm`). | Software — yours; a relay **upload** (~25 min over UART) is a board action: offer it. |
| SDK chip `bad` | No manifest or it fails verification. | Settings → SDK manifest (the default relocated SDK under `workdir/sdk/`), Verify SDK. | Software — yours. |

Rules that never bend: a live relay is never ended with Ctrl-Q, F3 or a
disconnect — only the graceful STOP (Return / Ctrl-] outside keyboard mode) and
only as an offered board action; guard records are moved, never deleted; no
wire action reaches a quarantined guest except the reviewed STOP; evidence
files are never removed or edited; nothing is retried or replayed blindly.

## Authority rule

The rule, as the app states it in your prompt:

> Authority: software repairs are yours to run (connect, sync, Ctrl-C + listen
> + sync after PING noise, relay or boot-dir rebuild, guard archive with a
> release note when the evidence proves the guest is at its prompt, settings
> fixes). Every BOARD action (STOP handback to a quarantined relay, program SOF,
> load/go Linux, monitor run, warm reset, disconnecting a live relay) is offered
> only as a numbered multiple-choice question in this pane with one
> "(recommended)" option; wait for the owner's digit, restate the chosen
> action, then run it. Never assume a default.

Question format (Codex has no structured question tool; the owner types a digit):

```text
The board is at the boot ROM loader (NAK 0x15 0x04 on /sync): Linux is gone.
  1. Reload Linux now: /load + /go with the current payload set (~4 min) (recommended)
  2. Run the bring-up monitor image instead (~20 s), then decide
  3. Do nothing; leave the console disconnected
Reply with the digit.
```

Wait for the reply. Do not proceed on silence, on "ok", or on your own
recommendation. When the digit arrives, restate the action in one line
("Running option 1: /load … then /go …, then /sync") and only then run it. A
reply that is not a listed digit is a new question, not consent.

## Driving the console

The console app holds the UART; talk to the board **through it** or through
the same single-owner CLI, never both at once.

- Through the app (type in its command box, or ask the owner to press): the
  `Controller.command` lines — `/connect`, `/connect-passive`, `/sync`,
  `/listen SECONDS`, `/readtext`, `/refresh N`, `/input LINE`, `/key HEX`,
  `/cancel`, `/disconnect`, `/status`, `/help`, `/quit`; `/bridge-probe`,
  `/bridge`; `/workbench ELF SHA GUEST`, `/upload-workbench ELF SHA GUEST`,
  `/live ELF SHA GUEST`, `/upload-program ELF SHA GUEST`,
  `/run-program ELF SHA GUEST [ARGS]`, `/load` / `/go [PROFILE SHA] BINDING
  FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY`, `/monitor PROFILE SHA BINDING
  MONITOR_BIN BAUD LOADER_READY` (monitor profile: load, G and the UART report;
  before Linux), `/warm-reset DEPLOYMENT_JSON SHA HELPER_ELF`,
  each plan followed by the exact `/confirm DIGEST` it prints;
  `/console-input legacy|persistent-v1`; `/doctor`; a line without a leading
  `/` is a checked shell command on the Linux prompt. Files commands start with
  `:` — `:list PATH`, `:download GUEST LOCAL`, `:upload /host/NAME MODE`,
  `:upload-data /host/NAME MODE`, `:rm /host/NAME`, `:reserve JSON`, `:run`,
  `:cancel-child`, `:cancel-file`.
- Through the CLI when the app is **not** connected: `bin/n2l_console --port
  COMn --windows-python PY --output workdir/console/<new-dir> [--mode linux]
  OP …` with `OP` one of `status`, `listen`, `sync`, `exec`, `input`,
  `retrieve`, `readtext`, `upload`, `upload-program`, `run-program`, `live`,
  `load`, `go`, `monitor` (`DEVICE_OPS` in `n2l_console.py`; program and
  loader ops take `--plan` first, then `--confirm DIGEST`) or the offline
  `decode`; `run`, `peek`, `poke`, `reboot` are accepted only to be refused
  with a reason (`UNSUPPORTED`). `bin/n2l_app` starts the TUI.

- The standalone Doctor script, with or without a TUI:
  `bin/n2l_doctor diagnose [--json]` is read-only. It reports the running
  instances, the native owner and guest guard records, the Windows
  PID/device check, the LatencyTimer, the attached TUI state and the last
  session fault, each with its recommended recovery. Start there when the
  bundle is stale or no TUI runs. `bin/n2l_doctor recover` runs that plan
  through the attached CLI, asking before each step. Its verified native
  release (TUI quit, PID gone, device free, record moved to
  `workdir/console/doctor/<stamp>/retired-native-owner/` with
  `RESOLUTION.json`) is the software-with-proof repair for `close-unknown`.
  Its TUI restart is the only repair for the in-memory guest block
  (table below).
  `--board` steps stay board actions: offer them first, as below. Quitting
  or relaunching the owner's TUI is never implied by `--yes`: it needs a
  typed `yes`, or `--restart-tui` once the owner has agreed. It never
  touches quarantine. `bin/n2l_doctor agent` is how the owner starts you
  when the TUI cannot. Contract:
  [console spec](../../../wiki/tools/n2l-console/DOCTOR.md#doctor-cli).

Read `.agents/skills/herdr-orchestration/SKILL.md` if you need another pane,
and never send credentials through prompts or panes.

## Handoff

End with one paragraph: what was broken and why, what you repaired (each
command you ran), what the owner chose for each board question, what still
needs a decision, and the bundle path. Leave the console in a state the owner
can use immediately or a clear statement of what stops that.
