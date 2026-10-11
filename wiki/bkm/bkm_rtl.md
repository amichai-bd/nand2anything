# RTL Best Known Methodology

## Scope

This page owns repository-wide SystemVerilog design style. A block's HAS and
MAS own its behavior and implementation-specific choices; this page owns the
defaults they follow.

`nand2anything` and the `nand2*` project names describe lineage and progression.
They do **not** require RTL to be built structurally from NAND gates or other
primitive gates. Use readable, idiomatic, architecture-level SystemVerilog.
Structural primitive composition is appropriate only when an owning
specification states a concrete educational, library, or implementation need.

## Source and specification shape

A product module is placed at:

```text
src/nand2linux/rtl/{core,ls,other}/n2l_<name>.sv
src/nand2doom/rtl/{core,ls,other}/n2d_<name>.sv
src/common/rtl/n2a_<name>.sv
wiki/src/<project>/<block>/HAS.md
wiki/src/<project>/<block>/MAS.md
```

`<project>` is a nand2x project. Linux and Doom group product RTL, including
board modules, into `core/` (CPU pipeline, decode, execute, registers, core
control), `ls/` (caches, TLB, MMU, memory controllers, all load/store logic)
and `other/` (peripherals, board integration, packages, and compositions
without a clearer owner). Constraints remain in `fpga/`. Each project's
layout page owns the exact file map. Other projects retain
`src/<project>/rtl/<block>/`. Common verification lives in
`src/common/dv/<block>/`. A wiki block groups one
coherent subsystem, such as `core`, `uart`, or
`vga`; a block may contain several small modules. The HAS states externally
observable requirements, interfaces, clocking, reset, and consumers. The MAS
states the chosen decomposition, state, timing, and implementation invariants.
DV plans stay beside the wiki specifications. Project tests, models, fixtures,
and simulation-only compositions live in `src/<project>/dv/<block>/`.

Search `src/common/` and existing contracts before adding a project-local
implementation. Move a block to `common` only after it has a project-neutral
interface, at least one real consumer, and common behavior tests. Address maps,
project timing policy, and board policy remain in thin project wrappers.

## SystemVerilog rules

