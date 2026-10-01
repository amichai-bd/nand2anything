---
name: asap
description: Produce a seven-step accelerated completion plan through validation, review, PR merge and cleanup, showing remaining LOC and tool runtimes. Use for requests to finish or merge ASAP with concrete timing, not as authorization to bypass delivery gates.
---

# ASAP

## Establish remaining work

Read current task state, acceptance criteria, repository delivery instructions, commits, PR/review status and existing validation evidence. Distinguish code completion, validation, approval and merge. Reuse applicable evidence rather than rerunning unrelated campaigns. Do not silently reduce scope to claim completion.

If human action or a decision could unblock delivery, read and use [needme](../needme/SKILL.md), announcing why it applies. Ask selectable questions only for genuine dependencies; ordinary failures remain agent-owned work.

## Give exactly seven steps

Present a compact table with exactly seven numbered rows and these columns:

| Step and completion condition | Remaining LOC | Code-generation time | Tool runtime and basis |
| --- | --- | --- | --- |

Adapt the following seven delivery stages to the actual task:

1. Confirm the bounded deliverable, acceptance criteria and critical blockers.
2. Finish the smallest necessary implementation, tests and owning documentation.
3. Run the smallest discriminating checks and fix failures.
4. Run required final scoped validation on the review candidate: build, test, simulation or synthesis only as applicable.
5. Commit, push and prepare or update the draft PR with exact evidence and issue linkage.
6. Obtain independent exact-head review; address findings and rerun only affected checks.
7. Verify approval, recorded regression evidence and mergeability; merge through the required process, verify issue state and post-merge main, then clean up safely.

Mark completed stages as done with zero remaining work. If the task is not a repository delivery, retain seven concrete stages but replace inapplicable PR operations with the actual handoff and acceptance steps; do not fabricate a PR.

## Estimate honestly at agent speed

- Estimate remaining changed LOC as a range, including tests/docs explicitly; use zero for tool-only stages and unknown where inspection is still necessary. LOC is not a quality target or completion percentage.
- Use the owner's **10,000 LOC/minute** assumption only as an optimistic generation baseline: `LOC / 10,000` minutes (1,000 LOC = 6 seconds). Label it as such, not measured or guaranteed validated throughput. Do not inflate generation estimates using human workday productivity.
- Keep generation separate from inspection, debugging, review, tool execution and resource queues. Name any material uncertainty instead of hiding it in a coding estimate.
- State every step's tool time in `HH:MM:SS`, using ranges if appropriate. Prefer recent comparable measured runs from local history, logs or the dashboard database. Identify measured versus estimated versus unknown, and the target/tool/profile or other material assumptions.
- A timeout cap is not an expected duration. An unknown duration remains unknown; give a bounded measurement strategy instead of inventing precision. Do not launch expensive tests merely to populate this plan.
- Build/test/simulation/synthesis/programming are separate costs when they are distinct stages. Include review and external queue uncertainty; do not promise a merge deadline that depends on unavailable reviewers or CI.
- Summarize optimistic and realistic remaining wall time after the table, with the critical path and safe parallel work identified. Do not sum parallel tasks as serial or assume shared FPGA/UART operations can overlap.

## Execute without compromising acceptance

If the user authorized finishing the work, immediately take the next authorized step after the plan. If the request is only for an estimate or plan, do not infer execution or merge permission.

Follow the repository's issue, isolated worktree, independent review, local regression evidence, merge and cleanup requirements. For nand2anything, use its agent-flow skill. Urgency means reducing avoidable waiting and finishing the smallest agreed deliverable, not skipping required checks, suppressing warnings, inventing evidence or bypassing review.

Do not automatically repeat a timed-out or uncertain physical, file-write or other side-effecting action. Recover its result first. Report actual merge/issue outcomes, remaining limitations and measured costs rather than claiming completion from code generation alone.
