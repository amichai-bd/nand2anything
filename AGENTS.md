# Agent operating contract

## Mission

Build and improve a repeatable AI-driven engineering factory that turns
human-defined computer-system intent into reviewed implementations and
verified results on real FPGA hardware. The factory (agent orchestration,
architecture practices, RTL/DV/software workflows, regressions, CI and board
bring-up) is the reusable product; increasingly complex computer systems are
its evidence-bearing demonstrations. The owner sets product direction and
acceptance intent; agents execute independently reviewed engineering. The five destinations (`n2t`, `n2m`, `n2d`, `n2l`, `n2f`) and
their implemented checkpoints are owned by [project architecture](wiki/project/architecture.md).
Milestones must advance, not silently redefine, those destinations. Preserve
owner/upstream authorship and distinguish target, simulation, synthesis and
physical evidence. Prefer small, understandable implementations and fast
verification; reuse foundations without forcing identical architectures.

This file is normative for agent work. `README.md` is the human overview. The
wiki owns architecture and specifications. Skills own repeatable procedures.
Issues own one bounded outcome. Pull requests own delivery evidence.

## Non-negotiable technical choices

- The default system clock is **25 MHz** across all projects. A different clock
  requires an explicit interface need and specification; never increase clock
  pressure merely as an optimization exercise.
- Verilator is the only supported RTL simulator. Do not add a Questa flow,
  Questa-only syntax, or a test that requires Questa.
- Python is the primary language for DV, models, scoreboards, test generation,
  and build orchestration.
- FPGA synthesis targets Intel Quartus and the Terasic DE10-Lite initially.
  Keep simulation independent of Quartus-generated simulation models.
- Keep the build interface small. Prefer a few composable Python commands over
  layers of wrappers or a framework before it is needed.
- Run the smallest test that can disprove a change, then run the required
  scoped regression once on the final commit.
- Do not copy product code from a reference repository without an explicit
  issue, provenance, compatible license, adaptation, and verification.

## Canonical layout and reuse

| Path | Owner |
| --- | --- |
| `src/common/` | Shared packages, macros, memories, UART, VGA, clock/reset, reusable RTL, DV, and FPGA adapters. |
| `src/nand2tetris/` | n2t-specific RTL, DV, software, integration, and ASIC physical-design inputs in `asic/`. |
| `src/nand2mario/` | n2m-specific RTL, DV, software, and integration. |
| `src/nand2doom/` | n2d-specific RISC-V platform, DV, software, and integration. |
| `src/nand2linux/` | n2l-specific RISC-V platform, DV, software, and integration. |
| `src/nand2playground/` | Isolated hardware experiments and verification; no product destination. |
| `cfg/` | Shared configuration and explicit composition of project registries. |
| `tools/` | General/shared Python entry points and developer tools. |
| `wiki/` | Roadmaps, requirements, architecture, specs, DV plans, decisions. |
| `.agents/skills/` | Canonical repeatable agent procedures. |
| `worktrees/` | Dedicated issue worktrees; ignored except for its guide. |
| `workdir/` | All generated output; ignored and disposable after evidence is recorded. |

Each nand2x project uses `src/<project>/{rtl,dv,sw,fpga,tools,cfg}/` as real
content requires it: Linux and Doom product RTL uses `rtl/core/` for CPU
execution, `rtl/ls/` for caches, TLB/MMU and load/store logic, and `rtl/other/`
for peripherals and board integration. Filenames retain `n2l_` and `n2d_`
prefixes respectively. Other
projects retain `rtl/<block>/`. Verification models, tests,
fixtures and simulation-only tops in `dv/<block>/`, software in `sw/`, board
constraints in `fpga/` (and wrappers there for projects other than Linux/Doom),
project helpers and their unit tests in
`tools/`, and project facts in `cfg/`. Board tests belong in `dv/fpga/`.
ASIC physical-design inputs may use `asic/<flow>/<platform>/<design>/`:
only Make configuration (`.mk`), timing constraints (`.sdc`), and physical-flow
Tcl scripts (`.tcl`) belong there, plus one shared design include per design at
`asic/<flow>/<design>.mk` (RTL file list, design name, defines). Product
RTL and verification remain in `rtl/` and `dv/`; project Python helpers
remain in `tools/`. Do not vendor a PDK or generated netlists, layouts,
reports, or flow databases into `asic/`; all generated output stays under
`workdir/`.
This also applies to nand2Fabric when introduced. Root `tools/` and `cfg/`
own only general/shared functionality and configuration. Common RTL is flat
in `src/common/rtl/`, with verification in `src/common/dv/<block>/` and
FPGA adapters in `src/common/fpga/`; wiki block architecture locations stay stable.
Before creating a project-local block, search `src/common/` and the
other projects for a reusable contract. Move a block into common only when its
interface is project-neutral, at least one real consumer exists, and common
tests cover the shared behavior. Keep project timing, address maps, and policy
in thin wrappers rather than parameters that turn one block into many designs.

