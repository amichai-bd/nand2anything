# nand2mario serial verification

## Strategy

Target `n2m_serial`: cocotb, Verilator 5.052; the independent
[model](../../../../src/nand2mario/dv/serial/serial_model.py) checks reads,
interrupt and transmit outputs, with literal closed forms (SB after `k`
shifts). The bench pulses `shift_clock_i` every 128th tick of a free-running
count and starts transfers at count zero. Seed 67; 100,000 edges (about
82,000 used), 120 s.

```sh
python3 tools/build/build.py test n2m_serial [--seed <n>]
```

## Test map

| Requirement | Check |
| --- | --- |
| SER-R7 | Reset SB `$00`, SC `$7E`; `$FF00`, `$FF03`, `$FF04`, `$FF0F`, `$FF7F` unclaimed and unanswered; SC `[6:1]` not stored. |
| SER-R4 | Clock select alone (`$01`) transfers nothing over 2,048 ticks; `$80` leaves SB unchanged and SC `$FE` for 2,048 ticks, no completion; `$00` clears the enable. |
| SER-R1, SER-R3 | `$A5` with `$81`: SB reads the literal value around each of the first seven shifts (128 ticks apart), SC `$FF`; no pulse before tick 1024, one pulse a cycle after carrying `$A5`, then SB `$FF`, SC `$7F`; 2,048 more ticks add none and `tx_data_o` holds. |
| SER-R1 | 384 idle edges leave SB unchanged; real 24-edge tick spacing completes on the same 1024th tick. |
| SER-R6, SER-R2 | Cancel after three shifts holds SB, nothing completes; restart (`$81`) 5 x 128 + 7 ticks in completes exactly 1017 ticks later (clock not restarted) with the restart bits; SC `$81` on the completing tick keeps the completion and restarts. |
| SER-R5 | SB write after two shifts supplies the remaining six bits; SB write on a shift tick wins while the old bit 7 went out. |
| Reset | Reset mid-transfer cancels it. |
| All | 1,500 random edges (ticks on half; SB/SC/unclaimed writes; reads), then 12 steered episodes (random byte, tick spacing 1-3, perturbation round robin none/SB write/cancel/restart): exactly nine complete. |

## Composed coverage

The [`n2m_system` smoke](../system/DV.md) transmits `"N2M"` and a joypad
byte, sleeping in HALT until each interrupt; the bench checks the byte
string, completion and entry ticks, the handler's SB/SC reads and an
external-clock transfer that waits and is cancelled. Divider-phase
alignment (SER-R2) is checked by Mooneye `serial/boot_sclk_align-dmgABCmgb`
([conformance](../conformance/DV.md)).
