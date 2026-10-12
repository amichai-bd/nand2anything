# Build tool

One small, predictable entry point for the fastest useful Verilator feedback
on a named block, plus the regression runner, run history, campaign supervisor
and the registered physical programming adapter. Project facts stay
reviewable in configuration. Python orchestrates; Verilator is the only RTL
simulator. The [DV BKM](../../bkm/bkm_dv.md) owns test methodology and the
[DevOps BKM](../../bkm/bkm_devops.md) repository-wide tool policy. Checked-in
consumers include non-product native and cocotb fixtures; product targets come
with the issues owning their RTL and DV. Excluded: dependency installation,
coverage, CI, a custom C++ bridge, plugin frameworks, programming outside the
registered adapter, vendor simulation.

<!-- wiki-budget: one owner for the builder CLI, registry schema, regression policy and scheduler, run history, campaign supervisor, physical adapter and the Doom and Quartus companions -->

## Outcomes

1. List targets without changing the workspace.
2. Inspect the exact compile or test plan without Verilator installed.
3. Compile one native or cocotb target with warnings as errors.
4. Run one bounded reproducible cocotb test through Verilator.
5. Diagnose configuration, target, discovery, timeout and child failures from a
   nonzero status and an actionable message.
6. Build reproducible manifested nand2doom RV32IM/ILP32 images (validation and
   real Doom from immutable licensed inputs, nothing committed) and run the
   Doom Quartus flow.
7. Run measured regression levels with bounded scheduling, local history and
   dashboard integration.

**Future direction.** A staged Bazel migration: first a real pilot building
and testing one Verilator target through declared dependencies (not a wrapper),
comparing cold and warm runs, reuse across clean worktrees and invalidation on
RTL, include, test, configuration or tool changes, with every input and tool
declared before trusting caches; measured qualification and Quartus/physical
actions keep their evidence and authorization contracts. A wider migration
needs a reviewed interface plan; the Python contract is unchanged.

## Command line

Run from any directory; paths resolve against the checkout holding `build.py`.

```text
python3 tools/build/build.py [--registry PATH] [--workdir PATH] list
python3 tools/build/build.py [--registry PATH] [--workdir PATH] plan TARGET [--action compile|test] [--verilator COMMAND] [--seed N] [--waves]
python3 tools/build/build.py [--registry PATH] [--workdir PATH] compile TARGET [--verilator COMMAND] [--waves] [--timeout-seconds N]
python3 tools/build/build.py [--registry PATH] [--workdir PATH] test TARGET [--verilator COMMAND] [--seed N] [--waves] [--timeout-seconds N]
```

| Command | Contract |
| --- | --- |
| `list` | Lexical names and descriptions. |
| `plan` | Default action `test`: kind, action, 25 MHz clock fact, output, exact shell-escaped command; cocotb adds seed, cycle bound, waves. No discovery, no mutation. |
| `compile` | Builds the simulator without running. |
| `test` | Compiles, then runs the native executable or cocotb testcase. `--seed` and `--waves` are cocotb-only (native rejects them); waves default off. |

