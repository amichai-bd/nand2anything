# RTL Style Checker Specification

## Ownership and files

| Path | Role |
| --- | --- |
| [`tools/style/rtl_style.py`](../../../tools/style/rtl_style.py) | Standard-library entry point and rule engine. |
| [`tools/style/tests/test_rtl_style.py`](../../../tools/style/tests/test_rtl_style.py) | Unit tests: classification, positive and adverse snippets per rule, repository gate for the clean projects, CLI behavior. |
| [`tools/style/tests/fixtures/adverse_product.sv`](../../../tools/style/tests/fixtures/adverse_product.sv) | Self-contained non-conforming module; the CLI test requires every rule to fire on it. |
| [`wiki/bkm/bkm_rtl.md`](../../bkm/bkm_rtl.md) | Owns the style the rules enforce. |

## Command-line contract

```text
python3 tools/style/rtl_style.py check [--project NAME ...] [--path FILE ...] [--as product|dv|macro]
python3 tools/style/rtl_style.py inventory [--json]
```

`check` scans tracked `src/**/*.{sv,svh,vh,v}` files (or only `--path`
files, classified by path unless `--as` forces a class for a fixture outside
`src/`), restricted to the named `src/<project>` trees when `--project` is
given, prints every finding as `path:line: rule: text` followed by a summary
line, prints the resolved-net inventory when it is non-empty, and exits 1 on
any finding. `inventory` prints `project/class: rule=count, ...` for every
project and always exits 0. Neither command writes files.

## File classes

| Class | Paths | Rules applied |
| --- | --- | --- |
| `macro` | `src/common/rtl/macros.vh`, `src/common/rtl/assertion_macros.vh` | `legacy-name`, `net-declaration`, `pragma-prose`; text inside `` `define`` bodies is exempt from every other rule |
| `product` | `src/common/rtl/*.sv`, `src/<project>/rtl/**` at any depth | all rules |
| `dv` | any `src/**/dv/**` | `legacy-name`, `net-declaration`, `pragma-prose` only |

Other paths (software, tools fixtures, wiki) are not scanned. Scanning at any
depth under `rtl/` means the Linux/Doom `core/ls/other` grouping needs no
checker change; placement is owned by each project's layout page.

## Rules

Comments and string literals are blanked before matching, preserving line
numbers.

| Rule | Detects | Not flagged |
| --- | --- | --- |
| `legacy-name` | any `FROG_` identifier | historical JSON manifests (not scanned) |
| `clocked-process` | `always`, `always_ff`, `always_latch` | `always_comb` |
| `nonblocking-assignment` | `<=` at parenthesis/brace depth zero whose text since the last statement boundary (`;`, `,`, case-label `:`, `begin`, `end`, `else`, `)`) is an lvalue or a concatenation of lvalues | `if (a <= b)`, `for (...; i <= n; ...)`, `assign x = a <= b`, ternaries, property arguments, `<==` |
| `net-declaration` | `wire`, `reg`, `tri`, `tri0`, `tri1`, `inout` declarations or ports | a `tri`/`inout` net named in `RESOLVED_NET_INVENTORY` for that file |
| `synthesis-guard` | `` `ifdef``/`` `ifndef``/`` `elsif SYNTHESIS`` | macro files, DV files |
| `module-function` | `function` or `task` outside `package ... endpackage` | package functions |
| `raw-initial` | `initial` | `N2A_ASSERT_PARAM`, `N2A_ASSERT_INITIAL`, `N2A_MEM_INIT_FILE` call sites (no `initial` token) |
| `raw-assert` | `assert` | canonical macro call sites |
| `transition-macro` | `` `N2A_NBA`` or `` `N2A_COMPAT_*`` call sites | canonical `N2A_DFF*`, `N2A_MEM_*`, `N2A_ASSERT*` |
| `pragma-prose` (all classes, raw comments) | a comment whose first word is `synthesis`, `synopsys`, `pragma`, `altera`, or `verilator` and whose second word is not a known directive (Quartus reads it as a malformed pragma; Verilator reports BADVLTPRAGMA) | `// synthesis translate_off`, `// synopsys full_case`, `/* verilator lint_off X */`, `// verilator public_flat_rw`, prose that does not start with the keyword |

The resolved-net inventory is a Python mapping from file path to net names in
`rtl_style.py`. Today it lists only the DE10-Lite SDRAM data bus (`DRAM_DQ`
and its pin-level DV model nets) in the Linux and Doom board tops, SoC, SDRAM
controller, and board fixtures. Adding an entry is a reviewed change owned by
the project that owns the bus; ordinary `wire` is never inventoried. Every
`check` report prints the inventory.

## Named macro operand coverage

The [RTL BKM named-operand rule](../../bkm/bkm_rtl.md#named-macro-operands)
is normative, but this checker does not currently parse or reject expressions,
slices, fields or indexed values in macro arguments. A zero-violation result is
not evidence of compliance with that rule. Assertion macros remain exempt.
Call-site migration and prospective checker work are tracked in
[RTL-MACRO-02](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/231); neither is claimed by the
existing lexical rules.

## Failure behavior

Unreadable files are decoded with replacement characters and still scanned.
A missing `git` or non-repository root raises `subprocess.CalledProcessError`.
The checker never masks a product violation: there is no per-line waiver
syntax. Exceptions live in the inventory mapping or in the file class table.

## Tests

`python3 -m unittest discover -s tools/style/tests -p 'test_*.py'` runs in
about one second. It asserts each rule fires on an adverse snippet and stays
silent on the positive forms, that comments and strings are ignored, that
macro bodies are exempt while the macro file's top level is not, that DV
allows processes but not legacy names, that the resolved-net inventory gates
`tri`, and that `common`, `nand2tetris`, and `nand2mario` are violation-free
in this checkout.
