# RTL Best Known Methodology

## Scope

This page owns repository-wide SystemVerilog style defaults; a block's
`HAS.md` owns its behavior and implementation choices. The `nand2*` names
describe lineage, **not** a requirement to build RTL from NAND or other
primitive gates. Write readable, architecture-level SystemVerilog; structural
primitive composition needs a concrete educational, library or
implementation reason stated in the owning specification.

## Source and specification shape

```text
src/nand2linux/rtl/{core,ls,other}/n2l_<name>.sv
src/nand2doom/rtl/{core,ls,other}/n2d_<name>.sv
src/common/rtl/n2a_<name>.sv
wiki/src/<project>/<block>/HAS.md
wiki/src/<project>/<block>/DV.md
```

| Location | Contents |
| --- | --- |
| Linux/Doom `rtl/core/` | CPU pipeline, decode, execute, registers, core control |
| Linux/Doom `rtl/ls/` | caches, TLB, MMU, memory controllers, all load/store logic |
| Linux/Doom `rtl/other/` | peripherals, board integration, packages, compositions without a clearer owner |
| Other projects | `src/<project>/rtl/<block>/` |
| `fpga/` | constraints |
| `src/<project>/dv/<block>/` | project tests, models, fixtures, simulation-only compositions |
| `src/common/dv/<block>/` | common verification |