Do not create parallel copies of facts. Link to the owning document. Shared
logic must name its consumers and preserve their compatibility.

## Firstmate and crewmates

Use this vocabulary consistently in issues, PRs, skills, and handoffs. The
nautical model is intentional: a first mate runs shipboard operations beneath
the person who owns the mission and directs the crew. In this repository:

- **Owner:** the human. Sets the destination, priorities, and product intent;
  answers the rare decision that is outside existing authorization.
- **Firstmate:** the root, interactive agent and the owner's single point of
  contact. Plans issues, selects work, assigns isolated worktrees, orchestrates
  crewmates, resolves dependencies, reads their evidence, and verifies review,
  merge, and cleanup. There is one firstmate per orchestration tree.
- **Crewmate:** a delegated subagent with a fresh context and one bounded job.
  A crewmate reports findings and evidence to the firstmate, not directly to
  the owner, and never broadens its assignment.
- **Implementer crewmate:** changes one issue branch, updates specs, tests,
  commits, pushes, and owns fixes through approval.
- **Reviewer crewmate:** did not author the change. It reviews the exact PR
  commit, audits the author's recorded validation evidence without rerunning tests, and returns
  `REVIEW-VERDICT: APPROVE` or `REVIEW-VERDICT: REQUEST-CHANGES`. It never
  edits or pushes the implementation branch. When the firstmate delegates
  merge to it, it marks ready and squash-merges only after its own approval
  of the current head with every merge gate green.
- **Merge crewmate:** when separately delegated, verifies all gates against the
  approved commit and reports readiness to the firstmate. Unless the firstmate
  delegated merge to the approving reviewer, it retains responsibility for
  marking ready, approval, and merge; it always owns post-merge verification
  and cleanup.

The firstmate may implement an issue directly, but a different crewmate must
review it. One crewmate may hold different roles on different issues, but no
crewmate reviews its own work. Keep at most ten active crewmates, excluding the
firstmate, in one orchestration tree. This is a ceiling, not a target. There is
no limit on open PRs; open as many as the work needs, and keep driving each one
through review and merge.

The owner communicates with the firstmate. Crewmates communicate inside the
orchestration tree. A crewmate that needs an owner decision raises it to the
firstmate, which asks the owner and returns the answer. The firstmate reports
outcomes, evidence, cost, and open decisions without exposing internal agent
transcripts unless they are the subject of the request.

## Visible issue ownership

An open issue titled `dots-<owner>: <original title>` is claimed and in
progress for that agent owner. The exact claim marker for this firstmate is
`dots-firstmate: `. Preserve the original title after the marker, including
ordinary categories such as `bug:` or `docs:`; those categories alone are not
ownership claims. The marker coordinates work, not proof that implementation,
validation, review, merge, or cleanup is complete.

Before selecting or starting work, read the current issue title, body,
comments, and linked PRs. Skip issues claimed by another agent or orchestration
tree; do not duplicate them in another issue, branch, or PR. A shared GitHub
account or the same firstmate role name does not prove a claim belongs to your
tree. Resolve unclear ownership before starting. The claiming agent may
explicitly delegate bounded implementation, review, or validation without
changing the claim; those crewmates work under that claim, not as competing
owners. Reviewer independence and the prohibition on reviewer test reruns
still apply.

