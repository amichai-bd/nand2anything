---
name: agent-flow
description: Run every nand2anything repository change through intent alignment, a GitLab issue, isolated branch/worktree, implementation and test loops, draft MR, independent crewmate review, firstmate approval and merge, and verified post-merge cleanup.
---

# Agent flow

Repository-wide delivery principles and tool/output ownership live in the
canonical [DevOps BKM](../../../wiki/bkm/bkm_devops.md). This skill owns the
command-level issue-to-merge procedure.

This skill is the command-level owner of repository delivery. `AGENTS.md` owns
policy and vocabulary. Use this flow for every tracked change, including docs,
configuration, skills, tools, RTL, DV, software, and FPGA files. Do not bypass
steps because a change appears small.

When the firstmate manages Codex or Claude Code crewmates through Herdr, also
read `../herdr-orchestration/SKILL.md`. Herdr owns the interactive panes and
communication; this skill still owns git and GitLab delivery.

Canonical loop:

```text
align intent -> issue -> branch + worktree -> code + spec -> test loop
-> commit -> push -> draft MR -> reviewer-crewmate loop
-> firstmate approval + merge -> post-merge verification + cleanup
```

GitLab unavailability alone does not authorize a bypass. Only with explicit
owner authorization, record a local issue and the approved integration target
(such as existing `temp-main`), branch from that target into an isolated
worktree, and keep the issue contract (`issue.md`) and review/validation
evidence in the root checkout's `workdir/local-issues/<id>/`. Never commit a
local issue record; mirror it to a GitLab issue before remote delivery and
link that issue, not a local file. Independent review of the exact head still applies.
Report local integration separately; remote issue/MR/CI/closure remain pending
until verified in GitLab. Apply the cleanup procedure below to that authorized
target; never infer authorization from a branch named `temp-main`.

## 1. Align intent and issue

The firstmate resolves the requested outcome against current specifications,
roadmaps, and open issues. Proceed without reconfirmation when the choice is
inside existing authorization. Ask the owner only when alternatives change
observable behavior, scope, acceptance, safety, or product direction.

Before drafting, selecting, or creating the work contract, read and follow
`../issue-creation/SKILL.md`. That skill is the canonical issue-authoring
procedure; return here after it identifies or creates one verified issue.

## 2. Create branch and worktree

Fetch and inspect `origin/main`. Create branch `<issue>-<short-slug>` and
worktree `worktrees/<issue>-<short-slug>/` from current `origin/main`. Keep the
root checkout clean on `main`. Never share an author worktree or implement in
the root checkout.

Before editing, confirm the worktree is clean, belongs to this issue, and is
not in use. If an occupied or dirty worktree contains work of unclear
ownership, preserve it and stop that path rather than resetting or deleting it.

## 3. Implement and test

Create one acceptance checklist from the issue. Identify source/spec owners,
interfaces, downstream consumers, fixtures, and verification inputs before
editing. Change implementation, configuration, and owning documentation
together.

During development, run the cheapest focused check that can reject the edit.
When a check fails, diagnose it, change the implementation or test as
appropriate, and rerun the affected check. Never hide a failure, mute a
warning, weaken an oracle, or delete compatibility coverage to make the loop
pass.

On the intended review head, run the complete scoped validation once. Record
exact commands, versions, seeds, results, evidence locations, and limitations.
Generated output stays under that worktree's `workdir/`.

## 4. Commit, push, and open a draft MR

Review the diff and confirm only issue-owned changes are present. Commit with
the GitLab user's verified name and email and push the issue branch. Then read
and follow `../mr-creation/SKILL.md`, the canonical procedure for composing,
opening, and reading back the **draft** MR that closes exactly the issue. It
records the head SHA, owning specs, consumers, exact validation evidence,
risks, and follow-ups from the canonical MR template, sets squash and
source-branch removal, and verifies the MR metadata from GitLab. Return here
with the verified MR IID, URL, and head SHA. A push or MR-creation failure is
diagnosed and retried only after its cause is known.

## 5. Independent reviewer-crewmate loop

The firstmate assigns a reviewer crewmate that did not author the change. Give
it the [mr-reviewer procedure](../mr-reviewer/SKILL.md), issue, MR, exact head
SHA, acceptance checklist, and validation commands.
The reviewer uses a detached review worktree when commands may write files,
does not edit the author branch, and posts findings plus exactly one verdict:

```text
REVIEW-VERDICT: APPROVE
```

or:

```text
REVIEW-VERDICT: REQUEST-CHANGES
```

For requested changes, the implementer addresses or concretely rebuts every
finding, reruns affected checks, commits, and pushes. The firstmate requests a
fresh review of the new SHA. Every push makes all earlier approvals stale.
Repeat until the exact current head is approved.

## 6. Approve and merge

The firstmate reads GitLab state directly. Before leaving draft, verify:

- the issue acceptance checklist is satisfied;
- the reviewer verdict is `APPROVE` for the current head SHA;
- required local checks and GitLab CI passed;
- every discussion and accepted finding is resolved;
- the MR has no conflicts and GitLab reports it mergeable;
- the MR closes its issue and is configured to squash.

Then mark the MR ready, record native approval where GitLab permits, and
squash-merge with source-branch removal. If shared credentials prevent native
self-approval, the independent current-SHA verdict is the approval record; do
not fabricate a native approval. Never merge an unreviewed SHA or waive a real
test, review, or CI failure.

## 7. Verify and clean up after merge

Do not infer success from the merge command alone. Read back the MR, merge
commit, issue state, and required `main` checks. Fetch with prune and
fast-forward local `main` before cleanup; never reset or discard user changes.
For explicitly authorized offline integration, inspect the actual authorized
target instead. Record its name and SHA and prove the reviewed head is included
with `git merge-base --is-ancestor <reviewed-head> <target>`. For a squash, verify
the squash commit is an ancestor of the target and prove equivalent content by
comparing the reviewed change with the squash diff at its integration base;
resolve any discrepancy before deletion. A branch name, MR status, or matching
commit message alone is not content proof.

Summarize needed commands/results, review verdict, integration proof, and
limitations in the MR or authorized local issue outside every worktree being
removed. Preserve any artifacts still needed for review, recovery, or unfinished
work at an identified retained location. A pointer to a log about to be deleted
is not retained evidence.

Inventory exact author/reviewer worktrees, branches, and obsolete generated
build/log paths, including issue-owned output in the root `workdir/`. Collect
handoffs and stop completed agents/processes before confirming each worktree is
clean (including untracked files), inactive, and contains no unfinished or
unrelated work; inspect ignored output separately. Each worktree HEAD and branch
tip must match the proven integrated head or have separate integration proof.
Preserve paths with unclear ownership or active consumers. After integration
and evidence verification, delete only obsolete generated output, remove
completed worktrees with
`git worktree remove <exact-path>`, and delete verified merged branches (remote
only when applicable). Do not force-remove a dirty worktree or broadly delete
`workdir/`; local issue records and retained evidence must survive.

Verify paths are absent from disk and `git worktree list`, merged branches are
gone, and the integration checkout is clean apart from known unrelated work.
Before declaring delivery complete or starting dependent work, report the target
SHA, GitLab or offline local state, exact removed paths/branches, and retained
items with reasons. Unresolved cleanup remains assigned to the firstmate;
handoff or session closure does not complete delivery.

Escalate only a product choice outside the issue/spec, unavailable access, or
physical action lacking authorization. Test, review, CI, conflicts, ordinary
merge failures, and cleanup are work for the firstmate and crewmates.
