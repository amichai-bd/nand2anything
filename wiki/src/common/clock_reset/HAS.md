# Common reset, scalar CDC, and macro architecture

## Scope and consumers

This contract supplies the smallest project-neutral clock/reset foundation:

- `n2a_reset_sync` converts one active-high asynchronous reset into an
  active-high reset that asserts asynchronously and releases on destination
  clock edges.
- `n2a_cdc_bit_sync` samples one stable asynchronous scalar level into one
  destination clock domain.
- `macros.vh` and `assertion_macros.vh` provide the canonical assertion forms, lint-only unused-bit intent, and repeated
  one-register sequential forms owned by the
  [common inventory](../README.md#assertion-and-sequential-macros).

The initial consumers are the common UART and VGA foundations and the
nand2mario, nand2doom, and nand2linux integration paths. Each destination
clock domain instantiates its own reset synchronizer. Protocol modules may use
the scalar synchronizer at a pin boundary, but keep sampling, edge detection,
and protocol state visible in their own RTL.

The repository default is 25 MHz. These blocks do not embed a frequency;
their destination clock is 25 MHz unless an owning subsystem explicitly
specifies another clock.

## Interfaces

### `n2a_reset_sync`

| Port or parameter | Direction/type | Contract |
| --- | --- | --- |
| `STAGES` | unsigned parameter, default `2` | Synchronizer length; values below `2` terminate simulation with an actionable error. |
| `clk_i` | input logic | Destination clock. |
| `async_reset_i` | input logic | Active-high asynchronous reset request. |
| `reset_o` | output logic | Active-high destination reset; asserts without a clock edge and releases after `STAGES` rising edges. |

### `n2a_cdc_bit_sync`

| Port or parameter | Direction/type | Contract |
| --- | --- | --- |
| `STAGES` | unsigned parameter, default `2` | Synchronizer length; values below `2` terminate simulation with an actionable error. |
| `RESET_VALUE` | one-bit logic parameter, default `0` | Value loaded into every synchronizer stage while reset is asserted. |
| `clk_i` | input logic | Destination clock. |
| `reset_i` | input logic | Active-high asynchronous reset for the synchronizer stages. |
| `async_i` | input logic | Asynchronous scalar level. It must remain stable long enough to be sampled through the complete chain. |
| `sync_o` | output logic | Destination-domain level from the final stage. |

Only the final synchronizer stage is consumed functionally. The scalar CDC
contract does not transfer pulses, correlated buses, counters, reset release,
or request/acknowledge state. Those uses require an explicit pulse/toggle,
handshake, Gray-code, FIFO, or dual-clock-memory contract.

## Macro boundary

The exact register and assertion contracts are owned by the
[common inventory](../README.md#assertion-and-sequential-macros). Every
register form expands to exactly one state-owning `always_ff` process whose
next value the caller computes with blocking logic; no macro creates a
synchronizer, clock crossing, generated clock, memory reset sweep, or hidden
design state. Assertion-only forms may own a state-free clocked process or a
declared support register whose name derives from the assertion name.

Fatal concurrent and clocked assertion forms are omitted when `SYNTHESIS` is
defined; the `*_UNGUARDED` clocked forms and `N2A_ASSERT_PARAM` are always
present; the error-severity concurrent family is omitted only when
`N2A_DISABLE_ASSERTIONS` is defined. Define either switch before the headers
are included.

## Safety and exclusions

The synchronizer attributes state implementation intent to supported FPGA
tools; placement and achieved mean time between failures remain implementation
evidence. RTL simulation proves reset polarity, edge ordering, stage latency,
and failure behavior. It cannot model analog metastability or prove that a
physical synchronizer meets an MTBF target. Quartus timing/placement analysis
and hardware evidence are separate from the portable Verilator contract.

PLL lock qualification, power-up delay, board reset polarity, debounce,
clock generation, and protocol recovery remain in board or project wrappers.

## Owned documents

- [Microarchitecture](MAS.md)
- [Verification plan](DV.md)
- [RTL BKM](../../../bkm/bkm_rtl.md)
- [Python DV BKM](../../../bkm/bkm_dv.md)

## Transition-only forms

`N2A_NBA(Q, D)` expands to one nonblocking assignment without a semicolon
inside a caller-owned sequential process; `N2A_ASSERT_IMMEDIATE(CONDITION)`
and `N2A_ASSERT_IMMEDIATE_FATAL(CONDITION, MESSAGE)` supply a procedural
assertion (default or explicit `$fatal` action) inside such a process and are
empty under `SYNTHESIS`. `N2A_COMPAT_DFF*` and `N2A_COMPAT_ASSERT*` keep the
cached-Linux argument order and delegate to the canonical bodies. All of these
remain defined only until the last product call site adopts a canonical form;
the style checker reports every product call site.

## Linux assertion-history form

`N2A_ASSERT_ERROR_STABLE_WHEN(NAME, CLK, RESET, HOLD, SIGNAL)` declares
`NAME_held_prev`, captures `HOLD` through the synchronous `N2A_DFF_RST` form,
and checks `NAME_held_prev |-> $stable(SIGNAL)`. A hold prevents the *next*
update, and the flopped hold term sees the same `HOLD` value at the same edge
as the guarded register even when a testbench changes an input of `HOLD` with
a blocking assignment at that edge; `$past(HOLD)` does not. Failures report
`$error("N2A_ASSERT %m.%s failed", NAME)`; `SYNTHESIS` does not disable this
family, only `N2A_DISABLE_ASSERTIONS` does. The guarded headers include each
other so either entry point makes every form available.
