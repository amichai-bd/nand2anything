# Raw PS/2 receiver verification

## Strategy

The cocotb `raw_frames` test drives a public-pin fixture at the configured
clock; the timing helper derives half-period and timeout from the required
`DV_CLOCK_HZ` and the test rejects a fixture `CLOCK_HZ` mismatch. Transitions
land 1/7/19 ns into the clock-low half-cycle. Fixtures hold no HDL delays; the
target supplies `timescale: 1ns/1ps`. Logs record frequency, period and timeout.

A Python Linux oracle exhaustively enumerates all 256 bytes with parity/stop
corruption, start rejection and clock rounding; Python PASS is not RTL
evidence, and the HDL matrix is a separate gate.

## Test map

| Target | Configuration | Checks |
| --- | --- | --- |
| `n2a_ps2_rx_contract` | 25 MHz (40 ns) | Raw prefix/data order; parity, stop and start errors; timeout exactly at 5000 clocks; falling edge wins at the deadline; reset/disable/abort at every partial-frame phase |
| `n2a_ps2_rx_contract_12m5` | `n2a_ps2_rx_12m5_fixture`, `CLOCK_HZ=12500000` (80 ns) | Same coroutine; timeout at 2500 clocks |

Both are in the shared registry `cfg/targets.json` with seed 74 and a
250000-cycle / 120 s bound. Plan without launching:
`python3 tools/build/build.py plan n2a_ps2_rx_contract`; `test` compiles and
simulates. The Linux wrapper targets are in `src/nand2linux/cfg/targets.json`
and the integrated receiver is covered by the
[Linux input DV](../../nand2linux/input/DV.md).

## Gaps

Declaring a 12.5 MHz target is not evidence it ran; standalone simulation is
not board integration. No Quartus or physical claim.
