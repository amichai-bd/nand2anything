# Common reset, scalar CDC, and macro microarchitecture

## Reset synchronizer

`n2a_reset_sync` contains a visible `STAGES`-bit shift register held by one
`N2A_DFF_ARST_VAL` form whose next value is the blocking shift. Assertion of
`async_reset_i` asynchronously fills every stage with `1`. On each rising
`clk_i` edge after assertion is removed, stage zero captures `0` and every
higher stage captures its predecessor. `reset_o` is the final stage, so the
default two-stage instance releases on the second destination rising edge.

The stage vector carries Intel `altera_attribute` synchronizer identification
(`SYNCHRONIZER_IDENTIFICATION FORCED`). Quartus does not recognize the
Xilinx-style `ASYNC_REG` attribute, so that redundant attribute is omitted;
the explicit stage topology remains portable to Verilator. The module uses an internal
legal minimum width only so an illegal `STAGES` value produces the intended
elaboration-time `$fatal` instead of a tool-dependent negative range. No
consumer observes the internal stage vector.

## Scalar level synchronizer

`n2a_cdc_bit_sync` uses the same explicit shift topology and register form.
Active-high
`reset_i` asynchronously loads all stages with `RESET_VALUE`. Stage zero
samples `async_i`; later stages sample only the preceding stage; `sync_o`
comes only from the final stage. The default two-stage instance therefore
publishes a stable new input level after two destination rising edges.

The asynchronous input must be a level, not a pulse whose width may be shorter
than a destination clock period. A source transition near a clock edge can
delay which edge captures the level; the functional contract does not promise
a fixed phase relationship to the asynchronous transition. The first stage is
never routed to protocol logic.

## Parameter failures

Both modules require `STAGES >= 2`. `N2A_ASSERT_PARAM(g_invalid_stages, ...)`
issues `$fatal` at simulation start with the module and parameter requirement
in the message; the label and message equal the former generate block. The internal storage remains syntactically legal for all parameter
values so Verilator reaches that diagnostic deterministically.

## Macro implementation

Concurrent assertion macros expand to named `assert property` statements
sampled on the given positive clock edge. Reset-aware forms use active-high
`disable iff`. The fatal family calls `$fatal` so the simulator returns
nonzero; `N2A_ASSERT_PROPERTY*` keep the default action; the error family
calls `$error` and continues. Under `SYNTHESIS` the fatal and default-action
concurrent forms expand to no RTL. `N2A_ASSERT_KNOWN` documents the four-state
intent, but Verilator's two-state model means independent behavioral checking
still establishes initialized values.

Clocked immediate forms expand to one `always_ff` that contains only the
assertion under `if (!(RESET))`, with an optional real nested `if (GUARD)`.
The `_ARST_*` forms (and `N2A_MEM_WRITE_ARST_GATED`) add `or posedge (RESET)`
to the event control so a signal used as an asynchronous reset elsewhere is
never sampled synchronously, and place the body in the `else` of a positive
`if (RESET) begin end`: the first condition matches the reset edge, which
Quartus template matching requires (Error 10200 otherwise), and it reproduces
the original processes' four-state behavior, where an X reset takes the else
branch. That X behavior is restored by construction, not demonstrated: the
repository's two-state Verilator flow cannot observe it. A reset asserted to
`1` inhibits the body at any event; a four-state `0->X` reset event executes
it, as the original processes did. `N2A_ASSERT_AFTER_RESET` declares `NAME_armed_q`
through `N2A_DFF_ARST_VAL`, and `N2A_ASSERT_HISTORY_RST` declares one support
register through `N2A_DFF_RST`; both exist only in simulation.

Each DFF macro expands to a single `always_ff` block. Synchronous reset has
priority over enable. Only the `_ARST_*` forms place reset in the event
control, and callers use them only where the owning HAS requires asynchronous
assertion. Array forms iterate `$low(MEM)` to `$high(MEM)`, or the caller's explicit
`LOW..HIGH` in the `_RANGE` forms for indexed slices (`_RST_RANGE` has no
enable, for arrays captured every edge); memory port forms
touch one indexed element per edge and never sweep or copy the array. The
macros neither declare design storage nor infer domain crossings.

## Source mapping

| Contract | Implementation | Focused target |
| --- | --- | --- |
| Reset synchronization | `src/common/rtl/n2a_reset_sync.sv` | `common_reset_sync` |
| Scalar level CDC | `src/common/rtl/n2a_cdc_bit_sync.sv` | `common_cdc_bit_sync` |
| Assertion/register forms | `src/common/rtl/macros.vh` and `src/common/rtl/assertion_macros.vh` | `common_macros`, `common_register_forms`, `common_assertion_fail`, `common_clocked_assertion_fail` |
| Non-default legal parameters | three-stage DV fixture | `common_clock_reset_parameters` |
| Async-gated memory write port | `n2a_mem_write_arst_gated_fixture` | `common_mem_write_arst_gated` |
| Simulation-initialization forms | `n2a_sim_init_fixture` + hex image | `common_sim_init` (expected nonzero without `+ROM_HEX`) |
| Illegal reset stages | reset invalid fixture | `common_reset_sync_invalid` (expected nonzero) |
| Illegal CDC stages | CDC invalid fixture | `common_cdc_bit_sync_invalid` (expected nonzero) |
