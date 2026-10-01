---
name: issue-creation
description: Draft or create one scoped nand2anything GitHub issue from an authorized goal, with duplicate detection, verifiable acceptance, explicit assignment, and read-back verification.
---

# GitHub issue creation

Turn one authorized goal into one implementation work contract. Structure the
body as `## Outcome`, `## Scope` (in and out), `## Acceptance`, and
`## Dependencies and risks`, carrying the required content listed below.
Resolve the goal
against current specifications and repository state before writing the issue.
Check the [project destinations](../../../wiki/project/architecture.md) before
scoping a milestone. State what it advances and what remains unimplemented;
reconcile a conflicting older issue before implementation rather than treating
its checkpoint as a replacement destination.
Do not add a routine owner-approval pause when `agent-flow` or the owner's
request already authorizes issue creation.

## Establish a unique scope

Search open and closed GitHub issues using distinctive terms from the goal,
and inspect likely matches. Every `gh` call names the repository with
`--repo amichai-bd/nand2anything`; do not infer it from the current directory. If an
existing issue owns the same outcome, use it instead of creating a duplicate.
If it only overlaps, make the boundary and dependency explicit.

```text
gh issue list --repo amichai-bd/nand2anything --state all --search '<distinctive-terms> in:title,body'
gh issue view <candidate-number> --repo amichai-bd/nand2anything --json number,title,state,body,url
```

The proposed issue must contain:

- one observable outcome, stated independently of its implementation;
- the affected project or common area and the exact owning specification path
  and section, or an explicit specification gap that this issue will close;
- explicit in-scope and out-of-scope boundaries;
- finite acceptance criteria that can be demonstrated by review or exact
  validation, including affected-consumer compatibility where applicable;
- dependencies, ordering constraints, risks, and required physical access, or
  an explicit `None`; and
- an assignee responsible for the outcome.

Use a concise, action-oriented title. Refine the draft before creation if it
combines independent outcomes, leaves scope or specification ownership
implicit, relies on vague criteria such as “works,” hides a predecessor, or
has no assignee. Track separable outcomes as linked issues rather than an
open-ended checklist.

## Draft or create

For a drafting request, return the proposed title, body, assignee, and any
duplicate or dependency findings without changing GitHub.

When remote creation is authorized, create the issue non-interactively with
`gh issue create`, passing the title, the complete body from a file, and the
assignee login:

```text
gh issue create --repo amichai-bd/nand2anything \
  --title '<outcome title>' --body-file <issue-body-file> --assignee <login>
```

Capture the created issue number and URL. Then run:

```text
gh issue view <number> --repo amichai-bd/nand2anything --json number,title,body,assignees,state,url
```

Verify the read-back title, body, assignee, `OPEN` state, repository, and
URL. Correct an in-scope mismatch and read it back again; otherwise report the
existing issue or the verified new issue number and URL to `agent-flow`.
