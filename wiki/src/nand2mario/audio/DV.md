# nand2mario audio verification

## Strategy

`n2m_apu`: cocotb on the public ports, Verilator 5.052. The cycle-level [APU model](../../../../src/nand2mario/dv/audio/apu_model.py) checks every read (a same-edge step and write apply step first). Test `apu_contract` runs four scenarios from reset; seed 71.

- **Power and masks:** post-boot reset reads (NR52 `$F1`, NR11/NR12/NR50/NR51 `$BF/$F3/$77/$F3`); power off (NR52 `$70`) and a full masked read-back; writes ignored while off, length loads accepted; power on (NR52 `$F0`), full register read-back; trigger sets status (`$F1`); power off clears registers and status but keeps wave RAM; unclaimed addresses are neither selected nor answered.
- **Length and status:** channel 2 length expiry through sequencer steps; DAC off clears status; trigger with DAC off stays off; channel 3 256-length and NR30 gate; the first-half extra length clock turning channel 4 off.
- **Sweep:** trigger-time overflow, sweep-step overflow, and negate mode staying on.
- **Random traffic:** 6000 seeded cycles of register, NR52 and wave RAM writes and reads mixed with sequencer steps (some on the same edge as a write), then a full read-back.

Mutation check: disabling the extra length clock in the RTL fails the target (NR52 read `$F8` where the model expects `$F0`).

```sh
python3 tools/build/build.py test n2m_apu
```

## System coverage

`n2m_system` wires `n2m_timer.sequencer_bit_o` to the APU, and its claim-exclusivity assertion includes `apu_selected`. The system, board and snapshot programs do not touch `$FF10-$FF3F`.
