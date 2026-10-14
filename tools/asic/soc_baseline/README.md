# Full-SoC admission and timing

This neutral helper supports the [same-RTL baseline contract](../../../wiki/experiments/asic-floorplans/CONTRACT.md)
under [issue #593](https://github.com/amichai-bd/nand2anything/issues/593), with
bounded physical admission in [issue #601](https://github.com/amichai-bd/nand2anything/issues/601).
It does not modify the existing ASIC runner or its #582 foundation.

`bindings.py` proves a bounded structural fact: selected retained logical
register bits in a flattened technology-mapped Yosys JSON resolve to actual
sequential Liberty pins with specified clock roots. It records all selected
bits, including explicit mapped constants and exact wire/register aliases.
It rejects fuzzy names, missing/width-changed records, unsupported combinational
or sequential mappings, multiple drivers, unknown values, incorrect clocks,
collapsed/bypassed synchronizers, and unexpected asynchronous-input fanout.
A successful binding is not RTL equivalence, a CDC proof, timing closure, or
an independent review.

## Invocation

```sh
python3 -B tools/asic/soc_baseline/bindings.py \
  --mapped-json workdir/run/mapped.json \
  --mapped-verilog workdir/run/mapped.v \
  --liberty /path/to/pinned/standard-cells.lib \
  --liberty /path/to/pinned/each-required-memory.lib \
  --contract workdir/run/binding-contract.json \
  --output-dir workdir/run/binding-001
```

Use JSON and Verilog from the same synthesis image. One supported way is to
read the exact final Verilog with Yosys and its exact Liberty cell definitions,
then `write_json` without optimizations. The receipt hashes both files, every
Liberty input, and the contract. It cannot itself establish that separately
supplied JSON and Verilog describe the same image; this remains an explicit
qualification condition, and the common OpenSTA constraints must verify exact
pin existence against the linked Verilog. Use a fresh output directory so a
failed rerun cannot leave an old successful result under the current tag.

The JSON must be flattened and fully technology mapped, with a Liberty view
for every cell. Timing binding supports scalar one-bit D flip-flops whose
Liberty `ff` has a literal clock, direct next-state data pin, and simple async
controls. Exact buffer/inverter chains and inverted-Q implementations are
traced with polarity. Latches, scan next-state expressions, arbitrary logic on
a purported state net, undeclared vector cell pins, and unresolved internal cells are
blocked instead of guessed.

## Exact selector contract

```json
{
  "schema": "n2a-soc-timing-binding/1",
  "top": "my_core",
  "bindings": [
    {
      "key": "uart_first_d",
      "kind": "d",
      "clock": "clk",
      "pin_count": 1,
      "signals": [{"net": "uart.rx_meta", "width": 1}]
    },
    {
      "key": "uart_second_d",
      "kind": "d",
      "clock": "clk",
      "pin_count": 1,
      "signals": [{"net": "uart.rx_sync", "width": 1}]
    }
  ],
  "chains": [{"first": "uart_first_d", "second": "uart_second_d"}],
  "fanout_checks": [{"port": "rx", "allow_bindings": ["uart_first_d"]}]
}
```

- `kind` is `q`, `d`, or `async`, all selected from the logical state net.
  `q` yields the actual retained flop output, `d` its actual data input,
  and `async` its unique asynchronous control. OpenSTA startpoint constraints
  must resolve Q provenance to its single-bit register cell or clock pin;
  flop Q pins themselves are not valid OpenSTA `-from` startpoints.
- `width` is mandatory and is the complete retained vector width.
  Optional `indices` selects exact declaration indices; Yosys `offset` and
  ascending-range `upto` are honored. An omitted list selects all bits.
- `clock` names the exact top-level scalar input, tracing only identity or
  inversion; `edge` defaults to `rise` and may be `fall` explicitly.
- Constants fail unless `allow_constants: true` is present. Even then at least
  one sequential pin must remain. Each constant is evidence about the mapped
  image, not independent proof that synthesis preserved required RTL state.
  `pin_count`, when supplied, checks the distinct retained pin count.
- Each chain checks distinct first/second cells, the same destination clock,
  polarity-correct first-Q-to-second-D connectivity, and exclusive first-stage
  fanout. Multiple signals in a group are matched in declaration order.
- Each asynchronous input fanout check compares the complete conservative
  combinational fanout endpoint set with the exact binding pins plus optional
  `allow_ports`. Both unexpected and missing endpoints fail. All sequential
  controls are endpoints, including clock and asynchronous pins.
- Optional `sources` entries contain `path` and `sha256`; each source hash is
  verified before binding. Use this for reviewed packed-record definitions.

Packed struct selectors must be derived from the owning source declaration,
not inferred from a net name or a guessed range. Constant/alias reduction and
all unsupported/missing witnesses must be reported in the baseline evidence;
never widen an exception to avoid a binding failure.

## Outputs and validation

`binding-receipt.json` contains every selected logical bit, actual pin/cell,
clock trace, polarity, explicit constant/alias evidence, topology checks and
input hashes. `bindings.tcl` sets `::n2a_pin_bindings` using quoted literal
names without executable substitution. No false path, multicycle, disabled
arc, or exception is created by this helper.

Focused tests are independent of EDA installation and finish in under a
second on ordinary hosts:

```sh
python3 -B -m unittest tools.asic.tests.test_soc_timing_bindings -v
```

## Source-derived profiles and alias preservation

```sh
python3 -B tools/asic/soc_baseline/profiles.py n2d --root . \
  --output workdir/run/n2d-contract.json
python3 -B tools/asic/soc_baseline/preserve.py emit \
  --contract workdir/run/n2d-contract.json \
  --output workdir/run/n2d-preserve.tcl
```

Use `n2l` similarly. Profiles parse the actual common JTAG packed typedefs,
including enum width and declaration order. Linux mailbox widths and VGA reset
constants also come from their owning source. The generated contract hashes
those sources and lists all exact selectors; it does not infer field offsets
from mapped names. Both whole-vector and exact bit-blasted names are supported
only when explicitly allowed by `layout: "vector_or_bits"`. A missing selected
bit remains a blocker, even if a similarly named net exists.

Source the generated hook through ORFS `SYNTH_CANONICALIZE_TCL`, after any ROM
initialization hook and before the standard `opt_clean -purge`. It flattens the
design, asserts exactly one wire per literal selector, dumps just these wires,
verifies every width and source/contract hash with `preserve.py verify`, and
sets `keep=1` on those wire aliases. It preserves provenance through alias
cleanup/bit splitting without changing RTL logic or creating timing exceptions.
Doom has ten such vectors; Linux has twenty-five, including the two VGA
synchronous-reset witness nets. There are no wildcard keep selectors, global
keep attributes, guessed anonymous-register names, or optional missing wires.
The emitted hook embeds the helper/contract paths; retain them for the run or
regenerate the hook in the final integration checkout.

The first real Doom mapped image demonstrated why the hook is required:
ordinary `opt_clean -purge` removed root-reset/UART/JTAG-reset aliases while
bit-blasting surviving JTAG records. The binder rejected this image at missing
`u_reset.stages_q` rather than guessing anonymous flops. Re-run synthesis with
the common preservation hook to establish the required provenance.

Linux VGA second-stage registers have synchronous reset muxes. Their chain
contract names the exact reset net and source-derived per-bit reset values.
The binder evaluates the mapped Liberty Boolean cone for every first-stage
state/reset combination, proves the inactive-reset first-Q/second-D relation
with correct inverted-Q polarity and the asserted-reset value, and rejects any
extra unbound port/state input. This does not weaken the first-stage exclusive
fanout check. Declared Liberty memory buses are supported as sequential
boundaries for connectivity; macro outputs are never accepted as simple FF
witnesses.

Additional focused suites:

```sh
python3 -B -m unittest tools.asic.tests.test_soc_timing_bindings \
  tools.asic.tests.test_soc_timing_profiles tools.asic.tests.test_soc_timing_preserve -v
```

## Common reference timing inputs

`reference/common.tcl`, `reference/n2d.sdc`, `reference/n2l.sdc` and
`reference/coverage.tcl` are the neutral proposed baseline conditions. Source
qualified `bindings.tcl` before the relevant SDC; missing pin mappings block
constraint loading. The reference is a **padless-core comparison**, not a
board, package, pad-ring or tapeout signoff contract.

Conditions are explicit: ns/pF, 0.100 ns min/max input slew, 0.050 pF min/max
output load on every output bit including clock/OE/constants, 0.200 ns setup
and 0.100 ns hold uncertainty. Primary external clock source latency is zero
in both early/late analysis. Final physical timing must read extracted
parasitics and propagate clocks; generated output-clock latency is not forced
to zero. The external PLL, TAP, pads, level shifters and package are outside
the digital core and need separate qualification. The nominal load models the
core-to-pad interface, not the real SDRAM/DAC/board load.

The authoritative starting points are the
[Doom board SDC](../../../src/nand2doom/fpga/n2d_de2_115.sdc),
[Linux board SDC](../../../src/nand2linux/fpga/n2l_de2_115.sdc),
[Linux memory timing specification](../../../wiki/src/nand2linux/platform/MAS.md),
and [common JTAG contract](../../../wiki/src/common/jtag/HAS.md).

| Item | Reference |
| --- | --- |
| Doom clocks | Core 25 MHz; JTAG 10 MHz; inverted 25 MHz SDRAM/VGA forwards |
| Linux clocks | Core/pixel 25 MHz; mem 100 MHz aligned 4:1; device 100 MHz at -3 ns; DAC +20 ns; JTAG 10 MHz |
| Doom SDRAM | Input 1.5..7.0 ns; output -1.8..2.8 ns |
| Linux SDRAM | Input 1.7..7.0 ns; output -1.8..2.5 ns |
| RGB | Output -2.0..0.7 ns against the forwarded DAC clock |
| Neutral TAP | All TDI/IR/control inputs 0..10 ns after falling TCK; TDO output 0..10 ns against rising TCK |
| Asynchronous/status inputs | Reference envelope 0..1 ns, with narrow named first-stage/root-reset exceptions |
| Slow/status/serial outputs | 0..10 ns; Linux HS/VS preserve the board's 0..0 ns budget |

Linux PLL outputs enter on physically disconnected core input ports. Declare
these primary clocks with the specified shared phase epoch; generating a clock
from one disconnected input to another produces OpenSTA warning 1062 after
propagation. Generated clocks are used only on actual output-forwarding paths.
The pixel interface retains its asynchronous-safe CDC intent but the nominal
physical clock phase is explicit; only named first-stage pins are cut, so an
unexpected CPU/pixel path cannot disappear in a broad clock group. For the
portable dual-clock VGA storage implementation, CPU-write/pixel-read
standard-cell paths remain timed. Arbitrary-phase memory/CDC behavior needs
separate verification; nominal related-clock STA does not prove it.

Existing protocol exceptions remain narrow and common to all entrants:
JTAG command max 80/min 0 ns and response max 100/min 0 ns; Linux registered
`request_q` setup/end 4 + hold/end 3; aligned `xdom_hold_view` setup/start 4 +
hold/start 3; SDRAM DQ input setup/end 2 with **no hold multicycle**. DQ retains
the 13 ns setup and next-beat +3 ns hold relationships. Non-exempt phase,
reset-release, quiesce and pending controls remain at their actual 10 ns
requirement. Root external reset cuts terminate only on the two root reset
synchronizer async controls; stage-two data and downstream recovery/removal
remain timed. The board's named JTAG first-stage reset exceptions are retained;
second-stage recovery/removal is not cut. No case analysis disables functional
modes, and no timing arcs are disabled.

Logical IO inventories are Doom 30 inputs/60 outputs (90 terminals) and
Linux 51/172 (223). Recombining split DQ into bidirectional pads would reduce
these simple signal counts to 73/190, before supply/ground, test/TAP, PLL, ESD,
DAC replication and package requirements. DQ OE receives the DQ output budget;
real pad enable/disable and bus-turnaround timing remain separate. Board
external budgets are transplanted as common core reference assumptions with
zero extra pad delay, not measured ASIC pad performance. Do not reuse prior
FPGA pad-to-D measurements as ASIC evidence.

`coverage.tcl` emits named report sections to captured STA stdout (several
OpenSTA report commands do not support `>` redirection) and writes expanded
SDC plus port/binding inventories under `::n2a_report_dir`. The integration
runner must parse coverage and all violation classes fail-closed. OpenSTA
`check_setup` reports exactly two forwarded-clock outputs as missing **data**
output delays/unconstrained data endpoints: Doom `sdram_clk_o,vga_clk_o`, Linux
`DRAM_CLK,VGA_CLK`. These must be published as exact clock-role exclusions
with generated-clock/latency evidence, not described as an unqualified zero
unconstrained count. Do not add fake self-referenced data delays to silence
them. Every other missing delay, unclocked endpoint, multiple clock, loop or
missing generated-clock path blocks qualification. Setup/hold, recovery/
removal, pulse width and Liberty electrical limits all remain reportable.

The proposal SDCs were command/clock/port tested in installed OpenSTA 3.1.0 on
synthetic exact-interface SG13G2 FF fixtures. This is command compatibility
and reference inventory evidence only; full mapped product binding and
integrated timing must be established by the parent baseline qualification.

## Fail-closed mapped report evaluation

`evaluate.py` evaluates the **15 ordered sections** emitted by the checked-in
`reference/coverage.tcl`. The mapped stage is
`synthesis_mapped_ideal_clocks_no_parasitics`; physical reports additionally
require the [producer admission](#physical-report-producer) below. A successful evaluation does not
qualify extracted RC, CTS, physical timing closure, pads, or tapeout. A failing
prelayout timing result remains useful negative evidence and does not by itself
invalidate constraint coverage.

Capture complete merged stdout/stderr from the STA process and its actual exit
status separately. The producer must print its completion marker only after
sourcing `coverage.tcl` and writing the expanded SDC. The existing recovery
producer prints `N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE n2d` (or `n2l`). Supply
that exact marker explicitly; it is never inferred from an absence of errors.

```sh
python3 -B tools/asic/soc_baseline/evaluate.py \
  --project n2d \
  --report workdir/run/n2d-sta.log \
  --expanded-sdc workdir/run/n2d-sta-001/expanded_reference.sdc \
  --stage synthesis_mapped_ideal_clocks_no_parasitics \
  --expected-completion 'N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE n2d' \
  --exit-status-file workdir/run/n2d-sta-exit-status.txt \
  --input workdir/run/run-sta.tcl \
  --input workdir/run/n2d-sta-001/port_roles.tcl \
  --output workdir/run/n2d-timing-evaluation-001.json
```

Use a fresh output path; existing receipts are never overwritten. Instead of
an exit-status file, `--exit-status INTEGER` is accepted when the caller owns
the process result. Never substitute the evaluator's exit status for STA's.
Repeat `--input` for producer/netlist/binding/Liberty provenance inputs that
must be retained in the receipt. The evaluator always SHA-256 hashes the exact
parsed report and expanded SDC, its implementation, the packaged report and
reference constraints, and the exit-status file when supplied. Explicit stage,
completion and status arguments have their own canonical JSON hash. Hashes
identify supplied bytes; they do not prove that a producer used those bytes.
Keep the run's source/netlist/library/binding qualification alongside the
receipt, including the exact producer that sourced this report protocol.

The JSON has three distinct verdicts:

- `execution`: complete, ordered, unique, non-nested report framing; explicit
  completion and scope; zero process exit status; no unexpected diagnostics.
- `coverage`: exact project IO/clock inventory, fixed reference periods/phases
  normalized to ns (only numeric display-rounding tolerance), and generated output-clock
  witnesses; only the two documented clock-role coverage exclusions above;
  expanded SDC and intrinsic disabled-edge evidence. Diagnostics anywhere in
  stdout, including inside timing reports, block qualification. Only the exact
  two warning blocks in `coverage.rpt`, with their exact ports, are permitted.
- `timing`: finite WNS/TNS in the explicitly reported time units; complete
  full-path and endpoint-summary evidence; and every `VIOLATED` event. Timing
  is `fail` for a valid negative result, or `blocked` if its evidence is
  incomplete/unrecognized. Invalid execution/coverage also blocks this verdict.

The process exits 0 only when all gates pass, 1 for a written failing/blocked
receipt, and 2 for invalid CLI/input/IO or an existing receipt path. An empty
violators or disabled-edge section is valid; absent section markers are not.
Setup, hold, clock and endpoint reports must contain affirmative evidence.
Missing, duplicate, reordered, nested or incomplete sections and a missing,
repeated, early or nonterminal completion marker cannot pass.

Every report occurrence is counted, with section/line evidence; repeated paths
in full, endpoint and violator reports are **not unique physical violations**.
Full path records retain startpoint, endpoint, max/min type, path group,
launch/capture clock classes, and signed slack. Recovery/removal and clock
gating setup/hold are classified from their actual path annotations, not
from a generic setup/hold label. Endpoint summaries provide max/min delay
envelopes; they cannot independently distinguish recovery/removal. Native
verbose pulse-width and minimum-period checks and slew/capacitance/fanout
checks are counted separately. Unknown violation formats are retained and
block qualification. OpenSTA can print a max-fanout `Slack (VIOLATED)` row
without its numeric slack; this still counts and fails, with `slack: null`.
No numeric value is invented. The run's pinned OpenROAD/OpenSTA version belongs
in its producer provenance; a moving upstream source branch is not a format
qualification receipt.

The expanded-SDC audit accepts only the bounded declarative `write_sdc`
command subset used by these reference constraints. It rejects executable
helper/source commands, `set_disable_timing` and `set_case_analysis`; it does
not interpret Tcl or certify every exception's semantics. Disabled-edge
reports preserve intrinsic constant-tied arcs and the explicit
`timing_enable_preset_clear_arcs` reason. Unknown/user-disabled reasons block
coverage. This distinction does not mask downstream recovery/removal checks.

Focused tests include positive explicit fixtures for both projects, isolated
pulse/period/gating failures with clean WNS, omitted numeric fanout slack,
unknown checks, diagnostics in every section, framing/completion/status
mutants, finite units/metrics, prohibited SDC commands, and negative WNS with
valid coverage:

```sh
python3 -B -m unittest tools.asic.tests.test_soc_timing_evaluate -v
```

## Physical report producer

`placed_ideal_clocks_no_parasitics` remains the default. The separately selected
`placed_propagated_clocks_placement_rc` requires schema 4. The
[owning contract](../../../wiki/experiments/asic-floorplans/CONTRACT.md#common-placed-stage-evaluation)
fixes common conditions, proof boundaries and separate qualification gates.
`physical.py` emits `n2a-soc-physical-stage/2` for an unchanged signal graph:

```sh
python3 -B tools/asic/soc_baseline/physical.py \
  --prepared workdir/baseline/inputs --database workdir/entry/placed.odb \
  --mapped-verilog workdir/baseline/1_2_yosys.v \
  --binding-receipt workdir/baseline/binding/binding-receipt.json \
  --tool-identity workdir/baseline/tool-identity.json \
  --baseline-evidence workdir/baseline/qualification.json \
  --output workdir/entry/physical-evaluation --timeout-seconds 1800

python3 -B tools/asic/soc_baseline/evaluate.py \
  --project n2d --stage placed_ideal_clocks_no_parasitics \
  --report workdir/entry/physical-evaluation/physical.log \
  --expanded-sdc workdir/entry/physical-evaluation/expanded_reference.sdc \
  --physical-receipt workdir/entry/physical-evaluation/physical-stage.json \
  --exit-status-file workdir/entry/physical-evaluation/physical-exit-status.txt \
  --expected-completion 'N2A_PHYSICAL_REFERENCE_STA_COMPLETE n2d' \
  --output workdir/entry/physical-evaluation/timing.json
```

Use `n2l` with its own prepared inputs. `--baseline-evidence` may repeat; those
files retain qualification/composition context and do not themselves prove
logical qualification. Tool identity contains path/SHA-256 `components` for
`yosys_launcher`, `yosys_binary`, `openroad_launcher`, `openroad_binary`.
Launchers must resolve to the actual PATH tools. Retain the complete output
and input files for verification; receipts contain exact paths, lengths and
hashes. Existing output directories are rejected. A changed source/helper/view
requires a fresh prepared bundle, not an update of an old successful receipt.

The finite original Yosys readback performs no optimization and must reproduce
the supplied binding JSON exactly, including bit identity. Binding contract
semantics must equal the admitted prepared contract; the existing strict
binder recomputes its entire result and Tcl. Two fresh OpenROAD processes
independently load the mapped reference and actual ODB, admit the sole common
SDC and reject retained constraints. Schema 2 compares signal exports and
used-master signatures exactly. Physical observations check placement, signal
IO coverage, clocks, parasitics and ordinary/special signal wires. API ambiguity
or unsupported geometry fails closed; PG special wires are permitted.

For bounded graph changes, invoke `physical_preservation.py` with the same
arguments and a fresh output directory. It emits `physical-preservation-stage.json`
with `n2a-soc-physical-stage/3`; give that receipt to the same evaluator. Two
additional fresh serial processes read the actual `physical.v`: no-opt Yosys
candidate JSON and candidate-linked pinned LEFs. Candidate used-master geometry
must match the ODB. The producer derives the proof lock from verified original
JSON, candidate JSON, prepared contract, ordered Liberty inputs and admitted
macro models. `preserve_graph.py` recomputes the complete proof; supplied PASS
or self-consistent substituted inputs cannot bypass it. Schema 2 stays strict
and cannot accept a relabelled schema 3 or 4 receipt. Common-lock and receipt
stages must agree exactly.

The proof contracts identity buffers and constants, checks same-instance
combinational functions with at most eight scalar inputs, and admits removal
only of dead combinational logic. Ports, sequential/macro instances and masters,
initial state, connectivity, protected witness identity/polarity and binding Tcl
must survive. Retiming, cloning, arbitrary remapping, new nontransparent logic,
tri-state/inout, unsupported functions, floating/multiple drivers, X/Z and loops
fail closed. Physically represented constant drivers must survive ODB export;
the readback never reconstructs lost constants or guesses renamed witnesses.
The helper proof alone marks `qualified_physical_stage=false`: only complete
producer composition can admit a physical stage, and timing remains separate.

For the propagated-clock/placement-RC stage, use `physical_preservation.py`
with `--stage placed_propagated_clocks_placement_rc`; pass the same stage to
`evaluate.py`. This emits `n2a-soc-physical-stage/4`, with the unchanged full
preservation proof. `physical.py` remains the ideal-only schema 2 entry point.
The fresh physical process additionally writes `physical-common.sdc`,
`physical-rc-before.tsv` and `physical-rc-after.tsv`. The pinned native observer
maps every signal net/driver to its exact ODB object. Before propagation and
estimation, no PI may exist; afterward every connected net has one driver and
four finite nonnegative rise/fall/min/max PI triples. Inventories must match,
and their driver count must equal the unchanged physical-facts observer.
Single-pin nets remain inventoried. All admitted clocks must be propagated;
ordinary/special signal routes and ODB extracted RC remain forbidden. The
native extracted-annotation count alone does not establish placement PI.

The pre-propagation common SDC must equal the independently loaded reference
byte-for-byte. Removing exactly one native propagation command for each
admitted clock must reproduce that same SDC; no other normalization or clock,
IO, reset/CDC exception or budget change is admitted. Missing/partial PI,
retained PI, cross-labelled stages, wrong RC views and altered constraints fail
closed. This stage observes clock/RC state, not CTS topology or timing closure.

Preserve full producer failures and null/unmeasured metrics. Negative WNS or
any classified violation yields timing failure after valid admission/coverage.
Do not infer route, full-grid PG, extracted timing, DRC/LVS or signoff from
placement or either report stage. Run with an external whole-process-group
RAM/reserve/time/cancellation guard sized to measured product use. Corrected
historical Doom evaluation peaked near 0.87 GiB; a small unit-test bound is
insufficient for full-product strict rebinding.

### Physical verification ownership

Pure-Python suites require no EDA installation:

```sh
python3 -B -m unittest tools.asic.tests.test_soc_timing_evaluate \
  tools.asic.tests.test_soc_physical_evaluate \
  tools.asic.tests.test_soc_physical_preservation \
  tools.asic.tests.test_soc_physical_placement_rc \
  tools.asic.tests.test_soc_physical_preservation_graph -v
```

These cover synthesis compatibility, stale and self-consistent wrong binding
receipts, prepared-contract drift, finite invocation/completion, actual stage
facts, retained exceptions, all report sections, schema relabelling, forged or
swapped proof inputs/results, changed master geometry and unsupported graph
transformations. Placement-RC controls cover complete finite PI, retained/partial
PI, clock propagation, common SDC equality, RC-view drift and schema/lock
cross-labels. Synthetic witness mutations are not native partial-annotation
experiments. Tiny actual Yosys/ODB controls additionally establish escaped
witness export, special signal-wire rejection, allowed PG geometry and changed
master-width detection. Corrected historical full-Doom schema 2 evidence accepts
execution/coverage but fails timing. Its original receipts are immutable;
each current prepared/helper/evaluator closure needs its own admitted product
evidence. Native protocol fixtures exercise CTS/hold identity preservation and
complete schema 4 reporting but do not qualify a product source. None replaces
common baseline qualification.
