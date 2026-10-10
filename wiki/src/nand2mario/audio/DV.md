# nand2mario audio verification plan

## Focused target

`n2m_apu` is a cocotb test on the public ports (peripheral request/response and selection), run with Verilator 5.052 through the repository builder at the 25 MHz clock contract. The oracle is the [APU model](../../../../src/nand2mario/dv/audio/apu_model.py), a literal restatement of the [HAS](HAS.md) table. The test also checks NR52 = `$70` directly. Seed 71 is the registry default.

Checks:

- After reset, every address `$FF10-$FF3F` reads its mask, and wave RAM reads `$00`.
- Writes of `$00`, `$FF` and `$80` to every `$FF10-$FF2F` address are ignored: a full re-read matches the masks after each pass.
- Wave RAM takes two full 16-byte patterns, each written and then read back.
- 200 random reads and writes across the range match the model.
- `$FF00`, `$FF0F`, `$FF40`, `$FF46`, `$FF7F`, `$FE9F`, `$0000` and `$FFFF` are not selected and get no response.
- A write presented with `valid` low doesn't land.
- A second reset clears wave RAM again.

A changed NR52 mask (`$70` → `$71`) fails the target; I checked this by mutating it locally.

## System coverage

`n2m_system` instantiates the block on its fan-out. The claim-exclusivity assertion includes `apu_selected`. Every system, board and snapshot target still compiles with the block and passes, because none of their owned programs touches `$FF10-$FF3F`.

```sh
python3 tools/build/build.py test n2m_apu
```
