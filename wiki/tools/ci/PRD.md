# CI Gate Product Requirements

## Purpose

Every pull request to `main` needs an automatic, cheap, high-confidence
signal that it did not break the repository's fast tests and source
invariants. That signal is the required `ci-gate` check. Agents share one
GitHub identity and the WSL build host also runs Quartus and long
simulations, so the check must be light, deterministic and offline. It must
never be left pending, and it must explain itself so that a red or
surprising selection can be diagnosed from the log alone.

## User outcomes

The user can:

1. open a PR and get `ci-gate` from a self-hosted WSL runner within about a
   minute, with no attended step;
2. rely on CI to run what the change could break: the suites that import a
   changed Python module directly or transitively, the suites and static
   checks that the declared rules map from a changed non-Python input, and
   everything for an unknown path, a change to CI itself, a push to `main`
   or a dispatch;
3. read, for every selected suite or check, the rule, import chain, path
   reference or safe default that selected it;
4. merge a documentation-only PR after only the whitespace check and the suites
   that read the changed documents;
5. reproduce the selection and the run locally with one command;
6. add a suite by adding a discoverable `test_*.py` module, and add a check, exclusion or
   rule by editing one declared file.

## Requirements

- Suites are the `python:` unittest entries that `regress.py` discovers and
  loads with `cfg/regression.json`, at any level or none; there is no second
  test registry.
- Every check and suite is deterministic and offline, and needs no Verilator,
  cocotb, Quartus or board. Anything slow, flaky or tool-dependent is
  excluded, with the reason recorded.
- Execution is bounded: per-item and job timeouts, at most two concurrent
  items, `nice`, and runner units with CPU, IO and memory limits.
- The selector has unit tests for docs-only, single-module,
  transitive-import, `cfg`, RTL, unknown-path and CI-self changes.

## Exclusions

CI does not run simulations, cocotb, Quartus, board or network actions, or
the `level1` and longer levels. It does not replace the author's recorded
local regression evidence or the independent review. It does not use hosted
GitHub runners or third-party actions other than a SHA-pinned
`actions/checkout`.

This page is the product requirements for the `ci-gate` CI tool.
