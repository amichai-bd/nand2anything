# nand2mario interrupts verification plan

## Focused target

`n2m_interrupts` is a deterministic cocotb test on the public ports
(peripheral request/response, selection, source requests, acknowledge,
flags) with Verilator 5.052 through the repository builder at the 25 MHz
clock contract. The oracle is the independent Python
[model](../../../../src/nand2mario/dv/interrupts/interrupts_model.py) from
[HAS.md](HAS.md); the flags output and every IF read are compared on every
edge. Seed 59 is the registry default.

Checks, in order:

- Reset: IF reads `$E0`; writes and sources during reset have no effect;
  `$FF00`, `$FF04`, `$FF07`, `$FF0E`, `$FF10` and `$FF7F` are not claimed,
  get no response and their writes change nothing.
- Literal truth table: for each of the five bits and every combination of
  stored flag (0/1), source request (0/1), CPU write (none/0/1) and
  acknowledge (0/1) on one edge, the bit follows acknowledge > write >
  source > hold while the other bits follow the write or hold; 120 cases.
- Several sources on one edge set together; an acknowledge clears only its
  bit; writing `$FF` reads `$FF`, writing `$00` reads `$E0`.
- Reset clears pending flags.
- 2,000 seeded random edges mixing sources, acknowledges, IF and unclaimed
  writes and IF reads against the model.

Bounds: 20,000 system edges (about 2,400 used), 60-second wall timeout.

Run:

```sh
python3 tools/build/build.py test n2m_interrupts
python3 tools/build/build.py test n2m_interrupts --seed <n>
```

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) writes and reads IF from the
program with IE zero, then takes the timer interrupt: the flag set by the
timer wakes HALT, the entry acknowledges it, and the handler and the main
program read IF back as `$E0`.

## Limits

The timer, serial and joypad sources are connected in the system today and
each wakes HALT in the smoke; VBlank and STAT requests are exercised through
the focused test's source inputs until the PPU attaches.
