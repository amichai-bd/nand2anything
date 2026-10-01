# RTL diagram test fixtures

`hier/hier.sv` is a synthetic design exercising the shapes the elaboration
parser must preserve: repeated instances of one module, a parameterized
specialization, a `for`-generate array of instances, a conditional generate
with one dead branch, an instance array with a range, a package, and a module
that is declared but never instantiated.

`hier/top.tree.json` and `hier/top.meta.json` are the recorded Verilator 5.052
`--json-only` outputs for that file. Tests parse the recording so they run
without Verilator. Regenerate from this directory when the fixture source or
the Verilator JSON format changes:

```sh
cd tools/rtl_diagram/fixtures/hier
verilator --json-only --timing --assert -Wno-fatal --top-module top --Mdir . \
  --json-only-output top.tree.json --json-only-meta-output top.meta.json hier.sv
```

Before committing, replace every `realpath` in `top.meta.json` with its
`filename`, drop the `pointers` map (run-specific addresses), and delete the
`.dat`/`.d` side files Verilator writes into the directory. The recorded
files must not contain a local machine path.
