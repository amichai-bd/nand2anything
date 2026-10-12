# Common reset, scalar CDC and macro architecture

`n2a_reset_sync` turns one active-high asynchronous reset into a destination
reset that asserts asynchronously and releases on clock edges;
`n2a_cdc_bit_sync` samples one stable asynchronous level into a clock domain;
`macros.vh` and `assertion_macros.vh` define the canonical register, memory-port,
initialization and assertion forms. Consumers: common UART, VGA, PS/2 and JTAG,
and the nand2mario, nand2doom and nand2linux integrations. The destination
clock is 25 MHz unless the owning subsystem specifies another; neither module
embeds a frequency.

## Interface

### `n2a_reset_sync`

| Port or parameter | Type | Contract |
| --- | --- | --- |
| `STAGES` | unsigned, default `2` | Chain length; below `2` is a time-zero `$fatal`. |
| `clk_i` | input | Destination clock. |
| `async_reset_i` | input | Active-high asynchronous reset request. |
| `reset_o` | output | Active-high; asserts without a clock edge, releases after `STAGES` rising edges. |

### `n2a_cdc_bit_sync`

| Port or parameter | Type | Contract |
| --- | --- | --- |
| `STAGES` | unsigned, default `2` | Chain length; below `2` is a time-zero `$fatal`. |
| `RESET_VALUE` | 1-bit, default `0` | Loaded into every stage while reset is asserted. |
| `clk_i` | input | Destination clock. |
| `reset_i` | input | Active-high asynchronous reset of the stages. |
| `async_i` | input | Asynchronous level, stable long enough to pass the whole chain. |
| `sync_o` | output | Final stage. |

One reset synchronizer per destination domain; only the final stage is
consumed. The scalar synchronizer carries stable levels only; pulses, buses,
counters, reset release and handshakes need an explicit toggle, handshake,
Gray-code, FIFO or dual-clock-memory contract. Protocol modules keep sampling
and edge detection visible, and no macro hides a synchronizer. PLL lock,
power-up delay, board polarity, debounce and clock generation stay in wrappers.

## Architecture

Both modules hold a visible `STAGES`-bit shift register in one
`N2A_DFF_ARST_VAL` form with a blocking next-value shift.

| Module | Reset | Each rising edge after reset | Output |
| --- | --- | --- | --- |
| `n2a_reset_sync` | `async_reset_i` fills every stage with `1` asynchronously | stage 0 takes `0`, stage *i* takes stage *i-1* | final stage: default releases on the second edge |
| `n2a_cdc_bit_sync` | `reset_i` loads `RESET_VALUE` asynchronously | stage 0 samples `async_i`, later stages shift | final stage: a stable new level appears after two edges |

The stage vector carries Intel `SYNCHRONIZER_IDENTIFICATION FORCED` (Quartus
ignores Xilinx `ASYNC_REG`, so it is omitted). No fixed phase to the input
transition is promised. `N2A_ASSERT_PARAM(g_invalid_stages, ...)` checks
`STAGES` over storage kept legally sized. Simulation proves polarity, order,
latency and failures, not metastability or MTBF.

## Assertion and sequential macros

Prefix `N2A_`; argument order is normative. `macros.vh` includes
`assertion_macros.vh` and each guarded header includes the other.

