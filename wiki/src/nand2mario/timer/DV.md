# nand2mario timer verification

## Strategy

Target `n2m_timer`: cocotb, Verilator 5.052; the independent
[model](../../../../src/nand2mario/dv/timer/timer_model.py) checks every
read and interrupt, with literal closed forms for rates and reloads. Each
edge drives a tick, at most one access and an optional STOP reset on a
tick. Seed 53 (any accepted); 80,000 edges (about 30,000 used), 120 s.

```sh
python3 tools/build/build.py test n2m_timer [--seed <n>]
```

## Test map

| Requirement | Check |
| --- | --- |
| TMR-R6, reset | Registers read `$AB 00 00 F8`; writes and ticks in reset have no effect; `$FF00`, `$FF03`, `$FF08`, `$FF0F`, `$FF7F` unclaimed and unanswered. |
| TMR-R1 rates | Per TAC selection, after a DIV write and TIMA = 0, `k` = 1..3 periods (256, 4, 16, 64) give TIMA = `k`; one rate repeated with real 24-edge tick spacing. |
| DIV | 0 after 63 ticks, 1 after 64, 255 after 64·255, 0 after 64·256. |
| TMR-R1, TMR-R2 | DIV write with the bit high increments, low does not; disabling TAC while high increments; re-enabling does not; high-to-low re-select increments, low-to-low does not. |
| Overflow | TIMA `$FE`, TMA `$A5`, period 4 reads `FE FE FE FE FF FF FF FF 00 A5 A5 A5 A6 A6` with one one-cycle pulse. |
| TMR-R3, TMR-R4 | Cycle-A TIMA write cancels reload and pulse; reload-tick TIMA write ignored; cycle-B TIMA write ignored, one after hold lands; cycle-B TMA write lands in both; cycle-A TMA write supplies the reload; TMA `$FF` pulses on every fall. |
| TMR-R1 STOP | STOP divider reset restarts from zero; a high selected bit counts once. |
| Reset | Reset with a reload pending cancels it. |
| Random | 2,000 edges: ticks on half, writes to the four registers and two unclaimed addresses (half on ticks), STOP resets, reads. Claims no overflow coverage. |
| Overflow episodes | 36 episodes: random rate (dense/half), TMA (`$FF` half), TIMA `$FC-$FF`, optional DIV write, one to three perturbations of one kind (DIV write, STOP reset, TAC re-select), then one of six placements round robin (none, cycle-A TIMA, reload-tick TIMA, cycle-B TIMA, cycle-B TMA, cycle-A TMA). Asserted: 36 overflows, each placement six times, at least 25 pulses, three TMA `$FF` reloads, three write-induced increments per kind. |

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) runs the timer under the real
timebase: readbacks, DIV progress and a TIMA overflow that reloads TMA and
wakes HALT through IF, with the Python timer model in lockstep with the CPU
oracle.
