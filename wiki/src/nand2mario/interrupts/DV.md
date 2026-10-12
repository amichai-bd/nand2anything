# nand2mario interrupts verification

## Strategy

Target `n2m_interrupts`: cocotb, Verilator 5.052; the independent
[model](../../../../src/nand2mario/dv/interrupts/interrupts_model.py) checks
flags and IF reads every edge. Seed 59; 20,000 edges (about 2,400 used), 60 s.

```sh
python3 tools/build/build.py test n2m_interrupts [--seed <n>]
```

## Test map

| Requirement | Check |
| --- | --- |
| INT-R4, INT-R3 | Reset reads `$E1`; writes and sources during reset have no effect; `$FF00`, `$FF04`, `$FF07`, `$FF0E`, `$FF10`, `$FF7F` are unclaimed, unanswered and unchanged by writes. |
| INT-R1 | Literal truth table: each bit, every combination of stored flag, source, write (none/0/1) and acknowledge on one edge; 120 cases. Other bits follow the write or hold. |
| INT-R2 | Several sources set together; an acknowledge clears only its bit; `$FF` reads `$FF`, `$00` reads `$E0`. |
| INT-R4 | Reset clears pending flags back to VBlank. |
| All | 2,000 seeded random edges mixing sources, acknowledges, IF and unclaimed writes and reads against the model. |

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) writes and reads IF with IE zero,
then takes the timer, joypad and serial interrupts: each flag wakes HALT,
entry acknowledges it, and IF reads back `$E0`. The system frame tests take
the VBlank interrupt.
