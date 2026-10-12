# CI gate

The required `ci-gate` check on every pull request to `main`: a cheap,
deterministic, offline signal that a change did not break the fast Python
suites and source invariants, explaining every selection in its log. Policy
(what runs, reruns, adding suites) is owned by the
[DevOps BKM](../../bkm/bkm_devops.md#continuous-integration); the two WSL
runner services by the [host BKM](../../bkm/bkm_host.md#ci-runners).

## Outcomes

1. A PR gets `ci-gate` from a self-hosted WSL runner in about a minute,
   unattended; it is never left pending.
2. CI runs what the change could break: suites importing a changed Python
   module directly or transitively, suites and checks the declared rules map
   from a changed non-Python input, and everything for an unknown path, a CI
   change, a push to `main` or a dispatch.
3. Each selected item names the rule, import chain, path reference or safe
   default that selected it.
4. A docs-only PR runs only the whitespace check and suites that read the
   changed documents.
5. One command reproduces selection and run locally.
6. A discoverable `test_*.py` module joins the pool; checks, exclusions and
   rules live in one declared file.

Requirements: suites are the `python:` unittest entries `regress.py`
discovers through `cfg/regression.json`, at any level or none (no second
registry). Every item is deterministic, offline and needs no Verilator,
cocotb, Quartus or board; slow, flaky or tool-dependent ones are excluded with
a recorded reason. Execution is bounded: per-item and job timeouts, at most
two concurrent items, `nice`, runner units with CPU, IO and memory limits.

Exclusions: no simulation, cocotb, Quartus, board, network, or `level1` and
longer levels; no replacement for recorded local regression evidence or
independent review; no hosted runners and no third-party actions other than a
SHA-pinned `actions/checkout`.

## Command line

```text
python3 tools/ci/ci.py select --diff BASE HEAD [--all]
python3 tools/ci/ci.py run    --diff BASE HEAD [--all] [--jobs N] [--logs DIR]
python3 tools/ci/ci.py compile [PATH ...]
python3 tools/ci/ci.py registry
```

| Command | Behavior |
| --- | --- |
| `select` | Prints the changed-path count, one `select <item>  <- <reason>` line per item and one `excluded` line per configured exclusion; exits 0. |
| `run` | Same lines, then runs items at most `N` at a time (1..4, default `jobs` in `cfg/ci.json`, 2). Prints `RESULT seconds item` per item and the last 4000 characters of each non-passing log, then `ci-gate: P passed, F failed, Ts`; exits 1 if any item did not pass. With `GITHUB_STEP_SUMMARY` set, appends a Markdown table of result, time, item and reason. Logs go to `workdir/ci/logs/`. |
| `compile` | Compiles each file in memory; writes no bytecode. |
| `registry` | Parses every tracked `cfg/**.json` and `src/<project>/cfg/**.json`, loads `cfg/regression.json` through `regress.py` and `cfg/ci.json`, runs `build.py list`. |

`compile` and `registry` exit nonzero on any failure.

`--diff BASE HEAD` changed paths are `git diff --name-only --no-renames
BASE...HEAD` (from the merge base: a moved base adds nothing, a rename gives
both sides); the same range bounds the whitespace check. `--diff` is required
unless `--all`, which selects every item and makes `py-compile` cover all
tracked Python. With `--all` and no range, checks whose `argv` uses `{base}`
or `{head}` (`check:whitespace`) print `skip <check>: no --diff range`.

## Workflow

[`.github/workflows/ci.yml`](../../../.github/workflows/ci.yml), job
`ci-gate`:

| Item | Value |
| --- | --- |
| Triggers | `pull_request` and `push` to `main`, `workflow_dispatch`; `permissions: contents: read`. |
| PR | Checks out `refs/pull/<n>/merge`, `fetch-depth: 2`, no LFS, no persisted credentials; runs `ci.py run --diff HEAD^1 HEAD`. A PR that cannot merge has no merge ref, so the gate is red until resolved. |
| Push, dispatch | `--all --diff HEAD^1 HEAD`. |
| Runner | `[self-hosted, n2a-ci]`, 10-minute timeout, `nice -n 10`. |
| Concurrency | Group `ci-<pr number or ref>` cancels superseded PR runs, never pushes to `main`. |

## Selection

An item is a check (`check:<name>` from `cfg/ci.json` `checks`) or a suite (a
discovered `python:` entry not listed in `excluded`; an `excluded` key naming
no entry is a configuration error). `always` items (`check:whitespace`) are
always selected. For each changed path, in order:

1. A `self` path (`.github/**`, `tools/ci/**`, `cfg/ci.json`) selects
   everything.
2. Otherwise the first rule whose `globs` match applies (`**/` spans
   directories, `*` stays in one component); no match selects everything.
   `select` tokens: `all`; `area:<area>` (the suites of that
   [regression area](../build/SPEC.md)); `suite:<id>`; `check:<name>`;
   `imports`, every suite whose source reaches the file in the import graph,
   or, if none, the suites of the file's area (`regress` `area_for`).
3. Every suite whose import closure contains the changed path as a literal
   string is also selected, even under documentation rules. This finds data
   files and documents tests open by name (for example `test_n2d_timing`
   parses the Doom FPGA MAS tables; `test_n2l_console_doctor` reads the
   herdr-orchestration skill). A document no suite names selects only the
   always-on checks.

The first reason found is recorded.

**Import graph.** Tracked `.py` files under `src/` and `tools/`. With
`--diff` it is the union of the checkout graph and the merge-base graph (read
in one `git cat-file --batch` pass), so a deleted or renamed module still
reaches every suite that used it at base; reference text holds both versions
of a differing file. If the base graph cannot be built (for example a missing
merge base in a shallow checkout) everything is selected.

| Edge | Resolution |
| --- | --- |
| `import a.b`, `from a.b import c` | `a/b.py` or `a/b/__init__.py` from the repository root and from the importer's directory, and submodule `a/b/c.py`; relative imports from the importing package. |
| Bare non-stdlib name resolving nowhere | Every tracked file with that stem, preferring the importer's directory (mirrors tests' `sys.path` insertions). |
| Load by path (`spec_from_file_location`, `runpy`, `subprocess` of a script) | Any string literal ending in `.py`: repository path, then relative to the module's directory (`HERE / "quartus.py"`), then path suffix preferring the module's own `src/<project>/` or `tools/<tool>/` tree. |

Over-approximation only selects more. A changed `.py` no suite reaches selects
its area's suites, never none; loads no static rule sees (fully computed
paths) are covered by that fallback, the rules and the full run on every push
to `main`.

