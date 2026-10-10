# nand2mario DMA verification plan

## Focused target

`n2m_dma` is a cocotb test with Verilator 5.052 through the repository
builder at the 25 MHz clock contract. It elaborates
[`n2m_dma_fixture`](../../../../src/nand2mario/dv/dma/n2m_dma_fixture.sv):
the real `n2m_timebase`, the DMA block between the test's CPU request port
and the real `n2m_memory`, a peripheral fan-out holding only the DMA
register, and the memory's PPU-side ports (blocking levels, OAM read port)
plus the DMA observation (active level, OAM write port) exposed. The oracle
is the independent Python [DMA model](../../../../src/nand2mario/dv/dma/dma_model.py)
written from [HAS.md](HAS.md) and the
[memory model](../../../../src/nand2mario/dv/memory/memory_model.py); a
monitor steps the DMA model at every machine tick, compares the active
level after each tick with the RTL and records every OAM write with the
tick it follows. Seed 79 is the registry default; the random phases print
and accept any seed. Stores are filled with seeded garbage before the first
edge; the ROM is loaded through the load port and the WRAM/VRAM source
pages are written through the bus.

The bench plays the CPU: each request is held until its response and the
latency is bounded (four edges, three at the window boundaries).

Checks, in order:

- Reset: the register reads `$00`, the level is low, an ordinary access has
  the one-edge latency.
- Transfer from WRAM page `$C0` (external bus) with CPU accesses during the window: both
  HRAM ends take a write and read it back, the DMA register reads `$C0`, a
  VRAM write reads back (other bus), `$FE9F`, `$FE10`, `$C000`, `$0100`
  and `$A000` read `$FF`, and IE takes a write; then 50 random accesses over
  the same address classes. The level is high exactly from
  the second tick after the write's tick for 160 ticks, the 160 OAM writes
  follow the model's schedule byte for byte (byte `k` after tick
  `write + 2 + k`), OAM read through the CPU and through the PPU port
  equals the source, restricted writes left their stores unchanged. A
  negative control flips one expected OAM byte and must fail.
- Window boundaries: a read accepted on the edge sampling the start tick
  returns data; one accepted on the edge sampling the end tick returns
  `$FF`.
- Every source class: ROM page `$12`; VRAM page `$91` with the PPU's VRAM
  blocking raised for bytes 40-89 (those read `$FF`, the others their
  bytes); the echo pages `$E3` and `$FF` (pages `$C3` and `$DF`); absent
  cartridge RAM page `$A0` (all `$FF`).
- VRAM-source transfer (page `$91`, VRAM bus) with CPU traffic: WRAM takes a
  write and reads it back, ROM and cartridge RAM are forwarded, `$8000`,
  `$9FFF`, `$9100`, `$FE00` and `$FE9F` read `$FF` and their writes are dropped
  (VRAM keeps its bytes); then 40 random accesses over both buses.
- Echo-source transfer (`$E3` reads `$C3`, external bus) with traffic: WRAM
  through both aliases reads `$FF` and a write is dropped; VRAM is served.
- Mutation check: blocking every bus during the transfer fails the WRAM-source
  traffic (VRAM read `$FF` where the model expects the written byte).
- A register write after 50 bytes of a transfer restarts it: the write log
  follows the model (the first page's bytes up to the restart, then bytes
  0-159), the level is continuous until 160 ticks after the restart starts,
  OAM equals the new page and the register reads it.
- Two writes one tick apart (the second while armed): the write log shows
  byte 0 then bytes 0-159, all from the second page and matching the
  model's schedule, the level spans exactly 161 ticks from the first start,
  OAM equals the second page and the register reads it.
- Reset after about 30 bytes: the level and the register clear, OAM keeps
  the bytes copied so far, ordinary accesses resume with latency one.

A slow-backing scenario stalls the fixture's backing (`backing_stall_i`) for 30-80 edges at six random points of a ROM-page transfer: every byte is written exactly once in order, the transfer stretches past 160 cycles and OAM ends an exact copy (#442; the pre-fix RTL fails it on `byte_done_before_tick`).

The RTL assertions (`byte_not_rearmed_while_owed`, `one_master_outstanding`,
`response_has_owner`, `offset_in_transfer`, `cpu_request_held`, the memory
map's `request_held`, `request_matches_held`, `dma_oam_port_uncontended`)
are active and fatal.

Bounds: 400,000 counted edges, the builder's 120-second wall timeout, a
20 ms simulated-time guard. The run is about 72,000 edges.

Run:

```sh
python3 tools/build/build.py test n2m_dma
python3 tools/build/build.py test n2m_dma --seed <n>
```

## System test

The [`n2m_system_objects`](../system/DV.md#n2m_system-objects-frame)
target is the integration consumer: its program copies OAM through the
transfer from an HRAM routine inside the VBlank handler, the test observes
the level for exactly 160 machine cycles from the register write's
retirement tick with every retirement in HRAM, and the captured frame
shows the copied sprites.

## Limits

OAM corruption, the DMG conflict read values and a transfer overlapping the
PPU's OAM scan are not covered.
