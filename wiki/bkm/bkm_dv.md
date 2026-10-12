# Design Verification Best Known Methodology

## Scope and oracle

This page owns repository-wide DV practice. A block's `HAS.md` defines
expected behavior and its `DV.md` maps requirements to tests. Oracles come
from the specification, not the RTL structure. Python is the language for
stimulus, reference models, scoreboards, test generation and regression;
Verilator is the only simulator. Use the lightest Python-to-Verilator
mechanism that keeps behavior clear and fast; add infrastructure only when a
real test needs it.

## Fast test ladder

Run the cheapest test that can reject the change:

1. Pure-Python unit tests for models, configuration and vectors.
2. A focused sub-IP Verilator compile and directed behavior test.
3. Boundary and error cases of the changed block.
4. The smallest composed project test covering affected connections.
5. A broader regression only when the changed contract can affect it.

Every implemented project has a bounded end-to-end smoke; important sub-IPs
keep focused tests that localize failures, never replaced by one slow system
test. Common blocks have project-neutral tests plus integration coverage in
each materially different consumer. The n2l complete Linux-shell simulation
is a boot-only diagnostic or snapshot calibration, not a level0/1 step: run
it for a boot-only failure, an image or tool change needing snapshot
recalibration, or an issue's explicit acceptance. Required guest behavior
needs actual execution; a short host test cannot establish it.

## Test value and maintenance

Each test protects an observable behavior or independently meaningful
contract; before adding one, name the regression it catches that existing
tests miss. Removal or consolidation follows the
[test-audit skill](../../.agents/skills/test-audit/SKILL.md): keep distinct
protocol, timing, safety, provenance and architecture checks (unchanged line
coverage alone does not justify removal); keep stimulus and response bounds,
negative controls and after-drain checks; challenge independently before
retiring a declaration; report reduced invocations or builds separately from
retained scenarios.

## Determinism and failure quality

- Directed tests are deterministic. Randomized tests accept and print an
  explicit seed.
- Tests bound cycles and wall-clock time, fail nonzero and report expected
  value, observed value, operation and cycle or transaction.
- Reference models favor obvious correctness over matching RTL decomposition;
  scoreboards compare externally observable transactions or state.
- Assertions check local invariants and protocol timing; a test still owns
  the observable pass condition.
- Warnings fail unless the owning spec documents why a specific one is safe.

Executables, objects, logs, traces and waves stay below the worktree's
`workdir/`; waves are opt-in debug output. Record commands, tool versions,
seeds, results and coverage limits in the PR.

## Python/cocotb boundary

Project tests, models, fixtures and simulation-only HDL tops live in
`src/<project>/dv/<block>/`; board tests in `dv/fpga/`; host helpers and their
unit tests in project `tools/`. Common block DV keeps its block-local layout
([root layout](../project/root-layout.md)).

- Focused RTL DV uses pinned `cocotb==2.1.0` and the native
  `cocotb_tools.runner` Verilator backend via the
  [build tool](../tools/build/SPEC.md): declare a `cocotb` target, not a
  per-block launcher. Use the current `sources` API; no deprecated
  `verilog_sources`, custom C++ bridge or second simulator flow.
- Drive and observe documented public ports; never inspect generated
  Verilator internals. An obvious Python reference calculation may sit beside
  the stimulus.
- Every target declares a default seed, maximum cycles and wall timeout.
  Print the seed; mismatches report cycle or transaction, operation, expected
  and observed values. Waves only when diagnosing, with result XML, logs and
  waves under the target's `workdir/` output.
- The checked-in non-product fixture only proves the tool boundary. Product
  RTL gets its own issue-owned target and DV plan; do not grow the fixture
  into a framework.

RTL style: [RTL BKM](bkm_rtl.md). Build entry points and regression
configuration: [DevOps BKM](bkm_devops.md).
