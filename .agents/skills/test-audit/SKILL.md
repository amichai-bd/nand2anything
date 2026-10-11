---
name: test-audit
description: Audit redundant or implementation-coupled tests and review the value of proposed tests in nand2anything. Use for test reduction, test-suite maintenance, or deciding whether a new regression adds independent coverage.
---

# Test audit

Reduce maintenance and execution cost while preserving useful failure detection.
Optimize for confidence, not deletion count or unchanged line coverage alone.
Use [agent-flow](../agent-flow/SKILL.md) for delivery and the
[DV BKM](../../../wiki/bkm/bkm_dv.md) for coverage ownership.

## Provenance

Adapted from OpenClaw's MIT-licensed
[test-audit](https://github.com/openclaw/openclaw/tree/5050eb796c4ec58f301cf20fd5269e506a257c8d/.agents/skills/test-audit).
The unmodified [upstream skill](references/upstream/SKILL.md.txt),
[campaign procedure](references/upstream/CAMPAIGN.md.txt), and
[license](references/upstream/LICENSE) are retained for reference.
The `.txt` snapshots preserve upstream bytes without registering another skill.
Upstream OpenClaw/Vitest/crabbox/PR commands are not local procedures; use this
entrypoint and this repository's build, DV and delivery skills.

## Value at authoring time

Before adding a test, identify its observable contract, a credible regression,
and why existing tests do not catch that regression. Extend an existing case
matrix when appropriate. Do not add a production export, wrapper or injection
hook solely to test an internal detail if a real boundary can prove the behavior.
A bug regression should fail on the pre-fix implementation for the intended
reason and pass with the fix; distinguish an unexecuted hypothesis from proof.

Different layers justify tests when they expose different risks. Preserve fast
sub-IP diagnosis, common-block contracts and materially different consumers;
a slow end-to-end test does not automatically replace them.

## Read-only discovery

Record the base SHA, scoped files, test declarations, LOC and baseline results.
Read complete candidates, production owners, callers, history, owning specs/DV
plans, sibling coverage and regression routing before editing. For a broad
sweep, assign independent read-only discovery lanes by production owner when
useful; give each candidate one owner.

Look for assertion-free probes, self-comparisons, expected values computed by
the implementation under test, mocks that supply the asserted behavior,
duplicate cases, copied inventories, historical migration replays and source
spelling checks. These are candidates, not automatic deletion authority.

Retain independent API, protocol, configuration, timing/reset, security,
storage, hardware, cross-language, provenance and architectural contracts.
In particular, source hashes may bind a warning disposition to an exact reviewed
RTL closure; source inspection can be the cheapest independent architectural
guard. Preserve negative controls that prove an oracle can reject bad behavior.
A baseline failure is evidence to investigate, never a reason to delete a test.

## Candidate ledger

Before each edit record:

- Exact test name/location and the failure it actually detects.
- Production owner and non-test callers (or that it checks source only).
- Remaining stronger proof, with exact test names, or why no contract needs proof.
- Relevant history and why the original check existed.
- Any support/seam removal unlocked, with a caller search.
- Risk and exact scoped validation command.

Mark each inspected declaration retain, repair, consolidate or delete. For
consolidation, name the keeper and move any unique assertion there first,
including its stimulus latency, exact response bound and post-drain lifetime
checks. A larger scenario matrix alone does not preserve a tighter witness. Do
not call an inventory a complete audit unless every scoped declaration was read
and classified. Report uncertain candidates as retained.

## Edit and prove

Apply coherent batches; do not edit a checkout while its tests run. Remove
unused support only after verifying callers. Update test registrations,
classification and the owning DV plan when coverage ownership changes.

Run the smallest affected Python check and the scoped regression once on the
review commit. For an RTL contract whose coverage moves, use the owning
Verilator target with assertions; compilation alone is not behavior proof.
When deleting a source grep, exercise its real script, planner or behavior owner.
Choose commands from [build SPEC](../../../wiki/tools/build/SPEC.md) and the
owning DV plan. Use bounded timeouts and keep logs below `workdir/`.

For a disputed or transferred contract, mutate its owner in isolation and
confirm the keeper fails for the intended reason, then restore the exact bytes.
Do not replace deleted tests with tests of their old spelling or mocks.
Run link/path checks for documentation and skill references, plus
`git diff --check`. Record limitations rather than claiming unmeasured coverage.

## Review and report

An independent reviewer compares removed assertions against the named keepers
at the exact commit. Resolve lost-contract findings before merge. Follow
agent-flow for review, integration and cleanup; an audit grants no extra
physical or external authority.

Report files and declarations removed separately from parameterized cases,
net test/support LOC and production LOC, checks actually run, retained false
positives, unresolved baseline failures, and exact delivery state. Continue
only with evidence-backed batches; record deferred candidates with an owner.
