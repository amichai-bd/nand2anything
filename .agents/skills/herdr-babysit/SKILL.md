---
name: herdr-babysit
description: Pair one Claude Code author crewmate with an adjacent monitor-only Codex babysitter in the same Herdr issue tab, so routine in-scope prompts, approvals, and answers keep the author moving while credentials, destructive, physical, external, product, and scope decisions still escalate to the firstmate.
---

# Herdr babysit

Use this skill when the firstmate delegates one issue to a Claude Code author
and wants an adjacent Codex session to keep that author moving without the
firstmate polling it. The pair is a supervision pattern, not a new role in
`AGENTS.md`: the author is an implementer crewmate; the babysitter is a
crewmate whose only job is to observe the author and relay routine answers.

`../herdr-orchestration/SKILL.md` owns the launch contract, flag verification,
naming rules, and communication commands. `../agent-flow/SKILL.md` still owns
issue, branch, worktree, MR, review, merge, and cleanup. This skill adds only
the pairing, the monitoring loop, the babysitter's decision boundary, and the
handoff.

## Roles and boundaries

- **Author** (`issue-<n>-author`): the only agent that edits the issue
  worktree, runs validation, commits, pushes, and opens the draft MR. It is a
  Claude Code session launched with `--model claude-fable-5-1
  --permission-mode auto`.
- **Babysitter** (`issue-<n>-babysitter`): a Codex session launched with
  `--yolo` in an adjacent pane of the same tab. It reads the author's terminal,
  answers routine questions, approves routine already-authorized commands, and
  reports. It never edits files, never runs `git` or `glab` mutations, never
  writes into the author worktree, and is never a co-author.
- **Firstmate**: launches both, receives escalations, verifies the author's
  evidence directly, and assigns a different crewmate as the independent
  reviewer.

The babysitter cannot be the independent reviewer of the MR it supervised. It
watched the change form, answered the author's questions, and approved its
commands; that is participation, not independence. Assign review through
`../mr-reviewer/SKILL.md` to a crewmate that took no part in the pair.

## Lay out the pair

One labeled tab per issue at the issue worktree; two panes, one per agent.
Both panes share the worktree path only because the babysitter is read-only
there. Any agent that will write needs its own worktree, per
`herdr-orchestration`.

```text
herdr tab create --workspace <workspace-id> --cwd <abs-worktree> --label issue-<n>-babysit
herdr pane split <author-pane-id> --direction right --cwd <abs-worktree>
```

Launch the author first, then the babysitter, from panes at a shell prompt:

```text
herdr agent start issue-<n>-author --kind claude --pane <author-pane-id> --timeout 30000 -- --model claude-fable-5-1 --permission-mode auto
herdr agent start issue-<n>-babysitter --kind codex --pane <babysitter-pane-id> --timeout 30000 -- --yolo
```

Before prompting either, read each rendered session and confirm the mode
banners described in `herdr-orchestration` (`Fable 5.1` plus `auto mode on`
for Claude; `permissions: YOLO mode` for Codex). Confirm both names with
`herdr agent list`; each entry should report `interactive_ready: true`, the
same `tab_id`, and different `pane_id` values.

## Prompt the pair

Prompt the author with the normal bounded implementer task from `agent-flow`:
issue, worktree, acceptance checks, applicable skills, allowed mutations,
required handoff.

Prompt the babysitter with a task that names the author, the issue, the
worktree, and the boundary. It must state all of the following:

- monitor-only: no file edits, no `git`/`glab` mutations, no co-authoring, no
  review verdict;
- which routine actions are already authorized by the issue and the author
  prompt (reads, edits inside the assigned worktree, validation, commit, push,
  draft MR creation);
- the escalation categories below, verbatim or by reference to this skill;
- the finish condition: author `done`, or a genuine escalation, then a concise
  intervention log to the firstmate.

Send prompts with `herdr agent prompt`, never through pasted credentials.

## Monitoring loop

The babysitter repeats a finite cycle until the finish condition:

```text
herdr agent get issue-<n>-author
herdr agent wait issue-<n>-author --until idle --until done --until blocked --timeout 120000
herdr agent read issue-<n>-author --source recent-unwrapped --lines 120
```

Rules for the cycle:

- Every `wait` has a `--timeout`. A timeout returns
  `{"error":{"code":"timeout",...}}` with a nonzero exit; that is a normal
  outcome while the author is `working`. Re-`get`, re-`wait`. Do not send a
  prompt merely because time passed.
- Act only on the exact rendered output. Read enough lines to see the whole
  question, permission dialog, or error, and the author's own proposed next
  step. Never infer the question from the terminal title or the `idle` state
  alone.
