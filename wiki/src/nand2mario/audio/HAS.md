# nand2mario audio high-level architecture

## Scope

Proposed scope, pending owner confirmation in #419: nand2mario is silent and register-correct. The DMG APU is present as a **powered-off register gateway**: it has no channel, frame sequencer, DAC, mixer or audio pin. This matches the standalone nand2mario gateway and a DMG whose APU is off. A sound-producing APU (register-accurate channels, then audio output on a board) is a separate owner decision, tracked in issue #419's audio-scope analysis.

## Registers

`n2m_apu` sits on the [system I/O fan-out](../system/HAS.md#io-fan-out) and claims `$FF10-$FF3F`. It answers in the same cycle as the request, with no fault.

- `$FF10-$FF2F`: writes are ignored, because power stays off and NR52 bit 7 can't be set. A read returns the register's read-back mask: unimplemented and unused bits read 1, and every stored bit is 0.

| Register | Address | Read | Register | Address | Read |
| --- | --- | --- | --- | --- | --- |
| NR10 | `$FF10` | `$80` | NR30 | `$FF1A` | `$7F` |
| NR11 | `$FF11` | `$3F` | NR31 | `$FF1B` | `$FF` |
| NR12 | `$FF12` | `$00` | NR32 | `$FF1C` | `$9F` |
| NR13 | `$FF13` | `$FF` | NR33 | `$FF1D` | `$FF` |
| NR14 | `$FF14` | `$BF` | NR34 | `$FF1E` | `$BF` |
| — | `$FF15` | `$FF` | — | `$FF1F` | `$FF` |
| NR21 | `$FF16` | `$3F` | NR41 | `$FF20` | `$FF` |
| NR22 | `$FF17` | `$00` | NR42 | `$FF21` | `$00` |
| NR23 | `$FF18` | `$FF` | NR43 | `$FF22` | `$00` |
| NR24 | `$FF19` | `$BF` | NR44 | `$FF23` | `$BF` |
| NR50 | `$FF24` | `$00` | NR51 | `$FF25` | `$00` |
| NR52 | `$FF26` | `$70` (power off, no channel active) | — | `$FF27-$FF2F` | `$FF` |

- `$FF30-$FF3F`: wave RAM, 16 bytes of plain read/write storage. On real hardware its power-up content is undefined. Here core reset clears it to `$00`, so simulation is deterministic.

The masks restate the SameBoy `Core/apu.c` `read_mask` table (MIT), the same pinned model the standalone nand2mario gateway cites. The RTL is an independent rewrite to this repository's peripheral-port contract; see the [source lineage](../source-lineage.md) row for `src/rtl/audio/n2m_apu.sv`.

## Compatibility

Before this block, the range fell to the open-bus default (`$FF` for everything, writes lost). NR52 read `$FF`, which claimed power on with all four channels active, and wave RAM did not hold data. Software that polls NR52 or reads back wave RAM now sees DMG powered-off values.

## Verification

See [DV.md](DV.md).
