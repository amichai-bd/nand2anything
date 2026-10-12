# Common reset, scalar CDC and macro verification

## Strategy

`python3 tools/build/build.py test <target>` runs each cocotb test on public
ports at 25 MHz, deterministic and bounded, warnings fatal, waves opt-in.
Checks are behavioral, never reading internal stages. Negative targets run
separately and pass only on nonzero status with their diagnostic.

## Test map

| Target | Required observation | Status |
| --- | --- | --- |
| `common_reset_sync` | Assertion without a clock edge; release only on the second edge; asynchronous reassertion | zero |
| `common_cdc_bit_sync` | Reset value; stable high and low levels appear only after two edges | zero |
| `common_clock_reset_parameters` | Three-stage reset release and scalar latency, `RESET_VALUE=1` | zero |
| `common_reset_sync_invalid`, `common_cdc_bit_sync_invalid` | `STAGES=1` gives the module's diagnostic | nonzero |
| `common_macros` | Six basic register forms, reset priority, enable/hold, non-firing assertions | zero |
| `common_register_forms` | `n2a_register_forms_fixture`: async reset+enable; arrays with and without sweep, including explicit-bound slices; lane and word memory ports (read-first, disabled-read hold, lane merge); register-file sweep that leaves no-reset array and async register untouched; every non-firing assertion form including the error family and history/armed state | zero |
| `common_assertion_fail` | Deliberate `N2A_ASSERT_NEVER` violation reports context | nonzero |
| `common_clocked_assertion_fail` | `N2A_ASSERT_CLOCKED_FATAL` condition low after reset terminates | nonzero |
| `common_mem_write_arst_gated` | Word kept across a reset edge and reset-held edges with a write requested; first enabled write after release lands; disabled write holds | zero |
| `common_sim_init` | `n2a_sim_init_fixture` (both ROM init and both plusarg knob forms): plain run lacks the image and must `$fatal` | nonzero |
| `common_nba` | Chained old-value capture, variable-index writes, collision old data, last-assignment and reset priority; passing default-action and fatal-message procedural assertions | zero |

`N2A_ASSERT_PARAM` rejection is proven by the RAM, VGA, reset and CDC
invalid-parameter targets.

An evidence runner also executes `common_sim_init`, recording argv and status:
`+KNOB=3 +MODE=b` with the image (3, 1 and the hex words on its `SIM_INIT`
line); defaults (0, 0); `+MODE=zzz` (nonzero naming `zzz`). The `+MODE=a`
branch and consumers' time-zero composition are not covered.

## Lint helper and assertion boundary

`python3 -m unittest tools.build.tests.test_warning_helper_contract -v`
(Verilator on PATH) drives the non-product `n2a_warning_helper_fixture` with
the native builder's `--timing --assert --Wall` plan, 120 s compile timeout per
mode and 10 s per nine-cycle vector; output under `workdir/warning-helper-*/`.

| Check | Expectation |
| --- | --- |
| HOLD changed by blocking assignment at the edge | `N2A_ASSERT_ERROR_STABLE_WHEN` samples it like the held register |
| Positive vector (alternating holds and updates) | Passes with and without `SYNTHESIS` |
| Negative vector (held payload updated) | Exact diagnostic on the following edge, with and without `SYNTHESIS` |
| `N2A_DISABLE_ASSERTIONS` | Removes only the assertion and its history; the corrupt vector completes with the independently checked payload |
| Preprocessing all `VERILATOR`/`SYNTHESIS`/`N2A_DISABLE_ASSERTIONS` combinations | `N2A_UNUSED_BITS` only with `VERILATOR`; the Quartus-like path (`-UVERILATOR -DSYNTHESIS -DN2A_DISABLE_ASSERTIONS`) has neither helper nor history |

Preprocessing is an inclusion check, not Quartus evidence.

## Gaps

Two-state Verilator cannot show X propagation, metastability, synchronizer
placement or MTBF; FPGA timing evidence must confirm synchronizer recognition.
A stable-level test cannot qualify the scalar synchronizer for pulses or buses.
Negative severity of `common_nba`'s passing assertions needs separate failure runs.
