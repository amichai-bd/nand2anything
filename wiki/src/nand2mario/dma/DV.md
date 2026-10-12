# nand2mario DMA verification

## Strategy

Target `n2m_dma` over
[`n2m_dma_fixture`](../../../../src/nand2mario/dv/dma/n2m_dma_fixture.sv)
(real timebase and `n2m_memory`, a DMA-only fan-out, PPU ports exposed).
The [DMA](../../../../src/nand2mario/dv/dma/dma_model.py) and
[memory](../../../../src/nand2mario/dv/memory/memory_model.py) models are
stepped every tick, checking the level and each OAM write's tick; stores
start as garbage; the bench CPU holds requests (latency at most four edges,
three at window boundaries). Seed 79; 400,000 edges (about 72,000 used),
120 s, 20 ms. RTL and memory assertions (`request_held`,
`request_matches_held`, `dma_oam_port_uncontended`) are fatal.

```sh
python3 tools/build/build.py test n2m_dma [--seed <n>]
```

## Test map

| Requirement | Check |
| --- | --- |
| DMA-R4 | Reset: register `$00`, level low, one-edge latency. |
| DMA-R1, CPU access | WRAM page `$C0`: HRAM ends write/read back, register reads `$C0`, VRAM write reads back, `$FE9F`, `$FE10`, `$C000`, `$0100`, `$A000` read `$FF`, IE writes; 50 random accesses. Level high from the second tick after the write's tick for 160 ticks; byte `k` after tick `write + 2 + k`; OAM via CPU and PPU port equals the source; blocked writes leave stores unchanged. A flipped expected byte must fail. |
| Window | Read accepted on the start-tick edge returns data; on the end-tick edge `$FF`. |
| DMA-R2 | ROM page `$12`; VRAM page `$91` with PPU VRAM blocking on bytes 40-89 (those `$FF`); echo `$E3`, `$FF` (pages `$C3`, `$DF`); absent cartridge RAM `$A0` (all `$FF`). |
| CPU access | VRAM page `$91`: WRAM served, ROM and cartridge RAM forwarded, `$8000`, `$9FFF`, `$9100`, `$FE00`, `$FE9F` read `$FF` and drop writes; 40 random accesses. Echo `$E3`: WRAM via both aliases `$FF`, write dropped, VRAM served. Mutation (block every bus) fails. |
| DMA-R3 | Write after 50 bytes: first page's bytes then 0-159, level continuous to 160 ticks after the restart, OAM and register equal the new page. Two writes one tick apart: byte 0 then 0-159 all from the second page, level 161 ticks. |
| DMA-R4 | Reset after about 30 bytes clears level and register, OAM keeps copied bytes, latency one resumes. |
| DMA-R5 | `backing_stall_i` for 30-80 edges at six random points of a ROM transfer: each byte once in order, stretched past 160 cycles, exact OAM (#442). |

## System test

[`n2m_system_objects`](../system/DV.md#n2m_system-objects-frame) copies OAM
from an HRAM routine in the VBlank handler; the level lasts exactly 160
machine cycles from the write's retirement tick with every retirement in
HRAM, and the frame shows the sprites. OAM corruption, conflict values and
scan overlap are not covered.