Each project's layout page owns its exact file map. A wiki block is one
coherent subsystem (`core`, `uart`, `vga`) and may hold several modules. Its
HAS states requirements, interfaces, clocking, reset, consumers,
decomposition, state, timing and invariants; the
[wiki BKM](bkm_wiki.md#page-set) owns the page set.

Search `src/common/` and existing contracts before adding project-local
RTL. Move a block to `common` only with a project-neutral interface, at least
one real consumer and common behavior tests. Address maps, timing policy and
board policy stay in thin project wrappers.

## SystemVerilog rules

- Synthesizable modern SystemVerilog (`logic`, `always_comb`, parameters,
  enums, packed structs, arrays, generate) where clear; types follow
  [packages](#types-and-shared-constants-live-in-packages).
- Explicit widths, signedness and sized constants; visible extension,
  truncation and comparison intent.
- Total combinational logic (defaults, every branch, no latches); one owner
  per piece of state.
- Explicit ports and named connections; interfaces only for a real shared
  contract.
- Small modules; comments explain protocol, timing, invariants or tradeoffs.
- Local assertions where they speed fault localization, simulator-neutral.

### Types and shared constants live in packages

- Every product-RTL `typedef` (struct, enum, union, scalar alias) is declared
  in a package (`*_pkg.sv`), never in a module.
- A constant or parameter default used by more than one module lives in a
  package. A module-local `localparam` is fine for a value derived only
  inside that module (for example a width from its own parameters).
- Package hierarchy:
  - one project package for project-wide types and constants (`n2l_pkg`);
  - subsystem packages for subsystem contracts (`n2l_cache_pkg`,
    `n2l_sdram_pkg`, `n2l_boot_dma_pkg`, `n2l_hostbridge_pkg`), adding one
    such as `n2l_mem_pkg` or `n2l_uart_pkg` when a block needs its own;
  - `src/common/rtl/*_pkg.sv` only for a project-neutral contract with a real
    consumer, under the [reuse rules](#source-and-specification-shape) and
    `AGENTS.md`.
- Packages cannot see module parameters. Preferred form for a struct field
  sized by one (for example a slot vector sized by `SLOT_COUNT`): split it out
  of the packaged struct into its own register beside it, with the same reset
  value; the rest stays one packaged struct.
- A subsystem may add a type-only package (types; no constants or functions)
  for blocks compiled in closures that do not list its main package, because
  pulling the main package in adds unused-parameter lint there. Examples:
  `n2l_boot_types_pkg` beside `n2l_boot_dma_pkg`, `n2l_ps2_pkg`,
  `n2l_mc_types_pkg`, common `n2a_types_pkg`, and nand2doom's
  `n2d_core_types_pkg`, `n2d_ls_types_pkg` and `n2d_types_pkg` beside
  `n2d_core_pkg` and `n2d_pkg`.

**Parameter-dependent exception.** A whole typedef may stay module-local
only when splitting cannot apply. SystemVerilog has no synthesizable
parameterized package: the parameterized-class form
(`pkg::geom#(W)::t_tag`) is rejected by Quartus Lite 25.1 (error 10170) and
unsupported by Verilator 5.052, so it is not used. The exception holds only
while **all** are true:

- real instances or tests set the parameters to more than one value, so a
  fixed-width package type would need one copy per geometry;
- splitting would dissolve the type: most fields follow the parameters and
  the record is handled as a unit (for example staged through a pipeline), or
  it is a width alias used by such records;
- the type is used only inside that module (ports keep explicit `logic`
  widths or package types);
- its declaration names a module parameter or localparam, directly or via
  another excepted type of the same module.

Each excepted type is listed by file and name with a reason in the checker's
`PARAMETER_TYPEDEF_EXCEPTIONS` (a reviewed change); the `module-typedef` rule
rejects any other typedef outside a package, and the pre-rule inventory is
empty ([checker spec](../tools/style/SPEC.md)). A type failing any condition
is split or moved to a package. A parameter no instance or test overrides
never qualifies: the type moves to a package and the module drops the
parameter (for example `n2l_mc_types_pkg::t_mc_read_queue_entry`). Current
exception: `n2l_cache_pipe` (lookup-pipe, tag-set and line-write records
follow the D-cache and I-cache geometries).

### Registers: blocking next-state plus canonical macros

Product RTL has no clocked process of its own. Every register is one call of
a canonical form from `src/common/rtl/macros.vh`, with its next value
computed by blocking assignments in `always_comb` or `assign`:

```systemverilog
always_comb begin
  count_d = count_q + 1'b1;
  if (count_q == LAST) count_d = '0;
end
`N2A_DFF_RST(count_q, count_d, clk_i, reset_i)
```

| Need | Form |
| --- | --- |
| Single register | `N2A_DFF`, `_EN`, `_RST`, `_RST_VAL`, `_RST_EN`, `_ARST_VAL`, `_ARST_EN`. Group a state machine's registers into one packed struct with an explicit reset constant when that clarifies ownership and reset. |
| Asynchronous reset | `_ARST_*` forms; never convert between asynchronous and synchronous reset. |
| Register array (palette, table, small buffer) | `N2A_DFF_ARRAY_EN` / `N2A_DFF_ARRAY_RST_EN` with a full named next-state array. Generated banks declare real current/next arrays in the bank scope and keep consumers; never pass an indexed slice of a larger array. `_RANGE` forms give explicit bounds on named arrays, not a named-operand exception. |
| Inferred memory | one `N2A_MEM_WRITE*` and one `N2A_MEM_READ*` process per port, array read inside the macro; in an asynchronous-reset domain the write port is `N2A_MEM_WRITE_ARST_GATED` (gates the write, never clears storage). Never use register-array macros or a combinational whole-memory next state: that destroys RAM inference and is a backend change. |

- No macro hides a process body, event expression or several unrelated
  registers. A new form enters the common header only for a repeated, narrowly
  specified idiom with a common test. `N2A_NBA` and `N2A_COMPAT_*` are
  transition-only and are checker violations at product call sites.
- Conversions preserve cycle, pulse, reset priority, enable and old-value
  semantics. Token comparison after a next-state rewrite is not proof; the
  block's focused Verilator test is.

### Named macro operands

At non-assertion macro call sites, declare each value or control term first
and pass its name: a separate `assign` for a combinational term, or an
existing blocking `always_comb` result. Names state purpose, stage and
polarity, not temporary numbers. The rule covers register, memory and other
non-assertion macros in every project, including common blocks, board
wrappers and DV call sites; it applies to the caller's arguments, not the
macro's implementation.

- Arguments are plain signal names, named (including package-qualified)
  constants or literals. No Boolean logic, comparisons, arithmetic, casts,
  concatenation, replication, function calls or ternaries. Extract even
  slices, struct fields and indexed values (`bus[7:2]`, `request.valid`,
  `data[index]`). An expression constant is a typed `localparam`, not a
  runtime net. Strings, macro labels and type names keep their argument roles.
- **Exempt:** assertion macros (`N2A_ASSERT*`) keep inline conditions,
  properties, sampled-value functions and history expressions; the
  [assertion contract](#assertions) governs them. `N2A_UNUSED_BITS(NAME, BITS)`
  (lint-only) accepts explicit slices and concatenations for `BITS`, since
  naming the discarded bits is its contract; this relaxes nothing else.
- Destination and memory arguments name the real state or storage. Never add
  a combinational memory copy, extra register or extra driver to get a name.
  For an indexed bank, declare bank-local in its generate scope and keep its
  ports and consumers. A selected register destination needs a reviewed
  state-ownership refactor, not a shadow `assign`.
- Extraction preserves width, signedness, four-state behavior, old-value
  sampling, reset/enable priority and latency. Size named arithmetic or cast
  results for the original context; naming adds no pipeline stage. Memory-port
  refactors still need the owning behavioral check (read-during-write,
  enable, reset).

Avoid:

```systemverilog
`N2A_MEM_WRITE(burst_bytes, clk,
    rx_data && rx_index_Q1H < 11'd256 && rx_index_Q1H[1:0] == 2'(lane),
    rx_index_Q1H[7:2], bulk_rx_byte)
```

Prefer, in the bank's generate scope (existing 64-entry byte bank, generate
index `lane`; `clk` and `bulk_rx_byte` already name signals):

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

The checker does not enforce this rule yet: review new or changed call sites,
without reclassifying the inventory as clean or rewriting unrelated RTL.

### Nets, functions, and diagnostics

- Ordinary signals are `logic` with a separate `assign`; no `wire`, `reg` or
  declaration-time assignment. A true resolved bidirectional bus (for example
  SDRAM data pins) keeps `tri`/`inout` and is listed with its owner in the
  checker's resolved-net inventory.
- No module-local `function` or `task`. Pure reusable helpers live in the
  owning project package (or common when shared) with explicit parameters; a
  helper with a hardware interface is a module. Neither adds latency,
  registers or rename-only wrappers.
- No `` `ifdef``/`` `ifndef SYNTHESIS`` in product RTL. Simulation/synthesis
  selection lives only in the canonical macro headers; vendor versus
  behavioral memory or PLL selection belongs to its shared backend boundary.
- `N2A_ASSERT_PARAM(label, condition, message)` at module scope validates
  parameters (always present; `initial $fatal` label, message, time-zero
  rejection).
- `N2A_MEM_INIT_FILE(mem, file)` loads a hex image and stays in synthesis; it
  is a block-spec contract, never a diagnostic to hide or a reason to reset
  storage.
- Simulation-selected images and knobs inside a parameter-selected simulation
  branch use `N2A_MEM_INIT_PLUSARG`, `N2A_PLUSARG_INT` and
  `N2A_PLUSARG_CHOICE2`. Splitting one combined knob task into separate forms
  changes time-zero delta ordering: the consumer proves values are stable
  before first use or keeps the combined initialization.
- Packed structs group cohesive request/control and response/status bundles.
  Clocks, resets and pins stay explicit ports; no mixed-direction bags, and no
  copies of a project's types in common without a real shared contract.

### Assertions

All assertions come from `src/common/rtl/assertion_macros.vh`; product RTL has
no raw `assert`, assertion process or synthesis guard around one. The form
never changes the original inclusion, sampling class or severity:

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

Never replace a default action or `$error` with `$fatal`, rewrite a
procedural check as a concurrent property (active-region and preponed
sampling differ), fold a nested `if (guard)` into `!guard || x` (not
four-state exact), or drop an unguarded assertion to use a macro. An
assertion whose event control no form covers is documented in the owning spec
and raised to the common owner, not approximated.

### Style gate

`python3 tools/style/rtl_style.py check --project <projects>` is the fast
lexical gate for its enumerated rules (named operands still need review);
`inventory` reports every project without failing. Mechanical moves and pure
renames also use token/expansion equivalence and source-list checks. Record
the tool version and exact warning applicability; a fatal-warning exit is not
a warning-clean PASS. Behavioral memory or controller changes are separate
work, never inferred from a filename or macro refactor.

## Clock, reset, and timing

The default clock is 25 MHz (40 ns). Prefer simplicity and easy closure over
speculative pipelining or frequency work. Another clock domain needs an
explicit interface need, an owning spec and documented CDC behavior. Each
module documents reset polarity, synchronous or asynchronous assertion,
release and reset values. Prefer clock enables to fabric-generated clocks; no
signal crosses a domain without a specified synchronizer or protocol.

## Compatibility and verification

Verilator is the only RTL simulator. RTL lints and compiles without warnings
under the configured policy, and its focused Python test passes. No
Questa-only constructs, Quartus-generated simulation models or pragmas that
change simulated behavior. FPGA-bound RTL must synthesize in Quartus, which
does not replace behavioral verification. Method: [Python DV](bkm_dv.md);
FPGA boundaries: [FPGA BKM](bkm_fpga.md).
