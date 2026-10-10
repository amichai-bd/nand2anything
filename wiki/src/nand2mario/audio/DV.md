# nand2mario audio verification plan

## Focused target

`n2m_apu` is a cocotb test on the public ports (peripheral request/response and selection, and the frame-sequencer bit), run with Verilator 5.052 through the repository builder at the 25 MHz clock contract. The oracle is the cycle-level [APU model](../../../../src/nand2mario/dv/audio/apu_model.py), which restates the [HAS](HAS.md) behaviour: a frame-sequencer step and a write on the same edge apply step first. Every read is compared with the model. The single registry test `apu_contract` runs four scenarios, each from reset. Seed 71 is the registry default.

- **Power and masks:** post-boot reset reads (NR52 `$F1`, NR11/NR12/NR50/NR51 `$BF/$F3/$77/$F3`); power off (NR52 `$70`) and a full masked read-back; writes ignored while off, length loads accepted; power on (NR52 `$F0`), full register read-back; trigger sets status (`$F1`); power off clears registers and status but keeps wave RAM; unclaimed addresses are neither selected nor answered.
- **Length and status:** channel 2 length expiry through sequencer steps; DAC off clears status; trigger with DAC off stays off; channel 3 256-length and NR30 gate; the first-half extra length clock turning channel 4 off.
- **Sweep:** trigger-time overflow, sweep-step overflow, and negate mode staying on.
- **Random traffic:** 6000 seeded cycles of register, NR52 and wave RAM writes and reads mixed with sequencer steps (some on the same edge as a write), then a full read-back.

Mutation check: disabling the extra length clock in the RTL fails the target (NR52 read `$F8` where the model expects `$F0`).

## System coverage

`n2m_system` wires `n2m_timer.sequencer_bit_o` to the APU. The claim-exclusivity assertion includes `apu_selected`. System, board and snapshot targets pass unchanged, because none of their owned programs touches `$FF10-$FF3F`.

```sh
python3 tools/build/build.py test n2m_apu
```
