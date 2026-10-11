---
name: agent-flow
description: Run every nand2anything repository change through intent alignment, a GitHub issue, isolated branch/worktree, implementation and test loops, draft pull request, independent crewmate review, merge by the firstmate or the delegated approving reviewer, and verified post-merge cleanup.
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
communication; this skill still owns git and GitHub delivery.

Canonical loop:

```text
align intent -> issue -> branch + worktree -> code + spec -> test loop
-> commit -> push -> draft PR -> reviewer-crewmate loop
-> merge (firstmate or delegated reviewer) -> post-merge verification + cleanup
```

The repository is `amichai-bd/nand2anything` on GitHub. Use `git` for
repository content and `gh` for issues and pull requests (PRs). Every `gh`
call that reads or mutates GitHub state passes `--repo amichai-bd/nand2anything`;
never let `gh` infer the repository from the current directory or a worktree
remote. GitHub unavailability does not authorize a bypass: wait, diagnose the
access problem, or escalate it to the owner.

## 1. Align intent and issue

The firstmate resolves the requested outcome against current specifications,
roadmaps, and open issues. Proceed without reconfirmation when the choice is
inside existing authorization. Ask the owner only when alternatives change
observable behavior, scope, acceptance, safety, or product direction.

Before drafting, selecting, or creating the work contract, read and follow
`../issue-creation/SKILL.md`. That skill is the canonical issue-authoring
procedure; return here after it identifies or creates one verified issue.
Before implementation, follow its [claim procedure](../issue-creation/SKILL.md#claim-before-work)
and verify the issue belongs to this orchestration tree. Skip others' claims;
delegated crewmates retain the assigning owner's marker. Carry the claimed
issue and delegation in each handoff. Re-read ownership before resuming work
or handing it to another crewmate; stop competing implementation on a conflict.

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
Scoped validation includes the local regression level(s) proportionate to the
change, chosen per the
[regression evidence](../../../wiki/bkm/bkm_devops.md#regression-evidence)
guidance; this local evidence is a merge gate alongside the fast
[`ci-gate`](../../../wiki/bkm/bkm_devops.md#continuous-integration) check,
which covers only seconds-fast Python suites and static checks.
Generated output stays under that worktree's `workdir/`.

A nand2linux PR whose diff changes anything the simulated SoC executes also
commits a performance-history record of its measured source: the truthful measured commit. Legacy versions permit only
`wiki/perf-history/` changes after it; newly qualified version 3 records may
prove unchanged measurement closure at a later head. Run
the Fast tier, `n2l_perf.py record` and `n2l_perf.py validate-records --pr <N>`.
The
[performance history](../../../wiki/perf-history/README.md#the-rule-nand2linux-prs)
owns this rule and its single skip rule. A later push follows that versioned rule: changed measurement dependencies
require new Fast evidence; only qualified outside-closure changes may reuse it. Review and regression still cover
the exact PR head. A nand2linux PR accepted with a DE2-115 fit or board run
also records those numbers in the record with `n2l_perf.py record-hw`, per
[fit and board numbers](../../../wiki/perf-history/README.md#fit-and-board-numbers).

A nand2linux performance study (an attribution split, an offline model or a
design gate that ends in an owner decision) records its result in the wiki,
not only in `workdir/` or issue comments:

1. Write `wiki/src/nand2linux/perf/studies/<issue>.md`: the question, the
   measured cause table, every option with its gain, including rejected
   options and why, the decision, and links to the issue comments and PRs.
   No raw logs.
2. Add or update the owner's decision in the
   [decision log](../../../wiki/src/nand2linux/perf/decisions.md), which owns
   the entry format.
3. Commit the study's small analysis model, if any, under
   `src/nand2linux/tools/perf_models/` with a deterministic unit test on
   synthetic input; never commit raw traces.

Land these in the PR that delivers the decision, or in a documentation PR
for a study without one, before that PR merges or the study issue closes.
When a later PR measures a decided change, it adds the measured outcome to the
decision entry.

## 4. Commit, push, and open a draft PR

Review the diff and confirm only issue-owned changes are present. Commit with
the git identity verified for the GitHub account and push the issue branch
with `git push -u origin <issue>-<short-slug>`. Then read and follow
`../pr-creation/SKILL.md`, the canonical procedure for composing, opening, and
reading back the **draft** PR that closes exactly the issue. It records the
head SHA, owning specs, consumers, exact validation evidence, risks, and
follow-ups, and verifies the PR metadata from GitHub. Return here with the
verified PR number, URL, and head SHA. A push or PR-creation failure is
diagnosed and retried only after its cause is known.

## 5. Independent reviewer-crewmate loop

The firstmate assigns a reviewer crewmate that did not author the change. Give
it the [pr-reviewer procedure](../pr-reviewer/SKILL.md), issue, PR, exact head
SHA, acceptance checklist, and the author's validation commands and recorded results for evidence review (not execution). Under Herdr, launch it as
a Codex session in a review tab and babysit it until the verdict lands, as
that skill's firstmate part describes.
The reviewer audits code, coverage rationale and author evidence without executing or rerunning tests. It does not edit the author branch, and posts findings plus exactly one verdict
as a PR comment (`gh pr comment <number> --repo amichai-bd/nand2anything
--body-file <file>`) that names the reviewed head SHA:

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

## 6. Merge

The firstmate merges, or delegates merge to the approving reviewer in the
review prompt; a delegated reviewer merges only after its own approval of the
current head. Whoever merges reads GitHub state directly. Before leaving
draft, verify:

```text
gh pr view <number> --repo amichai-bd/nand2anything \
  --json state,isDraft,headRefName,baseRefName,headRefOid,mergeable,mergeStateStatus,closingIssuesReferences,comments
```

- the issue acceptance checklist is satisfied;
- the latest reviewer comment is `REVIEW-VERDICT: APPROVE` for the current
  `headRefOid`;
- the PR records the author's local regression commands and results at the
  current head, the reviewer audited that evidence without rerunning tests, and
  there are no new failures relative to the base commit, per
  [regression evidence](../../../wiki/bkm/bkm_devops.md#regression-evidence)
  (`ci-gate` covers only fast Python suites and static checks);
- the required `ci-gate` check passed on the current `headRefOid`
  (`gh pr checks <number> --repo amichai-bd/nand2anything --required`); a
  red gate is work for the author, never a waiver, and branch protection
  refuses the merge until it is green;
- every review comment and accepted finding is resolved;
- `mergeable` is `MERGEABLE` and the PR has no conflicts;
- `closingIssuesReferences` lists exactly the issue.

Then mark the PR ready and squash-merge it, pinning the reviewed head and
deleting the issue branch:

```text
gh pr ready <number> --repo amichai-bd/nand2anything
gh pr merge <number> --repo amichai-bd/nand2anything --squash --delete-branch \
  --match-head-commit <reviewed-head-sha>
```

GitHub does not let a PR author approve its own PR, and crewmates usually
share the owner's GitHub identity. The independent current-SHA
`REVIEW-VERDICT: APPROVE` comment is therefore the approval record; do not
fabricate a native approval. Never merge an unreviewed SHA or waive a real
test, review, or check failure.

## 7. Verify and clean up after merge

Keep the issue's ownership marker through active review, merge, and cleanup.
It does not substitute for any delivery gate. Do not release or reassign
another owner's claim. Closed issues may retain the marker as history;
release of abandoned open work follows
[visible issue ownership](../../../AGENTS.md#visible-issue-ownership).

Do not infer success from the merge command alone. Read back the PR
(`gh pr view <number> --repo amichai-bd/nand2anything --json state,mergeCommit`),
the merge commit, the issue state
(`gh issue view <issue> --repo amichai-bd/nand2anything --json state`).
Fetch with prune and
fast-forward local `main` before cleanup; never reset or discard user changes.
Record the `main` SHA. A squash merge does not make the reviewed head an
ancestor of `main`, so verify the squash commit (`mergeCommit`) is an ancestor
with `git merge-base --is-ancestor <squash-sha> origin/main` and prove
equivalent content by comparing the reviewed change
(`git diff <reviewed-head-base>...<reviewed-head>`) with the squash diff at its
integration base (`git diff <squash-sha>^ <squash-sha>`); resolve any
discrepancy before deletion. A branch name, PR status, or matching
commit message alone is not content proof.

Summarize needed commands/results, review verdict, integration proof, and
limitations in the PR or issue outside every worktree being
removed. Preserve any artifacts still needed for review, recovery, or unfinished
work at an identified retained location, within the
[retained evidence budget](../../../wiki/bkm/bkm_devops.md#retained-evidence-budget)
(summaries, not logs or run directories). A pointer to a log about to be deleted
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
`git worktree remove <exact-path>`, and delete verified merged local branches
(`gh pr merge --delete-branch` normally removes the remote branch; confirm it
is gone with `git ls-remote --heads origin <branch>`). Do not force-remove a dirty worktree or broadly delete
`workdir/`; retained evidence must survive.

Verify paths are absent from disk and `git worktree list`, merged branches are
gone, and the integration checkout is clean apart from known unrelated work.
Before declaring delivery complete or starting dependent work, report the `main`
SHA, GitHub PR and issue state, exact removed paths/branches, and retained
items with reasons. Unresolved cleanup remains assigned to the firstmate;
handoff or session closure does not complete delivery.

Escalate only a product choice outside the issue/spec, unavailable access, or
physical action lacking authorization. Test, regression, review, conflicts,
ordinary merge failures, and cleanup are work for the firstmate and crewmates.
