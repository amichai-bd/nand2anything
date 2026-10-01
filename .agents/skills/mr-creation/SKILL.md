---
name: mr-creation
description: Prepare, open, and read back one draft GitLab merge request for a pushed nand2anything issue branch, using the canonical MR template, an explicit full --repo, the exact head SHA, a closing issue link, validation evidence, and squash plus source-branch removal, then verify the MR metadata from GitLab.
---

# GitLab draft MR creation

Turn one pushed issue branch into one verified draft merge request. This skill
owns only the draft-MR stage of `../agent-flow/SKILL.md`: preconditions on the
branch, the MR description, the `glab mr create` call, and the read-back.
Review, readiness, approval, merge, and cleanup stay with their later
`agent-flow` stages and `../mr-reviewer/SKILL.md`; do not perform them here.

Every `glab` call names the full repository URL with `--repo`; never let
`glab` infer the project from the current directory or a worktree remote.

## Confirm the branch is ready

The MR must describe exactly what the reviewer will see, so check the branch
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
verified GitLab user's name and email, and the local head SHA equals the
pushed remote head. Fix and push first if any check fails; an MR opened on an
unpushed or dirty branch records the wrong SHA and misleads the reviewer.

Record the head SHA now. It goes into the description and is compared against
the read-back.

## Compose the description

Start from `.gitlab/merge_request_templates/default.md` and keep its section
order and headings so every MR reads the same way. Write the body to
`workdir/mr-<issue>.md` inside the issue worktree, not into the repository.
Fill each section from the issue and the final validation run:

- **Outcome**: what now works, in one or two paragraphs, followed by
  `Closes #<issue>` on its own line so GitLab closes exactly that issue on
  merge.
- **Scope and specifications**: the project or common area, the owning
  specification paths and sections (or the spec gap this MR closes), and the
  affected consumers with their compatibility status.
- **Validation**: one table row per exact command run on the head SHA, with
  its result and evidence location under `workdir/`. Include randomized seeds,
  tool versions, and expected-failure checks. Do not summarize a command you
  did not run at this head.
- **Review**: the head SHA; `Independent reviewer: to be assigned by the
  firstmate`; `Verdict: pending`; no findings yet.
- **Risk and follow-up**: remaining risks and limitations, each deferred item
  linked to an issue, or `None`.

Use GitLab terms: merge request, MR, draft. Title the MR with the issue's
action-oriented outcome; `glab` adds the `Draft:` prefix.

## Open the draft MR

Create non-interactively, from the issue branch into `main`, as a draft, with
the description file, the accountable assignee, squash on merge, and source
branch removal set explicitly so project defaults cannot silently differ:

```text
glab mr create --repo <full-project-url> \
  --source-branch <issue>-<short-slug> --target-branch main \
  --title '<outcome title>' --description "$(cat workdir/mr-<issue>.md)" \
  --draft --assignee <username> \
  --squash-before-merge --remove-source-branch --yes
```

Do not use `--fill`; it rewrites the description from commit messages and
pushes on its own. Do not add `--push`; the branch is already pushed and
verified. Capture the returned MR IID and URL. If creation fails, read the
error, fix the cause (for example an existing open MR for the branch, a
missing push, or an invalid username), and retry once the cause is known.

## Read back and verify

Fetch the MR from GitLab and compare every field against what was intended:

```text
glab mr view <iid> --repo <full-project-url> --output json
```

Verify in the JSON:

- `source_branch` is the issue branch and `target_branch` is `main`;
- `state` is `opened` and `draft` is `true`;
- `sha` equals the recorded head SHA;
- `description` contains `Closes #<issue>` and the head SHA, and matches
  the composed body;
- `assignees` names the accountable user;
- `squash` is `true` and `force_remove_source_branch` is `true`;
- `web_url` and `references` point at the intended project.

Correct any mismatch with `glab mr update <iid> --repo <full-project-url>`
using the matching flag (`--draft`, `--assignee`, `--target-branch`,
`--squash-before-merge`, `--remove-source-branch`, `--description`, `--title`),
then read the MR back again. If `sha` differs from the local head, the branch
moved; re-run the readiness checks and update the description's head SHA.

Return the verified MR IID, URL, head SHA, and validation summary to
`agent-flow` for the independent reviewer-crewmate loop. Do not mark the MR
ready, approve, merge, or delete anything here.
