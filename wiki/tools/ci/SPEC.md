# CI Gate Specification

## Ownership and files

| Path | Role |
| --- | --- |
| [`.github/workflows/ci.yml`](../../../.github/workflows/ci.yml) | The `ci` workflow and its single job, `ci-gate`. |
| [`tools/ci/ci.py`](../../../tools/ci/ci.py) | Standard-library selector and bounded executor. |
| [`cfg/ci.json`](../../../cfg/ci.json) | Declared checks, exclusions, always-on checks and ordered path rules. |
| [`tools/ci/tests/test_ci.py`](../../../tools/ci/tests/test_ci.py) | Selector, import graph and executor unit tests (itself a `level0` suite). |
| [`cfg/regression.json`](../../../cfg/regression.json) | Its loader (`regress.load`) discovers the `python:` suites CI runs. |
| [DevOps BKM](../../bkm/bkm_devops.md#continuous-integration) | Policy: what runs, the selection map, reruns, adding suites. |
| [Host BKM](../../bkm/bkm_host.md#ci-runners) | The two WSL runner services and the keep-alive. |

## Command-line contract

```text
python3 tools/ci/ci.py select --diff BASE HEAD [--all]
python3 tools/ci/ci.py run    --diff BASE HEAD [--all] [--jobs N] [--logs DIR]
python3 tools/ci/ci.py compile [PATH ...]
python3 tools/ci/ci.py registry
```

`select` prints the number of changed paths, then one
`select <item>  <- <reason>` line per selected item and one `excluded` line per
configured exclusion, and exits 0. `run` prints the same lines and runs the
items with at most `N` at a time (1..4, default `jobs` in `cfg/ci.json`, 2).
It prints `RESULT seconds item` for each item and the last 4000 characters of
the log of any item that did not pass. It then prints
`ci-gate: P passed, F failed, Ts` and exits 1 when any item did not pass.
When `GITHUB_STEP_SUMMARY` is set, it appends a Markdown table of result,
time, item and reason to that file. Logs go to `workdir/ci/logs/`.
`compile` compiles each file in memory and writes no bytecode. `registry`
parses every tracked `cfg/**.json` and `src/<project>/cfg/**.json`, loads
`cfg/regression.json` through `regress.py`, loads `cfg/ci.json`, and runs
`build.py list`. Both internal subcommands exit nonzero on any failure.

`--diff BASE HEAD` names the change. The changed paths come from
`git diff --name-only --no-renames BASE...HEAD`, measured from the merge
base, so a moved base adds nothing and a rename contributes both of its
sides. The same range bounds the whitespace check. `--all` selects every check
and suite, and `py-compile` then covers all tracked Python files. `--diff` is
required unless `--all` is given. With `--all` and no `--diff`, the checks
that need a range (those whose `argv` uses `{base}` or `{head}`, that is
`check:whitespace`) are skipped with a `skip <check>: no --diff range` line.
The workflow always passes a range.

## Workflow

The workflow triggers on `pull_request` to `main`, on `push` to `main` and on
`workflow_dispatch`, with `permissions: contents: read`. A PR checks out
`refs/pull/<n>/merge` with `fetch-depth: 2`, no LFS and no persisted
credentials, and runs `ci.py run --diff HEAD^1 HEAD`. A push or dispatch runs
`--all --diff HEAD^1 HEAD`. The job runs on `[self-hosted, n2a-ci]`, has a
10-minute timeout and runs `ci.py` under `nice -n 10`. Concurrency group
`ci-<pr number or ref>` cancels superseded PR runs and never cancels pushes
to `main`. A PR that cannot merge has no merge ref; its checkout fails, so the
gate is red until the conflict is resolved.

## Selection

Each item is a check (`check:<name>` from `cfg/ci.json` `checks`) or a suite
(a discovered `python:` entry, at any level or none, not listed in
`excluded`). An `excluded` key that names no `python:` entry is a configuration
error. Items in `always`
(`check:whitespace`) are always selected. For each changed path, in order:

1. A path matching `self` (`.github/**`, `tools/ci/**`, `cfg/ci.json`) selects
   everything.
2. Otherwise the first rule whose `globs` match the path applies. In a glob,
   `**/` spans directories and `*` stays within one path component. A path
   no rule matches selects everything. The rule's `select` tokens are:
   `all`; `area:<area>`, which selects the suites of that
   [regression area](../build/SPEC.md); `suite:<id>`; `check:<name>`; and
   `imports`, which selects every suite whose source reaches the changed file
   in the import graph. When no suite reaches it, `imports` selects the
   suites of the file's own area (`regress` `area_for`).
3. Every suite whose import closure contains the changed path as a literal
   string is also selected, including for documentation rules that otherwise
   select nothing. Data files and documents that tests open by name are found
   this way; for example, `test_n2d_timing` parses the Doom FPGA MAS tables,
   and `test_n2l_console_doctor` reads the herdr-orchestration skill. A
   document that no suite names selects only the always-on checks.

The reason recorded for an item is the first one found.

The import graph covers tracked `.py` files under `src/` and `tools/`. With
`--diff`, it is the union of two graphs. One is built from the checkout. The
other is built from the merge-base tree, read in a single
`git cat-file --batch` pass. A module that the change deletes or renames
therefore still reaches every suite that imported, loaded or named it at
base. Where a file differs, the reference text holds both versions. If the
base graph cannot be built (for example, the merge base is missing from a
shallow checkout), everything is selected, with that reason. Each
`import a.b` and `from a.b import c` resolves to the files it can denote. It
tries `a/b.py` or `a/b/__init__.py` from the repository root and from the
importing directory, and the submodule `a/b/c.py`. Relative imports resolve
from the importing package. A bare non-stdlib name that resolves nowhere else
resolves to every tracked file with that stem, preferring the importer's own
directory; this mirrors the `sys.path` insertions tests use.
A module loaded by path is an edge too. This covers
`spec_from_file_location`, `runpy` and a `subprocess` of a script. Any string
literal ending in `.py` resolves first as a repository path, then relative to
the module's directory (for example `HERE / "quartus.py"`). Failing both, it
resolves as a path suffix, preferring the module's own `src/<project>/` or
`tools/<tool>/` tree.
Over-approximation only selects more suites. A changed Python file that no
suite reaches selects its area's suites, so a `.py` change never selects
none. A load that no static rule can see, such as a fully computed path, is
covered by that fallback, the declared rules and the full run on every push
to `main`.

## Execution

Each item runs from the checkout root in a new session, with
`PYTHONDONTWRITEBYTECODE=1`, stdin closed and output in its own log. On
timeout the whole process group is killed and the result is `TIMEOUT`. The
timeout is `timeout_seconds` (120 s) for checks and the smaller of that and
the registry timeout for suites. A suite that exits 0 still fails as
`SKIPPED` unless its log has exactly one `Ran N tests` line with N ≥ 1 and no
`OK (skipped=...)`; this is the same `unittest_covered` rule that
`regress.py` applies.

## Measured cost

These figures come from the WSL2 desktop, on a fresh shallow checkout without
LFS at the PR head, with stub `cc`, `gcc`, `verilator`, `riscv64-*` and
Quartus tools first on `PATH`; none of them was invoked. The command was
`nice -n 10 python3 -B tools/ci/ci.py run --all --diff HEAD^ HEAD --jobs 2`.

| Item | Seconds |
| --- | ---: |
| Selection (git diff, registry load, import graph of 936 files) | 2.5 |
| `check:whitespace` | 0.0 |
| `check:py-compile` (all 938 tracked files) | 1.9 |
| `check:registry` | 3.0 |
| `check:rtl-style:*` (six projects) | 0.1–0.8 each, 1.6 total |
| Slowest suites (lightly loaded host): `test_n2l_bootstrap_receiver` 30.5 (excluded), `test_regress_cli` 18.9, `test_build` 17.8, `test_n2l_quartus_staging` 12.9, `test_campaign` 12.1, `test_hack_vm` 11.9 | |
| Whole run, wall, lightly loaded host (273-suite pool at e5a1bb8) | 150 |
| Whole run, wall, load average about 10 from parallel simulations (284-suite pool at cfe3f2b) | 297 |
| Workflow push command line (`EVENT=push`), wall, light load (285-suite pool at c63dc6b) | 144 |

At `main` c63dc6b, the pool is 285 of the 361 discovered `python:` suites.
By level, it holds 97 `level0`, 51 `level1` and 137 unclassified suites. The
other 76 are excluded, each with its reason in `cfg/ci.json`:

| Reason | Suites |
| --- | ---: |
| needs a host C compiler | 22 |
| needs Textual (only in the main checkout's dashboard venv) | 21 |
| fails on `main` regardless of CI ([#519](https://github.com/amichai-bd/nand2anything/issues/519)) | 7 |
| needs the RISC-V toolchain or `dtc` | 6 |
| needs Verilator | 6 |
| needs the pinned clang/lld | 4 |
| needs Git LFS objects | 3 |
| collects zero tests | 2 |
| needs Chrome, a native Windows Python, or a generated oracle file | 3 |
| flaky under parallel load (`test_n2a_jtag_keyboard`) | 1 |
| slower than the 20 s bound | 1 |

Of the 600 tracked `test_*.py` files, the other 239 are not `python:` suites.
238 are cocotb modules, which run only through Verilator registry targets.
The last is the board-webcam skill's helper test under `.agents/`, which is
outside the discovery roots. Two checks
are excluded: a Markdown link check, because the repository has none, and a
full-tree whitespace check, because `main` still has blank-line-at-EOF debt.
The flaky bridge transport test of #498 is fixed on `main` and is not a
`python:` suite.

## Tests

`tools/ci/tests/test_ci.py` checks the configuration: pool membership,
rejection of stale exclusions, real rule targets and glob semantics. It checks
selection for docs-only changes, documents a suite names (the Doom MAS and
the herdr-orchestration skill), single-module, transitive-import,
relative-import, load-by-path (including `quartus.py` to `test_n2d_timing`),
area-fallback, project-`cfg`, RTL, literal-path-reference, unknown, shared and
CI-self changes, and that a rename yields both of its paths. It also builds
base and head graphs from temporary two-commit repositories, covering a
cross-area deleted module and a renamed module, and checks that a missing
base graph selects everything. It extracts the
`run` script from `ci.yml`, builds the exact command line for `pull_request`,
`push` and `workflow_dispatch`, and checks that each parses and selects
correctly. It also checks `--all` without `--diff`. It checks execution: pass, fail, timeout, skipped and zero-test suites, `compile`
errors without bytecode, and the exit status and summary of `run`.
