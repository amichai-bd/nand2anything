---
name: herdr-orchestration
description: Operate nand2anything as a Herdr-first development environment by creating tabs and panes, launching Codex or Claude Code crewmates in their verified autonomous modes, sending bounded prompts, monitoring state, reading handoffs, and preserving git worktree isolation.
---

# Herdr orchestration

Herdr is the preferred interactive environment for the nand2anything
firstmate and crewmates. It provides persistent workspaces, tabs, panes, agent
launching, state, and communication. Git, GitHub, `AGENTS.md`, and
`agent-flow` remain authoritative for source ownership and delivery.

Use the installed CLI contract (`herdr --version` and subcommand `--help`)
rather than assuming flags from a different release. The verified baseline is
Herdr 0.8.2.

## Map work to the interface

- One Herdr workspace represents this repository.
- Give each active issue or operational concern a labeled tab.
- Give each independently executing crewmate its own pane and git worktree.
- Codex and Claude Code are supported crewmate harnesses. Select the harness
  for the task; their authority and delivery obligations are identical.
- A pane, tab, or agent session never replaces the issue branch/worktree
  required by `agent-flow`.

Inspect before creating anything:

```text
herdr status server
herdr workspace list
herdr tab list
herdr pane list
herdr agent list
```

Reuse the existing `nand2anything` workspace when present. Create a labeled tab
at the exact repository or issue-worktree path, then split panes as needed:

```text
herdr tab create --workspace <workspace-id> --cwd <absolute-path> --label <label>
herdr pane split <pane-id> --direction right --cwd <absolute-worktree-path>
```

Do not place two independently writing crewmates in the same git worktree.

Use the active-crewmate ceiling in `AGENTS.md` (ten, excluding the firstmate).
Count authors, reviewers and babysitters across the orchestration tree; a
different harness does not create an additional crew allowance. Open PRs are
not limited. Crew capacity is not a compute budget: schedule
compiler, simulator and native-tool slots separately. Respect each harness's
runtime limits; the repository ceiling does not override them.

## Start and name crewmates

Start an agent only in a pane at an interactive shell prompt. Every new
crewmate launches in its harness's autonomous permission mode, as `AGENTS.md`
requires. Harness arguments follow the `--` separator:

```text
herdr agent start <crewmate-name> --kind codex --pane <pane-id> --timeout 30000 -- --yolo
herdr agent start <crewmate-name> --kind claude --pane <pane-id> --timeout 30000 -- --model claude-opus-5-5 --permission-mode auto
```

The flags are harness-specific and not interchangeable:

- Codex: `--yolo` skips approval and sandbox prompts. It is a hidden alias that
  `codex --help` does not list; the installed binary accepts it.
- Claude Code: `--model claude-opus-5-5` pins Opus 5.5 and
  `--permission-mode auto` enables auto mode. Literal `--yolo` is **not** a
  Claude Code option; `claude --yolo` fails with
  `error: unknown option '--yolo'` and no session starts.

Autonomous mode removes harness permission prompts only. It grants no
authority beyond the issue contract, does not relax safety or credential
rules, does not loosen worktree isolation, and does not replace independent
review. Prompts still state scope, allowed mutations, and escalation.

Before the first launch on a machine, or after a harness update, confirm the
installed binaries accept the flags without starting a session:

```text
codex --version && codex --yolo --version
claude --version && claude --permission-mode auto --model claude-opus-5-5 --version
claude --yolo </dev/null
```

Codex rejects unknown flags (`error: unexpected argument`), so a printed
version confirms `--yolo`. Claude validates `--permission-mode` choices but
prints its version even with an unknown option, so the third command must fail
with `unknown option '--yolo'` to confirm the boundary. Verified baseline:
Herdr 0.8.2, Codex CLI 0.159.3, Claude Code 2.1.287.

After launch, read the rendered session before sending work. A Codex pane shows
`permissions: YOLO mode`; a Claude pane header names `Opus 5.5` and its
footer shows `auto mode on`. If either is missing, stop the session and relaunch
with the correct arguments rather than prompting through approvals.

