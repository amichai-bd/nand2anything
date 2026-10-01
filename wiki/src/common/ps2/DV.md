# Receiver verification

Public-pin fixture and cocotb raw_frames specify raw prefix/data ordering,
parity/stop/start errors, missing-edge timeout exactly at 5000 clocks at 25 MHz or
2500 clocks at 12.5 MHz (200 us in either case), falling-edge
priority at that deadline, and reset/disable/abort at all partial-frame phases.
Data/clock transitions occur 1/7/19 ns into the clock-low half-cycle. The test drives
the explicitly configured clock (40 ns or 80 ns period) and enforces a 250000-cycle
maximum; seed 74 is fixed. A public fixture output exposes its elaborated
CLOCK_HZ; the test rejects a metadata mismatch before stimulus. The common
timing helper derives half-period and timeout from DV_CLOCK_HZ, which is required.
Both frequencies retain the same 1/7/19 ns offsets and every oracle.
Python Linux oracle exhaustively enumerates all
256 bytes with parity/stop corruptions and start rejection, and clock rounding.
Python PASS is not RTL evidence. The asserted HDL matrix is a separate gate.

Before integration acceptance, independently review and run this asserted
Verilator matrix at both frequencies. Declaring a 12.5 MHz target is not evidence
that it has run, nor is standalone simulation proof of board integration.
Each standalone target is bounded to 250000 cycles / 120 seconds. No Quartus or physical claim.

The fixtures contain no HDL delays or local timescale declarations. Isolated
lint supplies `--timescale 1ns/1ps` for the entire source closure; this is a
default time unit/precision, not a diagnostic waiver. The separately reviewed
simulation harness must provide precision sufficient for the explicit 1ns
Python stimulus offsets. No shared CDC timescale change is required.

The shared build target `n2a_ps2_rx_contract` is declared in the shared registry
`cfg/targets.json`; its real Linux wrapper consumer's targets are in
`src/nand2linux/cfg/targets.json` (the standalone `ps2_targets.json` was merged
at the #74 canonical integration).
It explicitly sets `timescale: 1ns/1ps`, seed 74, 25 MHz and 250000 cycles. Plan
without launching: `python3 tools/build/build.py plan n2a_ps2_rx_contract`.
The integrated receiver is exercised through the bus and SoC targets of the
[Linux input DV plan](../../nand2linux/input/DV.md), all not yet run.
After a separately granted slot, the same shared entry point's `test` action
performs compile plus simulation; no per-block launcher is required.

`n2a_ps2_rx_contract_12m5` uses the same coroutine through the thin
`n2a_ps2_rx_12m5_fixture` top, which explicitly selects CLOCK_HZ=12500000 in
the existing parameterized fixture. No production RTL or shared build-tool
parameter override is needed. It retains 1ns/1ps, seed 74, 250000 cycles and 120 s.
The final matrix log records actual selected frequency, period and timeout.
