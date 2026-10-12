# RTL style checker

A seconds-long, deterministic, lexical gate that finds departures from the
register-macro style owned by the [RTL BKM](../../bkm/bkm_rtl.md) (blocking
next-state logic plus canonical `N2A_*` macros, `logic` nets, package-owned
helpers and types, macro-owned assertions and synthesis selection) before
Verilator or a reviewer does. It never waives product violations silently and
does not confuse operators, strings, comments or DV fixtures with violations.
It does not parse SystemVerilog, prove equivalence, run Verilator, check
`rtl/{core,ls,other}` placement, or rewrite sources; JSON manifests, vendored
software and credits are not scanned.

## Command line

```text
python3 tools/style/rtl_style.py check [--project NAME ...] [--path FILE ...] [--as product|dv|macro]
python3 tools/style/rtl_style.py inventory [--json]
```

| Command | Behavior |
| --- | --- |
| `check` | Scans tracked `src/**/*.{sv,svh,vh,v}` (limited to `--project` trees, or only `--path` files classified by path unless `--as` forces a class for a fixture outside `src/`). Prints each finding as `path:line: rule: text`, a summary, the resolved-net inventory when non-empty, the typedef inventory counts and the parameter typedef exceptions; exit 1 on any finding. |
| `inventory` | Prints `project/class: rule=count, ...` per project, `typedef inventory <project>: typedefs=N files=M`, and one `parameter-dependent typedef exception <path>: <names>` line per file; always exit 0. |

Neither writes files. Undecodable bytes are replaced and still scanned. A
missing `git` or non-repository root raises `subprocess.CalledProcessError`.
There is no per-line waiver: exceptions live only in the inventories and the
class table.

## File classes

| Class | Paths | Rules |
| --- | --- | --- |
| `macro` | `src/common/rtl/macros.vh`, `src/common/rtl/assertion_macros.vh` | `legacy-name`, `net-declaration`, `pragma-prose`; text inside `` `define`` bodies is exempt from all others |
| `product` | `src/common/rtl/*.sv`, `src/<project>/rtl/**` at any depth | all |
| `dv` | `src/**/dv/**` | `legacy-name`, `net-declaration`, `pragma-prose` |

Other paths are not scanned. Any depth under `rtl/` means the Linux/Doom
`core/ls/other` grouping needs no checker change.

## Rules

Comments and string literals are blanked before matching (line numbers kept).

| Rule | Detects | Not flagged |
| --- | --- | --- |
| `legacy-name` | any `FROG_` identifier | JSON (not scanned) |
| `clocked-process` | `always`, `always_ff`, `always_latch` | `always_comb` |
| `nonblocking-assignment` | `<=` at parenthesis/brace depth zero whose text since the last statement boundary (`;`, `,`, case-label `:`, `begin`, `end`, `else`, `)`) is an lvalue or concatenation of lvalues | `if (a <= b)`, `for (...; i <= n; ...)`, `assign x = a <= b`, ternaries, property arguments, `<==` |
| `net-declaration` | `wire`, `reg`, `tri`, `tri0`, `tri1`, `inout` declarations or ports | a `tri`/`inout` net in `RESOLVED_NET_INVENTORY` for that file |
| `synthesis-guard` | `` `ifdef``/`` `ifndef``/`` `elsif SYNTHESIS`` | macro and DV files |
| `module-function` | `function`/`task` outside `package ... endpackage` | package functions |
| `module-typedef` | `typedef` outside a package not listed for that file in `TYPEDEF_INVENTORY` or `PARAMETER_TYPEDEF_EXCEPTIONS` | package typedefs; listed names |
| `raw-initial` | `initial` | `N2A_ASSERT_PARAM`, `N2A_ASSERT_INITIAL`, `N2A_MEM_INIT_FILE` call sites |
| `raw-assert` | `assert` | canonical macro call sites |
| `transition-macro` | `` `N2A_NBA``, `` `N2A_COMPAT_*`` call sites | `N2A_DFF*`, `N2A_MEM_*`, `N2A_ASSERT*` |
| `pragma-prose` (all classes, raw comments) | a comment whose first word is `synthesis`, `synopsys`, `pragma`, `altera` or `verilator` and whose second word is not a known directive (Quartus reads a malformed pragma; Verilator reports BADVLTPRAGMA) | `// synthesis translate_off`, `// synopsys full_case`, `/* verilator lint_off X */`, `// verilator public_flat_rw`, prose not starting with the keyword |

## Inventories

| Mapping in `rtl_style.py` | Contract |
| --- | --- |
| `RESOLVED_NET_INVENTORY` | File path to net names. Only the board SDRAM data buses (`DRAM_DQ` and their pin-level DV model nets) in the Linux and Doom board tops, SoC, SDRAM controller and board fixtures. Adding one is a reviewed change by the bus's owning project; ordinary `wire` is never listed. Printed by every `check`. |
| `TYPEDEF_INVENTORY` | Module-local typedefs that predated the [types-in-packages rule](../../bkm/bkm_rtl.md#types-and-shared-constants-live-in-packages). Now empty and pinned empty by a test (it only shrinks); its matching stays covered with a synthetic entry. |
| `PARAMETER_TYPEDEF_EXCEPTIONS` | Module-local typedefs the [RTL BKM exception](../../bkm/bkm_rtl.md#types-and-shared-constants-live-in-packages) sanctions because their shape follows the module's own parameters; not migration debt. A file may not appear in both typedef mappings. A test requires each to be a live out-of-package typedef whose declaration names a parameter, localparam or another listed type, and absent from the port list. |

The [named-macro-operand rule](../../bkm/bkm_rtl.md#named-macro-operands) is
normative but not checked: the checker does not reject expressions, slices,
fields or indexed macro arguments, so a clean result is no evidence of
compliance. Assertion macros are exempt; existing call sites are not
converted.

## Files

| Path | Role |
| --- | --- |
| [`tools/style/rtl_style.py`](../../../tools/style/rtl_style.py) | Entry point and rule engine. |
| [`tools/style/tests/test_rtl_style.py`](../../../tools/style/tests/test_rtl_style.py) | Unit tests. |
| [`tools/style/tests/fixtures/adverse_product.sv`](../../../tools/style/tests/fixtures/adverse_product.sv) | Non-conforming module on which every rule must fire. |

## Tests

`python3 -m unittest discover -s tools/style/tests -p 'test_*.py'` (about
one second): each rule fires on an adverse snippet and not on its positive
forms; comments and strings ignored; macro bodies exempt but not the macro
file's top level; DV allows processes but not legacy names; the resolved-net
inventory gates `tri`; typedefs pass only in packages or by listed file and
name; the typedef inventory is empty and entries live; parameter exceptions
are live, name a parameter and stay off ports; `common`, `nand2tetris` and
`nand2mario` are violation-free; the CLI fires every rule on the fixture.
