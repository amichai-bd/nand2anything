# Linux RTL mapping checker

> **Historical record (#102 E3).** Moved verbatim from `wiki/tools/n2l-layout/SPEC.md` (layout migration tool, `rtl_mapping.py`, history-classified). Only relative links were re-resolved.

`python3 src/nand2linux/tools/rtl_mapping.py` reads
`src/nand2linux/cfg/rtl_migration.json` and requires its exact baseline commit
in local Git storage. It performs no fetch, compilation or output writes.
It emits a JSON result on success and exits nonzero on failure.

Every HDL/header destination must be present, flat, prefix-correct and unique.
Cached and retained identities are distinct. Each baseline blob is checked
against its recorded SHA256 before lexical comparison. Only documented path
and cached identifier substitutions are allowed. Comments and whitespace are
excluded; string literals remain significant. `N2A_NBA` expands to its central
assignment form; redundant parentheses around a concatenation protect commas
at the macro argument boundary. Added central header includes are accounted
for separately from logic tokens. Process controls, resets, statement order,
array indexing and old-value expressions must match.

`historical_bytes` reads the pinned baseline for historical diagnostic tests;
it must never be used to report a current tool run. The separate current source
manifest binds relocated sources. Legacy warning inventories retain their old
hashes and cannot authorize warnings from a changed current closure.

Tests in `src/nand2linux/tools/tests/test_rtl_mapping.py` exercise positive
mapping and rejection of collisions, nested/unprefixed destinations, profile
substitution, changed literals/reset/old-state expressions and malformed macros.
`test_rtl_paths.py` checks both project registries, recursive include closure
and the cached QSF source/top closure. Global registry composition coverage
remains a separate integration test.

Legacy adapters are checked against baseline definitions in four combinations
of `SYNTHESIS` and the historical assertion-disable switch, both derived from
the pinned headers (exactly two guard names, fail-closed). Each adapter must forward identical
arguments to the exact central compatible body; dependent macro names are
normalized, including the original reset flop used for HOLD history. This is
body/formal/dependency checking, not a complete SystemVerilog preprocessor.
