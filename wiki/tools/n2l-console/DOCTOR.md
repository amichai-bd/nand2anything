# Console Doctor

Diagnosis and repair paths of the [console](SPEC.md).

<!-- wiki-budget: all three Doctor paths share one bundle, authority split and finding table cited by the console-doctor skill and Doctor code -->

## Doctor

The Doctor popup offers **Run AI Doctor** (`app.doctor`, below) and **Run
Script Doctor** (`app.script-doctor`, `/doctor script`,
[Script Doctor](#script-doctor)). The [console-doctor skill](../../../.agents/skills/console-doctor/SKILL.md)
owns the crewmate procedure.

**Run AI Doctor** (popup, **Ctrl-D** since every F-key is taken, or `/doctor`;
[n2l_console_doctor.py](../../../src/nand2linux/tools/n2l_console_doctor.py))
is always enabled, even disconnected, faulted, quarantined or live, because it
reads state and files only. One press, each step reported in the transcript:

1. **Bundle.** `bundle(controller, workbench, settings, repo_root)` and
   `write_bundle` write `<checkout>/workdir/console/doctor/<stamp>/bundle.json`
   (stamp UTC `YYYYMMDD-HHMMSS`, `-N` suffix within one second, never
   overwritten) and `SUMMARY.md` (one line per chip `✔/✘/? key — detail
   [source, age]`, the fault, guard/native/Quartus records, settings, evidence
   paths, transcript tail). Any key containing `token`, `identity`, `password`
   or `secret` becomes `<redacted>` at every depth; evidence files are named by
   path, never copied.
2. **Launch.** `workspace_id()` takes the `herdr workspace list` workspace
   labelled `nand2anything` (the focused one when several);
   `launch_plan`/`launch` run the
   [herdr-orchestration](../../../.agents/skills/herdr-orchestration/SKILL.md)
   lines: `herdr pane list --workspace WS`, `herdr tab create --workspace WS
   --cwd <checkout> --label doctor-<stamp>`, `herdr pane list` again (the new
   pane is the one with the created tab's `tab_id`, else the one new pane whose
   `cwd` is the checkout), `herdr pane process-info --pane <pane>` every 0.5 s
   for at most 20 s (`PANE_READY_SECONDS`) until the foreground is only a shell
   (`bash`, `zsh`, `sh`, `dash`, `fish`), then `herdr agent start
   doctor-<stamp> --kind codex --pane <pane> --timeout 30000 -- --yolo` (or,
   with Settings → Advanced **Doctor crewmate harness** `claude`, `--kind claude
   … -- --model claude-opus-5-5 --permission-mode auto`), retried after
   `agent_pane_busy` until the same deadline, and `herdr agent prompt
   doctor-<stamp> '<prompt>'`. `doctor-<stamp>` (`agent_name`) obeys herdr's
   rule (lowercase letter first, then lowercase letters, digits, `-`, `_`,
   1–32 characters), hence no `T`/`Z` in the stamp.
3. **Report.** `Doctor: bundle <path> (summary <path>)` and `Doctor: tab <id>
   pane <id> agent doctor-<stamp> (<harness>)`. A failed step (no `herdr`, no
   workspace, no shell within the bound, nonzero exit) gives one `ERROR Doctor:
   crewmate not launched (<reason>); run manually: herdr tab create … && herdr
   agent start … && herdr agent prompt …` line; the bundle stays. A created tab
   is closed first (`herdr tab close <tab>`) and the reason ends `tab w4:t2B
   (label doctor-…) closed`; only if that close fails does it name the tab,
   pane and label (`… already exist — reuse or close them`) with the manual
   command starting at `herdr agent start` on that pane.

The prompt names the bundle, the console-doctor skill, the goal (a stable
console with Linux running and the VGA mirror live) and `AUTHORITY_RULE`
verbatim: software repairs (connect, sync, Ctrl-C + listen + sync after PING
noise, relay or boot-dir rebuild, guard archive with a release note when the
evidence proves the guest is at its prompt, settings fixes) run on the
Doctor's authority; every **board action** (STOP handback to a quarantined
relay, program SOF, load/go Linux, monitor run, warm reset, disconnecting a
live relay) is offered only as a numbered multiple-choice question in the
Doctor's pane with one `(recommended)` option, waits for the owner's digit, is
restated, then runs; never a default. The AI Doctor has no TUI dialog; it is a
crewmate spawned for the owner that never widens its job.

| Bundle key (`schema` 1, JSON-plain) | Content |
| --- | --- |
| `schema`, `timestamp` | `1`; UTC `YYYY-MM-DDTHH:MM:SSZ`. |
| `repo` | `root`, `head`, `branch`, `worktree` (`unknown` without git), `dirty` (bool or `null`). |
| `chips[]` | `key`, `state`, `label`, `detail`, `source`, `age`, `action`. |
| `status` | `connection`, `mode`, `health`, `fault`, `port`, `baud`, `busy`, `live_blocked`, `passive_only`, `console_input`, `live_owner`. |
| `bridge` | `present` (`null` = not probed), `prompt_noise`, `info` (version, mode; token redacted). |
| `screen` | `sample_state`, `sample_time`, `frame_updates`. |
| `evidence` | `output`, `session_output`, `rx`, `tx`, `events` (derived from `session_output` with no session). |
| `records` | `directory` (main repository `workdir/n2l-console-owners`), `guest_guard`, `native_owner`: `path`, `exists`, redacted `content` or `error`. |
| `settings` | `port`, `transport`, `windows_python`, `host_directory`, `sdk_manifest`, `prompt`, `helper`, `console_input`, `quartus_bin`, `wsl_distro`, `boot_dir`, `loader_profile`, `loader_profile_sha256`, `loader_binding`, `doctor_harness` (token-like keys redacted). |
| `workbench` | `manifest`, `remote`, `child_state`, `message`. |
| `quartus` | `sof` (cached scan: path, name, mtime, sha256, `stale`, detail), `last` (`fpga`, `sof`, `programmed`), `runs` (newest three `workdir/console/quartus/*/result.json`). |
| `history[]` | Last 20 pipeline entries, newest first. |
| `transcript[]`, `output_tail[]` | Last 60 controller log and command-output lines. |

`doctor_harness` (`codex` default, `claude`) is saved in
`workdir/launchers/n2l_tui.json`. Tests
([test_n2l_console_doctor.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor.py),
the app suite, [test_n2l_console_setup.py](../../../src/nand2linux/tools/tests/test_n2l_console_setup.py),
the launcher suite): bundle content and redaction, summary, prompt, exact argv
of both harnesses, `launch` with a recording fake `run` and fake clock (pane by
tab id or cwd; busy once then a shell; never a shell or stays busy, ending with
the tab closed and one line; failed close naming tab and pane; first failing
step stops), the button/Ctrl-D/`/doctor` paths, the settings key. No test
spawns a process or writes repository settings.

## Script Doctor

**Run Script Doctor** and `/doctor script`
([n2l_console_script_doctor.py](../../../src/nand2linux/tools/n2l_console_script_doctor.py))
run a deterministic in-TUI doctor with no AI; they need TUI control. A
checklist dialog shows each stage `pending`, `running`, `pass`, `fixed`,
`skipped` or `failed` with its observation; Close hides it (the run
continues); **Stop run** ends it; each finished stage is one `Script Doctor:
…` transcript line. Checks read only the app's live objects; each failure names
one repair.

| # | Stage | Pass when | Repair |
| --- | --- | --- | --- |
| 1 | Serial ownership | No guest guard record, no unresolved native owner record, no in-memory guest block | Read-only probe with `bin/n2l_doctor`'s `gather` + `classify`; a native record whose release that classifier plans, with PID proven gone and device free, is moved (software). Otherwise fails naming the CLI path: quarantine (owner-only), `close-unknown` or the block (`bin/n2l_doctor recover`, TUI restart), a live session with the block (Run AI Doctor). |
| 2 | FPGA (USB-Blaster) | Last detection succeeded, or Linux answered | Detect (probe, `pipeline.detect`). |
| 3 | SOF fresh | Newest SOF exists, not stale, boot ROM directory not stale | Re-synthesize (board, `pipeline.synth`; a stale boot directory is rebuilt first). |
| 4 | Programmed | Linux answered, or the last programming succeeded after the SOF mtime, or this run programmed (a re-synth in this run needs a new Program) | Disconnect a non-live UART (software), Program SOF (board, `pipeline.program`); a live mirror fails the stage. |
| 5 | UART connected | Connected, not passive, no PING noise | Connect & sync (`pipeline.connect`); right after a Program in this run Connect without sync (`console.connect`); passive: Disconnect + Connect & sync; noise: Ctrl-C, Listen 0.5 s, Sync. No port or `close-unknown` fails. |
| 6 | Linux booted | Mode `linux`, `live`, `bridge` or `files`, health ok | `unknown`/`boot-pending`: Sync. Shell-exchange fault: Disconnect + Connect & sync. Loader fault or mode (`cli.fault_kind` `not-linux`), or a Program in this run: load Linux (board, `console.command.dma-load` of the production payload; a faulted session reconnects first); without the payload the monitor (board) when it can run, else fail. Monitor mode and other faults fail. |
| 7 | Synced shell and bridge | Prompt synced, bridge presence known | Noise: Ctrl-C, Listen 0.5 s, Sync; not probed: Probe bridge. |
| 8 | VGA mirror | Mirror live | Start screen through the bridge (software), or the relay when the bitstream has no bridge (board: build and upload). |

The production payload is `fw_jump.bin`, `Image`, `nand2linux_2m.dtb` in the
main repository's `workdir/console/linux-payload/`, checked against
[console_dma.json](../../../src/nand2linux/cfg/console_dma.json) as `bin/n2l_doctor
recover --payload-dir` does.

| Rule | Contract |
| --- | --- |
| Authority | Probes and software repairs run at once. Board actions (re-synthesize, program, load Linux, monitor, relay upload) are asked in a TUI dialog **Yes** / **Skip** / **Stop** (Esc is Stop); only Yes runs the existing action as a tracked job, and that Yes confirms the job's own confirmation (Program dialog, `/dma-load` digest); a software step that asks for confirmation fails. Skip records `skipped` and continues, except at Linux booted. Answer buttons and Stop run have no attached action: a CLI can start the run but never approve board actions. No STOP handbacks, warm resets, TUI restarts or guard releases: those stages fail naming the CLI or AI path. |
| Run | A repair is never repeated within a stage (a repeated repair or a job not `succeeded` fails it); the first failed stage ends the run, later ones stay `pending`; a busy console is waited for ≤ 60 s per stage; repairs reuse control actions and the job tracker, and Stop run cancels through `app.cancel-job`. |
| Ownership probe | Worker thread, from a snapshot of this TUI; the Windows device probe runs only when this TUI is the only console, has no session, is idle and disconnected (`gather(..., quiet_instance=…)`); the move is `retire_native_record`, rechecking SHA-256 and that no other console started, to `workdir/console/doctor/<stamp>/retired-native-owner/` beside `RESOLUTION.json`; never deleted. |
| Result | A background job writes `script.json` (schema 1, `kind` `script-doctor`: `outcome` `healthy`/`failed`/`stopped`/`incomplete` with the stage, `outcome_text`, `repo`, every stage's `key`, `title`, `result`, `observed`, `steps` (action, authority, label, args, observation, answer, outcome, detail), final `status`, `chips`, `settings`, redacted) and `SUMMARY.md` (pointing at Run AI Doctor when unhealthy) to a new `<checkout>/workdir/console/doctor/<stamp>/`; the transcript names outcome and paths. |

Tests ([test_n2l_console_doctor.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor.py),
the app suite) with fake states: all healthy (no question); stale SOF (Yes
synthesizes, Skip records); not programmed (Program and load questions);
faulted with a proven-stale native record released then Connect, nothing moved
without proof; a guard record; Linux not booted (load question, Skip ends,
monitor fallback); Stop with later stages pending; busy bound, no repeated
repair, failed job, cancel on Stop; no board action without Yes; bundle
redaction. The app test presses the button and types `/doctor script` against
patched Quartus and serial fakes: Skip and Stop run nothing, Yes runs
Synthesize and Program once each, the run stops at a failed Connect, both
bundles are written.

## Doctor CLI

`bin/n2l_doctor` ([n2l_console_doctor_cli.py](../../../src/nand2linux/tools/n2l_console_doctor_cli.py))
works when the app is faulted, has quit or left a native owner record. It
reads the main repository's `workdir/` (`--repo-root` overrides) and launcher
settings (`port`, `windows_python`, `doctor_harness`). Every subcommand holds
its attachment in memory (`MemoryClient`: the `n2l_console_cli.Client`
protocol without a session file); the TUI's audit still records its reads.

```sh
bin/n2l_doctor diagnose [--json] [--save]
bin/n2l_doctor recover [--yes] [--restart-tui] [--board --payload-dir DIR] [--json]
bin/n2l_doctor agent [codex|claude] [--dry-run] [--json]
# global: --instance ID  --port COMn  --windows-python PY  --repo-root DIR
```

**`diagnose`** is read-only, exits 1 on any fault finding, and writes only with
`--save` (`diagnose.json`, `SUMMARY.txt` under
`workdir/console/doctor/<stamp>/`). It inspects:

| Source | Rule |
| --- | --- |
| Console instances | [Discovery](CONTROL.md#discovery-and-attachment); with one instance or `--instance` it reads `state` (connection, mode, health, fault, busy, jobs, Program chip). |
| Native owner records `workdir/n2l-console-owners/COMn.json` | **Held** when `open` while a console runs; anything else is **native ownership unknown** (including `open` with none running). A release is planned only when the TUI agrees ownership is unresolved: none running, or `close-unknown`, or `disconnected`/`closed` and idle with no job. Otherwise **transient** (an ordinary connect writes `starting; ownership unknown` without a PID for about 5 s): info, no plan, also when nothing could be attached. A record without `native_pid_start_token` is never planned for release (`native-manual`, owner only). |
| Guest guards `guest-*.json` | **Quarantine**. |
| Windows check (native `python.exe`) | Reads the FTDIBUS `LatencyTimer` and port serial from the registry. For an unknown record the recorded PID is **gone** only on positive evidence: `OpenProcess` fails with `ERROR_INVALID_PARAMETER` (87); or `GetExitCodeProcess` succeeds with a code other than `STILL_ACTIVE` (259); or `GetProcessTimes` succeeds with another creation time (reuse); both return values checked. Access denied, failed reads, missing start time or a running matching process leave it unproven. Only with no console running and the PID gone, a D2XX `FT_OpenEx` then `FT_Close` (no UART bytes, the driver's `ftd2xx.dll`, a read-only diagnostic) proves the device free. |
| In-memory guest block (`Controller.live_blocked`) | Set by a failed bridge, live, workbench or Files operation that faults the session; writes no guard file; Connect answers `Guest state unresolved; read-only observation only`, Disconnect `Native close only; guest quarantine remains`; only a new TUI clears it. Evidence without control: transcript messages in every `view.transcript-page` (`guest state unresolved, no reconnect/sync`, `live state unresolved: no reconnect/sync`, the two refusals); VGA sample state `guest quarantine possible`; with control already owned, a refused `console.connect` while disconnected and idle (non-owners see only `not_owner`); a VGA frame fault alone. |
| Last `fault` event | Newest `events.jsonl` under `workdir/console/*/` and `workdir/console-control/*/`, cleared by a later `mode linux`; history only with a TUI attached. |

Each finding has status `ok`/`info`/`fault`, the observation and one plan with
its authority; `--json` prints `{schema: 1, findings, recommended, facts}`,
redacted (owner tokens never printed).

| Finding | Plan | Authority |
| --- | --- | --- |
| In-memory block without a guard file, including VGA `frame decode failed: payload CRC mismatch` | TUI restart (`app.quit`, new TUI), then Connect + Sync | software |
| Bridge VGA readout faults (kind `vga-readout`, still faults after drops): `frame auxiliary response missing`, `frame auxiliary sequence/deadline mismatch`, `frame cancellation unproven`, `frame terminated: X`, `identity/address/order mismatch`, `rejected cancellation without complete matching DONE`, `bridge readout resync failed`, `… consecutive frames; link unusable`, any other `… no frame published`; the hunt bound as `frame decode failed` | TUI restart then Connect + Sync (start a console first if none runs) | software |
| The block while a `live`, `bridge` or `files` session is connected | `bin/n2l_doctor agent` (ends only with graceful STOP) | board (offered by the Doctor) |
| Shell-exchange fault texts: `status/prompt mismatch`, `deadline waiting for`, `echo mismatch`, `unconsumed bytes`, `sync body not empty`, `shell echo …`, `reply completed after deadline` | Ctrl-C where admitted, Disconnect, Connect, Listen 0.5 s, Sync | software |
| Program chip running | Wait; or Ctrl-C, Return (bridge), Sync | software |
| Disconnected, no fault / prompt not verified | Connect + Sync / Sync | software |
| Native ownership unknown with a PID token, TUI agreeing | Verified release | software with proof; quitting the TUI needs typed `yes` or `--restart-tui` |
| Native ownership unknown without a PID token | `native-manual` | owner only |
| Unknown record, TUI not agreeing | None; diagnose again when idle | — |
| Loader, DMA or monitor faults (`post-DMA …`, `post-G strict Linux synchronization failed`, `Linux sync forbidden`, `loader`, `boot DMA …`, DMA deadline/short-write/read/guard, `reset/reidentify`, `monitor halted`, `monitor report …`), `loader`/`monitor` mode | `pipeline.program`, Connect, `console.command.dma-load` of the production profile, Sync | **board** |
| Guest guard on disk | The skill's owner-only procedure, printed | owner only |
| No console running | Start `bin/n2l_app`, rerun | software |
| Other fault text (a bare `failed` or `status` is not enough) | `bin/n2l_doctor agent` | software |
| LatencyTimer ≠ 1 ms | Optional owner setting (Device Manager, admin) | owner only |

**`recover`** runs the recommended plan of the first blocking finding (order:
quarantine, native ownership, TUI state, running program, last event), only
through the attached TUI CLI (`take-control`, finite actions, `confirm`,
`job`, `app.release-control`); it never opens a COM port.

| Rule | Contract |
| --- | --- |
| Prompts | Every step and returned TUI token is asked first; a decline stops (a token is rejected with `app.reject-confirmation`). Software `[y/N]`, skipped by `--yes`; TUI level (quitting the owner's TUI, typing the relaunch line into its pane) needs typed `yes` or `--restart-tui`, never `--yes`; board needs typed `yes` always. Without a terminal an unskipped prompt is refused. |
| Board steps | Only with `--board`; `--payload-dir` must hold `fw_jump.bin`, `Image`, `nand2linux_2m.dtb` matching size and SHA-256 in `console_dma.json`, checked first. |
| Jobs | Bounded waits; anything but `succeeded` stops with no retry; a job active at timeout is reported, not repeated; control released at the end. |
| Ctrl-C | Only where admitted: `input.enter`, `input.send 03`, `input.leave` in a live mirror's keyboard mode, or `/key 03` on a verified healthy shell; otherwise skipped with the reason. |
| Verified release | Refused for a PID-less record before anything is quit. A running console is quit (`app.quit`) only when a fresh `state` shows it idle with connection `close-unknown`, `disconnected` or `closed`, and discovery must show no instance within 10 s. Facts are regathered; the record is released only when the PID is gone, the device free, its SHA-256 unchanged and discovery just before the move still empty. It is renamed to `workdir/console/doctor/<stamp>/retired-native-owner/COMn.json` beside `RESOLUTION.json` (`moved_at`, `from`, `sha256`, `reason`, `verification`, `authority`; no token), never deleted. |
| TUI restart | Refused with a guard on disk, a connected live session, or a busy or job-running console. The TUI's pane is the one whose foreground process is the instance PID (`herdr pane list`, `herdr pane process-info`); argv and cwd from there or `/proc/<pid>/`. The relaunch line is `cd CWD && ARGV` keeping every flag except `--output`, which becomes `<old>-restart-<stamp>`. After `app.quit` the instance must vanish within 10 s; the line is typed with `herdr pane run` only after a second TUI-level confirmation and only at a shell foreground; it waits ≤ 60 s for a new instance, else prints the line (and `bin/n2l_tui` as the alternative). Connect + Sync is left to the next `recover`. |
| Quarantine | Guard records are only read, never moved or edited; a quarantine finding stops `recover` before any step. |

**`agent`** writes a schema-1 bundle from files and the attached `state`
(chips, status, records, newest-session evidence, `source: bin/n2l_doctor
agent`, the diagnose report under `doctor_cli`; screen, bridge, history and
transcript empty) and starts the crewmate with the same
`workspace_id`/`launch_plan`/`launch` (harness `codex` or `claude`, default the
setting; the prompt says where the bundle came from). `--dry-run` prints the
plan; a failed launch prints the manual command.

Tests ([test_n2l_console_doctor_cli.py](../../../src/nand2linux/tools/tests/test_n2l_console_doctor_cli.py))
fake discovery, the attached CLI, the Windows check and git: every
classification (including non-fault `failed`/`status` texts), PID-gone and
reuse evidence, the embedded Windows script under fake
`kernel32`/`ftd2xx`/`winreg` (87 against access denied, failed reads, reuse, no
device probe before PID proof), the device probe only without a console,
prompt levels (`--yes` without a terminal never quits or types; `--restart-tui`;
typed `yes`), `--board` gating, release refused for PID-less records and busy,
job-running or connected consoles, write-free `diagnose` and `--save`, the
in-memory client, payload checks, no retry, token rejection, the Ctrl-C path,
the verified release (moved never deleted, quarantine byte- and mtime-
identical), every refusal, `--json` redaction, the agent bundle and plan; for
the block each evidence source (a marker on the second transcript page,
owner-only capabilities), a guard on disk winning, the live refusal, relaunch
with a fresh `--output`, the printed command without a pane, no typing at a
non-shell pane, declined quit or relaunch, a TUI that does not exit.
