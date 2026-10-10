---
name: pr-reviewer
description: Run independent review of a nand2anything GitHub pull request. The firstmate launches a Codex reviewer (--yolo, gpt-6-astra) in a labeled Herdr tab and babysits it until a verdict lands; the reviewer reviews the exact head without editing the author branch, posts one structured verdict comment, and squash-merges after its own approval when every gate is green.
---

# PR reviewer

This skill has two parts: what the firstmate does to launch and babysit a
reviewer, and what the reviewer does. `../agent-flow/SKILL.md` owns the
surrounding delivery flow and post-merge cleanup;
`../herdr-orchestration/SKILL.md` owns the general Herdr launch and
communication contract. Every `gh` call passes
`--repo amichai-bd/nand2anything`.

## Part 1: Firstmate launches and babysits the reviewer

### Select and prepare

Read the linked issue's current title and the assigning firstmate's claim
and delegation. Follow [visible issue ownership](../../../AGENTS.md#visible-issue-ownership):
a valid owner-delegated review is allowed under the existing claim, including
`dots-firstmate: `. Do not claim the issue for the reviewer, remove its marker,
or start independent implementation. Resolve unclear or conflicting
ownership with the firstmate; a marker alone neither authorizes a review nor
proves that checks are complete.

The reviewer must not have authored the change, and must not be that author's
babysitter (see `../herdr-babysit/SKILL.md`). Use a fresh Codex session. Read
the PR head and create a detached review worktree at it from the repository
root:

```text
gh pr view <pr> --repo amichai-bd/nand2anything --json number,headRefOid,headRefName,isDraft,closingIssuesReferences
git fetch origin
git worktree add --detach worktrees/review-<pr> <head-sha>
```

### Launch and verify the spawn

Create a labeled tab at the review worktree. The result's `root_pane.pane_id`
and `tab.tab_id` are the pane and tab to use; record both.

```text
herdr tab create --workspace <workspace-id> --cwd <abs-repo>/worktrees/review-<pr> --label review-<pr> --no-focus
herdr agent start pr-<pr>-reviewer --kind codex --pane <pane-id> --timeout 60000 -- --yolo -m gpt-6-astra
herdr agent read pr-<pr>-reviewer --source visible
herdr agent get pr-<pr>-reviewer
```

The spawn is verified only when all of these hold:

- `agent start` exits 0 with `interactive_ready: true` and
  `argv: ["codex","--yolo","-m","gpt-6-astra"]`;
- the visible pane shows `permissions: YOLO mode` and a footer naming
  `GPT-6-Astra`;
- `agent get` reports the name, `agent: codex`, and the recorded tab and pane.

Otherwise follow the recovery table below before prompting.

### Prompt and confirm receipt

Write the prompt to `<abs-repo>/worktrees/review-<pr>/workdir/review-<pr>-prompt.txt`
from this template, then send it and require the agent to start working:

```text
You are the independent reviewer crewmate for PR #<pr> in amichai-bd/nand2anything
(issue #<issue>). Review exactly head <head-sha>; your detached review worktree is
<abs-repo>/worktrees/review-<pr>. Read AGENTS.md and follow Part 2 of
.agents/skills/pr-reviewer/SKILL.md. Never edit, commit to, or push the
implementation branch; write only under the review worktree workdir/.
Post one PR comment that names the reviewed head SHA and ends with exactly
REVIEW-VERDICT: APPROVE or REVIEW-VERDICT: REQUEST-CHANGES.
Merge authority: delegated. After your own APPROVE, run the merge gates in
Part 2; merge only if every gate passes, otherwise report the failing gate.
Escalate credentials, destructive, physical, external, product or scope
questions to the firstmate instead of acting. Finish with a handoff: reviewed
SHA, commands run with results, verdict comment URL, merge SHA or the reason
you did not merge.
```

```text
herdr agent prompt pr-<pr>-reviewer "$(cat <abs-repo>/worktrees/review-<pr>/workdir/review-<pr>-prompt.txt)" --wait --until working --timeout 15000
```

Receipt is confirmed when the result reports `agent_status: working`. An
`agent_prompt_stalled` or `timeout` error means only that the wait observed no
state change: Herdr may have accepted the submission, so delivery is
unconfirmed, not failed. Before any resend, run `agent get`, read the visible
pane, and run the verdict query below; resend only when the pane shows no
trace of the prompt, the agent is idle, and no verdict or merge exists for the
current head. A resend counts as a recovery.

### Babysit until a verdict

Repeat this cycle at a bounded cadence (five-minute waits) until a verdict for
the current head exists and the agent has returned its handoff:

```text
herdr agent wait pr-<pr>-reviewer --until idle --until done --until blocked --timeout 300000
herdr agent get pr-<pr>-reviewer
herdr agent read pr-<pr>-reviewer --source visible
gh pr view <pr> --repo amichai-bd/nand2anything --json headRefOid,comments \
  --jq '.headRefOid as $h | [.comments[] | select(.body | test("REVIEW-VERDICT: (APPROVE|REQUEST-CHANGES)")) | select(.body | contains($h))] | last | .body // "NO-VERDICT"'
```

Test the query's full output with `contains("REVIEW-VERDICT")` or an
equivalent match; do not pipe it through `tail -1`, since the comment body
ends with a newline and the last line is empty.

A `wait` timeout (nonzero exit, `"code":"timeout"`) is normal while the agent
is `working`. Progress means the `agent get` `revision` increases between
cycles or `herdr pane process-info --pane <pane-id>` shows a running command.
While the agent is `working`, read with `--source visible`; `recent` and
`recent-unwrapped` return `agent_not_idle` until it is idle. Early cycles
should show the reviewer checking out or inspecting the SHA (`gh pr view`,
`git log`, reading the diff); if they do not, treat it as a stall. Answer
questions as `../herdr-babysit/SKILL.md` describes, including its escalation
list.

| Symptom | Recovery |
| --- | --- |
| `agent start` fails or times out, or the YOLO/`GPT-6-Astra` banner is missing | Exit Codex (below), confirm the pane is back at a shell, start again with the exact arguments. |
| `idle` or `done` with no verdict or merge for the current head and no question shown | Check the PR state (`gh pr view <pr> --repo amichai-bd/nand2anything --json state,headRefOid`) and the visible pane; if the task is unfinished, re-send the prompt file once, with a line saying which steps the output shows are already done. |
| `working` with no revision change and no running command for three cycles | Read the visible pane; then treat as idle without a verdict. |
| `blocked`, or a question in the output | Read the whole question; answer in scope with its source, or escalate per `herdr-babysit`. |
| Agent missing from `herdr agent list`, or the pane foreground process is the shell | Crashed: start it again in the same pane with the same name and re-send the prompt. |

Allow at most three recoveries per reviewed head. After that, stop the agent,
keep the tab and worktree for inspection, record the evidence in the owner
report, and assign a different reviewer.

### Act on the verdict

- `REQUEST-CHANGES`: route the findings to the author. After the author pushes,
  prompt the same reviewer to re-review the new head SHA, naming it explicitly.
  Repeat until the current head is approved.
- `APPROVE` with a reported merge: verify the merge, closed issue, and
  integration in `main` per [agent-flow step 7](../agent-flow/SKILL.md#7-verify-and-clean-up-after-merge).
- `APPROVE` without a merge: resolve the reported failing gate (for example
  a failing local regression), then merge per agent-flow step 6 or prompt the
  reviewer to re-run its merge gates.

Close the session after its handoff is read and evidence is retained, within
the [retained evidence budget](../../../wiki/bkm/bkm_devops.md#retained-evidence-budget). Exit
Codex with a `/quit` prompt, confirm the pane foreground is the shell, then
close only this tab and remove the review worktree:

```text
herdr agent prompt pr-<pr>-reviewer '/quit'
herdr pane process-info --pane <pane-id>
herdr tab close <tab-id>
git worktree remove worktrees/review-<pr>
```

## Part 2: Reviewer reviews, posts the verdict, and merges

Review only a change you did not author. Resolve and record the PR head SHA
(`gh pr view <number> --repo amichai-bd/nand2anything --json headRefOid,files`).
Read the issue, including its current ownership marker and review delegation,
acceptance criteria, owning specifications, diff, changed
consumers, and claimed evidence. Check alignment with the
[project architecture owner](../../../wiki/project/architecture.md): a milestone
must not silently redefine its destination. Distinguish targets, implemented
checkpoints and exact simulation/native/physical evidence; neither source
presence nor an upstream result establishes current physical acceptance.

Review the diff and author-provided exact-head validation receipts, including coverage of important negative and boundary behavior. Do not execute or rerun tests, simulation, synthesis, performance runs, or other validation as a reviewer. If evidence is missing, stale, insufficient, or non-reproducible, request changes and require the author to run the appropriate checks. Treat unexplained warnings, missing spec updates, hidden compatibility breaks, and unsupported claims as findings. For a
nand2linux PR under the
[performance-history rule](../../../wiki/perf-history/README.md#the-rule-nand2linux-prs),
a missing record or missing/failing author evidence from `n2l_perf.py validate-records --pr <N> --head
<reviewed head>` is a finding. That check proves the record's measured source
is an ancestor of the head: legacy records allow only `wiki/perf-history/`
changes after it, while new version 3 records independently prove unchanged
measurement closure. Audit the version, original SHA, dependency and input/tool
receipts; do not apply the new allowance to an old record or active legacy gate.
When the PR's acceptance cites a DE2-115 fit or board run, a record without
the matching `quartus` or `board` section
([fit and board numbers](../../../wiki/perf-history/README.md#fit-and-board-numbers)),
or PR text whose numbers differ from it, is a finding.
For a nand2doom PR that changes RTL or the Quartus source list, require the author to run and record the
Quartus front-end check on both boards
(`src/nand2doom/tools/quartus.py --board de10_lite|de2_115 --elaborate-only`,
the `check:doom:quartus-elaborate:*` level1 entries). Verilator acceptance alone
does not prove Quartus Std accepts the RTL; a failure is a finding, and a
skip because Quartus is absent must be stated, not reported as a pass.

Do not edit, commit to, or push the implementation branch. Report findings in
severity order with paths and concrete reasoning. Finish with exactly one
verdict:

```text
REVIEW-VERDICT: APPROVE
```

or:

```text
REVIEW-VERDICT: REQUEST-CHANGES
```

Post the findings, the reviewed head SHA, and the verdict as one PR comment:

```text
gh pr comment <number> --repo amichai-bd/nand2anything --body-file <review-file>
```

GitHub does not let a PR author approve its own PR, and crewmates usually
share one GitHub identity, so this comment, not a native GitHub approval, is
the review gate. Approval applies only to the reviewed SHA. Any later push
requires a new review. Lack of findings is not approval without the explicit
verdict.

### Merge after your own approval

Merge only when the firstmate delegated merge authority and you posted
`REVIEW-VERDICT: APPROVE` for the reviewed SHA. Read GitHub state again:

```text
gh pr view <number> --repo amichai-bd/nand2anything \
  --json state,isDraft,headRefOid,mergeable,mergeStateStatus,closingIssuesReferences,comments
```

Every gate in [agent-flow step 6](../agent-flow/SKILL.md#6-merge) must hold:
`headRefOid` equals the SHA you approved, your approval is the latest verdict,
local regression evidence at that SHA shows no new failures relative to the
base commit ([regression evidence](../../../wiki/bkm/bkm_devops.md#regression-evidence)),
the required `ci-gate` check passed on that SHA
(`gh pr checks <number> --repo amichai-bd/nand2anything --required`;
[continuous integration](../../../wiki/bkm/bkm_devops.md#continuous-integration)),
review comments are resolved,
`mergeable` is `MERGEABLE`, and
`closingIssuesReferences` lists exactly the issue. If any gate fails, do not
merge; report the failing gate. Otherwise:

```text
gh pr ready <number> --repo amichai-bd/nand2anything
gh pr merge <number> --repo amichai-bd/nand2anything --squash --delete-branch \
  --match-head-commit <approved-sha>
gh pr view <number> --repo amichai-bd/nand2anything --json state,mergeCommit
```

Report `state: MERGED` and the `mergeCommit` SHA. A failure to delete the local
branch (it is checked out in the author worktree) is not a merge failure; the
read-back decides. Post-merge verification and cleanup stay with the
firstmate.
