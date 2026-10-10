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
gh issue view <candidate-number> --repo amichai-bd/nand2anything --json number,title,state,body,comments,url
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
- an assignee responsible for the outcome; and
- at least one project label, chosen by the rule below.

Use a concise, action-oriented title. Refine the draft before creation if it
combines independent outcomes, leaves scope or specification ownership
implicit, relies on vague criteria such as “works,” hides a predecessor, or
has no assignee or project label. Track separable outcomes as linked issues
rather than an open-ended checklist.

## Claim before work

Follow [visible issue ownership](../../../AGENTS.md#visible-issue-ownership).
During duplicate detection and selection, inspect the current title, body,
comments, and linked PRs. A leading `dots-<owner>: ` is an active ownership
claim on an open issue; `bug:`, `docs:`, and other ordinary categories are not.
Skip another owner's claimed outcome rather than opening a duplicate. Even a
`dots-firstmate: ` title needs a verified assignment to this orchestration
tree; a shared login or role name is insufficient. An explicitly delegated
crewmate keeps its assigning owner's claim.

For authorized implementation, the firstmate claims the selected unclaimed
issue before worktree creation. Immediately re-read its title and state,
preserve the entire original title, and prefix it exactly once with
`dots-firstmate: ` (or the explicitly assigned `dots-<owner>: ` marker).
An issue merely drafted, triaged, or recommended for later work is not yet
claimed. For an already claimed issue assigned to this tree, verify the
existing marker and continue without renaming it.

```text
gh issue view <number> --repo amichai-bd/nand2anything --json number,title,state,body,comments,url
gh issue edit <number> --repo amichai-bd/nand2anything --title 'dots-firstmate: <original title>'
gh issue view <number> --repo amichai-bd/nand2anything --json number,title,state,url
```

Substitute the freshly read complete title, not the literal placeholder.
Proceed only if the read-back is `OPEN` and exactly matches the expected
claimed title. GitHub title edits are not an atomic lock: if a competing
claim, changed title, conflicting assignment, or uncertain result appears,
stop and resolve ownership instead of overwriting or blindly retrying.
Never infer release from inactivity. Only the claiming agent or human owner
may authorize removal or replacement of a claim; re-read before that change,
preserve the outcome title, and verify the result. Do not change assignees,
labels, acceptance criteria, or somebody else's claim as a side effect.

## Label the project

Label by the area whose product, tests, or procedures the outcome changes.
These labels exist in the repository; do not invent new ones.

| Affected area | Label |
| --- | --- |
| `src/nand2tetris/` | `nand2tetris` |
| `src/nand2mario/` | `nand2mario` |
| `src/nand2doom/` | `nand2doom` |
| `src/nand2linux/` | `nand2linux` |
| nand2Fabric | `nand2fabric` |
| `src/nand2playground/` | `nand2playground` |
| Repo-wide: `src/common/`, root `tools/` and `cfg/`, `.agents/`, `AGENTS.md`, shared `wiki/` pages, host and board-lab setup | `nand2anything` |

Add one label per affected area. A change to shared code also names each
consuming project whose behavior or tests it touches, for example
`nand2anything` plus `nand2linux` and `nand2tetris` for a `src/common/` block
both use. Project-local work under a project's own `tools/`, `cfg/`, or wiki
section takes only that project's label.

## Draft or create

For a drafting request, return the proposed title, body, assignee, labels,
and any duplicate or dependency findings without changing GitHub.

When remote creation is authorized, create the issue non-interactively with
`gh issue create`, passing the title, the complete body from a file, the
assignee login, and the project labels:

```text
gh issue create --repo amichai-bd/nand2anything \
  --title '<outcome title>' --body-file <issue-body-file> --assignee <login> \
  --label <project-label>[,<project-label>...]
```

Capture the created issue number and URL. Then run:

```text
gh issue view <number> --repo amichai-bd/nand2anything --json number,title,body,assignees,labels,state,url
```

Verify the read-back title, body, assignee, project labels, `OPEN` state,
repository, and URL. Fix a missing or wrong label with
`gh issue edit <number> --repo amichai-bd/nand2anything --add-label <label>`
(or `--remove-label`). Correct an in-scope mismatch and read it back again; otherwise report the
existing issue or the verified new issue number and URL to `agent-flow`.
