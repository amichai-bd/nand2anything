# Build Tool Specification

## Ownership and files

This page owns the build CLI, target schema, planning, generated-output
contract, and failure behavior. The [DV BKM](../../bkm/bkm_dv.md) owns test
methodology; the [DevOps BKM](../../bkm/bkm_devops.md) owns repository-wide
tool policy.

| Path | Role |
| --- | --- |
| [`tools/build/build.py`](../../../tools/build/build.py) | Public standard-library entry point. |
| [`tools/build/cocotb_driver.py`](../../../tools/build/cocotb_driver.py) | Thin pinned cocotb runner adapter; not a second public CLI. |
| [`src/nand2doom/tools/n2d_image.py`](../../../src/nand2doom/tools/n2d_image.py) | Bounded nand2doom RV32IM/ILP32 image builder. |
| [`src/nand2doom/tools/n2d_doom.py`](../../../src/nand2doom/tools/n2d_doom.py) | Pinned licensed-input Doom fetch and RV32IM image builder. |
| [`tools/build/requirements-dv.txt`](../../../tools/build/requirements-dv.txt) | Python DV dependency pin. |
| [`tools/build/rom_image.py`](../../../tools/build/rom_image.py) | Exact ROM image rule shared by the common `n2a_rom` backends: `$readmemh` word-image completeness check, Verilog-hex to Intel `.mif` conversion with round-trip proof, staging record; contract owned by the [shared memory contracts](../../src/common/memory/SHARED_CONTRACTS.md#synchronous-rom-with-initial-contents). |
| [`cfg/targets.json`](../../../cfg/targets.json) | Versioned declarative target registry. |
| [`tools/build/tests/test_build.py`](../../../tools/build/tests/test_build.py) | Builder unit tests. |
| [`tools/build/tests/test_runtime_inputs.py`](../../../tools/build/tests/test_runtime_inputs.py) | Runtime-input staging unit tests. |
| [`tools/build/tests/test_rom_image.py`](../../../tools/build/tests/test_rom_image.py) | ROM image rule unit tests. |
| [`tools/build/fixtures/build_fixture.sv`](../../../tools/build/fixtures/build_fixture.sv) | Non-product native fixture. |
| [`tools/build/fixtures/cocotb/cocotb_fixture.sv`](../../../tools/build/fixtures/cocotb/cocotb_fixture.sv) | Non-product public-port cocotb RTL fixture. |
| [`tools/build/fixtures/cocotb/test_cocotb_fixture.py`](../../../tools/build/fixtures/cocotb/test_cocotb_fixture.py) | Passing and deliberately failing cocotb tests. |

## Command-line contract

### Regression inventory

`python3 -B tools/build/inventory.py` emits a deterministic JSON discovery
snapshot without importing tests or launching tools. The inventory reuses the
builder's validated composed registries. A registry test is one candidate with
prepare/compile/test stages, not two independent compile and test entries.
Python tool-test modules are static candidates with suggested unittest commands;
these need discovery/dependency qualification before execution. Standalone
checks, compile-only contracts, software builds and Quartus flows require an
explicit audit before the inventory can claim completeness.

`cfg/regression_actions.json` adds reviewed standalone non-physical commands
with explicit `check:` identities, ownership, argv, stages, source and finite
timeouts. Initially this includes five per-area RTL style checks; no aggregate
all-project duplicate or empty Fabric check is scheduled. These checks are
distinct from unit tests of the checker. Physical actions are rejected from
this file. Configuration is loaded through the same bounded dashboard reader
as other inventory inputs, and does not itself qualify a level or duration.

Published-diagram freshness has one standalone check per existing product
(Tetris, Mario, Doom, Linux), with no duplicate all-project entry. Missing or
stale published artifacts fail the owning check; these are the objects being
verified, not prerequisites whose absence should be hidden as a skip. The
runner never repairs, regenerates or publishes diagrams during these checks.

Standalone commands may declare repository-relative `inputs` and output-relative
`artifacts`. Missing inputs produce a recorded SKIPPED result before launching.
An argv token exactly equal to `{output}` is replaced with that entry's fresh
artifact directory; no shell substitution is used. A successful command must
also produce every declared nonempty regular artifact without symlink paths;
the result records sizes and SHA-256 hashes. Input hashes are retained in the
execution identity. These checks establish artifact presence, not arbitrary
semantic correctness: each owning build tool retains its own validation.
The original Mario smoke assembler is the first software-build entry; it does
not execute a CPU test or authorize resumed Mario product development.

The Doom validation-image build similarly produces an inspected RV32IM ELF,
binary, map and manifest without executing on a simulator or board. Its
`tools` mapping declares the owning CLI's environment variables and default
executables; effective overrides are checked before launch and their resolved
binary hashes are retained. Missing tools are SKIPPED, not compiler failures.
Relative executable overrides and relative PATH components resolve from the
repository execution directory, not the caller's working directory.
These tool declarations do not authorize replacement toolchains or establish
full support-file closure qualification.

Single-stage entries record that named stage separately from orchestration wall
time, including preflight and output validation, with the same PASS/SKIPPED/
TIMEOUT/CANCELLED result semantics. Registry entries retain their existing inner
compile/test stages; no duplicate outer compiler-stage duration is invented.

Candidate IDs preserve the dashboard's `registry:NAME:test` and
`python:PATH` identities. Product source ownership selects the area; common-only
closures belong to common even when a compatibility target has a product name.
Multiple product areas in one target require explicit resolution. Framework
fixtures belong to infra. Fabric remains empty until real entries exist.

`configuration_sha256` hashes target configuration without its descriptive name
and prose. It detects review candidates such as two names for one configuration;
it is NOT a source-closure hash or measurement qualification. Changed seeds,
runtime inputs and parameters remain different configurations. Discovery never
deletes an entry, publishes a level or turns historical observations into fresh
evidence. `complete: false`, null levels and qualification `pending` make this
boundary explicit. [Inventory tests](../../../tools/build/tests/test_inventory.py)
cover ownership, identity and absence of premature classification.

Run commands from any directory; repository-relative paths resolve against the
checkout containing `build.py`.

```text
python3 tools/build/build.py [--registry PATH] [--workdir PATH] list
python3 tools/build/build.py [--registry PATH] [--workdir PATH] plan TARGET [--action compile|test] [--verilator COMMAND] [--seed N] [--waves]
python3 tools/build/build.py [--registry PATH] [--workdir PATH] compile TARGET [--verilator COMMAND] [--waves]
python3 tools/build/build.py [--registry PATH] [--workdir PATH] test TARGET [--verilator COMMAND] [--seed N] [--waves]
```

`list` emits lexical target names and descriptions. `plan` defaults to `test`
and prints the target kind, action, 25 MHz clock fact, output, and exact
shell-escaped command. A cocotb plan also prints its selected seed, cycle bound,
and waves state. List and plan neither discover tools nor mutate files.

`compile` creates the target simulator without running a test. `test` compiles
and then runs the configured native executable or cocotb testcase. `--seed`
and `--waves` apply only to cocotb; native targets reject them. Waves default
off.

The nand2doom compiled-C milestone adds one deliberately narrow companion
command rather than broadening the RTL target schema:

```text
python3 src/nand2doom/tools/n2d_image.py [--output workdir/software/n2d_validation] [--plan]
```

It accepts tool overrides `N2D_RISCV_GCC`, `N2D_RISCV_OBJCOPY`, and
`N2D_RISCV_READELF`, confines output below `workdir/`, compiles fixed-name
objects, and emits ELF, flat image, map, and a stable JSON manifest. Planning
does not discover tools or create output. The exact ABI, memory layout, and
manifest meaning are owned by the
[nand2doom software architecture](../../src/nand2doom/software/HAS.md).
Before hashing, the builder replaces its selected output-directory prefix in
the linker map with the literal `${OUTPUT}` token. This preserves the map's
sections, symbols, object identities, and integrity hash while making clean
builds in different allowed output directories byte-identical.

The registry exposes two composed nand2doom consumers of that manifest:
`n2d_integrated_system` performs reset-only fast preload and complete VGA/PS2
coverage, while `n2d_c_runtime_system` performs the separate real UART image
load. Both wrap the same `n2d_system` product top and generated image; target
separation keeps the default feedback loop bounded without weakening serial
coverage. Native target `n2d_system_product` compiles only the product boundary
and excludes fast-memory, preload, and fault-injection wrappers.

The separately selectable actual-Doom flow is:

```text
python3 src/nand2doom/tools/n2d_doom.py prepare
python3 src/nand2doom/tools/n2d_doom.py build [--variant production|deterministic|all]
python3 tools/build/build.py test n2d_doom_system --verilator /path/to/verilator
```

`build` produces both firmware variants by default, each in its own
directory: production in `workdir/software/n2d_doom` and the verification-only
deterministic-time variant in `workdir/software/n2d_doom_deterministic`.
`--output` selects the directory of one variant, production unless
`--variant` names another; `--variant all` cannot take an `--output`. A
non-production output first hard-links the production output's pinned
downloads and unpacked toolchain when they exist, instead of fetching and
extracting about 1.3 GB again; every input is still digest-verified. Each manifest
records its variant name, compiler defines and time source. The deterministic
variant's behavior is owned by the
[software HAS](../../src/nand2doom/software/HAS.md#deterministic-time-verification-build);
the performance harness uses it for its CRC oracle. The cocotb Doom gate and
board loading use the production image.

Each variant has a default engine compiler profile: production and
deterministic build the upstream engine `-O2` with engine-only LTO;
render-verification builds it `-Os` without LTO
([software HAS](../../src/nand2doom/software/HAS.md#engine-compiler-experiments)).
`build --engine-opt Os|O2|O3` and `--engine-lto`/`--no-engine-lto` override
the variant's profile for an experiment; LTO is serial `-flto=1`
compilation/linking with one LTO partition. Platform, startup, memory, clock,
capture and generated capture identity objects retain `-Os` and explicitly
disable LTO whenever the engine uses it.
The selected `compiler_options` are recorded both in the image manifest and
its pre-link capture identity inputs, alongside pinned dependency digests and
actual compiler identities. Prefix maps, warnings and capture symbol/layout
checks remain required. This option changes no engine algorithms.

`build --plan [--variant ...] [--engine-opt ...] [--[no-]engine-lto]` validates
output confinement and prints each variant's resolved recipe without downloads,
compiler discovery or writes. Compiler experiments use distinct explicit
`--output` directories during measurement. Options do not apply to `prepare`.

Doom performance is measured with the native harness, which takes a backend of `fast` or `sdram`:

```text
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --frames 2 --reuse-image --check-pins
```

The [platform DV plan](../../src/nand2doom/platform/DV.md#native-performance-harness) owns its backends, outputs and checks.

It pins DoomGeneric, Freedoom, and Picolibc by URL, version/revision, and full
SHA-256. Downloads, notices, extracted source, compiler objects, ELF/map/binary,
WAD, and manifests stay below each variant's output directory. `build` obtains the
pinned Picolibc package there and unpacks its data tarball with the Python
standard library (ar container, zstd via Python 3.14 `compression.zstd`,
`data` extraction filter), so no host packaging tool such as `dpkg-deb` is
required. On an older Python a zstd data member fails with an error naming
Python 3.14 and `--picolibc-prefix`; `test_n2d_doom.py` checks that error and
the ar/tar/filter handling on every Python, and skips only its zstd-decode
case, with that reason, when `compression.zstd` is absent.
`--picolibc-prefix` is an explicit development
override, never an implicit `/usr` fallback. Two sparse manifest segments keep
firmware at zero and map the 28.8 MiB WAD at `0x0200_0000` without a zero-filled
gap. Compiler file and macro prefix maps replace both the disposable output
root and repository root with stable virtual paths, so upstream `__FILE__`
diagnostics cannot make otherwise identical firmware depend on its worktree.
The Doom output must resolve below repository `workdir/`; an absolute escape or
any existing symbolic-link descendant, including downloads, extracted source,
toolchain, build, temporary, or manifest paths, fails before a download or
write. An explicit
Picolibc prefix remains read-only and is accepted only when each consumed
library archive and retained copyright digest matches the pinned package. A
deterministic digest over relative names and contents of all 270 installed
headers covers direct and transitive includes. Those verified digests are
recorded in the image manifest; override mode never claims an unverified or
missing license notice. The verified copyright is copied to the output as
`PICOLIBC-COPYRIGHT.txt`, and its path and digest plus the selected source mode
(`pinned_package` or `verified_override`) are explicit in the manifest.
The manifest also records schema version, endianness, memory-map revision
`n2d-platform-v1`, and the actual first-line GCC and objcopy version identities.
The capture-enabled image also records the exact ELF-derived mailbox layout,
input build identity and final ELF digest. The
[capture identity contract](../n2d-capture/SPEC.md#identity-and-exact-addresses)
owns their validation and non-circular hash relationship; ordinary N2D1 image
loading retains its existing segment format.

Local platform adapters compile with `-Wall -Wextra -Werror` and no warning
exceptions. Only the pinned, disposable upstream DoomGeneric sources receive
exceptions for its older cross-configuration idioms: partial aggregate
initializers; signed/enum comparisons and conversions; intentional switch
fallthrough; configuration-dependent unused parameters, variables, and
constants; portability checks that become constant under RV32; older format
strings; and GCC's conservative dangling-pointer diagnostic in upstream
configuration code. Every other upstream warning remains fatal.

## Quartus hardware build

```text
python3 src/nand2doom/tools/quartus.py --plan [--board de2_115]
python3 src/nand2doom/tools/quartus.py --board de2_115 --quartus /path/to/quartus_sh
python3 src/nand2doom/tools/quartus.py --board de2_115 --elaborate-only [--output DIR]
```

The separate standard-library companion reads `src/nand2doom/cfg/n2d_quartus.json`
(`--config` overrides it). The manifest owns device, top, sources, headers,
pins, clock, timeout, settings, and SDC paths. `--board` selects `de10_lite`
(default: the manifest's top level) or an entry of its `boards` object, which
overrides only board facts (project, top, device, settings, constraints, pins,
per-pin I/O standards, reference and forwarded clock pins, reviewed warnings,
compile/audit timeout)
and swaps named board sources. The shared source list and RAM requirements
are written once. The output is `workdir/quartus/<board project>/`. Tool precedence is `--quartus`,
`QUARTUS_SH`, then `quartus_sh` on PATH; `quartus_sta` is taken from the same
directory. The supported host is native Linux Quartus.
No local installation path is checked in. Planning validates inputs without
discovering tools or writing files.

The build stages sources preserving repository-relative paths under
`workdir/quartus/PROJECT/`, emits QPF/QSF and input SHA-256 hashes, then runs
`quartus_sh --flow compile PROJECT` and a separate `quartus_sta` audit.
The audit writes unconstrained/ignored-constraint reports and detailed
setup/hold paths. Acceptance validates actual fitted RAM geometry, clock/port
modes and relevant OLD_DATA fields, generated clock phase and physical target,
and all twelve SDRAM read/write setup/hold path reports across three corners.
Evidence records each external path and its worst direction/check margin;
missing or malformed reports fail. The owning FPGA MAS defines these contracts.
RAM requirements identify generated bank arrays or a named scalar array;
the bulk staging scalar is explicitly single-port, synchronous 4096x8/four
M9Ks, with the same required OLD_DATA/Single Clock checks. No unaccounted
fitted memory is accepted. The board settings cap Quartus workers at two.
Quartus databases and SOF/POF remain generated output.
`--elaborate-only` stages the same project into `workdir/quartus/<board
project>-elaborate/` (or `--output`, which must stay below `workdir/`) and
runs only `quartus_map PROJECT --analysis_and_elaboration` from the
`quartus_sh` directory. It passes only when the map summary reports success,
the log has no error, and every warning matches the board's reviewed list
(connectivity rows included); a failure prints the Quartus error lines. It
makes no fit, timing or image claim. Without Quartus it prints `SKIPPED` and
exits 77 instead of passing; the full build still fails then.
The process-local `TBB_MALLOC_DISABLE_REPLACEMENT=1` setting avoids a Quartus
allocator interposition failure; it does not change synthesis.
Each hardware invocation is bounded separately by the selected board's
`timeout_seconds`, a strictly positive integer in seconds. The DE10-Lite
default remains 1800 s; the DE2-115 overrides it with 5400 s for each compile
and timing-audit invocation. Planning prints the selected bound. The allowance
is a deadline, not a predicted runtime or a timing-closure claim. A compile
plus audit can therefore take up to twice the selected bound. Tool processes
run in their own process group, which a timeout kills as a whole, and a
sidecar records the launched PID and group. A per-project exclusive
lock prevents a concurrent invocation from replacing a live database. After
an interrupted launcher, verify its recorded PID and child processes have
exited before removing a stale `workdir/quartus/<project>.lock`.

The exact electrical and clock assumptions are owned by the
[nand2doom FPGA specification](../../src/nand2doom/fpga/HAS.md).

### Timing analysis

```text
python3 src/nand2doom/tools/n2d_timing.py --plan
python3 src/nand2doom/tools/n2d_timing.py [--board de2_115] [--mhz 25 50] [--paths 20] [--sta-only]
python3 src/nand2doom/tools/n2d_timing.py --board de2_115 --mhz 25 --sta-only --build-dir workdir/quartus/n2d_de2_115
```

`n2d_timing.py` is analysis only; it neither gates nor programs. `--board`
resolves the same manifest board as `quartus.py`. For each
requested system clock (default 25 and 50 MHz) it stages the same manifest
inputs as the hardware build under `workdir/timing/PROJECT_<MHz>mhz/`, runs
`quartus_sh --flow compile`, then a `quartus_sta` script that records, per
corner, Fmax per clock, worst setup/hold/recovery/removal slack and TNS per clock domain, and the
worst setup paths with one path per endpoint. A clock other than 25 MHz adds a
scratch override after `derive_pll_clocks` in the staged SDC copy, redefining
the PLL system clock period from the derived clock's own PLL input pin
(`get_clock_info -master_clock_pin`, unescaped); the fitter then optimizes
against that period.
The shipped SDC and QSF are never modified. Results are `timing.json` and a
`timing.md` table whose path rows are classified by source/destination
hierarchy and mapped to the owning roadmap work item. `--sta-only` reruns the
analysis on an existing compiled project; with `--build-dir` and one `--mhz`
it analyzes another compiled project below `workdir/`, such as the
`quartus.py` hardware build, and writes its tables there. Every run records
the period of the system clock actually analyzed and fails, writing no
tables, when it differs from the requested `--mhz`; a 25 MHz database is
never labeled as a what-if. Table cells escape hierarchy pipes (`\|`) so
GitHub-flavored Markdown keeps one cell per column. The WSL build host has no
Quartus or heavy lock, so timing runs there take none and may run in parallel;
board-host coordination is unchanged.

## Verilator registry schema

The JSON root contains `schema_version` and `targets`, plus optional
`project_registries`: an ordered list of repository-relative `.json` paths.
Root `cfg/targets.json` owns shared targets and lists each project's
`src/<project>/cfg/targets.json`. Each included file uses the same schema but
cannot include other registries. All source and module paths remain relative
to the repository root, even when a project registry is used directly with
`--registry`. Missing/invalid files, escaping paths, repeated registry paths,
nested includes, and duplicate target names across registries fail before
planning or mutation. The composed result lists targets in lexical order.

Project registries normally include project-owned RTL. The retained
`n2d_rv32_regfile` compatibility test name is an explicit exception: it runs
the shared `register_file_contract` oracle on `n2a_rv32_regfile` directly,
with only the common RTL source. It does not require a rename-only RTL wrapper.
The layout test pins this exact target, top, source and oracle; other project
targets still require project-owned RTL.

Schema version `2` has a non-empty target object keyed by
`[a-z][a-z0-9_-]*`. Every target has
exactly these base fields:

| Field | Contract |
| --- | --- |
| `kind` | `native` or `cocotb`. |
| `description` | Non-empty user-facing string. |
| `top` | HDL module identifier. |
| `sources` | Ordered, non-empty list of existing repository-relative `.sv` or `.v` files; absolute paths and `..` are rejected. |
| `clock_hz` | Positive integer; system targets use `25000000`. |
| `timeout_seconds` | Positive recommended wall-clock bound for the complete compile or test action; `compile`/`test --timeout-seconds N` overrides it for one run (see [wall-clock bounds](#wall-clock-bounds-are-recommendations)). |

A native target may declare `trace_fst: true`. It adds `--trace-fst` to the Verilator compile command only, so the testbench can dump FST waveforms; dumping itself stays under the testbench's control. Any other value, or the field on a cocotb target, is rejected, and leaving it out preserves the previous target identity.

A native target may declare `native_plusargs`, an ordered list of unique,
nonempty `+arguments` without whitespace/control characters. They are appended
as individual argv elements only to the simulator test command, never to the
compiler or a shell. Paths in these arguments are relative to the repository
root, the native test working directory; regression entries declare required
image files as inputs for preflight and identity capture. Absent means no
arguments and preserves the previous target identity. Cocotb targets reject
this native-only field.

A native target may additionally declare `defines`, an ordered list of unique
SystemVerilog macro identifiers. Each becomes one explicit Verilator `-D`
argument. Cocotb targets reject this field when non-empty so simulation
configuration stays owned by their public test contract.

A `cocotb` target adds exactly:

| Field | Contract |
| --- | --- |
| `test_module` | Existing dotted Python module containing the cocotb test. |
| `testcase` | Named cocotb testcase selected for this target. |
| `default_seed` | Non-negative deterministic seed, overridden by `test --seed`. |
| `max_cycles` | Positive test cycle budget passed as `DV_MAX_CYCLES`. |

A cocotb target may additionally declare `runtime_inputs`, an ordered list
of repository-relative regular files (no absolute path, `..` or
symbolic-link component; unique sources; unique basenames; never the
reserved basenames `results.xml`, `dump.vcd` or `runtime_inputs.json`).
The `test` action copies each file byte-for-byte into the target's test
directory under its basename before the simulator starts, so RTL that names
a fixed image by bare file name (for example an `n2a_rom` fixture) finds it
in the simulator's working directory. `plan` prints each staging pair
without copying; `compile` stages nothing. Native targets reject the field.
A source that resolves below the target's own output directory is rejected
when the plan is made, so no input can alias a generated artifact or its own
staged copy. At the staging boundary every source is revalidated, every
destination and the manifest are confined, and all bytes are captured before
the first write, so a source or link changed after planning is neither
followed nor left partially staged. Each staged copy is verified against its
source hash and `test/runtime_inputs.json` records the target, each source
path, basename, source and staged SHA-256, and byte count. Nothing is
generated or substituted for a missing input; the action fails with status
`1`. Whether a declared input is a tracked file is a source-test obligation
of the owning block (the common memory tests use `git ls-files`), not a
builder runtime dependency.

Unknown, missing, or invalid fields fail before planning or mutation. Keeping a
deliberately failing testcase as a separate target makes failure-path evidence
repeatable without adding a hidden test switch.

## Native execution

For target `T`, native output is `WORKDIR/verilator/T/`. The builder invokes
Verilator with `--binary --timing --assert --Wall`, the declared top and source
order, any declared macro definitions, and a fixed object directory. `test`
executes the fresh binary. Existing native behavior remains the smallest
dependency-free tool smoke path. `n2d_system_product_synthesis` compiles the
same complete product source closure as `n2d_system_product` with `SYNTHESIS`
defined and warnings fatal.

## Cocotb execution

Install the exact DV dependency into a user-selected environment:

```text
python3 -m pip install -r tools/build/requirements-dv.txt
```

The adapter requires `cocotb==2.1.0` and invokes
`cocotb_tools.runner.get_runner("verilator")`. Its build call uses the current
`sources` argument, never deprecated `verilog_sources`, and enables timing,
assertions, and warnings-fatal behavior. It does not implement a custom C++
bridge.

For target `T`, cocotb output is `WORKDIR/cocotb/T/`:

```text
build/          simulator and compilation objects
test/results.xml
test/dump.vcd    only for a successful `test --waves`
test/<basename>  each declared runtime input, staged byte-for-byte
test/runtime_inputs.json  staging record, only when inputs are declared
build.log
test.log
```

With `--waves`, the runner rebuilds with trace support and places `dump.vcd`
under the test output directory. Tests receive `DV_CLOCK_HZ`, `DV_MAX_CYCLES`,
and `DV_SEED`; a test must enforce its own cycle budget while the builder
enforces the target's wall timeout over the complete child process group. The
runner result XML is parsed explicitly, so an assertion failure returns
nonzero even when the simulator process itself exits zero.

## Confinement and fresh artifacts

`WORKDIR` must resolve to the repository `workdir/` or a descendant. Before any
mutation and again after execution, every concrete output path is resolved and
confined against that canonical root. Existing symbolic-link components are
rejected, including nested build and test paths.

Before execution the exact expected simulator executable is removed, as are
logs, results, and a requested wave that the action will produce. Success
requires a new regular executable with an execute bit; test success
additionally requires a new result XML with at least one test and no failures
or errors. A wave-requested test requires a new regular, confined `dump.vcd`.
Thus a stale artifact, output symlink, or an exit-zero tool that creates no
artifact cannot pass. Python bytecode generation is disabled for the cocotb
child so no unplanned cache tree exists. Partial diagnostic output remains
confined below `workdir/`.

## Run records

Compile/test actions use the mandatory external SQLite recorder described below.
Automatic build execution never writes a second record under
`workdir/dashboard/runs`. The `--no-record` flag is rejected before execution;
plan/list remain read-only. JSON observations under that directory remain
readable evidence, not a second authoritative automatic history store. The
`runrecord.py unittest` and `campaign` compatibility commands use the same mandatory SQLite recorder and owned
process supervisor, with named test steps and fresh output directories. Campaigns
stop at the first non-PASS; unavailable recording prevents tool execution.
The absolute monotonic deadline includes identity and recording setup. Expiry
or cancellation during setup prevents worker launch; workers recheck the same
deadline before launching a tool and retain only its remaining execution time.

## Discovery and failures

Verilator discovery precedence is `--verilator`, `VERILATOR`, then `PATH`.
An explicit local override is supported without checking a private machine path
into repository configuration. The adapter prepends the selected executable's
directory for cocotb and verifies that cocotb resolves the same Verilator.

Missing Verilator or cocotb, or the wrong cocotb version, returns status `2`
with installation or override guidance before target output is created.
Generated commands remain below the selected workdir; cocotb child bytecode is
disabled.

| Status | Meaning |
| --- | --- |
| `0` | Operation and required artifacts succeeded. |
| `1` | Artifact/result validation or cocotb test failure. |
| `2` | Configuration, target, dependency, path, or tool-discovery error. |
| `124` | Configured wall-clock timeout expired; the child process group was terminated. |
| `127` | A planned command could not execute after discovery. |
| other nonzero | Child-process status propagated. |

### Wall-clock bounds are recommendations

Registry `timeout_seconds`, outer `timeout` wrappers and wall-time budgets in
skills or DV plans are recommended safety envelopes for unattended runs, not
acceptance limits. Host load, cold compilation and Quartus jobs can push an
otherwise healthy run past them. A wall timeout (status `124`) is not a test
failure by itself and must not stop progress: check whether the run was
advancing (compile versus simulation split, simulated time or cycles
reached), then rerun with `compile`/`test --timeout-seconds N` and record the
measured duration. The timeout message states this. Simulated-cycle budgets
such as `max_cycles` are different: they are functional bounds owned by each
DV plan, so diagnose an exhausted cycle budget before changing it.

## Verification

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

Project helpers and target-specific unit checks live in their project tools
trees. The all-target layout check loads the composed registry once, exercises
each real planner and renderer, and checks each distinct Python module once.
Dedicated native/cocotb CLI tests cover dispatch. Required target membership
belongs to project contracts rather than a copied global inventory. Shared
test fixtures do not inherit runnable tests; the physical integration and
native refusal suites each collect only their own scenarios. The shared suite
covers registry composition, duplicate/invalid project registries, source/module
resolution and real compile plans for every target, category ownership,
local documentation links and policy symlinks, schema validation, deterministic plans, seed/wave
selection, dependency and tool guidance, nested-symlink rejection (including
bytecode-cache and waveform probes), child status, missing/stale artifact
rejection, and runtime-input staging (default targets unchanged, native
rejection, missing/escaping/symlinked/duplicate/colliding/reserved inputs,
read-only plan, exact staged bytes and hashes, aliased-source refusal,
late source change refusal without partial staging, nested output symlink
rejection). Integration evidence records the
exact Python, cocotb, and Verilator versions, seed, command, result, and elapsed
time. Run the passing target once from a cold output directory and once warm;
the deliberately failing target must return nonzero with mismatch context.

## Local run-history storage

The internal [run-history store](../../../tools/build/run_history.py) uses a
machine-local SQLite database at `../sql-db/nand2anything-runs.sqlite3`, relative
to the main checkout, not the issue worktree. Git common-directory resolution
gives all worktrees the same store; nonstandard layouts require an explicit
absolute path. Paths with symlink components are refused. The database and its
WAL files are not source artifacts and are never committed or removed with a
worktree. Disposable raw logs remain under that worktree's `workdir/`.

Schema and application identities prevent silently adopting an unrelated or
unsupported database. Writers use foreign keys, WAL, full synchronization,
five-second busy waits and transactions. Recording errors propagate: a caller
must not launch an operation whose initial run/step record could not be saved.
The builder's public compile/test actions automatically record whole-action
timing, including preparation, and named compile/test stages. Native compile
steps measure compiler command completion; missing executable validation still
fails the enclosing run. The cocotb driver records compilation and test/oracle
evaluation separately in the same database/run identity. A missing, empty,
failed, errored or skipped XML suite/case cannot pass. List/plan/help remain
read-only. Other tool adapters are not integrated; no unmeasured
component duration is inferred by subtracting measured stages from total time.

`N2A_RUN_DB` selects an explicit absolute database path for isolated tests or
machine configuration; normal execution uses the sibling default above. Before
launch the builder commits a RUNNING row and fsynced fallback receipt under
`workdir/run-history/`. After execution it persists the real terminal receipt
before updating SQLite. Recording failure returns 75 with the actual result
and recovery instruction; no subsequent tool action or automatic retry occurs.
Configuration rejection before a valid target/plan is not a launched run.
Until a full source/tool/resource comparison profile is established, these
records use unknown profile/cache and cannot qualify levels or be pooled.

```sh
python3 tools/build/run_history.py show registry:common_sync_ram:test
python3 tools/build/run_history.py recover workdir/run-history/RUN_ID.json
python3 tools/build/run_history.py prune
```

Recovery verifies receipt identity against its original recorded run and rejects
nonterminal or conflicting evidence. It does not replace a lost database with
invented context; restore the database first if the original run is absent.
Per-stage terminal receipts are applied first, after matching their run, ordinal,
name and start time. If step recording fails after tool completion, the next
stage is not started. Recovering that step records the actual outcome, not a
second execution. An orchestration recording failure is INCOMPLETE (exit 75),
not a fabricated failing tool result; a completed stage retains its real result.
After the parent terminates a timed-out or cancelled child, any still-active
stage is closed with that terminal status and unknown stage duration/return code,
not an invented child completion timestamp. Nested XML suites must each agree
with their descendant testcase count and have no failure/error/skip counters.
Working-tree hashes and the committed revision are distinct:
the recorded HEAD alone does not establish that executed files matched a clean
commit. Builder/driver/history and direct input hashes are retained locally;
complete qualification still requires the full dependency/tool/resource profile.

Runs record entry, exact revision, execution profile, clean/cached/unknown state,
UTC start/finish, measured monotonic elapsed seconds, actual result and return
code, plus caller-provided metadata. Named steps have an ordered sequence and
their own timings/results. A run cannot finish while a step is active. Terminal
receipt replay is idempotent for matching result/duration/returncode and rejects
conflicts. Repairing recording must recover a retained receipt first; this API
never launches or repeats the underlying action. Recording failure is not an
alternative tool result. Step errors and unavailable logs cannot be represented
as successful tool evidence.

The completed-history read API omits running jobs. Its 90-day median/range groups
require identical revision, profile, cache and result; unknown cache/profile
records remain singleton groups. It never pools failures or warm builds with
clean passing qualification. Stored numeric seconds retain precision;
presentation uses the dashboard's HH:MM:SS formatter.

Explicit retention folds terminal records older than 90 days into daily
count/sum/min/max groups with the same comparison keys, and deletes their run
and step details in one transaction. Exact-boundary records remain in the
90-day view; active/interrupted-without-receipt records are not guessed terminal
or deleted. Daily aggregates do not claim an exact long-term median. Repeated
retention is idempotent. Read-only connections never create a missing database.
[Isolated tests](../../../tools/build/tests/test_run_history.py) cover lifecycle,
concurrent writers, retention, conflict recovery and comparability without
touching the machine's actual history.

## Regression selection and scheduling policy

### Dashboard campaign supervisor

The dashboard consumes `tools.build.campaign_client.CampaignClient`. Constructing
a client, listing campaigns, reading detail/logs and previewing selection are
passive. `submit` is the explicit Start boundary. It rederives the approved
declarative preview and refuses changed definitions; a caller-supplied command
is never executed. Supported entries are the inventory's registered Verilator
actions, discovered Python unittest modules and reviewed nonphysical standalone
checks. Other dashboard recipes remain unavailable.

Explicit entry selection includes and labels its transitive dependency closure.
Area/level requests use the existing exclusive classification policy, including
refusal of incomplete all-tests classification. They do not promote dependency
jobs from other levels; unsatisfied dependencies remain visible and dependent
jobs are skipped as incomplete coverage. Explicitly selected dependency jobs
do not acquire a new level. Preview records exact stable IDs, declarative argv, fresh output template,
dependencies, timeout, CPU/heavy tokens, missing tools/inputs, input/tool hashes,
and unknown comparable duration. The runner Python defaults to repository PATH
`python3`, with an explicit `N2A_RUN_PYTHON` or API override. Its resolved path
and executable identity are approved; cocotb availability is checked in that
interpreter. Dashboard virtual environments are not silently substituted.

All work runs in the selected **LIVE WORKING TREE**. The preview records HEAD
and dirty state without demanding a clean commit. Execution history records
the actual argv, input/tool identities and pre/post observation. These are not
a coherent snapshot of mutable sources. No source copy, checkout, reset, stash
or protection against arbitrary concurrent edits is supplied. Fresh artifacts
and separate durable job logs live under `workdir/campaigns/<campaign>/<job>/`.

The existing machine-local run-history SQLite database additionally owns
`campaigns`, `campaign_jobs`, `campaign_resolutions` and `campaign_daily`.
This is an additive schema-2 extension, created only on write-open; existing
completed history and qualification tables retain their identities and data.
Queue admission is transactional and a caller request UUID makes repeated Start
idempotent. A host-local file lock beside this database admits one detached
dispatcher across clients/worktrees. The dispatcher launches one campaign at
a time using that campaign's approved interpreter and working directory.
The reused regression scheduler grants at most four active adapters, eight CPU
workers and one heavy slot. Pending campaigns survive client closure. A queued
preview is revalidated before dispatch; definition/prerequisite drift pauses it
until an explicit refreshed preview is approved. Original selected identities
cannot be replaced during approval.

External unfinished recorded runs and observed external builder/Verilator/
Quartus processes pause admission for inspection. This observation does not
prevent an unrelated external process from starting afterward; the runner does
not claim ownership of other tools. Its process controls only affect its own
identity-verified descendants. All commands have finite entry deadlines and
stdin is `/dev/null`. Failed dependencies are SKIPPED with reasons; independent
jobs continue. Pending-measurement entries remain unclassified after execution.
Exact negative-test oracles and soft budget reporting remain the regression
adapter's responsibility.

`stop_after` stops new admissions while active jobs finish. `cancel` asks active
owned workers to perform bounded termination/cleanup. Unstarted cancelled jobs
are CANCELLED, distinct from dependency SKIPPED. Completed outcomes remain
unchanged. Owned survivors retain a persistent shared-resource hold, including
after the campaign returns. Recording failure refuses launch or stops further
admission and preserves available outcome receipts; it never authorizes replay.
Retry Failed creates a new preview of FAIL/TIMEOUT entries plus dependencies.
INTERRUPTED/UNKNOWN is not eligible for automatic retry.

Live detail joins actual run-history stages by campaign output identity. An
uninstrumented stage is unavailable; elapsed time never fabricates progress.
Log reads validate the selected job, reject symlink paths and return at most
64 KiB plus a byte offset and bounded sanitizer state. Sequential callers start
at offset zero with empty state, then return both the offset and state from the
previous response. The dashboard resets both when selecting another job and
discards responses from an obsolete selection. Terminal control strings,
including OSC and DCS split across reads, are stripped with constant carried
state and work proportional to the read size; UTF-8 characters may span reads.
Missing logs are explicit. Durable raw logs remain disposable files, not
database blobs.
`run_history.py prune` removes terminal campaign/job detail older than 90 days,
retaining daily count/sum/min/max by approved preview identity and result.
Active/interrupted campaigns and recovery audits are retained for inspection.
Daily campaign totals are not additional per-entry measurements.

#### Manual supervisor recovery

Physical campaigns declare their canonical device/UART resources separately
from automated campaigns' `host:cpu` resource. An unresolved physical operation
holds those resources until audited recovery; it must not by itself prevent
unrelated CPU-only work. Missing or malformed physical resource identity is
globally conflicting, not evidence that a device is free. Resource-specific
admission also checks unfinished recorded runs and native ownership; absence
of an advisory record alone never proves exclusive device access. These rules
apply to the physical controls, not to regression classification.

A dead dispatcher produces an INTERRUPTED/UNKNOWN projection with retained
logs, never a statement that children stopped. A later dispatcher records the
interruption and holds the shared CPU/resource pool; it neither adopts nor
replays that campaign. Closing the dashboard while a live dispatcher remains
is ordinary reconnect and requires no recovery.

Recovery requires inspection of the supervisor PID/start tick/boot identity,
each job's durable `ownership.json`, process descendants, resource users and
available run/step/outcome receipts. Stop surviving owned processes through an
independently verified, authorized operation; this recovery API does not kill
anything. Repair recording and recover valid terminal receipts with the existing
history recovery command where appropriate. Because an observer killed between
process-table samples cannot prove a complete descendant list, independently
check for unrecorded descendants and conflicting tools before resolving a hold.

For automated campaigns, `campaign_client.manual_resolve(root, campaign_id, audit)` accepts exactly four
nonempty evidence narratives: `reviewer`, `process_inspection`,
`resource_inspection`, and `receipt_inspection`. It refuses a live supervisor
or any still-live identity in retained worker ownership evidence. The explicit
inspection audit is stored separately; original run/step facts are not edited,
UNKNOWN is not converted to PASS, and resolution does not launch/resume queued
work. Reopen a queued preview and explicitly Start after inspection. There is
no unconditional unlock control. Automated campaigns consume the shared CPU
pool; their uncertain ownership conflicts with automated campaigns. Physical
campaigns instead retain their explicit device/UART resources and cannot be
resolved by the generic POSIX process audit.

#### Registered SRAM programming adapter

`physical_actions` owns the finite catalog and passive preview;
`physical_admission` records launch approval and acquires native ownership before
queueing; `physical_executor` records ordered actions, stages and outcomes.
`physical_service` connects these to the shared `fpga_program` adapter. Both the
dashboard and project clients reuse this adapter rather than creating a second
programmer or ownership namespace. Dashboard launch policy is specified in
[Physical Actions](../dashboard/SPEC.md#physical-actions).

The local JSON binding has exactly `programmer` and `uart`. `uart` is a canonical
Windows COM identity. The programmer specification requires pinned
`programmer`, `jtagconfig`, `native_python` objects (absolute path and SHA-256),
`wsl_distro`, `uart_port`, exact `cable`, ordered `chain` entries (`idcode`,
`name`), one-based `device_position`, project `device`, pinned `sof` path/hash,
`timeout_seconds` and `discovery_timeout_seconds`. Both deadlines are finite,
positive and at most 3600 seconds; they do not authorize terminating an unsafe
operation. Only `.sof` SRAM programming is supported. Flash, power cycling,
Linux reload and file transfer are not implied.

Preview hashes local inputs without accessing devices. Admission stores a
campaign/token-bound reservation and runs one native Windows guardian that
holds an exclusive UART handle continuously through identity checking and
programming. Shared cooperative records use the existing console-owner
namespace; they supplement, not replace, native exclusivity. The declared JTAG
bench assumption is explicit in launch approval. Later jobs cannot reuse an
old approval, reservation or result to issue another programming command.

A conflicting recorded resource rejects launch without native acquisition;
the rejection, resource/campaign reason and terminal history commit in one
database transaction. A native CreateFile sharing/access refusal is a definite
rejection only with a token-bound NO_HANDLE_ACQUIRED receipt, verified native
exit and mandatory recording before removal of this attempt's STARTING guard.
Access denied does not identify another owner. Other native errors or missing
proof remain UNKNOWN. Existing external ownership is never removed or changed.

Normal terminal handling records results before permitting UART close, then
records matching CLOSED/native-exit evidence before removing the shared guard.
Cancellation before execution invokes `abort_reserved` on an untouched exact
reservation without identify/program permits; changing programming inputs does
not authorize any tool action or prevent this close-only path. Missing identity,
stage evidence, recording failure or uncertain exit retains the guard and
UNKNOWN resource hold. Native release-only manual recovery requires original
reservation identity, matching CLOSED evidence and independently checked native
exit; it never sends programming/finish permits or kills a guardian. An alive
guardian or missing closure proof remains blocked for explicit manual handling.

`CampaignClient.physical_recovery_preview(campaign_id)` explicitly inspects
retained closure and native OS process identity, not the device. Confirmation
uses `physical_recover(preview, audit)` with the four named manual audit fields
above. Its preview binds the original reservation and claim token, current
guard bytes, CLOSED receipt and native PID/creation-time exit proof. It removes
only that already-closed reservation guard after mandatory audit/history and
fresh verification. Original UNKNOWN/tool outcomes remain unchanged; recovery
does not start queued work. A failure after the SQL release restores the old
campaign's UNKNOWN hold without recreating claims over a later owner.

Unfinished recorder rows created outside this supervisor also block
admission. After independently inspecting the exact operation's processes,
resources and retained receipts, `resolve_external_run(root, run_id, audit)`
records the same four audit narratives in `external_run_resolutions`, bound to
the original row's complete SHA-256. It neither edits the original result nor
launches work. Admission ignores only an unchanged row covered by that audit;
conflicting audits are rejected. This is per-operation manual recovery, not a
blanket stale-row unlock. A live campaign executor identity also prevents manual
campaign resolution even when its dispatcher died. Dispatcher death fences new
job admissions; active workers may finish their owned cleanup and write receipts,
but those receipts cannot clear the campaign's UNKNOWN/manual resource hold.

Static Python discovery includes direct unittest TestCase/IsolatedAsyncioTestCase
classes under project/common DV trees, including imported aliases. Cocotb-only
DV modules remain represented by registered simulator targets, not duplicate
Python invocations. Discovery does not import test modules or certify execution.

The internal [regression policy](../../../tools/build/regression.py) validates
exclusive identities, area/level membership, finite entry timeouts and explicit
worker requests. Classified entries require a clean-measurement reference;
the reference names the exact entry, a nonempty string run ID and profile,
finite elapsed seconds, and the completed oracle result. Normal and long levels
require PASS; levelfail requires FAIL. Skipped, interrupted, timed-out or
recording-failed samples cannot establish a completed runtime classification.
Expected-negative oracle success is PASS, not levelfail evidence.
The reference's `recipe_sha256` binds the entry's execution fields using canonical
JSON and SHA256 (recipe schema 1). Command, timeout, workers, dependencies,
input/artifact declarations, tool selection and expected-fatal changes invalidate
it. Discovered entries also bind their configuration fingerprint, including
registry seeds, clock, source lists and testcase selection even when their CLI
command is unchanged. A changed recipe returns the entry to pending measurement
until a new clean run is reviewed; retaining the older measurement record does
not requalify it. Level, evidence and debt-assignment bookkeeping are excluded to allow the
measured recipe to be classified without invalidating itself. This digest is
not a source/tool dependency closure or proof that the referenced run occurred.
Publishing that reference additionally requires the issue's evidence review,
not merely passing format validation. Unclassified entries are inventory debt,
not implicitly selected under levellong. Known failure takes levelfail precedence
and keeps its optimization link if slow. Physical entries have no automated
level and cannot be selected or automatic dependencies.

Measured classifications may be published incrementally while other entries
remain explicitly pending measurement. Selected classified levels are runnable;
an all-tests request still refuses incomplete classification with a nonzero
result. Initial placement uses reviewed clean observations and conservative
serial-cost headroom, not a claim of measured assembled-level compliance.
Whole-level observations establish that separately; no passing observation is
invented for pending entries and historical harness failures are not relabeled
as product failures.

`python3 -m tools.build.measurement_evidence --entry ID --receipt PATH
--summary PATH [--database PATH]` checks an explicitly selected retained run
without executing tests or modifying the database/configuration. It cross-checks
the terminal SQLite row, terminal receipt, identity digest, recipe, clean
pre/post identity and campaign outcome/cleanup, using preparation-inclusive
elapsed seconds. Output is a **pending** candidate with evidence hashes, not
permission to publish a level. Original unknown cache/profile values remain
unknown; a reviewed adapter/source/input/tool/resource audit is still required.
Missing/expired database details, missing old recipe metadata, changed recipes,
inconsistent records and incomplete outcomes are rejected. Historical evidence
requiring reconstruction is not silently upgraded by this command.
Worker result, return code, elapsed time, ownership count and monitor status
must be explicit. Outer PASS requires a successful worker, except that a
declared expected-negative entry requires raw failure plus the adapter's
explicit matched-fatal witness. A failed post-process artifact check can retain
outer FAIL with a successful worker only with a recorded rejection detail.

History schema 2 adds separate qualification annotations. The internal storage
API accepts an explicit reviewed source/input/tool/resource/clean-build audit,
evidence digest, comparison profile and preparation-inclusive duration for a
completed PASS/FAIL run. It validates linkage and shape; it does not replace
the evidence verifier or engineering review. Original `runs` metadata, unknown
cache/profile and duration are never overwritten. Identical annotations are
idempotent; conflicting annotations fail rather than replacing history.
Read-only schema-1 clients remain supported; write-open migrates atomically.
After 90 days, qualified durations roll up into `qualified_daily` separately
from original `daily` observations before detail removal. Consumers must not
sum both views as distinct runs. The dashboard's read-only projection retains
original facts alongside annotated comparison values; the storage API alone
does not provide a public qualification-import action.

Selection has no implicit level nesting. A dependency outside a selected set
does not silently execute another level: its dependent is explicitly SKIPPED
until prerequisite preparation supplies an appropriate reviewed selection.
Duplicate identities, dependency cycles and unknown catalog references fail
validation. Empty selections do not claim passing product coverage.
An all-five-level selection refuses unresolved unclassified entries in its areas
rather than quietly excluding them and claiming complete coverage.

The scheduler grants at most four concurrent adapters (fewer when the caller
lowers the bound), eight declared CPU workers and one heavy synthesis slot. An execution adapter must enforce the
entry's finite deadline, verify prerequisites/oracles, record history and finish
owned-process cleanup before returning; the scheduler never imposes a thread
timeout that could abandon a running subprocess. Independent jobs continue after
ordinary failures; failed prerequisites skip dependents. Recording failures stop
new admissions, while already admitted adapters finish their safe work. Resource
tokens remain held until actual terminal return. A new test failure never changes
its configured level automatically.
Reported owned-process leftovers override an adapter's PASS, prevent subsequent
admissions and request cancellation of other active adapters through their owned
cleanup paths; the campaign cannot present a successful resource release.

Whole-group elapsed time spans first dispatch through last terminal return,
including in-group resource waits. Normal budget comparisons are soft and
reported separately from correctness. Concurrent mixed-area campaigns are not
isolated per-area calibration evidence. Long-level estimates show summed measured
samples, unknown count and finite serial timeout bound; these estimates are not
measured parallel wall time. [Fake-adapter tests](../../../tools/build/tests/test_regression.py)
exercise policy without launching tools. Qualified production membership and
the remaining non-registry build adapters are incomplete; an unclassified
catalog is not a complete regression delivery.

Each group summary records its sorted selected member identities and a SHA256
binding their execution recipes, area/level assignments and scheduler resource
limits. Reordering or changing debt prose does not alter this identity; removing
an entry, moving a level or changing an execution recipe does. A matching digest
identifies the measured selection, not proof that the selection covered the full
configured level or that its source/tool closure remains current.
The `run` command also records a mandatory `regression-campaign` row before
admitting any adapter, with selected groups, members and their digest. Its wall
time includes orchestration and recording setup; its PASS means every selected
entry passed. Otherwise its result is INCOMPLETE and individual records preserve
their specific failure causes. Recording failure retains the normal recovery
receipt and returns 75, never silently rerunning tools. Calibration retains its
per-entry records without claiming whole-level timing.

### Execution and bounded calibration

Intel-stub rejection rules are checked against the common memory
`negative_oracles.json` identities and their named RTL fatal blocks. Their
fixture fallback messages never count as success. Expected-fatal acceptance
rejects warnings and unrelated errors; the only allowed error companion is one
`Verilog $stop` at the matched fatal's basename and line.

`python3 tools/build/regress.py list` reports the current candidates; optional
area, level and exact-entry filters are intersections and execute no tests.
Without a level filter, pending/unclassified candidates remain visible. `plan`
and `run` take explicit `--area` and `--level` selections; `all-tests` selects
all five exclusive levels. No command defaults to an expensive campaign.
`plan`/`run --entry ID` (repeatable) select exactly the named non-physical
entries. With `--level` or `--area`, every named entry must lie in that
selection; an unknown, physical or outside entry is a usage error (exit 2),
never a fallback to the whole campaign. `--jobs N` (or the `N2A_REGRESS_JOBS`
default) lowers the concurrent-adapter bound to N in 1..4 for `plan`, `run`
and `calibrate`. The plan prints it, and the campaign summary and
`regression-campaign` record carry it as `adapters`/`jobs`. Group membership
digests bind the bound, so a lowered bound never matches four-adapter timing
evidence.
`calibrate --entry ID` (repeatable) runs explicitly selected pending candidates
without publishing a level or claiming comparable clean-profile qualification.
The selection and cost estimate are printed before execution. Configuration
lives in `cfg/regression.json`; aliases are accepted only while both targets'
full declarative configurations match. The common-only Doom register-file
compatibility target aliases the common target for regression scheduling;
neither public target nor its test oracle is deleted.

Each entry gets a fresh directory under `workdir/regression/`. The runner
overrides inherited `CCACHE_DISABLE` and `SCCACHE_DISABLE` with `1` and records
these effective settings in its execution identity. Fresh directories alone
do not prevent shared compiler-cache hits. This bypass does not qualify other
entry-owned caches or external build artifacts; those still require adapter
audit before a clean-build classification is published.

The Linux worker
is a child subreaper and records descendants by PID/start time; signals use
pidfds so reused PIDs cannot be targeted. Cleanup includes detached descendants
after leader exit, escalates TERM to KILL within bounded grace periods, and
reports remaining identities. Adopted zombie descendants are
reaped during execution as well as cleanup, so a tool can observe its own
terminated process groups disappearing; the original child's status is reaped
only through its `Popen` owner. Missing worker evidence is unverified cleanup,
not permission to schedule replacement work. Cancellation asks workers to clean
up instead of killing the supervisor. Monitor exceptions follow the same
cleanup path. These ownership guarantees require Linux `/proc` and pidfds.

Missing tools are recorded SKIPPED. Python unittest entries require a positive
test count and no skipped coverage, not merely process exit zero. Each outer
regression entry records orchestration wall time; a registry entry's builder
also records its named stages under its own run identity. These are separate
timing scopes, not additional test executions. Worker/thread environment limits
are advisory for arbitrary tools; qualification must verify each adapter's real
compiler concurrency before publishing its resource profile.

An expected-fatal registry entry declares the exact RTL basename, hierarchy
and message in regression configuration. A nonempty, duplicate-free `any_of`
list may enumerate exact alternative witnesses when multiple nested components
reject the same invalid input; exactly one fatal must still occur, never one
per alternative. The held-RAM invalid-depth entry binds both alternatives to
the common memory negative-oracle contract. Acceptance requires a unique recorded
inner builder run for the fresh output, terminal FAIL with the same return code,
compile PASS followed by test FAIL, fault-free supervision with no cancellation,
nonzero non-timeout/non-recording-error status, no remaining owned processes,
and exactly one matching `%Fatal` line. Source line numbers are not identity.
Additional or malformed fatals, fallback messages, wrong hierarchy and compile
failures cannot satisfy the rule. The raw builder failure remains in history;
only the regression oracle records expected-negative PASS. No rule is inferred
from target names, and no known failure is silently quarantined.

Artifact-dependent Python entries may declare an explicit `argv`, `inputs`,
`artifacts`, `tools` and `stage` override in regression configuration. These
fields participate in recipe identity, so changing preparation invalidates old
qualification. Declared tool defaults or caller overrides are passed into the
child environment, matching the selection checked by preflight and provenance.
The headless diagram browser recipe selects `RTL_DIAGRAM_BROWSER` (default
`google-chrome`) and reserves all eight worker tokens, preventing concurrent
regression entries; browser-internal parallelism still needs profile audit.
The Linux VGA-helper modules each compile a fresh pinned
Clang/LLD RV32 Linux helper before running their existing offline tests, through
`src/nand2linux/tools/vga_helper_regression.py`. Compilation and test stages are
recorded separately; each subprocess is bounded to 30 seconds, and the outer
entry allows 65 seconds including preparation. Missing tools are SKIPPED by
preflight; wrong tool pins, compiler diagnostics, skipped tests or missing
artifacts cannot pass. The executable is inspected/fake-transferred only, never
executed on a target, and no UART access is authorized by this adapter.

The live and workbench relay Python entries use
`src/nand2linux/tools/host_relay_regression.py` to generate matching wire headers
and compile fresh sanitized HOST_TEST executables with pinned Clang. Named
prepare/compile/test stages include that preparation in their measured cost.
Compilation has a 30-second bound, the unchanged Python oracle 120 seconds,
and the outer entry 155 seconds. Compiler diagnostics fail the entry. Existing
or symlinked output directories are rejected. These tests execute host processes
with fake descriptors and host PTYs, not target code or physical UART access.
Each relay recipe reserves all eight worker tokens: guardian, file worker,
reservation reaper and child processes must not be hidden behind a two-worker
reservation or run concurrently with other regression entries.
Run-history concurrency tests, scheduler concurrency tests and process-worker ownership tests likewise
reserve all eight tokens for their explicit thread pools and nested process
topologies; these stress tests are not two-worker unit-test recipes.
The dashboard, worktree and catalog UI-test modules also reserve all eight
tokens for the five concurrent refresh collectors they exercise with offline
fixtures. Other sequential dashboard modules retain their smaller reservation.

The Doom RV32IM core test's existing C sub-build declares GCC and objcopy in
its regression recipe. It retains their resolved paths/hashes and both commands'
stdout, stderr and status in the fresh simulation output. Each command has a
20-second bound; compiler/objcopy diagnostics fail rather than disappearing
behind a successful return code. The original instruction/signature oracle and
whole-target timeout remain unchanged.

The Mario CPU entry prepares its original checked-in smoke assembly with
`src/nand2mario/tools/cpu_regression.py` before invoking the unchanged `n2m_cpu`
registry test. Software and simulator output directories must be fresh and
separate. Preparation is included in measured time and must produce the complete
32768-byte image; its hash is retained as an artifact. The software command has a
30-second bound, the builder 120 seconds and the outer entry 155 seconds. This
executes existing CPU simulation coverage, not gameplay or physical hardware.

The Mario system entry prepares the checked-in memory-map smoke assembly with
`src/nand2mario/tools/system_regression.py` (the same preparation code with the
system program recipe) before invoking the unchanged `n2m_system` registry
test through `N2M_SYSTEM_IMAGE`. The same fresh-directory, image-size, hash
and timeout rules apply. This executes the first composed CPU/memory smoke,
not gameplay or physical hardware. The Mario background entry
(`registry:n2m_system_background:test`) uses the same preparation code with
`--program system_background`, assembling the background frame program before
the unchanged `n2m_system_background` registry test; it executes one captured
background frame against the Python renderer, not gameplay. The Mario MBC1
entry (`registry:n2m_system_mbc1:test`) uses `--program system_mbc1`: after
the 30-second assembly it runs `src/nand2mario/tools/mbc1_image.py` (a
recorded `expand` stage, 30-second bound) to grow the direct image into the
complete 1,048,576-byte 64-bank cartridge image, which must exist with that
exact size before the unchanged `n2m_system_mbc1` registry test receives it
through `N2M_SYSTEM_IMAGE`; it executes banked cartridge code in
simulation, not gameplay or physical hardware.

The canonical Linux compiled ABI entry uses
`src/nand2linux/tools/abi_regression.py` to invoke the existing owned checkpoint
compiler in a fresh output directory, then validate the ELF, binary, symbols and
ISA-derived signature with its existing independent image oracle. Preparation
is a recorded stage (50-second compiler-helper bound plus 5-second symbol
inspection); the unchanged registry simulation retains its 120-second bound.
The outer entry allows 180 seconds and declares GCC, objcopy and nm as tools.
Only the freshly checked binary and its SHA256 reach the simulation. Software
and simulator directories must be distinct, fresh and unlinked. No target or
physical execution is authorized.

The same adapter's `--kind atomic` prepares the existing residual atomic
encoding vectors as assembly, compiles RV32IMA with a bounded code-only linker
layout at canonical SDRAM address `0x80000000` and checks ELF, symbols and every binary word against the existing
independent instruction encodings. GCC, objcopy and nm each have a 15-second
bound and retained diagnostics; any diagnostic failure stops before simulation.
The original `n2l_atomic_encoding_vectors` oracle receives only that fresh binary
and SHA256. Its 120-second builder and the 180-second outer limit are unchanged.

The base Linux workbench host-C campaign compiles the unchanged service/file/fd
tests with its strict compiler flags (`N2L_HOST_CC`, default `/usr/bin/cc`), runs its behavior and Python reference
checks, and compares its 256 KiB fixture with independent hashlib output. Its
existing 60-second campaign bound is inside a 75-second regression bound.
This entry does not exercise the optional frozen wire/child codecs, RV32 binaries
or physical transfers. Generated pins, commands, verdict and artifacts are retained.

Each configured RTL diagram profile has one elaboration/render entry with fresh
JSON and HTML artifacts. These entries measure documentation generation, not
functional simulation or publication readiness: a one-profile model may be
deliberately partial. The profile's frontend deadline is retained; the outer
bound adds 90 seconds for version queries, source identity and rendering.
The inventory test enforces one-to-one correspondence with the owning diagram
configuration. Published freshness checks remain separate read-only gates.

The Linux vendor-input verification entry checks every archive and source bundle
against its owning manifest without staging, downloading or compiling. All
manifest members and both software/platform configurations are declared inputs;
an inventory test rejects drift between that closure and the vendor manifest.
Missing input files produce SKIPPED/incomplete coverage, not a passing check.

The current loader ROM simulations use `src/nand2linux/tools/loader_regression.py`
to rebuild the owned loader in a fresh directory. Five serial tool commands have
15-second bounds and retained diagnostics. The existing binary hash and instruction
oracle, ROM hash, packing round trip and entry/BSS/stack symbols must agree before
simulation. A generated registry adds only the two fresh runtime inputs; original
sources, clocks, seeds, tests and simulator bounds remain unchanged. The adapter
wait allows five seconds beyond the builder's unchanged action deadline so its
two-second termination cleanup and result recording can complete without a
competing parent timeout. This is cleanup grace, not additional simulation time. The outer
entry adds 85 seconds for preparation and dispatch. `registry:n2l_loader_smoke:test`
now declares this same preparation recipe and its source/header/map inputs in
`cfg/regression.json`, following the explicit [current-ROM migration](../../src/nand2linux/platform/DV.md#cached-loader-input-migration).
Run it from a fresh checkout/workdir with:

```text
python3 tools/build/regress.py run --entry registry:n2l_loader_smoke:test --jobs 1
```

The adapter checks both freshly written inputs again before invoking the builder:
the binary must satisfy the existing instruction/hash oracle, and the ROM must be
8448 bytes, match its admitted SHA256 and exactly pack that binary. Missing,
non-regular or wrong inputs fail before any RTL compile or process launch. The
builder then declares/copies those files into the private simulation cwd and
records their hashes. A raw `build.py test n2l_loader_smoke` call does not prepare
software; use the declared regression entry or the adapter with separate fresh
`--output` and `--workdir` paths. Historical missing-input FAIL/UNQUALIFIED receipts
remain unchanged; this recipe does not publish a new regression level or reuse an
old image's performance measurement.

Before dispatch, regression metadata captures the committed tree and revision,
clean/dirty status, exact requested command/resource limits, Python version and
launcher-installed package versions, platform, and hashes of the launcher Python,
effective command executable, Verilator, make and C++ driver executables. Schema 2
records both configured and effective argv, including output substitution; an
alternate interpreter is not mislabeled as the launcher's Python environment.
Its support/package closure remains pending until audited. A digest binds that snapshot. This is retained
provenance, not yet a complete execution-profile qualification: driver support
files, external images/SDKs, entry-owned build caches and actual compiler worker
limits still require the entry's audit. Dirty snapshots never claim committed
bytes were executed. The outer scheduler's elapsed time includes identity
preparation; the per-run recording interval begins after this read-only snapshot.
The adapter repeats the identity snapshot after the tool terminates and retains
both digests, clean-state flags and equality in campaign evidence and the terminal
recovery receipt. A failed post-run observation records instability, not a fabricated
match. Receipt metadata also retains preparation-inclusive elapsed time; the
SQLite recording interval remains distinct. Tool correctness is preserved when
identity changes, but that run cannot establish a stable classification profile.
This endpoint check does not detect a modification that is reverted during a run
and does not replace the remaining support-file/input/resource qualification.

## Cocotb public visibility and concurrency

A cocotb target may specify positive integer `public_depth` to limit Verilator
VPI visibility to that module depth. When absent, cocotb's existing global
visibility is retained. The adapter passes `--no-public-flat-rw --public-depth N`
after cocotb's defaults. This is useful for public-port DV of large pipelines;
it does not disable assertions or warnings. Native targets reject the field.
A cocotb target may also specify `parameters`, a non-empty object mapping
top-level HDL parameter names to integers; the adapter passes each as a
Verilator `-GNAME=VALUE` override, in name order. This lets one fixture serve
a second configuration (for example the nand2linux 4 KiB cache geometry)
without a wrapper that would change the observed hierarchy. Native targets
reject the field. The pinned cocotb runner's compile concurrency is capped at two jobs.
Regression configuration cannot declare fewer than two workers for a cocotb
entry: its resource reservation must cover the adapter's fixed compile limit.

## Regression compile-only contracts

Registry `regression_action` defaults to `test`. Native targets whose owning
DV contract is compilation only may explicitly set it to `compile`; cocotb
targets reject that value. Regression discovery emits exactly one corresponding
`:compile` entry with a compile stage and never executes its simulator binary.
This metadata changes neither explicit builder CLI actions nor the meaning of
other native fixtures. Compilation is not behavioral or Quartus evidence.
The action participates in the entry configuration identity; omission preserves
existing test-recipe identities.

## Cocotb default HDL timescale

A cocotb target may declare `"timescale": "1ns/1ps"`. The string is exactly
`unit/precision`, each composed of magnitude `1`, `10`, or `100` and one of
`s`, `ms`, `us`, `ns`, `ps`, `fs`; whitespace and other syntax are rejected.
Precision must be no coarser than the unit. Explicit null and non-string values
are invalid, and native targets reject this field.

The plan carries `--timescale` to the existing cocotb adapter, which passes the
validated pair to the pinned runner. This sets Verilator's default timescale,
not `--timescale-override`: explicit HDL declarations retain their meaning.
It does not change `clock_hz`, assertions, warning handling, or run deadlines.
When omitted, the adapter does not pass a timescale argument and existing
behavior is unchanged. PS/2 receiver and Linux peripheral verification need
this contract to retain 1 ns stimulus offsets with a 40 ns clock; their registry
declarations remain owned by the PS/2 integration issue.

### n2l qualified performance reuse and consolidated witnesses

The [performance HAS](../../src/nand2linux/perf/HAS.md#qualified-evidence-reuse)
owns the new run/build receipt checks. This is an n2l performance-tool admission
rule, not a generic cache or a regression-level timing qualification. New
combined regression recipes discard old measurements and need fresh admission.
The [platform DV plan](../../src/nand2linux/platform/DV.md#physically-timed-board-clock-capture-boundary)
owns the single SDRAM phase keeper; the TQ forwarding keeper also preserves the
old 80-cycle-fill/eight-tick response witnesses. These reduce six independent
build/test invocations to two while retaining their scenarios. Full shell boot
remains explicitly selectable and outside routine level0/1. Unchanged tiers
and all performed setup/build/provenance costs are reported honestly; this
change does not qualify the original #392 120/600/900-second WSL goals.
