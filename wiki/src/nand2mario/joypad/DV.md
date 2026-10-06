# nand2mario joypad verification plan

## Focused target

`n2m_joypad` is a deterministic cocotb test on the public ports (buttons,
peripheral request/response, selection, selected-active, interrupt and wake
pulses) with Verilator 5.052 through the repository builder at the 25 MHz
clock contract. The oracle is the independent Python
[joypad model](../../../../src/nand2mario/dv/joypad/joypad_model.py) written
from [HAS.md](HAS.md); every P1 read, the selected-active level and the
interrupt pulse are compared with the model on every edge, and `wake_o`
must equal `interrupt_o` on every edge. The row/select table and the event
cases are additionally checked against literal expectations so the model
and the RTL cannot share a mistake. Seed 61 is the registry default; the
random phase prints and accepts any seed.

The bench drives one system edge at a time: the button byte and at most one
register access (presented for exactly one cycle, like the memory map does).

Checks, in order:

- Reset: P1 reads `$CF`; `$FF01`, `$FF02`, `$FF04`, `$FF0F` and `$FF7F` are
  not claimed, get no response and their writes change nothing; no pulse.
- Literal row table: each of the eight buttons alone under each of the four
  select values reads its line low exactly when its row is selected, the
  select bits read back and the other write bits are ignored (32 cases).
- Two rows together (Right and Start): `$C6`, `$D7`, `$EE`, `$FF` under the
  four select values; writes of `$00`, `$FF` and `$0F` read `$C6`, `$FF`,
  `$C6`.
- Events: a press on a selected line pulses exactly one cycle after the
  sampling edge and once only while held; an unselected press and a release
  are silent; a second selected line pulses again; a select write exposing
  a pressed button pulses, one hiding it does not; two lines falling on one
  edge and a press coinciding with an exposing select write make one pulse.
  `selected_active_o` follows the selected rows.
- Reset: with a button held through reset, no pulse during reset and one
  pulse on the first edge after release; a clean reset reads `$CF` with no
  pulse.
- 2,000 seeded random edges mixing button changes (30%), P1 and unclaimed
  writes, and P1 reads against the model; the phase must show at least 100
  pulses.

Bounds: 20,000 system edges (about 2,200 used), 60-second wall timeout.

Run:

```sh
python3 tools/build/build.py test n2m_joypad
python3 tools/build/build.py test n2m_joypad --seed <n>
```

The RTL's assertions are active and fatal.

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) presses buttons from the bench at
labelled program points: the program reads each row, both rows and no row
under held buttons, sees the flag a select write raises, sleeps in HALT
until a selected press enters the joypad handler at the predicted tick, and
reads P1 inside the handler; its signature pins the bytes.

## Limits

The focused test does not drive the core's STOP state (the core test owns
the `joyp_selected_active_i`/`wake_i` behavior), physical switches or
debounce.