- Respond with `herdr agent prompt`. Use `--wait --until working
  --timeout 10000` when confirmation that the author resumed matters; an
  `agent_prompt_stalled` result means the prompt did not land, so read the
  pane and retry once before escalating.
- One response per observed question. If the author asks again or the same
  dialog persists after a reply, read the exact state again instead of
  repeating the answer.
- Use `herdr agent prompt` for every question the author asks in prose. Use
  `herdr agent send-keys` only for a rendered permission dialog that prose
  cannot answer, following the fallback below.
- Do not prompt the author while it is `working` unless the visible output
  shows it is waiting on something the babysitter can supply.

## Permission dialog fallback

Auto mode should remove Claude Code's permission prompts. If the author pane
nevertheless renders an actual approval dialog (a command or file action with
numbered or highlighted `Yes`/`No` style choices and no free-text field), the
babysitter handles it in this order and never skips a step:

1. Read the exact dialog with `herdr agent read issue-<n>-author --source
   visible`. Identify the full command or action text, every offered choice,
   and which choice is currently selected.
2. Decide as for any command: approve only if the action is routine and
   already authorized by the issue, specifications, and author prompt (see
   the lists below). If the command is ambiguous, truncated, touches anything
   in the escalation list, or would grant a standing "always allow" rather
   than a one-time approval, do not press anything; escalate with the dialog
   text.
3. Send the minimal keys that select the approved one-time choice, then
   confirm it. Send only key names the installed Herdr accepts; unsupported
   names are rejected with `{"error":{"code":"invalid_key",...}}` before
   anything reaches the pane. Verified names on Herdr 0.7.5: `enter`, `up`,
   `down`, `tab`, `space`, `esc`, single characters such as `1` or `y`, and
   `c-<char>` for control keys such as `c-c`.

   ```text
   herdr agent send-keys issue-<n>-author enter
   herdr agent send-keys issue-<n>-author down enter
   ```

4. Re-read the pane. Confirm the dialog is gone and the author resumed the
   approved action, not a different one. If the dialog is unchanged, a
   different dialog appeared, or the author now shows an unexpected command,
   stop sending keys and escalate.

Every key reaches the pane immediately and is not undoable. Never send keys
from memory of an earlier read, never send a sequence longer than the dialog
needs, and never use `send-keys` to type prose, credentials, or a command. To
decline a dialog that must not proceed, escalate rather than pressing a
rejection key; the firstmate decides whether the author should be told to
stop, redirected, or answered.

## What the babysitter may answer or approve

Only actions that the issue, the owning specifications, and the author's
prompt already authorize. Typical routine items:

- reading files, searching, running help or version commands;
- edits confined to the assigned issue worktree;
- focused checks, lint, validators, and scoped regression;
- `git add`, `git commit`, `git push` of the issue branch;
- `glab mr create` as a draft that closes the assigned issue;
- clarifying questions whose answer is stated in the issue, `AGENTS.md`, a
  skill, or the author prompt. Quote the source in the reply.

If the answer would require judgment the issue does not settle, it is not
routine. Escalate instead of guessing.

## What must escalate

The babysitter stops answering and reports to the firstmate, with the exact
author output, when the author asks for or is about to perform any of:

- **Credentials**: tokens, passwords, keys, logins, or anything that would be
  typed into a pane or prompt as a secret.
- **Destructive actions**: force-push, history rewrite, branch or worktree
  deletion, `reset --hard`, removing files outside the issue diff, editing
  `main` or the root checkout, or clearing another agent's work.
- **Physical actions**: board programming, wiring, power, or any DE10-Lite
  step.
- **External actions**: anything outside the repository and its GitLab
  project, including network services, installs, or messages to people.
- **Product decisions**: behavior, interface, clock, architecture, or
  acceptance choices not settled by the issue and specifications.
- **Scope expansion**: touching another issue, widening the diff beyond the
  issue, splitting acceptance, or weakening a test or check to pass.
- **Delivery gates**: marking the MR ready, approving, merging, or acting as
  reviewer. These stay with the firstmate and an independent reviewer.

Escalation is a report, not a decision. The firstmate answers the author
directly or through the babysitter, or asks the owner when the decision is
outside existing authorization.

## Handoff and cleanup

When the author reaches `done`, or reports its own handoff, the babysitter
reads the final output and returns to the firstmate:

- the author's reported branch, head SHA, validation commands, and MR;
- every prompt it sent, each with the observed question and the source that
  authorized the answer;
- every escalation raised and its outcome;
- anything it saw that the firstmate should verify (failed checks, warnings,
  unexplained retries).

The firstmate verifies `git log`, `git status`, the MR, and the validation
claims directly; babysitter notes are scheduling evidence, not delivery
evidence. Close the two panes only after `agent-flow` cleanup confirms the
work is merged or safely parked, and only the exact panes of this issue.
