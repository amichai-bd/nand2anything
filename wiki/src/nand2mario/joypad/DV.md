# nand2mario joypad verification

## Strategy

Target `n2m_joypad`: cocotb, Verilator 5.052; the independent
[model](../../../../src/nand2mario/dv/joypad/joypad_model.py) checks P1,
`selected_active_o` and the pulse each edge (`wake_o` equals
`interrupt_o`), plus literal row and event expectations. Seed 61; 20,000
edges (about 2,200 used), 60 s.

```sh
python3 tools/build/build.py test n2m_joypad [--seed <n>]
```

## Test map

| Requirement | Check |
| --- | --- |
| JOY-R2, JOY-R6 | Reset reads `$CF`; `$FF01`, `$FF02`, `$FF04`, `$FF0F`, `$FF7F` unclaimed, unanswered, unchanged; no pulse. |
| JOY-R1 | Each button alone under each of four select values (32 cases); select bits read back, other write bits ignored. Right+Start read `$C6`, `$D7`, `$EE`, `$FF`; writes `$00`, `$FF`, `$0F` read `$C6`, `$FF`, `$C6`. |
| JOY-R3, JOY-R4, JOY-R5 | Selected press pulses one cycle after sampling, once while held; unselected press and release silent; second line pulses again; exposing write pulses, hiding write does not; two lines on one edge, and a press with an exposing write, make one pulse; `selected_active_o` follows the rows. |
| JOY-R4 | Button held through reset: no pulse in reset, one on the first edge after; clean reset `$CF`, no pulse. |
| All | 2,000 random edges (30% button changes, P1 and unclaimed writes, reads) against the model; at least 100 pulses. |

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) presses buttons at labelled
program points: it reads each row, both and none, sees the flag a select
write raises, wakes from HALT into the joypad handler at the predicted tick
and reads P1 there; the signature pins the bytes. The core test owns STOP
(`joyp_selected_active_i`/`wake_i`).
