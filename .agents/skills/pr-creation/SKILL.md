---
name: pr-creation
description: Prepare, open, and read back one draft GitHub pull request for a pushed nand2anything issue branch, using the canonical PR body sections, an explicit --repo, the exact head SHA, a closing issue link, and validation evidence, then verify the PR metadata from GitHub.
---

# GitHub draft PR creation

Turn one pushed issue branch into one verified draft pull request (PR). This
skill owns only the draft-PR stage of `../agent-flow/SKILL.md`: preconditions
on the branch, the PR body, the `gh pr create` call, and the read-back.
Review, readiness, merge, and cleanup stay with their later `agent-flow`
stages and `../pr-reviewer/SKILL.md`; do not perform them here.

Every `gh` call names the repository with `--repo amichai-bd/nand2anything`;
never let `gh` infer the repository from the current directory or a worktree
remote.

## Confirm the branch is ready

The PR must describe exactly what the reviewer will see, so check the branch
before composing anything:

```text
git status --porcelain
git diff --check origin/main...HEAD
git diff --stat origin/main...HEAD
git log --format='%H %an <%ae> %s' origin/main..HEAD
git fetch origin && git rev-parse HEAD origin/<issue>-<short-slug>
```

Proceed only when the worktree is clean, the diff contains only files the
issue authorizes and has no whitespace errors, every commit carries the
verified git identity, and the local head SHA equals the pushed remote head.
Fix and push first if any check fails; a PR opened on an unpushed or dirty
branch records the wrong SHA and misleads the reviewer.

Record the head SHA now. It goes into the body and is compared against the
read-back.

## Compose the body

Use the section order and headings below so every PR reads the same way.
Write the body to `workdir/pr-<issue>.md` inside the issue worktree, not into
the repository. Fill each section from the issue and the final validation run:

- **Outcome**: what now works, in one or two paragraphs, followed by
  `Closes #<issue>` on its own line so GitHub closes exactly that issue on
  merge.
- **Scope and specifications**: the project or common area, the owning
  specification paths and sections (or the spec gap this PR closes), and the
  affected consumers with their compatibility status.
- **Validation**: one table row per exact command run on the head SHA, with
  its result and evidence location under `workdir/`. Include randomized seeds,
  tool versions, and expected-failure checks. Do not summarize a command you
  did not run at this head. A nand2linux PR under the
  [performance-history rule](../../../wiki/perf-history/README.md#the-rule-nand2linux-prs)
  also states its record path, `perf_tldr` and headline weighted-IPC delta
  here.
- **Review**: the head SHA; `Independent reviewer: to be assigned by the
  firstmate`; `Verdict: pending`; no findings yet.
- **Risk and follow-up**: remaining risks and limitations, each deferred item
  linked to an issue, or `None`.

Title the PR with the issue's action-oriented outcome, omitting only its
leading `dots-<owner>: ` coordination marker from the PR title. Preserve
ordinary outcome categories such as `bug:` or `docs:`. Keep the issue's
ownership marker unchanged through active delivery; it is not a review or
completion verdict. Give the PR the closing
issue's project labels, plus a label for any further area the diff touches,
per the [issue-creation label rule](../issue-creation/SKILL.md#label-the-project):

```text
gh issue view <issue> --repo amichai-bd/nand2anything --json labels --jq '[.labels[].name] | join(",")'
```

## Open the draft PR

Create non-interactively, from the issue branch into `main`, as a draft, with
the body file and the accountable assignee set explicitly:

```text
gh pr create --repo amichai-bd/nand2anything \
  --base main --head <issue>-<short-slug> \
  --title '<outcome title>' --body-file workdir/pr-<issue>.md \
  --draft --assignee <login> --label <project-label>[,<project-label>...]
```

Do not use `--fill`; it rewrites the body from commit messages. The branch is
already pushed and verified. Capture the returned PR URL and number. If
creation fails, read the error, fix the cause (for example an existing open PR
for the branch, a missing push, or an invalid login), and retry once the cause
is known. Squash merging and branch deletion are chosen at merge time by
`agent-flow` (`gh pr merge --squash --delete-branch`).

## Read back and verify

Fetch the PR from GitHub and compare every field against what was intended:

```text
gh pr view <number> --repo amichai-bd/nand2anything \
  --json number,url,state,isDraft,headRefName,baseRefName,headRefOid,body,assignees,labels,closingIssuesReferences
```

Verify in the JSON:

- `headRefName` is the issue branch and `baseRefName` is `main`;
- `state` is `OPEN` and `isDraft` is `true`;
- `headRefOid` equals the recorded head SHA;
- `body` contains `Closes #<issue>` and the head SHA, and matches the
  composed body;
- `closingIssuesReferences` lists exactly the issue;
- `assignees` names the accountable user;
- `labels` holds at least the closing issue's project labels;
- `url` points at `amichai-bd/nand2anything`.

Correct any mismatch with `gh pr edit <number> --repo amichai-bd/nand2anything`
using the matching flag (`--add-assignee`, `--add-label`, `--base`, `--body-file`, `--title`),
or `gh pr ready <number> --repo amichai-bd/nand2anything --undo` to return it
to draft, then read the PR back again. If `headRefOid` differs from the local
head, the branch moved; re-run the readiness checks and update the body's head
SHA.

Return the verified PR number, URL, head SHA, and validation summary to
`agent-flow` for the independent reviewer-crewmate loop. Do not mark the PR
ready, merge, or delete anything here.
