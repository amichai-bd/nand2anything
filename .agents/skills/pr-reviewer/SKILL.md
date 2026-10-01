---
name: pr-reviewer
description: Guide an independent nand2anything reviewer crewmate through reviewing a GitHub pull request at an exact commit without editing the author branch, ending in one structured verdict comment.
---

# Reviewer crewmate

Review only a change you did not author. Resolve and record the PR head SHA
(`gh pr view <number> --repo amichai-bd/nand2anything --json headRefOid,files`).
Read the issue, acceptance criteria, owning specifications, diff, changed
consumers, and claimed evidence. Check alignment with the
[project architecture owner](../../../wiki/project/architecture.md): a milestone
must not silently redefine its destination. Distinguish targets, implemented
checkpoints and exact simulation/native/physical evidence; neither source
presence nor an upstream result establishes current physical acceptance.

Use a detached review worktree when execution could alter files. Rerun the
smallest validation set that proves the claims, including important negative or
boundary behavior. Treat unexplained warnings, missing spec updates, hidden
compatibility breaks, and non-reproducible evidence as findings.

Do not edit the implementation branch. Report findings in severity order with
paths and concrete reasoning. Finish with exactly one verdict:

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
