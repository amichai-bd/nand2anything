# nand2mario timer verification plan

## Focused target

`n2m_timer` is a deterministic cocotb test on the public ports (tick,
divider reset, peripheral request/response, selection, interrupt pulse)
with Verilator 5.052 through the repository builder at the 25 MHz clock
contract. The oracle is the independent Python
[timer model](../../../../src/nand2mario/dv/timer/timer_model.py) written
from [HAS.md](HAS.md); every presented read is compared with the model, and
the interrupt pulse is compared on every edge. Rates, the overflow sequence
and the reload rules are additionally checked against literal closed-form
expectations so the model and the RTL cannot share a mistake. Seed 53 is the
registry default; the random phase prints and accepts any seed.

The bench drives one system edge at a time: a tick, at most one register
access (presented for exactly one cycle, like the memory map does) and an
optional STOP divider reset that only coincides with a tick.

Checks, in order:

- Reset: zero registers (TAC reads `$F8`), writes and ticks during reset
  have no effect, `$FF00`, `$FF03`, `$FF08`, `$FF0F` and `$FF7F` are not
  claimed and get no response.
- Rates: for each TAC selection, after a DIV write and TIMA=0, `k` periods
  of dense ticks give TIMA=`k` for `k`=1..3 (periods 256, 4, 16, 64); one
  rate repeated with the real 24-edge tick spacing.
- DIV: 0 after 63 ticks, 1 after 64, 255 after 64·255, wraps to 0 after
  64·256.
- Write-induced edges: a DIV write with the selected bit high increments
  TIMA, with it low does not; disabling TAC with the signal high increments;
  re-enabling (rising edge) does not; re-selecting from a high bit to a low
  bit increments; from a low bit to a low bit does not.
- Overflow: TIMA=`$FE`, TMA=`$A5`, period 4: the tick-by-tick read sequence
  is `FE FE FE FE FF FF FF FF 00 A5 A5 A5 A6 A6` with exactly one interrupt
  pulse of one cycle.
- Reload rules from a pending state: a TIMA write in cycle A cancels the
  reload and the pulse; a TIMA write on the reload tick is ignored; a TIMA
  write in cycle B is ignored while one after the hold lands; a TMA write in
  cycle B lands in TIMA and TMA; a TMA write in cycle A supplies the reloaded
  value; TMA=`$FF` pulses on every falling edge.
- STOP divider reset on a tick: the divider restarts from zero and a high
  selected bit counts one increment.
- Reset while a reload is pending cancels it.
- 2,000 seeded random edges: ticks on half the edges, writes to the four
  registers and two unclaimed addresses (half coinciding with ticks), STOP
  resets on ticks, reads of every register. Unbiased writes keep TIMA from
  reaching `$FF`, so this phase claims no overflow coverage.
- 36 seeded overflow episodes: each arms a random rate (dense or half-density
  ticks), a random TMA (`$FF` half the time) and TIMA in `$FC-$FF`, optionally
  a DIV write, then runs ticks with reads and one to three perturbations of
  one kind per episode (DIV write, STOP divider reset or TAC selection
  change, round robin, injected mostly while the selected bit is high) until
  the model reports the pending reload, then applies one of six placements
  in round robin: nothing, a TIMA write in cycle A (cancel), a TIMA write on
  the reload tick, a TIMA write in cycle B, a TMA write in cycle B, a TMA
  write in cycle A; followed by reads of every register. Coverage is counted
  inside this phase only and asserted: 36 overflows, each placement six
  times, at least 25 interrupt pulses, at least three reloads from TMA=`$FF`,
  and at least three write-induced increments of each perturbation kind.

Bounds: 80,000 system edges (about 30,000 used), 120-second wall timeout.

Run:

```sh
python3 tools/build/build.py test n2m_timer
python3 tools/build/build.py test n2m_timer --seed <n>
```

The RTL's assertions are active and fatal.

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) runs the timer under the real
timebase through the memory map and the I/O fan-out: register readbacks,
DIV progress, a TIMA overflow that reloads TMA and wakes the CPU from HALT
through the interrupt-flag register, with the Python timer model advanced in
lockstep with the CPU oracle.

## Limits

The focused test does not model T-cycle write placement (the HAS collapses
it onto the machine cycle), STOP-mode counter halting, double speed or the
APU frame sequencer.