A shell alias can silently add arguments: the board host's shell aliases
`claude` to add `--dangerously-skip-permissions`, which replaces auto mode.
Launch Claude crewmates from a pane where `claude` is not aliased (check with
`type claude`; run `unalias claude` in that pane first), then re-check the
footer for `auto mode on`.

```text
herdr agent read <crewmate-name> --source visible
```

Use a short role/issue name such as `issue-12-author` or `pr-12-reviewer`.
Confirm detection with `herdr agent get <name>` or `herdr agent list` before
sending work. A reviewer crewmate uses a separate detached review worktree and
must not share the implementer's pane or branch; launch and babysit it with
`../pr-reviewer/SKILL.md`, which pins the Codex model (`-m gpt-6-astra`).

## Communicate and monitor

Send a bounded task containing the issue/PR, exact SHA when reviewing, worktree
path, acceptance checks, applicable skills, allowed mutations, and required
handoff. When physical evidence is involved, tell the crewmate it can see the
board through the [board webcam](../board-webcam/SKILL.md). Never send
credentials or private tokens through pane text or prompts.

```text
herdr agent prompt <crewmate-name> '<task>'
herdr agent wait <crewmate-name> --until idle --until done --until blocked --timeout <ms>
herdr agent read <crewmate-name> --source recent-unwrapped --lines <n>
```

Use finite wait timeouts so the firstmate remains responsive. While an agent
is `working`, read it with `--source visible`; history sources return
`agent_not_idle` until it is idle. A Herdr state is
a scheduling signal, not delivery evidence: read the handoff and independently
verify git status, commit SHA, tests, PR state, and review verdict. If an agent
is blocked, read its output, resolve what is within scope, and prompt it with
the answer. Only the firstmate communicates decisions to the owner.

Use `herdr agent prompt`, not raw keystrokes, for normal agent messages. Reserve
`herdr agent send-keys` and pane-level input for recovery when the structured
agent command cannot work, and inspect terminal output before sending control
keys.

To pair a Claude Code author with an adjacent monitor-only Codex babysitter
that keeps the author moving through routine in-scope prompts, follow
`../herdr-babysit/SKILL.md`. It builds on the launch and communication
commands above and adds the babysitter's decision boundary and handoff.

## Multiple machines

Herdr 0.9.3 reaches every saved SSH machine, so one firstmate can observe and
direct agents on any of them. A machine's label comes from `herdr machine
list`. Any command takes `--machine <label>` to run there:

```text
herdr machine list
herdr machine status
herdr --machine <label> agent list
herdr --machine <label> agent read <agent-name> --source visible
herdr --machine <label> agent prompt <agent-name> '<task>'
```

Address remote agents by name: pane IDs change as the remote layout changes.
Reading is always safe. Before prompting another machine's agent, check that
it is not mid-task for its own firstmate. Each machine keeps its own clone,
worktrees, `workdir/` and host locks; GitHub branches, PRs and issues are the
only state they share. Route work by the host roles in the
[host setup BKM](../../../wiki/bkm/bkm_host.md#scope): compute to the build
host, and physical actions to an agent on the board host. Prefer heavy Quartus
synthesis, fitting and timing analysis on WSL2; transfer the SOF with verified
source/input/tool identity and timing/warning evidence for Omarchy programming.
Smaller simulations and useful Quartus builds on Omarchy remain allowed;
preserve an already progressing fit rather than restarting it solely to move.

## Close safely

Before stopping a completed crewmate, read its handoff and retain needed evidence
outside its worktree. Stop its processes before worktree removal, then follow
[agent-flow cleanup](../agent-flow/SKILL.md#7-verify-and-clean-up-after-merge).
Close only the exact assigned pane/tab once it has no unfinished work, running
process, or unread evidence. Session closure does not replace verified worktree,
branch, and obsolete build/log removal or the firstmate's concrete cleanup
report. Never bulk-close a workspace to clean one issue.

If Herdr is unavailable, delivery may continue through the harness's native
subagent mechanism with the same firstmate/crewmate roles and worktree rules.
Record the fallback in the handoff; Herdr availability is not a reason to
weaken review, verification, or cleanup.
