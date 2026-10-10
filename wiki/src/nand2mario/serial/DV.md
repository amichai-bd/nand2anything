# nand2mario serial verification plan

## Focused target

`n2m_serial` is a deterministic cocotb test on the public ports (tick,
peripheral request/response, selection, interrupt pulse, transmit
observation) with Verilator 5.052 through the repository builder at the
25 MHz clock contract. The oracle is the independent Python
[serial model](../../../../src/nand2mario/dv/serial/serial_model.py) written
from [HAS.md](HAS.md); every presented read is compared with the model, and
the interrupt pulse, `tx_valid_o` and `tx_data_o` are compared on every
edge. The shift sequence and completion timing are additionally checked
against literal closed-form expectations (`SB` after `k` shifts is the byte
shifted left `k` with `k` ones) so the model and the RTL cannot share a
mistake. Seed 67 is the registry default; the random phase prints and
accepts any seed.

The bench drives one system edge at a time: a tick and at most one register
access (presented for exactly one cycle, like the memory map does).

Checks, in order:

- Reset: SB `$00`, SC `$7E`; `$FF00`, `$FF03`, `$FF04`, `$FF0F` and `$FF7F`
  are not claimed and get no response; SC bits `[6:1]` are not stored; the
  clock select alone (`$01`) transfers nothing over 2,048 ticks.
- The bench plays the timer: it drives `shift_clock_i` on every 128th tick of
  a free-running count, and `start` waits for that count to reach zero
  before the SC write so the closed-form timings below hold.
- Closed-form transfer of `$A5` with `$81`: SB reads the literal shifted
  value before and after each of the first seven shifts (128 ticks apart,
  reads are not ticks), SC reads `$FF` meanwhile, no pulse before the
  1024th tick, exactly one pulse one cycle after it carrying `$A5`, then SB
  `$FF` and SC `$7F`; a further 2,048 ticks add no completion and
  `tx_data_o` holds `$A5`.
- Idle edges never advance (384 idle edges leave SB unchanged); a transfer
  with the real 24-edge tick spacing completes on the same 1024th tick.
- External clock (`$80`): 2,048 ticks leave SB unchanged and SC `$FE` with
  no completion; writing `$00` clears the enable.
- Cancel after three shifts (SC `$01`): SB holds the three-shift value,
  nothing completes later; a restart (`$81`) 5 x 128 + 7 ticks in completes
  exactly 1017 ticks after the restart (the clock is not restarted) with the
  bits shifted from the restart value; an SB write after two shifts supplies the remaining six
  bits; an SB write on a shift tick wins while the old bit 7 went out; an
  SC `$81` write on the completing tick keeps the completion and restarts.
- Reset mid-transfer cancels it.
- 1,500 seeded random edges (ticks on half, writes to SB/SC/unclaimed,
  reads) against the model, then 12 steered episodes: each starts a random
  byte with a random tick spacing (1-3 edges), runs a random part of the
  byte, applies one perturbation in round robin (none, SB write, cancel,
  restart) and runs past the byte period; exactly nine episodes must
  complete (all but the three cancels), with every register read after
  each.

Bounds: 100,000 system edges (about 82,000 used), 120-second wall timeout.

Run:

```sh
python3 tools/build/build.py test n2m_serial
python3 tools/build/build.py test n2m_serial --seed <n>
```

The RTL's assertions are active and fatal.

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) transmits `"N2M"` and a joypad
byte one transfer at a time, sleeping in HALT until each serial interrupt;
the bench checks the exact byte string and completion ticks on the system's
observation port, the entry tick of each interrupt, the handler's SB/SC
reads, and an external-clock transfer that waits and is cancelled.

## Limits

The focused test does not model a partner's clock or data, CGB fast serial
The divider-phase alignment itself is checked at system level by Mooneye
`serial/boot_sclk_align-dmgABCmgb`.