## Execution

Each item runs from the checkout root in a new session with
`PYTHONDONTWRITEBYTECODE=1`, stdin closed and its own log. Timeout kills the
process group (`TIMEOUT`): `timeout_seconds` (120 s) for checks, the smaller
of that and the registry timeout for suites. A suite exiting 0 still fails
`SKIPPED` unless its log has exactly one `Ran N tests` line with N ≥ 1 and no
`OK (skipped=...)`, the same `unittest_covered` rule as `regress.py`.

## Measured cost

WSL2 desktop, fresh shallow checkout without LFS, stub `cc`, `gcc`,
`verilator`, `riscv64-*` and Quartus first on `PATH` (never invoked):
`nice -n 10 python3 -B tools/ci/ci.py run --all --diff HEAD^ HEAD --jobs 2`.

| Item | Seconds |
| --- | ---: |
| Selection (git diff, registry, import graph of 936 files) | 2.5 |
| `check:whitespace` | 0.0 |
| `check:py-compile` (938 files) | 1.9 |
| `check:registry` | 3.0 |
| `check:rtl-style:*` (six projects) | 0.1–0.8 each, 1.6 total |
| Slowest suites: `test_n2l_bootstrap_receiver` 30.5 (excluded), `test_regress_cli` 18.9, `test_build` 17.8, `test_n2l_quartus_staging` 12.9, `test_campaign` 12.1, `test_hack_vm` 11.9 | |
| Whole run, light load (273-suite pool, e5a1bb8) | 150 |
| Whole run, load average about 10 (284-suite pool, cfe3f2b) | 297 |
| Push command line, light load (285-suite pool, c63dc6b) | 144 |

At c63dc6b the pool is 285 of 361 discovered `python:` suites (97 `level0`,
51 `level1`, 137 unclassified); 76 are excluded with reasons in
`cfg/ci.json`:

| Reason | Suites |
| --- | ---: |
| host C compiler | 22 |
| Textual (main checkout's dashboard venv only) | 21 |
| fails on `main` regardless of CI ([#519](https://github.com/amichai-bd/nand2anything/issues/519)) | 7 |
| RISC-V toolchain or `dtc` | 6 |
| Verilator | 6 |
| pinned clang/lld | 4 |
| Git LFS objects | 3 |
| zero tests collected | 2 |
| Chrome, native Windows Python, or a generated oracle file | 3 |
| flaky under parallel load (`test_n2a_jtag_keyboard`) | 1 |
| slower than the 20 s bound | 1 |

The other 239 of 600 tracked `test_*.py` files are 238 cocotb modules (run
only through Verilator registry targets) and the board-webcam skill's helper
test under `.agents/` (outside the discovery roots). Excluded checks: a
Markdown link check (the repository has none) and a full-tree whitespace check
(`main` still has blank-line-at-EOF debt).

## Files

| Path | Role |
| --- | --- |
| [`.github/workflows/ci.yml`](../../../.github/workflows/ci.yml) | The `ci` workflow and its job `ci-gate`. |
| [`tools/ci/ci.py`](../../../tools/ci/ci.py) | Standard-library selector and bounded executor. |
| [`cfg/ci.json`](../../../cfg/ci.json) | Checks, exclusions, always-on checks, ordered path rules. |
| [`cfg/regression.json`](../../../cfg/regression.json) | Its loader (`regress.load`) discovers the suites. |
| [`tools/ci/tests/test_ci.py`](../../../tools/ci/tests/test_ci.py) | Unit tests (a `level0` suite). |

## Tests

| Behavior | Coverage in `test_ci.py` |
| --- | --- |
| Configuration | Pool membership, stale exclusions rejected, real rule targets, glob semantics. |
| Selection | Docs-only; documents a suite names (Doom MAS, herdr-orchestration skill); single-module, transitive, relative import; load by path (`quartus.py` to `test_n2d_timing`); area fallback; project `cfg`; RTL; literal path reference; unknown, shared and CI-self changes; rename yields both paths. |
| Base graph | Temporary two-commit repositories: cross-area deleted module, renamed module; missing base graph selects everything. |
| Workflow | Extracts the `run` script from `ci.yml`, builds the `pull_request`, `push` and `workflow_dispatch` command lines, checks each parses and selects; `--all` without `--diff`. |
| Execution | Pass, fail, timeout, skipped and zero-test suites; `compile` errors without bytecode; `run` exit status and summary. |
