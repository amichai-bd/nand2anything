# nand2mario audio architecture

`n2m_apu` is a **silent register block** (owner decision, #419): DMG register behaviour (power, status, length, triggers, channel-1 sweep overflow, DAC enables, wave RAM) with no waveform, envelope output, DAC, mixer or audio pin.

Core reset leaves the **DMG post-boot state** (Pan Docs; there is no boot ROM): power on, channel 1 active (NR52 reads `$F1`), NR11 `$BF` (reads `$BF`), NR12 `$F3`, NR50 `$77`, NR51 `$F3`, every other register zero. Power-off values follow from writing NR52 `$00`.

## Registers

It claims `$FF10-$FF3F` on the [I/O fan-out](../system/HAS.md#io-fan-out), answering in the same cycle without fault. `$FF10-$FF25` read (mask | stored byte); `$FF15`, `$FF1F`, `$FF27-$FF2F` read `$FF`; NR52 reads `{power, 111, channel 4..1 status}`.

| Register | Address | Mask | Register | Address | Mask |
| --- | --- | --- | --- | --- | --- |
| NR10 | `$FF10` | `$80` | NR30 | `$FF1A` | `$7F` |
| NR11 | `$FF11` | `$3F` | NR31 | `$FF1B` | `$FF` |
| NR12 | `$FF12` | `$00` | NR32 | `$FF1C` | `$9F` |
| NR13 | `$FF13` | `$FF` | NR33 | `$FF1D` | `$FF` |
| NR14 | `$FF14` | `$BF` | NR34 | `$FF1E` | `$BF` |
| NR21 | `$FF16` | `$3F` | NR41 | `$FF20` | `$FF` |
| NR22 | `$FF17` | `$00` | NR42 | `$FF21` | `$00` |
| NR23 | `$FF18` | `$FF` | NR43 | `$FF22` | `$00` |
| NR24 | `$FF19` | `$BF` | NR44 | `$FF23` | `$BF` |
| NR50 | `$FF24` | `$00` | NR51 | `$FF25` | `$00` |
| NR52 | `$FF26` | `$70` | — | — | — |

The masks restate the SameBoy `Core/apu.c` `read_mask` table (MIT). Behaviour references are Pan Docs and SameBoy; the RTL is an independent implementation (no code copied).

## Behaviour

- **Power (NR52 bit 7).** Power off clears NR10-NR51, every channel status bit, and the sweep state; writes to NR10-NR51 are then ignored, except that the DMG length loads (NR11/NR21 bits 5-0, NR31, NR41 bits 5-0) still set the length counters. Power on resets the frame sequencer so the next step is step 0. Wave RAM is not affected by power.
- **Frame sequencer.** Each falling edge of DIV bit 4 (the timer's machine-cycle divider bit 10, `sequencer_bit_o`) is one step, eight steps per cycle (512 Hz at DMG speed). Steps 0, 2, 4, 6 clock length counters; steps 2 and 6 clock the sweep. A DIV write that drops the bit also steps it, as on DMG. Nothing steps while power is off.
- **Length.** Counters hold the remaining length (64 for channels 1, 2, 4; 256 for channel 3). A length clock with length enable (NRx4 bit 6) set decrements a nonzero counter; reaching zero clears the channel status. Enabling length in the first half of a period (the next step does not clock length) clocks it once more, and that can turn the channel off unless the same write triggers.
- **Trigger (NRx4 bit 7).** Sets the channel status if its DAC is on; reloads a zero counter to full (full - 1 if length is enabled in the first half). Channel 1 loads the shadow frequency, reloads the sweep timer (period 0 counts as 8), enables the sweep if period or shift is nonzero, and with a nonzero shift turns the channel off if the first calculation exceeds `$7FF`.
- **Sweep.** On a sweep step the timer counts down; on expiry it reloads, and with sweep enabled and a nonzero period it computes the next frequency: over `$7FF` turns channel 1 off, otherwise with a nonzero shift it is written back to the shadow and NR13/NR14 and a second overflow check runs. The negate-to-add mode-change quirk is out of scope.
- **DACs.** Channel 1, 2, 4 DACs are on when NRx2 bits 7-3 are nonzero; channel 3 when NR30 bit 7 is set. Turning a DAC off clears that channel's status at once.
- **Wave RAM** `$FF30-$FF3F` is 16 bytes of plain storage, cleared by core reset (undefined on hardware). The DMG access-while-channel-3-plays behaviour is out of scope: reads and writes always reach the addressed byte.

Envelope and LFSR state have no register-visible effect beyond the DAC gate and are not modelled.

## Files

| Path | Role |
| --- | --- |
| [`rtl/audio/n2m_apu.sv`](../../../../src/nand2mario/rtl/audio/n2m_apu.sv) | RTL |
| [`dv/audio/apu_model.py`](../../../../src/nand2mario/dv/audio/apu_model.py) | Model; [DV.md](DV.md) owns verification |