| Status | Meaning |
| --- | --- |
| `0` | Operation and required artifacts succeeded. |
| `1` | Artifact/result validation or cocotb test failure. |
| `2` | Configuration, target, dependency, path or discovery error. |
| `75` | Run recording failed ([run history](#local-run-history-storage)). |
| `124` | Wall-clock timeout; the child process group was terminated. |
| `127` | A planned command could not execute after discovery. |
| other | Child status propagated. |

Verilator discovery: `--verilator`, `VERILATOR`, then `PATH` (no machine path in
configuration); the adapter prepends the executable's directory for cocotb and
verifies cocotb resolves the same Verilator. Missing Verilator or cocotb, or the
wrong cocotb, exits 2 with guidance before any target output.

### Wall-clock bounds are recommendations

Registry `timeout_seconds`, outer `timeout` wrappers and wall budgets in
skills or DV plans are safety envelopes, not acceptance limits. A wall timeout
(124) is not a failure by itself: check whether the run progressed (compile
versus simulation split, simulated time or cycles), rerun with
`compile`/`test --timeout-seconds N` and record the measured duration (the
timeout message says so). Simulated-cycle budgets such as `max_cycles` are
functional bounds owned by DV plans: diagnose them before changing.

## Verilator registry schema

The root holds `schema_version`, `targets` and optional `project_registries`
(ordered repository-relative `.json` paths). Root `cfg/targets.json` owns shared
targets and lists each `src/<project>/cfg/targets.json`; included files use the
same schema without nesting; source and module paths stay repository-relative
even with `--registry`. Missing or invalid files, escaping paths, repeated
registries, nested includes and duplicate names fail before planning; targets
list lexically. Project registries hold project RTL, except the retained
`n2d_rv32_regfile` compatibility name, which runs the shared
`register_file_contract` oracle on `n2a_rv32_regfile` with only common RTL (the
layout test pins its target, top, source and oracle).

Schema version `2`, target names `[a-z][a-z0-9_-]*`, each with exactly:

| Field | Contract |
| --- | --- |
| `kind` | `native` or `cocotb`. |
| `description` | Non-empty. |
| `top` | HDL module identifier. |
| `sources` | Ordered non-empty existing repository-relative `.sv`/`.v`; absolute and `..` rejected. |
| `clock_hz` | Positive; system targets `25000000`. |
| `timeout_seconds` | Positive recommended bound for the whole action; `--timeout-seconds` overrides one run. |

| Optional field | Kind | Contract |
| --- | --- | --- |
| `trace_fst: true` | native | Adds `--trace-fst` to compile only (the testbench dumps); other values rejected. |
| `native_plusargs` | native | Ordered unique nonempty `+arguments` without whitespace/control characters, appended as argv elements to the simulator run only; paths relative to the repository root (the native working directory); regression entries declare needed images as inputs. |
| `defines` | native | Ordered unique macro identifiers, one `-D` each (non-empty on cocotb rejected). |
| `regression_action: "compile"` | native | Compile-only DV contract: regression discovery emits one `:compile` entry and never runs the binary (not behavioral or Quartus evidence); part of configuration identity; default `test`; cocotb rejects. |
| `test_module`, `testcase`, `default_seed`, `max_cycles` | cocotb (required) | Existing dotted module; named testcase; non-negative seed (`--seed` overrides); positive cycle budget passed as `DV_MAX_CYCLES`. |
| `runtime_inputs` | cocotb | Ordered repository-relative regular files (no absolute, `..` or symlink component; unique sources and basenames; never `results.xml`, `dump.vcd`, `runtime_inputs.json`), copied byte for byte into the test directory (the simulator cwd) by `test` only (`plan` prints pairs; `compile` stages nothing). A source below the target's own output is rejected at planning; at staging every source is revalidated, destinations and manifest confined and all bytes captured before the first write (no following a changed link, no partial staging); each copy is hash-verified and `test/runtime_inputs.json` records target, source path, basename, source and staged SHA-256 and size. Missing inputs fail with 1. Tracked-file status is the owning block's test obligation. |
| `public_depth` | cocotb | Positive; passes `--no-public-flat-rw --public-depth N` after cocotb's defaults (assertions and warnings unchanged). |
| `parameters` | cocotb | Non-empty name → integer map passed as `-GNAME=VALUE` in name order (for example the n2l 4 KiB cache geometry without a wrapper). |
| `timescale` | cocotb | Exactly `unit/precision`, each magnitude `1`, `10`, `100` and unit `s`, `ms`, `us`, `ns`, `ps`, `fs`, precision no coarser than unit; null or non-string invalid. Passed as `--timescale` (Verilator's default timescale, not `--timescale-override`); omitted passes nothing. Needed by PS/2 and Linux peripheral DV for 1 ns offsets with a 40 ns clock. |

Unknown, missing or invalid fields fail before planning; a deliberately failing
testcase is a separate target (no hidden switch). Absent optional fields keep
the previous target identity.

## Execution

| Kind | Contract |
| --- | --- |
| Native | Output `WORKDIR/verilator/T/`: `verilator --binary --timing --assert --Wall`, the top, ordered sources, defines and a fixed object directory; `test` runs the fresh binary. `n2d_system_product_synthesis` compiles the `n2d_system_product` closure with `SYNTHESIS` defined, warnings fatal. |
| Cocotb | `python3 -m pip install -r tools/build/requirements-dv.txt`; the adapter ([cocotb_driver.py](../../../tools/build/cocotb_driver.py)) requires `cocotb==2.1.0` and calls `cocotb_tools.runner.get_runner("verilator")` with the current `sources` argument (never `verilog_sources`), timing, assertions, warnings fatal; compile concurrency capped at two jobs (a cocotb regression entry cannot reserve fewer than two workers). Output `WORKDIR/cocotb/T/`: `build/`, `test/results.xml`, `test/dump.vcd` (only a successful `test --waves`, which rebuilds with tracing), `test/<basename>` runtime inputs, `test/runtime_inputs.json`, `build.log`, `test.log`. Tests receive `DV_CLOCK_HZ`, `DV_MAX_CYCLES`, `DV_SEED` and enforce their cycle budget; the builder enforces the wall timeout over the process group. Result XML is parsed explicitly (an assertion failure fails even if the simulator exits 0). |

**Confinement and fresh artifacts.** `WORKDIR` must resolve to repository
`workdir/` or below; every concrete output path is confined and checked for
existing symlink components before mutation and after execution (nested build
and test paths included). The expected executable, logs, results and requested
wave are removed first; success needs a new regular executable with the execute
bit, and test success a new result XML with ≥ 1 test and no failures or errors,
plus a new confined regular `dump.vcd` when waves were requested. A stale
artifact, output symlink or exit-zero tool without artifact cannot pass. Cocotb
child bytecode is disabled; partial diagnostics stay under `workdir/`.

## Run records

Compile and test are recorded by the mandatory SQLite recorder
([run history](#local-run-history-storage)); nothing is written under
`workdir/dashboard/runs` (JSON there is read-only evidence for the
[dashboard](../dashboard/SPEC.md)); `--no-record` is rejected before execution;
list and plan stay read-only. `runrecord.py unittest -s DIR -p MODULE` and
`runrecord.py campaign --plan PLAN.json` use the same recorder and owned process
supervisor with named steps and fresh outputs; campaigns stop at the first
non-PASS; unavailable recording prevents execution. The absolute monotonic
deadline covers identity and recording setup: expiry or cancel during setup
prevents launch; workers recheck it and keep only the remaining time.

## nand2doom companions

### Validation image

```text
python3 src/nand2doom/tools/n2d_image.py [--output workdir/software/n2d_validation] [--plan]
```

[`n2d_image.py`](../../../src/nand2doom/tools/n2d_image.py) takes
`N2D_RISCV_GCC`, `N2D_RISCV_OBJCOPY`, `N2D_RISCV_READELF`, confines output to
`workdir/`, compiles fixed-name objects and emits ELF, flat image, map and a
stable JSON manifest (ABI, layout and meaning: [software architecture](../../src/nand2doom/software/HAS.md)).
`--plan` discovers nothing and creates nothing. The output prefix in the map is
replaced by `${OUTPUT}` before hashing, so clean builds in different allowed
directories are byte-identical. Consumers: `n2d_integrated_system` (reset-only
fast preload, full VGA/PS2 coverage) and `n2d_c_runtime_system` (real UART
load), both wrapping the `n2d_system` top; native `n2d_system_product` compiles
the product boundary only (no fast-memory, preload or fault-injection
wrappers).

### Doom image

```text
python3 src/nand2doom/tools/n2d_doom.py prepare
python3 src/nand2doom/tools/n2d_doom.py build [--variant production|deterministic|all] [--engine-opt Os|O2|O3] [--[no-]engine-lto] [--output DIR] [--picolibc-prefix DIR] [--plan]
python3 tools/build/build.py test n2d_doom_system --verilator /path/to/verilator
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --frames 2 --reuse-image --check-pins
```

| Item | Contract |
| --- | --- |
| Variants | Default builds both: production in `workdir/software/n2d_doom`, verification-only deterministic-time in `workdir/software/n2d_doom_deterministic` ([software MAS](../../src/nand2doom/software/MAS.md#deterministic-time-verification-build); used by the performance harness's CRC oracle; the cocotb gate and board use production). `--output` selects one variant's directory (production unless `--variant`); `--variant all` takes no `--output`. A non-production output hard-links the production output's pinned downloads and unpacked toolchain when present (avoiding about 1.3 GB), still digest-verifying every input. Manifests record variant, defines and time source. |
| Compiler profile | Production and deterministic: engine `-O2` with engine-only LTO; render-verification: `-Os` without LTO ([engine experiments](../../src/nand2doom/software/MAS.md#engine-compiler-experiments)). `--engine-opt`/`--[no-]engine-lto` override for experiments (LTO is serial `-flto=1`, one partition); platform, startup, memory, clock, capture and identity objects keep `-Os` and disable LTO. `compiler_options` are recorded in the manifest and the pre-link capture identity inputs; no engine algorithm changes; experiments use distinct `--output`. |
| Plan | `build --plan` validates confinement and prints each variant's recipe without downloads, discovery or writes (options do not apply to `prepare`). |
| Inputs | DoomGeneric, Freedoom and Picolibc pinned by URL, version/revision and SHA-256; downloads, notices, sources, objects, ELF/map/binary, WAD and manifests stay in the variant output. Picolibc's package is unpacked with the standard library (ar, zstd via Python 3.14 `compression.zstd`, `data` filter; no `dpkg-deb`); older Python fails naming 3.14 and `--picolibc-prefix` (`test_n2d_doom.py` checks it and skips only zstd decoding without `compression.zstd`). `--picolibc-prefix` is an explicit read-only override (never `/usr`), accepted only when each consumed archive and copyright digest matches the package and a digest over all 270 headers covers includes; the copyright becomes `PICOLIBC-COPYRIGHT.txt` with its digest and the mode (`pinned_package` or `verified_override`) in the manifest. |
| Layout | Two sparse segments: firmware at zero and the 28.8 MiB WAD at `0x0200_0000`, no zero-filled gap. File and macro prefix maps replace the output and repository roots with stable virtual paths. |
| Confinement | Output below `workdir/`; an absolute escape or any existing symlink descendant (downloads, sources, toolchain, build, temporary, manifest) fails before any download or write. |
| Manifest | Schema version, endianness, map revision `n2d-platform-v1`, first-line GCC and objcopy versions, verified digests; the capture-enabled image adds the ELF-derived mailbox layout, input identity and ELF digest ([capture identity](../n2d-capture/SPEC.md#identity-and-exact-addresses)). |
| Warnings | Local adapters `-Wall -Wextra -Werror` with no exceptions; only pinned DoomGeneric sources get exceptions for partial aggregate initializers, signed/enum comparisons and conversions, intentional fallthrough, configuration-dependent unused parameters, variables and constants, constant portability checks under RV32, older format strings, and GCC's conservative dangling-pointer diagnostic in configuration code. Every other upstream warning is fatal. |

The [platform DV plan](../../src/nand2doom/platform/DV.md#native-performance-harness)
owns the `fast`/`sdram` performance harness.

### Quartus hardware build

```text
python3 src/nand2doom/tools/quartus.py --plan [--board de2_115]
python3 src/nand2doom/tools/quartus.py --board de2_115 --quartus /path/to/quartus_sh
python3 src/nand2doom/tools/quartus.py --board de2_115 --elaborate-only [--output DIR]
```

Reads `src/nand2doom/cfg/n2d_quartus.json` (`--config` overrides): device, top,
sources, headers, pins, clock, timeout, settings, SDC. `--board` selects
`de10_lite` (the top level) or a `boards` entry overriding only board facts
(project, top, device, settings, constraints, pins, per-pin standards,
reference and forwarded clock pins, reviewed warnings, timeout) and swapping
named board sources; shared sources and RAM requirements are written once.
Output `workdir/quartus/<board project>/`. Tools: `--quartus`, `QUARTUS_SH`,
then `quartus_sh` on PATH, `quartus_sta` beside it; native Linux Quartus is
supported; no install path is checked in; planning discovers and writes
nothing. `TBB_MALLOC_DISABLE_REPLACEMENT=1` is process-local (avoids an
allocator interposition failure). The [FPGA specification](../../src/nand2doom/fpga/HAS.md)
owns electrical and clock assumptions.

| Step | Contract |
| --- | --- |
| Build | Stage sources at repository-relative paths under `workdir/quartus/PROJECT/`, write QPF/QSF and input SHA-256, run `quartus_sh --flow compile PROJECT` and a separate `quartus_sta` audit (unconstrained and ignored-constraint reports, detailed setup/hold paths). Board settings cap Quartus at two workers. |
| Acceptance | Fitted RAM geometry, clock/port modes and OLD_DATA fields; generated clock phase and target; all twelve SDRAM read/write setup/hold path reports across three corners, recording each path's worst margin; missing or malformed reports fail. RAM requirements name generated bank arrays or a scalar array (the bulk staging scalar: single-port synchronous 4096x8, four M9Ks, with the same OLD_DATA/Single Clock checks); no unaccounted fitted memory. Tool failures, missing artifacts, failed timing and unreviewed warnings fail the gate. |
| `--elaborate-only` | Stages into `workdir/quartus/<board project>-elaborate/` (or `--output` under `workdir/`) and runs only `quartus_map PROJECT --analysis_and_elaboration`; passes only with a successful map summary, no error and every warning on the reviewed list (connectivity rows included); prints Quartus errors on failure; no fit, timing or image claim. Without Quartus it prints `SKIPPED` and exits 77 (the full build still fails). |
| Bounds | Each invocation bounded by the board's positive integer `timeout_seconds` (DE10-Lite default 1800 s, DE2-115 5400 s; compile plus audit can take twice); a deadline, not a prediction. Tools run in their own process group killed as a whole on timeout; a sidecar records PID and group; a per-project exclusive lock protects a live database (after an interrupted launcher verify the recorded processes exited before removing `workdir/quartus/<project>.lock`). |

Databases and SOF/POF are generated output; no programming or vendor
simulation.

### Timing analysis

```text
python3 src/nand2doom/tools/n2d_timing.py --plan
python3 src/nand2doom/tools/n2d_timing.py [--board de2_115] [--mhz 25 50] [--paths 20] [--sta-only]
python3 src/nand2doom/tools/n2d_timing.py --board de2_115 --mhz 25 --sta-only --build-dir workdir/quartus/n2d_de2_115
```

Analysis only (no gate, no programming). Per requested clock (default 25 and 50
MHz) it stages the same manifest inputs under
`workdir/timing/PROJECT_<MHz>mhz/`, compiles, and runs a `quartus_sta` script
recording per corner Fmax per clock, worst setup/hold/recovery/removal slack and
TNS per domain, and worst setup paths (one per endpoint). A non-25 MHz clock adds
a scratch override after `derive_pll_clocks` in the staged SDC copy, redefining
the PLL system clock period from the derived clock's own PLL input pin
(`get_clock_info -master_clock_pin`, unescaped), so the fitter optimizes against
it; the shipped SDC and QSF never change. Outputs `timing.json` and a `timing.md`
table whose path rows are classified by hierarchy and mapped to the owning
roadmap item (hierarchy pipes escaped `\|`). `--sta-only` reanalyzes an existing
project; with `--build-dir` and one `--mhz`, another compiled project under
`workdir/` (such as the hardware build), writing tables there. Every run records
the analyzed clock period and fails without tables if it differs from `--mhz`
(a 25 MHz database is never a what-if). The WSL build host takes no heavy lock;
runs there may be parallel.

## Regression

### Levels and areas

Each runnable configuration has one owning area (tetris, mario, doom, linux,
fabric, common, infra) and one measured level of five disjoint levels: level0,
level1, level2, levellong, levelfail. `all-tests` selects all five without
rerunning compilation as separate coverage when the test includes it. Physical
operations are separately authorized gates, never regression actions.

| Rule | Contract |
| --- | --- |
| Budgets | Whole-area level0/1/2 target 30/600/1800 s including preparation and compilation, with ≤ 4 concurrent entries, 8 CPU workers and 1 heavy synthesis job; overruns are performance warnings, not failures; per-entry timeouts still apply; levellong has no ceiling and shows an estimated total. |
| Debt | Both debt buckets need an issue and owner; levelfail takes precedence for combined failure and performance debt (keeping the optimization issue and over-budget flag); expected-negative tests with passing oracles are not debt. |
| Classification | Only from qualified clean-build measurements; unknown entries stay unclassified (inventory debt, not implicitly levellong); measured entries may be published incrementally; selected levels run; all-tests over incomplete classification returns nonzero; new failures never change classification automatically; review may remove redundant tests with a concise rationale but never hide failures. |
| Prerequisites | Missing ones give SKIPPED and a nonzero incomplete aggregate while independent entries continue. |

### Inventory

`python3 -B tools/build/inventory.py` emits a deterministic JSON snapshot
without importing tests or launching tools, reusing the validated composed
registries. A registry test is one candidate with prepare/compile/test stages;
Python tool-test modules are static candidates with suggested commands (needing
discovery and dependency qualification); static discovery includes direct
unittest TestCase/IsolatedAsyncioTestCase classes under project and common DV
trees (imported aliases included), never importing them; cocotb-only DV stays
with registry targets. Candidate IDs keep the dashboard's `registry:NAME:test`
and `python:PATH`; product source ownership selects the area (common-only
closures are common even under a product name; multiple product areas need
explicit resolution; framework fixtures are infra; fabric stays empty).
`configuration_sha256` hashes target configuration minus name and prose to spot
duplicates (not a source closure; seeds, runtime inputs and parameters differ).
Discovery never deletes, publishes a level or turns history into evidence
(`complete: false`, null levels, `pending`).
[Inventory tests](../../../tools/build/tests/test_inventory.py) cover
ownership, identity and no premature classification.

`cfg/regression_actions.json` adds reviewed standalone non-physical commands
with `check:` identities, ownership, argv, stages, source and finite timeouts
(physical actions rejected; loaded by the bounded dashboard reader; qualifying
nothing):

| Check family | Contract |
| --- | --- |
| RTL style | Five per-area checks (no aggregate or empty Fabric check), distinct from the checker's unit tests. |
| Diagram freshness | One per product (Tetris, Mario, Doom, Linux); missing or stale publications fail (never repaired, regenerated or published). |
| Software builds | The Mario smoke assembler (no CPU test or Mario development authorization) and the Doom validation image (ELF, binary, map, manifest; never executed), whose `tools` mapping declares the CLI's environment variables and default executables, checked before launch with resolved binary hashes kept (missing tools SKIPPED; relative overrides and PATH entries resolve from the repository; no replacement toolchains or support-file qualification). |

Standalone commands may declare repository-relative `inputs` (missing gives a
recorded SKIPPED before launch) and output-relative `artifacts`; an argv token
exactly `{output}` becomes a fresh artifact directory (no shell); success also
needs every declared artifact as a nonempty regular file without symlinks
(sizes and SHA-256 recorded); input hashes join the execution identity;
artifact presence, not semantic correctness. Single-stage entries record that
stage separately from orchestration wall time with the same PASS / SKIPPED /
TIMEOUT / CANCELLED semantics; registry entries keep their inner stages.

### Regression commands

```text
python3 tools/build/regress.py list [--area A] [--level L] [--entry ID]
python3 tools/build/regress.py plan|run --area A --level L | all-tests [--entry ID]... [--jobs N]
python3 tools/build/regress.py calibrate --entry ID [--entry ID]... [--jobs N]
python3 tools/build/regress.py run --entry registry:n2l_loader_smoke:test --jobs 1
```

`list` filters are intersections and execute nothing; without a level, pending
candidates stay visible. `plan` and `run` need explicit `--area`/`--level`
(`all-tests` = five levels); nothing defaults to an expensive campaign. `--entry`
(repeatable) selects exactly those non-physical entries; with `--level` or
`--area` each must lie inside (unknown, physical or outside entries exit 2,
never falling back to the whole campaign). `--jobs N` (or `N2A_REGRESS_JOBS`)
lowers concurrent adapters to 1..4 for `plan`, `run` and `calibrate`, printed and
recorded as `adapters`/`jobs` and bound into group digests (lowered runs never
match four-adapter timing). `calibrate` runs selected pending candidates,
printing selection and cost estimate first, without publishing a level or
claiming clean-profile qualification. Configuration is `cfg/regression.json`;
aliases are accepted only while both targets' full configurations match (the
common-only Doom register-file target aliases the common target; neither is
deleted).

### Policy

The [regression policy](../../../tools/build/regression.py) validates exclusive
identities, area/level membership, finite timeouts and worker requests.

| Rule | Contract |
| --- | --- |
| Measurement reference | Names the exact entry, nonempty run ID and profile, finite elapsed seconds and completed oracle result: PASS for normal and long levels, FAIL for levelfail (skipped, interrupted, timed-out or recording-failed samples never classify; expected-negative success is PASS). `recipe_sha256` binds execution fields (canonical JSON, SHA-256, recipe schema 1): command, timeout, workers, dependencies, inputs/artifacts, tool selection, expected-fatal; discovered entries also bind their configuration fingerprint (seeds, clock, sources, testcase). A changed recipe returns the entry to pending; level, evidence and debt bookkeeping are excluded. Not a dependency closure or proof the run happened; publishing needs evidence review. |
| Selection | No implicit nesting: a dependency outside the selection skips its dependent explicitly; explicitly selected dependencies get no new level; duplicates, cycles and unknown references fail; empty selections claim nothing; all-five-level selections refuse unresolved unclassified entries. Physical entries have no level and cannot be selected or be dependencies. |
| Scheduler | ≤ 4 concurrent adapters (fewer if lowered), 8 declared CPU workers, 1 heavy slot. Adapters enforce the entry deadline, verify prerequisites and oracles, record history and finish owned-process cleanup before returning (no thread timeout abandons a subprocess). Independent jobs continue after failures; failed prerequisites skip dependents; recording failures stop admissions while admitted adapters finish; tokens are held until terminal return; reported owned-process leftovers override PASS, stop admissions and cancel other adapters through their cleanup. |
| Timing | Group elapsed spans first dispatch to last return including resource waits; budget comparisons are soft and separate from correctness; mixed-area campaigns are not per-area calibration; long-level estimates show summed samples, unknown count and the serial timeout bound (not parallel wall time). |
| Group identity | Each summary records sorted members and a SHA-256 over their recipes, area/level assignments and scheduler limits (order and debt prose excluded); a match identifies the measured selection, not full coverage or current closure. |
| Campaign record | `run` records a mandatory `regression-campaign` row before admitting any adapter (groups, members, digest); its time includes orchestration and setup; PASS means every entry passed, else INCOMPLETE with per-entry causes; recording failure keeps the recovery receipt and exits 75 without rerunning. Calibration keeps per-entry records without whole-level timing. |
| Evidence check | `python3 -m tools.build.measurement_evidence --entry ID --receipt PATH --summary PATH [--database PATH]` cross-checks a retained run (terminal SQLite row, receipt, identity digest, recipe, clean pre/post identity, campaign outcome and cleanup, preparation-inclusive elapsed) without executing or writing, and outputs a **pending** candidate with evidence hashes; unknown cache/profile stays unknown; missing or expired details, changed recipes, inconsistent or incomplete records are rejected. Worker result, return code, elapsed, ownership count and monitor status must be explicit; outer PASS needs a successful worker, except expected-negative entries (raw failure plus the matched-fatal witness); a failed post-process artifact check may keep FAIL with a successful worker only with a recorded detail. |
| Qualification annotations | History schema 2 stores separate reviewed annotations (source/input/tool/resource/clean-build audit, evidence digest, comparison profile, preparation-inclusive duration) for completed PASS/FAIL runs, validating linkage and shape only; original metadata is never overwritten; identical annotations are idempotent, conflicting ones fail; schema-1 readers work, write-open migrates atomically; after 90 days qualified durations roll into `qualified_daily` apart from `daily` (never summed together); no public import action. |

[Fake-adapter tests](../../../tools/build/tests/test_regression.py) exercise
policy without launching tools. Production membership and the remaining
non-registry adapters are incomplete.

### Execution and bounded calibration

Each entry gets a fresh `workdir/regression/` directory; inherited
`CCACHE_DISABLE` and `SCCACHE_DISABLE` are forced to `1` and recorded (fresh
directories alone do not stop shared compiler caches; entry-owned caches still
need audit). The Linux worker is a child subreaper recording descendants by
PID/start time and signalling through pidfds (no reused-PID targeting); cleanup
includes detached descendants, escalates TERM to KILL within bounded grace and
reports survivors; adopted zombies are reaped during execution and cleanup (the
original child only through its `Popen`); missing worker evidence is unverified
cleanup, never permission to schedule; cancellation asks workers to clean up;
monitor exceptions take the same path (Linux `/proc` and pidfds required).
Missing tools are SKIPPED; unittest entries need a positive test count and no
skips. Outer entries record orchestration time; registry builders record their
own stages separately (distinct scopes, not extra executions). Worker limits
are advisory; adapters' real compiler concurrency must be verified before
publishing a resource profile.

**Expected-fatal entries** declare the exact RTL basename, hierarchy and
message (or a nonempty duplicate-free `any_of` of exact alternatives when nested
components reject the same input; exactly one fatal must occur; the held-RAM
invalid-depth entry binds both alternatives to the common memory negative-oracle
contract). Acceptance: a unique recorded inner builder run for the fresh output,
terminal FAIL with the same return code, compile PASS then test FAIL, fault-free
supervision without cancel, nonzero non-timeout non-recording status, no owned
leftovers, exactly one matching `%Fatal` (line numbers are not identity); extra
or malformed fatals, fallback messages, wrong hierarchy or compile failures
fail. Intel-stub rejections use the common memory `negative_oracles.json`
identities and their named fatal blocks (fixture fallback messages never count;
warnings and unrelated errors reject; the only allowed companion is one
`Verilog $stop` at the matched fatal's basename and line). The raw failure stays
in history; only the oracle records expected-negative PASS; nothing is inferred
from names or quarantined.

**Artifact-dependent entries** may override `argv`, `inputs`, `artifacts`,
`tools` and `stage` (all in recipe identity); tool defaults or overrides pass
into the child environment as preflight checked.

| Entry | Recipe |
| --- | --- |
| Diagram browser | `RTL_DIAGRAM_BROWSER` (default `google-chrome`); reserves all eight worker tokens. |
| Linux VGA-helper modules | `src/nand2linux/tools/vga_helper_regression.py` compiles a fresh pinned Clang/LLD RV32 helper before the offline tests; separate compile and test stages; each subprocess 30 s, entry 65 s; wrong pins, diagnostics, skips or missing artifacts fail; the executable is inspected and fake-transferred only. |
| Live and workbench relay | `src/nand2linux/tools/host_relay_regression.py` generates wire headers and compiles sanitized HOST_TEST executables with pinned Clang (prepare/compile/test stages; compile 30 s, oracle 120 s, entry 155 s; diagnostics fail; existing or symlinked outputs rejected); host processes with fake descriptors and PTYs; all eight tokens (guardian, file worker, reaper, children). |
| Concurrency suites | Run-history, scheduler and process-worker ownership tests, and the dashboard, worktree and catalog UI modules (five concurrent collectors), reserve all eight tokens; other dashboard modules less. |
| Doom RV32IM core | The C sub-build declares GCC and objcopy, keeping resolved paths/hashes and both commands' output and status; 20 s each; diagnostics fail. |
| Mario CPU | `src/nand2mario/tools/cpu_regression.py` assembles the smoke into a fresh directory (complete 32768-byte image, hash kept) before `n2m_cpu`; software 30 s, builder 120 s, entry 155 s. |
| Mario system, background, MBC1 | `src/nand2mario/tools/system_regression.py` (`--program system_background`, `--program system_mbc1`) with the same rules through `N2M_SYSTEM_IMAGE`; MBC1 adds an `expand` stage (`src/nand2mario/tools/mbc1_image.py`, 30 s) growing the image to exactly 1,048,576 bytes (64 banks). Simulation only, not gameplay. |
| Linux compiled ABI | `src/nand2linux/tools/abi_regression.py` runs the checkpoint compiler fresh and validates ELF, binary, symbols and the ISA-derived signature with the image oracle (helper 50 s plus 5 s symbol inspection; simulation 120 s; entry 180 s; tools GCC, objcopy, nm); only the checked binary and hash reach simulation. `--kind atomic` assembles the residual atomic vectors as RV32IMA at `0x80000000` with a code-only layout, checking ELF, symbols and every word (15 s per tool), feeding `n2l_atomic_encoding_vectors`. |
| Linux workbench host C | Compiles the service/file/fd tests with strict flags (`N2L_HOST_CC`, default `/usr/bin/cc`), runs behavior and Python reference checks, compares the 256 KiB fixture with hashlib; 60 s campaign inside 75 s; no wire/child codecs, RV32 or transfers. |
| RTL diagram profiles | One elaboration/render entry per profile with fresh JSON and HTML (documentation generation, possibly partial); the frontend deadline plus 90 s; an inventory test enforces one-to-one with the diagram configuration. |
| Linux vendor inputs | Verifies every archive and bundle against the manifest without staging, downloading or compiling; all members and both configurations are inputs (an inventory test checks drift); missing inputs SKIPPED. |
| Linux loader ROM | `src/nand2linux/tools/loader_regression.py` rebuilds the loader fresh (five serial commands, 15 s each); binary hash and instruction oracle, ROM hash, packing round trip and entry/BSS/stack symbols agree before simulation; the generated registry adds only the two fresh runtime inputs; the adapter waits 5 s beyond the builder deadline for cleanup; entry adds 85 s. `registry:n2l_loader_smoke:test` declares this recipe ([current-ROM migration](../../src/nand2linux/platform/DV.md#cached-loader-input-migration)): before the builder the binary must pass its oracle and the ROM be 8448 bytes with its admitted SHA-256 packing that binary; a raw `build.py test n2l_loader_smoke` prepares nothing (use the entry or the adapter with fresh `--output` and `--workdir`). |

**Execution identity.** Before dispatch, metadata captures the committed tree
and revision, clean/dirty state, the exact command and resource limits, Python
and launcher package versions, platform, and hashes of the launcher Python,
effective executable, Verilator, make and the C++ driver; schema 2 records
configured and effective argv (output substitution included) without
mislabelling an alternate interpreter; a digest binds the snapshot (support
files, images, SDKs, caches and real compiler limits still need audit; dirty
snapshots never claim committed bytes). The snapshot is repeated after the tool
ends and both digests, clean flags and equality are kept in campaign evidence
and the receipt (a failed observation records instability); receipts keep
preparation-inclusive elapsed apart from the SQLite interval; a changed
identity keeps correctness but cannot qualify a profile; a change reverted
mid-run is not detected.

**n2l qualified performance reuse.** The
[performance HAS](../../src/nand2linux/perf/HAS.md#qualified-evidence-reuse)
owns its run/build receipt checks (an n2l admission rule, not a generic cache or
level qualification); new combined recipes need fresh admission. The
[platform DV plan](../../src/nand2linux/platform/DV.md#physically-timed-board-clock-capture-boundary)
owns the SDRAM phase keeper; the TQ forwarding keeper keeps the 80-cycle-fill
and eight-tick response witnesses; six build/test invocations become two with
the same scenarios; full shell boot stays outside routine level0/1; this does
not qualify the #392 120/600/900 s WSL goals.

## Local run-history storage

The [run-history store](../../../tools/build/run_history.py) is machine-local
SQLite at `../sql-db/nand2anything-runs.sqlite3` relative to the main checkout
(git common-directory resolution shares it across worktrees; nonstandard layouts
need an explicit absolute path; symlink components refused); `N2A_RUN_DB`
selects an absolute path for tests or machine configuration. The database and
WAL are never committed or removed with a worktree; raw logs stay in the
worktree's `workdir/`.

```sh
python3 tools/build/run_history.py show registry:common_sync_ram:test
python3 tools/build/run_history.py recover workdir/run-history/RUN_ID.json
python3 tools/build/run_history.py prune
```

| Rule | Contract |
| --- | --- |
| Writing | Schema and application identities prevent adopting a foreign database; foreign keys, WAL, full sync, 5 s busy waits, transactions. Errors propagate: nothing launches whose initial record failed. Before launch a RUNNING row and an fsynced fallback receipt under `workdir/run-history/`; after, the terminal receipt is persisted before SQLite. Recording failure exits 75 with the real result and recovery instruction, no further action or retry. Configuration rejected before a valid plan is not a run. |
| Content | Entry, exact revision, profile, clean/cached/unknown, UTC start/finish, monotonic elapsed, result and return code, caller metadata; ordered named steps with their own timings and results (a run cannot finish with an active step). Builder compile/test record whole-action time including preparation plus compile and test stages (native compile measures compiler completion; missing executable still fails the run); the cocotb driver records compile and test/oracle in the same run; missing, empty, failed, errored or skipped XML never passes (nested suites must agree with descendant counts, no failure/error/skip counters). No component is derived by subtraction. Working-tree hashes and HEAD are distinct. Until a full comparison profile exists these records have unknown profile/cache and cannot qualify or pool. |
| Recovery | Verifies receipt identity against the original run and rejects nonterminal or conflicting evidence; never invents a lost database (restore first). Stage receipts are applied first (run, ordinal, name, start time); a failed step record stops the next stage, and recovering it records the real outcome (no second execution). Orchestration recording failure is INCOMPLETE (75). After the parent kills a timed-out or cancelled child, an active stage closes with that status and unknown duration/return code. Replay is idempotent for matching result, duration and code; conflicts rejected; nothing is launched or repeated. |
| Reading | Completed history omits running jobs; 90-day median/range groups require identical revision, profile, cache and result (unknown are singletons; never pooling failures or warm with clean passes); numeric seconds keep precision (HH:MM:SS for display). Read-only connections never create a database. |
| Retention | `prune` folds terminal records older than 90 days into daily count/sum/min/max groups with the same keys and deletes details in one transaction; boundary records stay; active or receipt-less interrupted records are kept; idempotent; aggregates claim no exact median. Campaign detail older than 90 days folds into daily totals by approved preview identity and result (not per-entry measurements); active or interrupted campaigns and recovery audits are kept. |

[Isolated tests](../../../tools/build/tests/test_run_history.py) cover
lifecycle, concurrent writers, retention, conflict recovery and comparability
without touching real history.

## Dashboard campaign supervisor

The dashboard uses `tools.build.campaign_client.CampaignClient`: construction,
listing, detail/log reads and previews are passive; `submit` is the Start
boundary, rederiving the approved declarative preview and refusing changed
definitions (no caller command is executed). Supported entries: registered
Verilator actions, discovered Python unittest modules and reviewed nonphysical
standalone checks.

| Item | Contract |
| --- | --- |
| Preview | Explicit selection includes and labels its transitive dependencies (no new levels); area/level requests use the exclusive classification policy (incomplete all-tests refused; dependency jobs from other levels are not promoted: dependents skip). Records stable IDs, declarative argv, fresh output template, dependencies, timeout, CPU/heavy tokens, missing tools/inputs, input/tool hashes, unknown duration. Runner Python: PATH `python3` or `N2A_RUN_PYTHON`/API override, its resolved path and identity approved, cocotb checked in it; dashboard venvs are never substituted. |
| Working tree | Runs in the **LIVE WORKING TREE**; preview records HEAD and dirty state; history records actual argv, input/tool identities and pre/post observations; no copy, checkout, reset, stash or protection from concurrent edits. Artifacts and durable job logs in `workdir/campaigns/<campaign>/<job>/`. |
| Storage | Additive schema-2 tables `campaigns`, `campaign_jobs`, `campaign_resolutions`, `campaign_daily`, created only on write-open. Transactional admission; a request UUID makes Start idempotent. |
| Dispatch | A host-local file lock beside the database admits one detached dispatcher across clients and worktrees, running one campaign at a time with its approved interpreter and directory, inside the scheduler limits (4 adapters, 8 workers, 1 heavy). Pending campaigns survive client closure; queued previews are revalidated and drift pauses them for a refreshed approval (selected identities cannot be swapped). External unfinished recorded runs and observed external builder/Verilator/Quartus processes pause admission (nothing prevents later external starts; controls affect only verified own descendants). Finite deadlines; stdin `/dev/null`; failed dependencies SKIPPED with reasons; pending entries stay unclassified. |
| Control | `stop_after` stops admissions; `cancel` asks owned workers for bounded cleanup (unstarted jobs CANCELLED, distinct from SKIPPED; completed outcomes unchanged; owned survivors keep a persistent resource hold). Recording failure refuses launch or stops admission, keeping receipts. Retry Failed previews FAIL/TIMEOUT entries plus dependencies; INTERRUPTED/UNKNOWN is never retried automatically. |
| Live detail | Joins run-history stages by output identity (uninstrumented stages unavailable; elapsed never fabricates progress). Log reads validate the job, reject symlinks and return ≤ 64 KiB plus a byte offset and bounded sanitizer state (callers start at offset 0 with empty state and pass both back; the dashboard resets on reselection and drops stale responses); terminal control strings, OSC and DCS split across reads included, are stripped with constant carried state; UTF-8 may span reads; missing logs explicit; logs are files, not blobs. |

### Manual supervisor recovery

A dead dispatcher projects INTERRUPTED/UNKNOWN with retained logs (never "stopped
children"); a later dispatcher records the interruption and holds the shared
pool without adopting or replaying; closing the dashboard alone is a reconnect.
Physical campaigns declare canonical device/UART resources apart from automated
`host:cpu`; an unresolved physical operation holds its resources (not unrelated
CPU work); missing or malformed resource identity conflicts globally; admission
also checks unfinished runs and native ownership (an advisory record's absence
is not proof). Recovery inspects the supervisor PID/start tick/boot identity,
each job's `ownership.json`, descendants, resource users and receipts; survivors
are stopped by an independently verified authorized operation (the API kills
nothing); receipts are recovered with the history command; unrecorded
descendants and conflicting tools are checked independently.

| API | Contract |
| --- | --- |
| `campaign_client.manual_resolve(root, campaign_id, audit)` | Automated campaigns: exactly four nonempty narratives `reviewer`, `process_inspection`, `resource_inspection`, `receipt_inspection`; refused with a live supervisor or any live identity in retained ownership (a live executor also blocks after dispatcher death; its later receipts cannot clear the hold). Stores the audit separately; never edits run/step facts, converts UNKNOWN or resumes work (reopen a preview and Start). No unconditional unlock. |
| `resolve_external_run(root, run_id, audit)` | Unfinished recorder rows from outside the supervisor: the same four narratives in `external_run_resolutions`, bound to the row's SHA-256; admission ignores only that unchanged row; conflicting audits rejected; per-operation, not a blanket unlock. |
| `CampaignClient.physical_recovery_preview(campaign_id)` / `physical_recover(preview, audit)` | Physical campaigns: inspects retained closure and native process identity (not the device); the preview binds the original reservation and claim token, current guard bytes, CLOSED receipt and native PID/creation-time exit proof; removes only that closed reservation's guard after audit, history and fresh verification; outcomes stay UNKNOWN; queued work does not start; a failure after the SQL release restores the UNKNOWN hold without reclaiming over a later owner. Generic POSIX audits cannot resolve physical campaigns. |

## Registered SRAM programming adapter

`physical_actions` (finite catalog, passive preview), `physical_admission`
(launch approval, native ownership before queueing), `physical_executor`
(ordered actions, stages, outcomes) and `physical_service` connect to the shared
`fpga_program` adapter used by both the dashboard and project clients (no second
programmer or ownership namespace). Launch policy:
[dashboard physical actions](../dashboard/SPEC.md#physical-actions).

| Item | Contract |
| --- | --- |
| Binding | Local JSON with exactly `programmer` and `uart` (a canonical Windows COM identity). The programmer specification pins `programmer`, `jtagconfig`, `native_python` (absolute path and SHA-256), `wsl_distro`, `uart_port`, exact `cable`, ordered `chain` (`idcode`, `name`), one-based `device_position`, project `device`, `sof` path and hash, `timeout_seconds` and `discovery_timeout_seconds` (finite, positive, ≤ 3600; never authorizing termination of an unsafe operation). `.sof` SRAM only; no flash, power cycling, Linux reload or file transfer. |
| Admission | Preview hashes inputs without devices. Admission stores a campaign/token-bound reservation and runs one native Windows guardian holding an exclusive UART handle through identity checking and programming; shared cooperative records (console-owner namespace) supplement native exclusivity; the JTAG bench assumption is explicit in approval; later jobs cannot reuse an approval, reservation or result. A conflicting recorded resource rejects without native acquisition, committing rejection, reason and history in one transaction. A CreateFile sharing/access refusal is definite only with a token-bound NO_HANDLE_ACQUIRED receipt, verified native exit and mandatory recording before this attempt's STARTING guard is removed (access denied names no owner; other errors stay UNKNOWN); external ownership is never touched. |
| Termination | Results are recorded before UART close, then matching CLOSED/native-exit evidence before removing the shared guard. Cancel before execution calls `abort_reserved` on the untouched reservation without identify/program permits (changed inputs authorize nothing else). Missing identity, stage evidence, recording failure or uncertain exit keep the guard and UNKNOWN hold. Release-only manual recovery needs the original reservation identity, matching CLOSED evidence and independently checked native exit; it sends no permits and kills no guardian; a live guardian or missing proof stays blocked. |
| Tests | `tools/build/tests/test_physical_*.py` (contract, admission, executor, integration) with fake devices; not physical safety evidence. |

## Files

| Path | Role |
| --- | --- |
| [`tools/build/build.py`](../../../tools/build/build.py) | Public standard-library entry point. |
| [`tools/build/cocotb_driver.py`](../../../tools/build/cocotb_driver.py) | Pinned cocotb runner adapter (not a public CLI). |
| [`tools/build/requirements-dv.txt`](../../../tools/build/requirements-dv.txt) | DV dependency pin. |
| [`tools/build/rom_image.py`](../../../tools/build/rom_image.py) | Shared `n2a_rom` image rule: `$readmemh` completeness, Verilog-hex to `.mif` with round-trip proof, staging record ([shared memory contracts](../../src/common/memory/SHARED_CONTRACTS.md#synchronous-rom-with-initial-contents)). |
| [`tools/build/run_history.py`](../../../tools/build/run_history.py), `regression.py`, `inventory.py`, `regress.py`, `campaign_client.py`, `measurement_evidence.py`, `physical_*.py`, [`process_worker.py`](../../../tools/build/process_worker.py) | History, policy, inventory, runner, supervisor, evidence check, physical adapter, owned-process worker. |
| [`cfg/targets.json`](../../../cfg/targets.json), `cfg/regression.json`, `cfg/regression_actions.json` | Target registry, regression configuration, standalone checks. |
| [`src/nand2doom/tools/n2d_image.py`](../../../src/nand2doom/tools/n2d_image.py), [`n2d_doom.py`](../../../src/nand2doom/tools/n2d_doom.py) | nand2doom image builders. |
| [`tools/build/fixtures/build_fixture.sv`](../../../tools/build/fixtures/build_fixture.sv), [`cocotb/cocotb_fixture.sv`](../../../tools/build/fixtures/cocotb/cocotb_fixture.sv), [`cocotb/test_cocotb_fixture.py`](../../../tools/build/fixtures/cocotb/test_cocotb_fixture.py) | Non-product native and public-port cocotb fixtures (passing and deliberately failing). |

## Tests

```text
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest discover -s tools/build/tests -v
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest src/common/dv/memory/test_memory_backends.py
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest discover -s src/nand2doom/tools/tests -v
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest discover -s src/nand2linux/tools/tests -v
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest discover -s src/nand2mario/tools/tests -v
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest discover -s src/nand2tetris/tools/tests -v
python3 tools/build/build.py list
python3 tools/build/build.py plan cocotb_fixture --action test
python3 tools/build/build.py test cocotb_fixture --verilator /path/to/verilator
python3 tools/build/build.py test cocotb_fixture_fail --seed 17 --verilator /path/to/verilator
```

| Test | Coverage |
| --- | --- |
| [`test_build.py`](../../../tools/build/tests/test_build.py) | Registry composition, duplicate and invalid project registries, source/module resolution and real compile plans for every target (the layout check loads the composed registry once, exercises each planner and renderer, each Python module once), category ownership, documentation links and policy symlinks, schema validation, deterministic plans, seed and wave selection, dependency and tool guidance, nested-symlink rejection (bytecode-cache and waveform probes), child status, missing or stale artifacts. Target membership belongs to project contracts; shared fixtures do not inherit runnable tests (the physical integration and native refusal suites collect only their own scenarios). |
| [`test_runtime_inputs.py`](../../../tools/build/tests/test_runtime_inputs.py) | Default targets unchanged, native rejection, missing/escaping/symlinked/duplicate/colliding/reserved inputs, read-only plan, exact staged bytes and hashes, aliased-source refusal, late source change without partial staging, nested output symlinks. |
| [`test_rom_image.py`](../../../tools/build/tests/test_rom_image.py) | ROM image rule. |
| `test_inventory.py`, `test_regression.py`, `test_run_history.py` | Above. |
| Fixtures | The native and public-port cocotb fixtures compile and run through the public entry with all output under `workdir/`, once cold and once warm; `cocotb_fixture_fail` returns nonzero with seed, cycle, expected and observed context. Evidence records Python, cocotb and Verilator versions, seed, command, result and elapsed time. |