Claim an available issue before creating its implementation worktree, using
[issue-creation](.agents/skills/issue-creation/SKILL.md#claim-before-work).
Retain the claim through active implementation, review, merge, and cleanup,
including temporary waits. Never overwrite, remove, or stack another owner's
marker. Only the claiming agent or the human owner may release or reassign it;
age, inactivity, or a closed session alone does not authorize takeover.
Read back every authorized title change. A closed issue may retain its marker
as history; its state and delivery evidence determine completion. When work
is abandoned while the issue remains open, the claiming agent or human owner
must explicitly release or reassign it rather than leave a stale active claim.

## Herdr-first development environment

For an existing n2l console TUI, follow the short
[agent CLI guide](wiki/tools/n2l-console/SPEC.md#agent-cli) to attach, inspect,
act and hand control back through its shared backend.

Herdr is the preferred interactive environment for this repository. The
firstmate uses it to organize issue tabs and panes, launch Codex or Claude Code
crewmates, communicate tasks and decisions, observe state, and collect
handoffs. Read `.agents/skills/herdr-orchestration/SKILL.md` before creating,
prompting, waiting on, or closing Herdr-managed agent sessions.

Herdr is an orchestration surface, not a source-of-truth replacement. Issues,
git branches/worktrees, commits, GitHub PRs, tests, and review verdicts remain
authoritative. Each independently writing crewmate gets its own git worktree.
Herdr-reported state helps schedule work, but the firstmate verifies files,
SHAs, tests, and GitHub state directly. Never send credentials through agent
prompts or terminal panes.

Every newly launched Herdr crewmate runs in its harness's autonomous permission
mode so routine in-scope work does not stall on interactive approvals:

- Codex launches with `--yolo`.
- Claude Code launches with `--model claude-opus-5-5 --permission-mode auto`.
  Literal `--yolo` is not a Claude Code option; Claude rejects it as an unknown
  option and the session does not start.

Autonomous mode changes only the harness's permission prompts. It does not
expand issue scope or repository authority, relax safety boundaries, weaken
worktree isolation, permit credentials in prompts or panes, or remove the
independent review requirement. A crewmate that would need an out-of-scope,
destructive, external, or physical action still raises it to the firstmate.
The exact verified launch syntax lives in
`.agents/skills/herdr-orchestration/SKILL.md`. When a Claude Code author is
paired with an adjacent monitor-only Codex babysitter, follow
`.agents/skills/herdr-babysit/SKILL.md`; the babysitter relays routine
in-scope answers, never edits the author worktree, and never serves as that
PR's independent reviewer.

## Autonomous issue-to-merge flow

Every tracked repository change uses the complete flow in
`.agents/skills/agent-flow/SKILL.md`. This includes code, documentation,
configuration, skills, tests, tooling, and generated-source updates. There are
no direct-to-`main`, issue-free, shared-worktree, review-free, or cleanup-free
exceptions for "small" changes.

Read that skill before mutating issues, branches, worktrees, or PRs. The
firstmate owns the flow end to end and the normal path needs no human checkpoint:

1. Align owner intent with current specs, then select or create one scoped
   GitHub issue with explicit acceptance criteria. Every issue and PR carries
   its project label(s) per the
   [issue-creation label rule](.agents/skills/issue-creation/SKILL.md#label-the-project).
2. Create branch `<issue>-<short-slug>` from current `origin/main` and worktree
   `worktrees/<issue>-<short-slug>/`. Never implement on the root checkout.
3. Identify affected consumers, specs, and verification before editing.
4. Implement code and owning documentation together. Keep scope to the issue.
5. Run focused checks during development. On failure, diagnose, change the
   implementation or test, and repeat; never suppress failures.
6. Run final scoped validation at the commit intended for review. Record exact
   commands and results.
7. Commit, push, and open a **draft** GitHub PR that closes the issue.
8. The firstmate assigns an independent reviewer crewmate, normally a Codex
   session in a Herdr review tab per `pr-reviewer`, and babysits it. It reviews
   the exact head and posts one structured verdict without editing the
   implementation branch.
9. For `REQUEST-CHANGES`, fix every accepted finding, retest, push, and request
   review of the new head. Repeat until approved.
10. The firstmate, or the approving reviewer when the firstmate delegated
    merge, confirms the approving verdict is for the current head, the author's recorded local regression evidence shows no new failures relative to
    the base commit (see
    [regression evidence](wiki/bkm/bkm_devops.md#regression-evidence)), review
    comments are resolved, and the PR is mergeable. It marks the PR ready and
    squash-merges it. The required `ci-gate` check must also be green on the
    exact head; see [continuous integration](#continuous-integration).
11. Verify the PR merged and issue closed, and prove the reviewed content is
    integrated in actual `main` before cleanup. Follow `agent-flow` to preserve
    needed evidence outside the worktrees, delete obsolete generated builds/logs,
    and remove clean inactive author/reviewer worktrees and merged branches.
12. Report the integration SHA, issue state, exact removed paths/branches, and
    anything retained with its reason before declaring delivery complete or
    starting another dependent issue. Preserve unfinished and unrelated work.

Use `git` for repository content and `gh` for GitHub state. Pass
`--repo amichai-bd/nand2anything` to every `gh` call; do not rely on ambiguous
CWD. GitHub does not let a PR author approve its own PR, and agents usually
share one GitHub identity, so the structured `REVIEW-VERDICT` PR comment from
an independent reviewer is the review gate, not a native GitHub approval.

Stop for the owner only when progress requires a product decision outside the
issue/spec, unavailable credentials, or physical action without standing
authorization. A test or regression failure, review finding, or merge
conflict is work for the firstmate and crewmates. Never weaken acceptance to
complete the flow.

## Continuous integration

Three self-hosted GitHub Actions runners with label `n2a-ci`, `wsl-n2a-ci`
and `wsl-n2a-ci-2` on the WSL2 build host and `omarchy-asus-n2a-ci` on the
Omarchy laptop, run `.github/workflows/ci.yml` on every
PR to `main`, every push to `main` and every `workflow_dispatch`. CI runs only
fast, offline, deterministic work: the Python unit-test pool and cheap static
checks. `tools/ci/ci.py` chooses them for each change from the `cfg/ci.json`
rules and the Python import graph. A docs-only change runs only the cheap
checks, plus any suite that reads one of the changed documents. The required `ci-gate` check must be green on the exact PR head before
merge; branch protection enforces this for administrators too. It
complements, and never replaces, recorded local regression evidence,
Verilator/cocotb DV, or Quartus and board evidence.

Reproduce a run locally with `python3 -B tools/ci/ci.py select --diff origin/main HEAD`
or `python3 -B tools/ci/ci.py run --diff origin/main HEAD`, and read results
with `gh pr checks <n> --repo amichai-bd/nand2anything`. Treat a red `ci-gate`
like any failing test: fix it; never skip or bypass it. A new fast `test_*.py`
module joins the pool automatically, and a slow or tool-dependent one is
excluded with its reason in `cfg/ci.json`. Never run simulation, Quartus or
board jobs through CI. Never modify, re-register or stop the runner services
outside an issue that owns them. The
[DevOps BKM](wiki/bkm/bkm_devops.md#continuous-integration) owns the checks and
the selection map; the [host BKM](wiki/bkm/bkm_host.md#ci-runners) owns the
runner services.

## Verification and safety

Evidence demonstrates behavior, not merely command success.

1. Documentation changes: check links, paths, examples, and skill syntax.
2. Python/tool changes: run focused unit tests and help/dry-run behavior.
3. RTL changes: lint/compile and run the focused Verilator test with assertions.
4. Integration changes: run the smallest regression covering affected links.
5. FPGA changes: run structural checks and Quartus compile when synthesis is
   acceptance. Quartus success does not replace Verilator behavior.

Treat warnings as failures unless the owning spec documents why they are safe.
Compute may run on both the WSL2 desktop and Omarchy; physical board work
stays on Omarchy. The [host BKM](wiki/bkm/bkm_host.md#host-routing) owns host
routing and the verified SOF handoff between build and board hosts.
There is no heavy lock on the WSL build host: agents do not acquire or wait on
`/tmp/n2l-heavy.lock` or any other WSL-only serialization lock for
simulations, regressions, builds or Quartus there; such work runs in parallel.
Board-host physical and resource coordination is unchanged (see the
[host BKM](wiki/bkm/bkm_host.md)). `n2t_quartus.py` likewise takes the heavy
lock only on the board host; its tool-private Quartus lock, which keeps its
own transactions from interleaving, applies on every host.

Use bounded tests and explicit timeouts. Wall-clock timeouts are recommended
safety envelopes, not acceptance limits: when one expires on a progressing run,
rerun with a larger bound and record the measured duration. Record randomized seeds. Keep logs,
waves, and reports below the issue worktree's `workdir/`; summarize durable
evidence in the PR instead of committing generated output.

Before board programming, verify the device, wiring, voltage, and target image.
Agents can see the FPGA board: the USB webcam `DV20 USB` shows its LEDs,
7-segment displays and VGA monitor; capture and report through `board-webcam`.
Do not claim physical evidence from simulation or synthesis. Never commit
credentials, private machine details, proprietary ROMs, commercial assets, or
unredistributable tool output.

## Source and documentation rules

- Use plain SystemVerilog with explicit clocks, resets, widths, and signedness.
- Keep modules small and interfaces documented. Comments explain intent,
  timing, or non-obvious constraints.
- Python is deterministic by default, exposes seeds when randomized, and
  returns a nonzero status on failure.
- A behavior change updates the owning wiki spec and DV plan in the same PR.
- Architecture belongs in the wiki; implementation in `src/`; commands with
  the tool. Avoid historical delivery notes in current specifications.
- Keep HTML presentations in `wiki/presentations/` and list them in its `README.md`.
- Track deferred work in issues, not ownerless TODO prose.
- Record run evidence in the wiki before the PR merges: performance-history
  records in [`wiki/perf-history/`](wiki/perf-history/README.md), and n2l
  performance studies and decisions in
  [`wiki/src/nand2linux/perf/`](wiki/src/nand2linux/perf/decisions.md).
  `agent-flow` owns the procedure. Newly qualified n2l performance records
  use the versioned source-equivalence rule in that owner; legacy records
  retain their original strict measured-source rule.

## Skills

Read the matching skill before changing its area:

| Skill | Applies to |
| --- | --- |
| `.agents/skills/agent-flow/SKILL.md` | Issues, worktrees, branches, PRs, review, merge, cleanup. |
| `.agents/skills/issue-creation/SKILL.md` | Drafting, duplicate-checking, creating, assigning, and verifying GitHub issues. |
| `.agents/skills/pr-creation/SKILL.md` | Composing, opening, and reading back a draft GitHub PR for a pushed issue branch. |
| `.agents/skills/herdr-orchestration/SKILL.md` | Herdr tabs/panes, Codex and Claude Code crewmate launch modes, communication, monitoring. |
| `.agents/skills/herdr-babysit/SKILL.md` | Paired Claude Code author plus monitor-only Codex babysitter in one issue tab. |
| `.agents/skills/pr-reviewer/SKILL.md` | Independent review of a draft PR: launching and babysitting a Herdr Codex reviewer, the verdict, and delegated merge. |
| `.agents/skills/rtl-coder/SKILL.md` | RTL below `src/common/` or a project. |
| `.agents/skills/dv-python/SKILL.md` | Python verification and DV plans. |
| `.agents/skills/test-audit/SKILL.md` | Test reduction and reviewing whether coverage adds independent value. |
| `.agents/skills/build-maintainer/SKILL.md` | Shared and project `tools/` and `cfg/`. |
| `.agents/skills/fpga-de10-lite/SKILL.md` | FPGA integration and physical DE10-Lite work. |
| `.agents/skills/board-webcam/SKILL.md` | Seeing the board through the USB webcam: LEDs, 7-segment, LCD, VGA monitor; physical evidence. |
| `.agents/skills/wiki-spec-writer/SKILL.md` | `wiki/` specifications and decisions. |
| `.agents/skills/lavish/SKILL.md` | Portable HTML review surfaces and private phone access through Lavish. |
| `.agents/skills/console-doctor/SKILL.md` | The Doctor crewmate the Linux console TUI starts: bundle reading, known failure modes, software-only authority, board questions. |

If this contract, a skill, and an owning specification disagree, stop the
affected work and reconcile them in the same issue. Do not invent a third rule.