| Assertion macro | Contract |
| --- | --- |
| `N2A_ASSERT(NAME, CLK, RESET, PROPERTY)` | Concurrent, `disable iff` active-high `RESET`, `$fatal`. |
| `N2A_ASSERT_NO_RESET(NAME, CLK, PROPERTY)` | No reset-disable; only for behavior valid from the first edge. |
| `N2A_ASSERT_NEVER(NAME, CLK, RESET, CONDITION)` / `N2A_ASSERT_KNOWN(NAME, CLK, RESET, SIGNAL)` | Negation / `!$isunknown` (intent only in two-state Verilator). |
| `N2A_ASSERT_PROPERTY(...)` / `_NO_RESET(...)` | Default action (message, continue). |
| `N2A_ASSERT_AFTER_RESET(NAME, CLK, RESET, PROPERTY)` | Fatal, armed one edge after async `RESET` releases via flop `NAME_armed_q`. |
| `N2A_ASSERT_HISTORY_RST(TYPE, NAME, NEXT, CLK, RESET)` | Support register `TYPE NAME` (`N2A_DFF_RST` of `NEXT`) read only by assertions. |
| `N2A_ASSERT_ERROR(NAME, CLK, RESET, PROPERTY)`, `_NO_RESET`, `_NEVER`, `_KNOWN` | `$error("N2A_ASSERT %m.%s failed", NAME)`; continues; removed only by `N2A_DISABLE_ASSERTIONS`. |
| `N2A_ASSERT_ERROR_STABLE_WHEN(NAME, CLK, RESET, HOLD, SIGNAL)` | [Linux assertion-history form](#linux-assertion-history-form). |
| `N2A_ASSERT_CLOCKED(CLK, RESET, CONDITION)`, `_FATAL(..., MESSAGE)`, `_ERROR(..., MESSAGE)` | Immediate, one `always_ff` at `posedge CLK` under `if (!(RESET))`: default, `$fatal(1, MESSAGE)` or `$error(MESSAGE)`. |
| `N2A_ASSERT_CLOCKED_WHEN(CLK, RESET, GUARD, CONDITION)`, `_FATAL_WHEN`, `_ERROR_WHEN` | Adds a real nested `if (GUARD)`. |
| `N2A_ASSERT_CLOCKED_ARST(...)`, `_ARST_WHEN`, `_ARST_FATAL`, `_ARST_FATAL_WHEN` | Event `posedge CLK or posedge RESET`, body in the `else` of `if (RESET) begin end`. |
| `N2A_ASSERT_CLOCKED_FATAL_UNGUARDED`, `_ERROR_UNGUARDED`, `_FATAL_WHEN_UNGUARDED`, `_ERROR_WHEN_UNGUARDED`, `_ARST_FATAL_UNGUARDED`, `_ARST_FATAL_WHEN_UNGUARDED` | Same bodies kept under `SYNTHESIS`. |
| `N2A_ASSERT_PARAM(LABEL, CONDITION, MESSAGE)` | `generate if (!(CONDITION)) begin : LABEL initial $fatal(1, MESSAGE); end endgenerate`; always present. |
| `N2A_ASSERT_INITIAL(CONDITION)` | Time-zero default-action immediate assertion. |

Under `SYNTHESIS` every form above is omitted except the error family, the
`*_UNGUARDED` forms and `N2A_ASSERT_PARAM`.

`_ARST_*` forms (and `N2A_MEM_WRITE_ARST_GATED`) never sample an
asynchronous-reset net synchronously; the leading `if (RESET)` satisfies Quartus
template matching (Error 10200 otherwise) and keeps the original four-state
behavior (an X reset takes the `else`) by construction, unobservable in
two-state Verilator. A form never changes the original inclusion, sampling or
severity; the [RTL BKM](../../../bkm/bkm_rtl.md#assertions) maps shapes to forms.
Define `SYNTHESIS` or `N2A_DISABLE_ASSERTIONS` before including the headers.

Register forms are blocking next-state logic plus exactly one macro; each
expands to one state-owning `always_ff` and hides no clock crossing.
Synchronous reset has priority over enable.

| Register or memory macro | Expansion |
| --- | --- |
| `N2A_DFF(Q, D, CLK)` | One positive-edge assignment. |
| `N2A_DFF_EN(Q, D, CLK, ENABLE)` | Guarded by a clock enable. |
| `N2A_DFF_RST(Q, D, CLK, RESET)` | Synchronous active-high reset to `'0`. |
| `N2A_DFF_RST_VAL(Q, D, CLK, RESET, VALUE)` | Synchronous reset to `VALUE`. |
| `N2A_DFF_RST_EN(Q, D, CLK, ENABLE, RESET, VALUE)` | Reset, then enable. |
| `N2A_DFF_ARST_VAL(Q, D, CLK, RESET, VALUE)` | Asynchronous assertion, only where the owning HAS requires it. |
| `N2A_DFF_ARST_EN(Q, D, CLK, ENABLE, RESET, VALUE)` | Asynchronous reset, then enable. |
| `N2A_DFF_ARRAY_EN(MEM, NEXT_MEM, CLK, ENABLE)` | Register array: every element `$low..$high` copied under `ENABLE`. Never a RAM. |
| `N2A_DFF_ARRAY_RST_EN(MEM, NEXT_MEM, CLK, ENABLE, RESET)` | Reset clears every element to `'0` before the enabled copy. |
| `N2A_DFF_ARRAY_RST_RANGE(MEM, NEXT_MEM, CLK, RESET, LOW, HIGH)` | No enable: reset sweeps `LOW..HIGH`, otherwise every element captured each edge. |
| `N2A_DFF_ARRAY_EN_RANGE(..., ENABLE, LOW, HIGH)` / `N2A_DFF_ARRAY_RST_EN_RANGE(..., ENABLE, RESET, LOW, HIGH)` | Caller-named bounds for an indexed slice (one bank of `x[0:1][0:255]`), since synthesis rejects `$low`/`$high` there. |
| `N2A_MEM_WRITE(MEM, CLK, WRITE_ENABLE, ADDRESS, DATA)` | One indexed word per edge, no reset. |
| `N2A_MEM_WRITE_LANES(..., DATA, LANE_ENABLE, LANE_WIDTH)` | Lane `l` covers bits `[l*LANE_WIDTH +: LANE_WIDTH]`. |
| `N2A_MEM_READ(Q, MEM, CLK, ADDRESS)` / `N2A_MEM_READ_EN(Q, MEM, CLK, READ_ENABLE, ADDRESS)` | Registered read every edge, or holding while disabled. |
| `N2A_MEM_WRITE_ARST_GATED(MEM, CLK, RESET, WRITE_ENABLE, ADDRESS, DATA)` | Event `posedge CLK or posedge RESET`, empty reset branch, write in the `else`; storage never cleared. |
| `N2A_MEM_WRITE_RST(MEM, CLK, WRITE_ENABLE, ADDRESS, DATA, RESET)` | Register file: synchronous reset sweeps every element to `'0` before the write. Not an inferred RAM. |
| `N2A_MEM_INIT_FILE(MEM, FILE)` | `initial $readmemh(FILE, MEM)` in simulation and synthesis; a functional contract, adds no reset. |
| `N2A_MEM_INIT_PLUSARG(MEM, PLUSARG_FORMAT, PATH_BITS, MESSAGE)` | Declares `MEM_init_path`; time-zero `$readmemh` from the plusarg, else `$fatal(1, MESSAGE)`. Unguarded; only in a parameter-selected simulation branch. |
| `N2A_PLUSARG_INT(VAR, FORMAT, DEFAULT)` | Time-zero integer knob. Unguarded. |
| `N2A_PLUSARG_CHOICE2(VAR, FORMAT, DEFAULT, KEY_A, VALUE_A, KEY_B, VALUE_B, MESSAGE)` | Time-zero two-choice string knob via task `VAR_plusarg_read`; absent selects `DEFAULT`, other values `$fatal(1, MESSAGE, value)`. Unguarded. |
| `N2A_UNUSED_BITS(NAME, BITS)` | Lint-only: under Verilator (even with `SYNTHESIS`) declares `NAME = ^(BITS)`; empty elsewhere. `NAME` uses the `unused_` prefix with no consumers; exact slices stay at the call site. |

Separate read and write port processes make same-address collisions
read-first; memory ports touch one element per edge. Generated clocks,
synchronizers, multi-register protocols and whole-memory copies stay explicit
RTL; fabric-generated clocks are not a common idiom.

## Transition-only forms

`N2A_NBA(Q, D)` (one nonblocking assignment in a caller process),
`N2A_ASSERT_IMMEDIATE(CONDITION)` and `N2A_ASSERT_IMMEDIATE_FATAL(CONDITION,
MESSAGE)` (procedural, empty under `SYNTHESIS`), and `N2A_COMPAT_DFF*` /
`N2A_COMPAT_ASSERT*` (cached-Linux argument order, canonical bodies) exist only
until the last product call site migrates; the style checker reports each use.

## Linux assertion-history form

`N2A_ASSERT_ERROR_STABLE_WHEN(NAME, CLK, RESET, HOLD, SIGNAL)` declares
`NAME_held_prev`, captures `HOLD` with `N2A_DFF_RST` and checks
`NAME_held_prev |-> $stable(SIGNAL)`. The flopped term sees the same `HOLD`
as the guarded register even when a testbench changes it with a blocking
assignment at that edge; `$past(HOLD)` does not. Error severity; only
`N2A_DISABLE_ASSERTIONS` removes it.

## Files

| Path | Role | Targets |
| --- | --- | --- |
| `src/common/rtl/n2a_reset_sync.sv` | Reset synchronizer | `common_reset_sync`, `common_reset_sync_invalid` |
| `src/common/rtl/n2a_cdc_bit_sync.sv` | Scalar level CDC | `common_cdc_bit_sync`, `common_cdc_bit_sync_invalid` |
| `src/common/rtl/macros.vh`, `assertion_macros.vh` | Macro forms | see [DV](DV.md) |
