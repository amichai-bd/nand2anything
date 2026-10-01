---
name: mr-reviewer
description: Guide an independent nand2anything reviewer crewmate through reviewing a GitLab merge request at an exact commit without editing the author branch.
---

# Reviewer crewmate

Review only a change you did not author. Resolve and record the MR head SHA.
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

Approval applies only to the reviewed SHA. Any later push requires a new
review. Lack of findings is not approval without the explicit verdict.
