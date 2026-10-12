# Design Verification Best Known Methodology

## Scope and oracle

This page owns repository-wide DV practice. A block's `HAS.md` defines expected
behavior; its `DV.md` maps those requirements to tests. Tests derive their
oracle from the specification, not from the RTL structure.

Python is the primary language for stimulus, reference models, scoreboards,
test generation, and regression orchestration. Verilator is the only RTL
simulator. Keep the boundary small: use the lightest Python-to-Verilator
mechanism that makes the behavior clear and fast, and add infrastructure only
after a real test requires it.

## Fast test ladder

Run the cheapest test capable of rejecting a change:

1. Pure-Python unit tests for models, configuration, and vectors.
2. A focused sub-IP Verilator compile and directed behavior test.
3. Boundary and error cases for the changed block.
4. The smallest composed project test that covers affected connections.
5. A broader project regression only when the changed contract can affect it.

Every implemented project must ultimately have a bounded end-to-end smoke test,
while important sub-IPs retain focused tests that diagnose failures quickly.
Common blocks have project-neutral tests plus integration coverage in each
materially different consumer. Do not replace useful sub-IP tests with one
slow system test. The n2l complete Linux-shell simulation is an explicit
boot-only diagnostic or snapshot calibration, not a default level0/1 step.
Run it for a boot-only failure, a material image/tool change requiring snapshot
recalibration, or an owning issue's explicit acceptance. Required guest behavior
still needs actual execution; a short host test cannot establish it.

## Test value and maintenance

Each test protects an observable behavior or an independently meaningful
contract. Before adding coverage, identify the regression it catches and why
existing tests cannot catch it. Use the
[test-audit skill](../../.agents/skills/test-audit/SKILL.md) for evidence-backed
removal or consolidation. Preserve distinct protocol, timing, safety, provenance
and architecture checks; unchanged line coverage alone does not justify removal.
Consolidation preserves stimulus and response bounds, negative controls and
after-drain checks, with independent challenges before retiring a declaration.
Report reduced invocations/builds separately from retained scenarios.

## Determinism and failure quality

- Directed tests are deterministic. Randomized tests accept and print an
  explicit seed so a failure is exactly reproducible.
- Tests have bounded cycles and wall-clock timeouts, fail nonzero, and report
  the expected value, observed value, operation, and cycle or transaction.
- Reference models favor obvious correctness over matching RTL decomposition.
  Scoreboards compare externally observable transactions or state.
- Assertions check local invariants and protocol timing; a test still owns the
  observable pass condition.
- Warnings fail unless the owning specification documents why a specific
  warning is safe.

Generated executables, object files, logs, traces, and waves stay below the
issue worktree's `workdir/`. Waves are opt-in debug evidence, not the default
test output. Record exact commands, tool versions, seeds, results, and known
coverage limits in the pull request.

## Python/cocotb boundary

Project tests, reference models, fixtures and simulation-only HDL tops live in
`src/<project>/dv/<block>/`; board tests use `dv/fpga/`. Project host helpers
and their unit tests live in project `tools/`. Common block DV retains its
block-local layout. The [root layout](../project/root-layout.md) owns the map.

Focused RTL DV uses the pinned `cocotb==2.1.0` dependency and the native
`cocotb_tools.runner` Verilator backend through the repository
[build tool](../tools/build/SPEC.md). Declare a `cocotb` target rather than
writing a per-block launcher. The adapter uses the current `sources` API; do
not introduce deprecated `verilog_sources`, a custom C++ bridge, or a second
simulator flow.

Drive and observe documented public ports. A test may keep an obvious Python
reference calculation close to the stimulus, but it must not inspect generated
Verilator internals. Every target declares a default seed, maximum cycles, and
wall timeout. Print the selected seed and include cycle or transaction,
operation, expected value, and observed value in a mismatch. Opt in to waves
only when diagnosing a failure, and keep the result XML, logs, and wave below
that target's `workdir/` output.

Use the checked-in non-product fixture only to prove the tool boundary. Product
RTL gets its own issue-owned target and DV plan; do not grow the fixture into a
general framework.

RTL style is owned by the [RTL BKM](bkm_rtl.md). Build entry points and
regression configuration follow the [DevOps BKM](bkm_devops.md).
