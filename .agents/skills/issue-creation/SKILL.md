---
name: issue-creation
description: Draft or create one scoped nand2anything GitLab issue from an authorized goal, with duplicate detection, verifiable acceptance, explicit assignment, and read-back verification.
---

# GitLab issue creation

Turn one authorized goal into one implementation work contract. Use
`.gitlab/issue_templates/feature.md` as the body structure. Resolve the goal
against current specifications and repository state before writing the issue.
Check the [project destinations](../../../wiki/project/architecture.md) before
scoping a milestone. State what it advances and what remains unimplemented;
reconcile a conflicting older issue before implementation rather than treating
its checkpoint as a replacement destination.
Do not add a routine owner-approval pause when `agent-flow` or the owner's
request already authorizes issue creation.

## Establish a unique scope

Search open and closed GitLab issues using distinctive terms from the goal,
and inspect likely matches. Every `glab` call names the full repository URL
with `--repo`; do not infer the project from the current directory. If an
existing issue owns the same outcome, use it instead of creating a duplicate.
If it only overlaps, make the boundary and dependency explicit.

```text
glab issue list --repo <full-project-url> --all --search <distinctive-terms> --in title,description
glab issue view <candidate-iid> --repo <full-project-url> --output json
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
duplicate or dependency findings without changing GitLab.

When remote creation is authorized, create the issue non-interactively with
`glab issue create --repo <full-project-url>`, passing the title, complete
description, assignee username, and `--yes`. Capture the created issue IID and
URL. Then run:

```text
glab issue view <iid> --repo <full-project-url> --output json
```

Verify the read-back title, description, assignee, open state, project, and
URL. Correct an in-scope mismatch and read it back again; otherwise report the
existing issue or the verified new IID and URL to `agent-flow`.