- Use synthesizable modern SystemVerilog at the abstraction matching the
  architecture: `logic`, `always_comb`, parameters, enumerated state, packed
  structs, arrays, and generate constructs are preferred when clear. Where
  their types and shared constants live is fixed by
  [types and shared constants](#types-and-shared-constants-live-in-packages).
- Declare widths and signedness explicitly. Size constants and make arithmetic
  extension, truncation, and comparison intent visible.
- Keep combinational logic total: assign defaults, cover every branch, and do
  not infer unintended latches. Sequential state has one clear owner.
- Use explicit ports and named connections. Interfaces are useful only when
  they make a real shared contract clearer.
- Keep modules small enough for focused tests. Comments explain protocol,
  timing, invariants, or a non-obvious tradeoff—not syntax.
- Add local assertions when they shorten fault localization without creating a
  simulator-specific dependency.

### Types and shared constants live in packages

- Every `typedef` in product RTL (struct, enum, union or scalar alias) is
  declared in a package (`*_pkg.sv`), never inside a module.
- A constant or parameter default used by more than one module lives in a
  package. A module-local `localparam` stays allowed for a value derived only
  inside that module, such as a width computed from its own parameters.
- Packages form a hierarchy:
  - one project package for project-wide types and constants (for example
    `n2l_pkg`);
  - subsystem or block packages for that subsystem's contracts (for example
    `n2l_cache_pkg`, `n2l_sdram_pkg`, `n2l_boot_dma_pkg`,
    `n2l_hostbridge_pkg`), with a new one such as `n2l_mem_pkg` or
    `n2l_uart_pkg` added when a block needs its own contract;
  - `src/common/rtl/*_pkg.sv` only for a genuinely shared, project-neutral
    contract with a real consumer, under the [reuse rules](#source-and-specification-shape)
    and `AGENTS.md`.
- A package cannot see a module parameter. The preferred form for a struct
  field whose width follows one (for example a slot vector sized by
  `SLOT_COUNT`) is to split it out: it should leave the packaged struct and
  become its own register beside it in the module, with the same reset
  value, while the rest of the state stays one packaged struct.
- A subsystem may add a small type-only package (types, no constants or
  functions) for blocks compiled in closures that do not otherwise list its
  main package. Pulling the main package in would add unused-parameter lint
  there; a type-only package never does. Examples: `n2l_boot_types_pkg`
  beside `n2l_boot_dma_pkg`, `n2l_ps2_pkg`, `n2l_mc_types_pkg`, the
  common blocks' `n2a_types_pkg`, and nand2doom's `n2d_core_types_pkg`,
  `n2d_ls_types_pkg` and `n2d_types_pkg` beside `n2d_core_pkg` and
  `n2d_pkg`.

**Parameter-dependent exception.** Splitting parameter-sized fields out of a
packaged struct (above) is the preferred form. A whole typedef may stay
module-local only when splitting cannot apply: its shape follows its own
module's parameters, and those parameters genuinely vary per instance.
SystemVerilog has no synthesizable parameterized package: the
parameterized-class form (`pkg::geom#(W)::t_tag`) is rejected by Quartus Lite
25.1 (error 10170) and unsupported by Verilator 5.052, so it is not used. The
exception holds only while all of these are true:

- real instances or tests set those parameters to more than one value, so a
  fixed-width package type would need one copy per geometry;
- splitting would dissolve the type: most of its fields follow the
  parameters, and the record is handled as a unit (for example staged through
  a pipeline), or it is a width alias used by such records;
- the type is used only inside that module (ports keep explicit `logic`
  widths or package types), so no other module depends on its layout;
- its declaration names a module parameter or localparam, directly or through
  another excepted type of the same module.

Each such type is listed by file and name in the checker's
`PARAMETER_TYPEDEF_EXCEPTIONS`, with a one-line reason. Adding an entry is a
reviewed change. A type that fails any condition is split or moves into a
package. A parameter that no instance or test overrides never qualifies: the
type moves into a package and the module drops the parameter (for example
`n2l_mc_types_pkg::t_mc_read_queue_entry`). Current exception:
`n2l_cache_pipe`, whose lookup-pipe, tag-set and line-write records follow the
D-cache and I-cache geometries.

The style checker's `module-typedef` rule rejects a typedef outside a package
unless it is listed for that file in the parameter-dependent exceptions. Its
typedef inventory of pre-rule typedefs is empty: each project's migration
issue moved them into the right package, splitting parameter-sized fields
into registers of their own, and the inventory only shrinks
([checker spec](../tools/style/SPEC.md)).

### Registers: blocking next-state plus canonical macros

Product RTL contains no clocked process of its own. Every register is one
call of a canonical form from `src/common/rtl/macros.vh`, and its next value
is computed with blocking assignments in `always_comb` or `assign`:

```systemverilog
always_comb begin
  count_d = count_q + 1'b1;
  if (count_q == LAST) count_d = '0;
end
`N2A_DFF_RST(count_q, count_d, clk_i, reset_i)
```

- Prefer the existing single-register forms (`N2A_DFF`, `_EN`, `_RST`,
  `_RST_VAL`, `_RST_EN`, `_ARST_VAL`, `_ARST_EN`). Group a state machine's
  registers into one packed struct with an explicit reset constant when that
  makes the single owner and the reset value clearer.
- Asynchronous reset stays asynchronous: use the `_ARST_*` forms; never
  rewrite an asynchronous reset as a synchronous one or the reverse.
- Register arrays (palettes, tables, small buffers) use `N2A_DFF_ARRAY_EN` /
  `N2A_DFF_ARRAY_RST_EN` with a full named next-state array. For generated
  banks, declare the actual current-state and next-state arrays in the bank's
  scope and preserve their consumers; do not pass an indexed slice of a larger
  array. The `_RANGE` forms provide explicit bounds on named arrays, not an
  exception to the named-operand rule below. Inferred memories never use
  register-array next-state macros: they use one `N2A_MEM_WRITE*` port process and one `N2A_MEM_READ*` port
  process per port, with the array read inside the macro process; in an
  asynchronous-reset domain the write port is `N2A_MEM_WRITE_ARST_GATED`,
  which gates the write without clearing storage. Never build
  a combinational copy of a whole memory as its next state; that destroys RAM
  inference and is a memory-backend change, not a style change.
- No macro hides a process body, event expression, or several unrelated
  registers. A new form is added to the common header only for a repeated,
  narrowly specified idiom with a common test; `N2A_NBA` and `N2A_COMPAT_*`
  are transition-only and are checker violations at product call sites.
- Preserve the original cycle, pulse, reset-priority, enable, and old-value
  semantics when converting. Token comparison after a next-state rewrite is
  not proof; the block's focused Verilator test is.

### Named macro operands

At non-assertion macro call sites, declare each value/control term first and
pass its name. Use a separate `assign` for a combinational term; an existing
blocking `always_comb` next-state result is also a named term and need not be
assigned again. Choose names that state purpose, stage and polarity, rather
than temporary numbers.

This rule applies to register, memory and other non-assertion macros in all
projects, including common blocks, board wrappers and DV call sites. It applies
to the caller's arguments, not the canonical macro implementation's prescribed
operation. **Assertion macros (`N2A_ASSERT*`) are exempt**: their conditions,
properties, sampled-value functions and history expressions may stay inline.
Their inclusion, sampling class and severity remain governed by the assertion
contract below.
The lint-only `N2A_UNUSED_BITS(NAME, BITS)` form also accepts explicit slices
and concatenations for `BITS`: enumerating exactly the intentionally discarded
bits is its contract. This exception adds no functional state or logic and
does not relax named operands for register or memory forms.

Non-assertion value/control arguments are plain signal names, named constants
(including package-qualified constants), or literal constants. Do not put
Boolean logic, comparisons, arithmetic, casts, concatenations, replication,
function calls or ternaries in an argument. Extract even direct slices, struct
fields and indexed values into named signals: `bus[7:2]`, `request.valid` and
`data[index]` do not go directly into a macro call. Constants that require an
expression use a suitably typed `localparam`, not a runtime net. Literal
strings, macro labels and type names remain in their original argument roles.

Avoid:

```systemverilog
`N2A_MEM_WRITE(burst_bytes, clk,
    rx_data && rx_index_Q1H < 11'd256 && rx_index_Q1H[1:0] == 2'(lane),
    rx_index_Q1H[7:2], bulk_rx_byte)
```

Prefer these declarations and assignments in the bank's generate scope:

```systemverilog
logic [7:0] burst_bytes [0:63];
logic       burst_write_enable;
logic [5:0] burst_write_address;

assign burst_write_enable = rx_data && rx_index_Q1H < 11'd256 &&
                            rx_index_Q1H[1:0] == 2'(lane);
assign burst_write_address = rx_index_Q1H[7:2];

`N2A_MEM_WRITE(burst_bytes, clk, burst_write_enable,
               burst_write_address, bulk_rx_byte)
```

`clk` and `bulk_rx_byte` already name signals; no redundant aliases are needed.
This example assumes the existing 64-entry byte bank and a generate index
`lane`; it does not propose changing memory geometry or banking.

Destination and memory-object arguments must name the actual state/storage.
Do not create a combinational copy of a memory, an extra register, or an
additional driver to obtain a simple name. For an indexed memory bank, prefer
a bank-local declaration inside its generate scope and preserve its read/write
ports and all consumers. A selected register destination needs a reviewed
state-ownership refactor, not an input-style `assign` to a shadow copy.

Extraction preserves width, signedness, four-state behavior, old-value sampling,
reset/enable priority and latency. In particular, size a named arithmetic or
cast result for the original assignment context; preserve truncation and sign
extension deliberately. Naming a signal adds no pipeline stage. Memory-port
refactors still require the owning behavioral check; syntactic equivalence is
not a substitute for read-during-write and enable/reset verification.

The existing style checker does not yet enforce this operand rule. Review it
explicitly for new or changed call sites. Do not
silently reclassify the current inventory as clean or rewrite unrelated RTL as
part of a small change.

### Nets, functions, and diagnostics

- Ordinary signals are `logic` with a separate `assign`; no `wire`, `reg`, or
  declaration-time continuous assignment. A true resolved bidirectional bus
  (for example SDRAM data pins) keeps `tri`/`inout` and is listed in the style
  checker's resolved-net inventory with its owner.
- Module-local `function` and `task` definitions are prohibited. Pure,
  reusable helpers live in the owning project package (or a common package
  when genuinely shared) with parameters passed explicitly; a helper with a
  meaningful hardware interface is a module. Neither adds latency, registers,
  or a rename-only wrapper.
- Product RTL contains no `` `ifdef``/`` `ifndef SYNTHESIS``. Simulation
  versus synthesis selection lives only in the canonical macro headers;
  vendor-versus-behavioral memory or PLL selection belongs to its dedicated
  shared backend boundary, not to consumers.
- Parameter validation uses `N2A_ASSERT_PARAM(label, condition, message)`
  at module scope; it is always present and provides the
  `initial $fatal` label, message, and time-zero rejection. Behavioral memory
  initialization from a hex image uses `N2A_MEM_INIT_FILE(mem, file)`, which
  stays present in synthesis; it is a contract owned by the block's
  specification, never a diagnostic to hide or a reason to add storage reset.
  Simulation-selected images and knobs inside a parameter-selected simulation
  branch use `N2A_MEM_INIT_PLUSARG`, `N2A_PLUSARG_INT`, and
  `N2A_PLUSARG_CHOICE2`; splitting one combined knob task into separate forms
  changes time-zero delta ordering, so the consumer proves its values are
  stable before first use or keeps its combined initialization.
- Packed structs group cohesive request/control and response/status bundles.
  Clocks, resets, and physical pins stay explicit ports; do not build a mixed
  direction bag or duplicate a project's types in common without a real
  shared contract.

### Assertions

All assertions come from `src/common/rtl/assertion_macros.vh`; product RTL
has no raw `assert`, no assertion process, and no synthesis guard around one.
Choosing a form never changes the original inclusion, sampling class, or
severity:

| Original | Canonical form |
| --- | --- |
| Concurrent property, `$fatal`, simulation only | `N2A_ASSERT`, `_NO_RESET`, `_NEVER`, `_KNOWN` |
| Concurrent property, default action, simulation only | `N2A_ASSERT_PROPERTY`, `_NO_RESET` |
| Concurrent property, `$error`, disabled only by `N2A_DISABLE_ASSERTIONS` | `N2A_ASSERT_ERROR`, `_NO_RESET`, `_NEVER`, `_KNOWN`, `_STABLE_WHEN` |
| Immediate assert in the non-reset branch of a synchronous-reset process | `N2A_ASSERT_CLOCKED`, `_FATAL`, `_ERROR` (+`_WHEN` for a nested guard) |
| The same in an asynchronous-reset process | `N2A_ASSERT_CLOCKED_ARST`, `_FATAL` (+`_WHEN`) |
| Immediate assert with no synthesis guard | the matching `*_UNGUARDED` form |
| Armed one cycle after reset, or assertion-only history state | `N2A_ASSERT_AFTER_RESET`, `N2A_ASSERT_HISTORY_RST` |
| Time-zero or elaboration check | `N2A_ASSERT_INITIAL`, `N2A_ASSERT_PARAM` |

Never replace a default action or `$error` with `$fatal`, rewrite a procedural
check as a concurrent property (active-region and preponed sampling differ),
fold a nested `if (guard)` into `!guard || x` (not four-state exact), or erase
an unguarded assertion merely to use a macro. An assertion whose original
event control is not covered by these forms is documented in the owning spec
and raised to the common owner rather than approximated.

### Style gate

`python3 tools/style/rtl_style.py check --project <projects>` is the fast
lexical gate for its enumerated rules; the named-operand rule above currently
requires review. `inventory` reports every project without
failing. Mechanical moves and pure renames additionally use token/expansion
equivalence and source-list checks. Retain the tool version and exact warning
applicability; a fatal-warning exit is not a warning-clean PASS. Behavioral
memory/controller changes are separate work, not inferred from a filename or
macro refactor.

## Clock, reset, and timing

The default system clock is 25 MHz, a 40 ns period. Prefer architectural
simplicity and easy timing closure to speculative pipelining or frequency
optimization. A different clock domain requires an explicit interface need,
an owning specification, and documented clock-domain crossing behavior.

Each module documents reset polarity, synchronous or asynchronous assertion,
release behavior, and reset values. Clock enables are preferred to fabric-
generated clocks. No signal crosses a clock domain without a specified
synchronizer or protocol.

## Compatibility and verification

Verilator is the only RTL simulator. RTL must lint and compile without warnings
under the repository's configured warning policy, and its focused Python test
must pass. Do not add Questa-only constructs, Quartus-generated simulation
models, or synthesis pragmas that change simulated behavior. Quartus synthesis
compatibility is required for FPGA-bound RTL, but synthesis does not replace
behavioral verification.

The canonical verification method is [Python DV](bkm_dv.md), and FPGA-specific
boundaries are in the [FPGA BKM](bkm_fpga.md).
