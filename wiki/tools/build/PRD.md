# Build Tool Product Requirements

## Purpose

Developers and agents need one small, predictable entry point for the fastest
useful Verilator feedback on a named repository block. The tool removes
per-project command invention while leaving project facts reviewable in
configuration.

The checked-in consumers are non-product native and cocotb smoke fixtures.
Product targets are added by the issues that own their RTL and verification
contracts.

## User outcomes

The user can:

1. list available targets without changing the workspace;
2. inspect the exact compile or test plan without needing Verilator installed;
3. compile one named native or Python/cocotb target with warnings treated as
   errors;
4. run one bounded, reproducible Python/cocotb test through Verilator; and
5. diagnose configuration, target, tool-discovery, timeout, and child-process
   failures from a nonzero status and an actionable message.

The nand2doom compiled-C consumer can additionally produce one reproducible,
manifested RV32IM/ILP32 freestanding image without introducing a general
firmware framework or hosted runtime. Its manifest and normalized linker map
are identical across clean builds in different allowed output directories.
It can also build selectable real Doom from immutable licensed inputs without
committing engine archives, WADs, libc packages, or generated output.

## Requirements

- Python is the implementation and orchestration language; Verilator is the
  only invoked RTL simulator.
- Target kind, name, description, top, ordered sources, 25 MHz clock fact, and
  timeout are declared in the owning project's `cfg/targets.json`; shared
  targets and explicit registry composition stay in root `cfg/targets.json`. Cocotb
  targets additionally declare their test module, testcase, default seed, and
  cycle bound. Native targets may declare an ordered set of compile-mode macro
  identifiers when a product closure must be checked under those guards.
  A cocotb target may declare tracked repository files as runtime inputs; the
  test action stages exact copies of them into the target's private test
  directory, which is the simulator's working directory, and records their
  identity, so a fixed-image test needs neither the repository as working
  directory nor an external preparation step.
- Help, list, and plan are deterministic and do not create files or
  directories.
- Compile and test place all generated files below the repository's ignored
  `workdir/` tree. Every concrete output path is checked for confinement and
  existing symbolic-link components before mutation. Waves are off by default
  and opt in explicitly for cocotb targets; a requested wave must be a fresh,
  confined regular artifact. Cocotb child bytecode generation is disabled so
  it cannot create an unplanned cache tree.
- Tool lookup precedence is an explicit executable override, the `VERILATOR`
  environment variable, then `PATH`. Local installations require no
  machine-specific repository fact.
- Python DV uses the pinned cocotb 2.1.0 native runner and its current
  `sources` interface. A missing or wrong dependency fails actionably before
  generated output is created.
- A focused test is bounded by its configured timeout. Child exit status is
  propagated; user/configuration errors are distinguished from child failures.
- Compile success for either target kind requires a fresh regular executable
  created by that invocation. A zero child status without the artifact fails,
  and an artifact left by an earlier invocation cannot satisfy the check.
- The public builder uses the Python standard library. Cocotb execution adds
  only the explicitly pinned DV dependency.

## Exclusions

The single-target builder does not install dependencies, provide coverage or
CI, add a custom C++ simulator bridge, or introduce a plugin framework.

## Future build-system direction

Plan a staged migration to Bazel for one standard developer interface across
builds, tests, and dependency tracking. Start with a real pilot that builds and
tests one Verilator target through declared Bazel dependencies, rather than
merely wrapping the current Python command. Compare cold and warm runs, reuse
across clean worktrees, and
invalidation when RTL, includes, test code, configuration, or tool versions
change. Declare all inputs and tools explicitly before trusting cached results.
Keep fresh, measured qualification runs and Quartus/physical actions subject to
their existing evidence and authorization contracts. A wider migration requires
a separately reviewed interface and registry plan; this section does not change
the current Python command contract.

## Measured regression requirements

Issue #19 owns the regression extension: each runnable configuration has one
owning area (tetris, mario, doom, linux, fabric, common or infra) and one
measured level. The five disjoint levels are level0, level1, level2, levellong
and levelfail. All-tests includes all five, without rerunning compilation as
a separate coverage unit when the test already includes it. Physical operations
are separately authorized gates, never implicit regression actions.

Classification requires qualified clean-build measurements. Unknown entries
stay explicitly unclassified. Measured entries can be published before all
remaining entries are measured; incomplete all-tests coverage remains nonzero.
Whole-area level0/1/2 target 30/600/1800 seconds
including preparation and compilation, using at most four concurrent entries,
eight total CPU workers and one heavy synthesis job. Overruns are performance
warnings, not correctness failures; per-entry finite timeouts still apply.
levellong has no whole-level ceiling and displays an estimated total cost.
Both debt buckets require an issue and owner. levelfail takes precedence for
combined failure/performance debt, retaining the optimization issue and
over-budget flag. Expected-negative tests with passing oracles are not debt.

Missing prerequisites produce SKIPPED and nonzero incomplete aggregate status
while independent available entries continue. New failures never automatically
change classification. Review may remove redundant tests with a concise
rationale, not a formal redundancy proof; deletion must not hide failures.

Measured entries have published regression levels, bounded scheduling,
qualification, local run history and dashboard integration. Entries without
qualified measurements remain explicitly pending; selected measured levels are
runnable, while all-tests returns nonzero for incomplete coverage. Completing
the remaining measurements and automated build-gate coverage is tracked by #152;
successful discovery alone does not establish runtime qualification.

## FPGA hardware build

The bounded Quartus companion command consumes a declarative board manifest,
accepts an explicit tool executable, and runs analysis/synthesis, fitter,
timing analysis, and assembly. It stages reviewable inputs and writes reports
and programming artifacts under `workdir/`. Planning requires no installed
Quartus and writes nothing. Tool failures, missing artifacts, failed timing,
and unreviewed warnings must fail the hardware gate. No programming or vendor
simulation action is provided.

## Acceptance

The [tool specification](SPEC.md) and unit tests demonstrate deterministic
parsing/planning, actionable failures, fresh-artifact enforcement, and
exit-status propagation. The non-product native and public-port cocotb
fixtures must compile and run with Verilator through the public entry point,
with complete output below `workdir/`. A deliberately wrong cocotb expectation
must return nonzero with seed, cycle, expected, and observed context.
