# Common reset, scalar CDC, and macro verification plan

## Strategy

Focused cocotb tests drive only public ports at the repository-default 25 MHz
clock. They are deterministic, carry explicit cycle and wall-clock bounds, and
run through the declarative builder. Separate negative targets prove that
assertion and illegal-parameter failures return nonzero rather than being
mistaken for passing tests. Generated logs, results, executables, and optional
waves remain under the selected `workdir/`.

## Coverage

| Target | Required observation | Expected status |
| --- | --- | --- |
| `common_reset_sync` | asynchronous assertion without a clock edge; release only on the second edge; asynchronous reassertion | zero |
| `common_cdc_bit_sync` | asynchronous reset value; stable high and low levels appear only after two sampling edges | zero |
| `common_macros` | all six register forms, reset priority, enable/hold behavior, and non-firing assertion forms | zero |
| `common_assertion_fail` | deliberately violate `N2A_ASSERT_NEVER` and observe assertion context | nonzero |
| `common_register_forms` | async reset+enable, register arrays with and without reset sweep (including explicit-bound bank slices with and without enable), lane and word memory ports (read-first collision, disabled-read hold, lane merge), register-file sweep, and every non-firing assertion form including the error family and history/armed support state | zero |
| `common_mem_write_arst_gated` | known word retained across a reset edge and reset-held clock edges with a write requested; first enabled write after release lands; disabled write holds | zero |
| `common_clocked_assertion_fail` | drive the `N2A_ASSERT_CLOCKED_FATAL` condition low after reset and require termination | nonzero |
| `common_clock_reset_parameters` | three-stage reset release, three-stage scalar latency, and `RESET_VALUE=1` | zero |
| `common_reset_sync_invalid` | instantiate `STAGES=1` and observe the reset-module diagnostic | nonzero |
| `common_cdc_bit_sync_invalid` | instantiate `STAGES=1` and observe the CDC-module diagnostic | nonzero |

The Python checks are independent behavioral expectations rather than mirrors
of the stage-vector implementation. Tests do not access internal stage state.
Warnings are fatal under the builder's Verilator command.

## Limits

Two-state Verilator cannot demonstrate unknown-value propagation, analog
metastability, synchronizer placement, or MTBF. The tests demonstrate digital
latency and ordering only. FPGA implementation evidence must separately
confirm timing and synchronizer recognition. A stable-level test also cannot
qualify the scalar synchronizer for pulses or multi-bit protocols; those are
outside the HAS.

## Commands

Use `python3 tools/build/build.py test <target>` for each positive target. Run
each negative target separately and require a nonzero status with its intended
diagnostic. Use `--waves` only for focused debugging; waves are off by default.

## Register and assertion form fixture

`n2a_register_forms_fixture` instantiates every form beyond the six basic
registers on passing conditions. It checks that a synchronous reset sweeps the
register file and reset array but leaves the no-reset array and the
asynchronous register untouched, that both memory read ports return the old
word on a same-edge write, and that the enabled read port holds. Its second
testcase is the deliberate clocked-fatal failure. `N2A_ASSERT_PARAM` rejection
is proven by the existing invalid-parameter targets of the RAM, VGA, reset, and
CDC blocks, which now expand that macro.

## Simulation-initialization fixture

`common_sim_init` is a native fixture holding both ROM initialization forms
and both plusarg knob forms. The plain registry run passes no plusargs, so
the missing-image `$fatal` makes it an expected-nonzero target and proves the
absent case. The same binary is then executed by an evidence runner with
explicit vectors: image present with `+KNOB=3 +MODE=b` (values 3 and 1 and
the hex words on its `SIM_INIT` line), image present with defaults (0 and 0),
and `+MODE=zzz` (nonzero exit naming `zzz`). Those executions are recorded
with exact argv and status; no build field is added for them. Coverage limits:
the explicit `+MODE=a` branch is not exercised (the default value happens to
equal the `a` value, which does not parse that branch), and this standalone
fixture does not prove a consumer's time-zero composition of several forms;
each consumer audits that ordering itself.

## Assignment preservation fixture

`common_nba` checks chained old-value capture, variable-index array writes,
read/write collision old data, last-assignment priority, and synchronous reset
priority in one short fixture. It exercises default-action and fatal-message
procedural assertion forms on passing conditions. Negative severity behavior
requires separate deliberate failure runs; a passing condition does not prove
failure reporting. No broader regression is implied by this focused target.

## Lint-helper and assertion-boundary fixture

`n2a_warning_helper_fixture` is a non-product native timing fixture driven and
scored by `tools/build/tests/test_warning_helper_contract.py`. Its Python vectors
change HOLD with a blocking assignment at the active clock edge, proving that
`N2A_ASSERT_ERROR_STABLE_WHEN` samples HOLD consistently with the held register.
The positive vector alternates holds and updates; the negative vector deliberately
updates a held payload and must produce the exact assertion diagnostic on the
following edge. Both vectors run with and without `SYNTHESIS`; explicit
`N2A_DISABLE_ASSERTIONS` removes only the assertion and its history, allowing the
same corrupt vector to complete with the independently checked payload sequence.

The test also preprocesses all combinations of `VERILATOR`, `SYNTHESIS`, and
`N2A_DISABLE_ASSERTIONS`. The lint-only `N2A_UNUSED_BITS` declaration and reduction
are present only with `VERILATOR`; the stable assertion and its history are
present unless explicitly disabled. In particular, the Quartus-like path
(`-UVERILATOR -DSYNTHESIS -DN2A_DISABLE_ASSERTIONS`) contains neither helper nor
assertion-owned history. Preprocessing is an inclusion check, not Quartus
synthesis evidence.

Run `python3 -m unittest tools.build.tests.test_warning_helper_contract -v` with
the supported Verilator on PATH. It uses the shared native builder's strict
`--timing --assert --Wall` compile plan, a 120-second compile timeout per mode,
and a ten-second simulation timeout for each bounded nine-cycle vector. All
generated inputs, preprocessed sources, logs, and binaries stay under
`workdir/warning-helper-*/`.
