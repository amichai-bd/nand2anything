# nand2mario DMA high-level architecture

## Purpose

`n2m_dma` is the DMG OAM DMA: the `$FF46` register, the engine that copies
160 bytes from a source page into OAM, and the CPU bus gate that keeps the
CPU off the buses the transfer uses. It is the second bus master of the
system: it sits between the [core](../core/HAS.md) and the
[memory map](../memory/HAS.md) and owns the CPU's bus while a transfer
runs. The register attaches to the memory map's
[peripheral port](../memory/HAS.md#peripheral-port) through the
[system I/O fan-out](../system/HAS.md#io-fan-out); the engine counts the
machine-cycle enable of the [timebase](../core/HAS.md#initial-timebase-interface).
It is an independent rewrite from public Game Boy documentation (Pan Docs);
the [source lineage](../source-lineage.md) records the reference DMA as
behavior evidence only.

## Timebase and granularity

The block works at **machine-cycle granularity** in the 25 MHz system
domain: the transfer state changes only on edges where
`machine_cycle_enable_i` is sampled high (a *tick*), and one byte is copied
in each machine cycle of the transfer, through the ordinary memory map
inside that cycle (a few system edges after the tick). The register write
itself lands on whatever system edge the peripheral port delivers it.

## Register

| Register | Address | Read | Write |
| --- | --- | --- | --- |
| DMA | `$FF46` | The last written value (`$00` after reset; no boot ROM runs). | The source page `$XX`: starts a transfer from `$XX00-$XX9F` after the delay below. Pages `$E0-$FF` read the WRAM echo, that is page `$XX - $20` (the DMG external bus never reaches OAM, the I/O window or HRAM as a source). |

## Transfer

- A write at a system edge inside machine cycle `W` (the cycle ending at
  tick `T0`) arms the transfer at `T0`; the transfer **starts at the next
  tick** `T1` and copies byte `k` (`k = 0..159`) during the machine cycle
  that begins at tick `T1 + k`, reading `$XX00 + k` and writing OAM `$FE00
  + k` on the same edge the read is answered. It **ends** at tick
  `T1 + 160`. The transfer is therefore active for exactly 160 machine
  cycles, beginning one full machine cycle after the one holding the write
  (Pan Docs: 160 M-cycles after a one-cycle setup).
- The source byte is read through the memory map's CPU path, so the map's
  own rules apply: ROM and cartridge RAM pages go to the
  [cartridge port](../cartridge/HAS.md#interfaces) (banked by the
  mapper, one outstanding request, `$FF` while cartridge RAM is disabled),
  VRAM, WRAM and the echo return their bytes, and a VRAM byte read while the
  [PPU blocks VRAM](../video/HAS.md#required-behavior) (mode 3) returns
  `$FF` (a documented project choice; the DMG bus conflict is not modeled).
  The OAM write lands regardless of the PPU mode; a transfer overlapping
  the PPU's OAM scan is visible to the scan as whatever bytes OAM holds at
  that moment ([video sampling](../video/HAS.md#sampling-and-simplifications)).
- A second write while the transfer is **armed** (before it starts)
  restarts it: the first transfer still starts at its tick and copies its
  byte 0, then the restart begins at offset 0 one tick later; both reads
  use the page last written, so 161 bytes are written and the restriction
  spans 161 machine cycles. A write while the transfer **runs**
  reaches the register (the I/O window stays reachable, below) and restarts
  the same way: the running transfer continues until the restart starts two
  ticks later at offset 0 from the new page, so the restriction stays
  continuous. The register reads the last written page.
- Reset ends any transfer, clears the register and leaves OAM unchanged.

## CPU access during a transfer

While the transfer is active (the 160 machine cycles) the CPU loses the bus
the transfer reads from and OAM. The DMG has separate external and VRAM
buses (Pan Docs, OAM DMA bus conflicts). A VRAM source (`$80-$9F`) blocks
VRAM `$8000-$9FFF`. Any other source blocks the external bus: ROM,
cartridge RAM, WRAM and echo (`$0000-$7FFF`, `$A000-$FDFF`). OAM and the
unusable window `$FE00-$FEFF` are always blocked. The other bus, the I/O
window `$FF00-$FF7F` (so the DMA register reads back and a write restarts
the transfer, see above), HRAM and IE `$FFFF` stay reachable. A blocked
request is answered by the DMA block itself with open-bus `$FF` for a read
and a dropped write, with the ordinary one-edge latency and exactly one
response, like a PPU-blocked access. Hardware returns the byte the DMA is
reading on a conflicting read; that is a documented gap here (#471). The
level is sampled with the request on its acceptance edge: a request
accepted on the edge where the transfer starts is still served, one
accepted on the edge where it ends is still restricted.

Programs follow the DMG convention: write the register from a routine in
HRAM that waits 160 machine cycles (for example `LD A, 40` then
`DEC A / JR NZ` four cycles per iteration) touching nothing but HRAM
before returning through the stack. The
[system objects program](../../../../src/nand2mario/sw/system/objects.asm)
does exactly this from its VBlank handler and reads the register back only
after the routine returns.

## Bus ownership

The DMA block forwards every CPU request it does not restrict to the memory
map unchanged and passes the response back. Its own source reads use the
same memory request path with read access kind `DATA`; the CPU and the
engine never hold the memory at the same time: an engine read waits for an
outstanding CPU response, and a CPU request presented while the engine
holds the memory is accepted after the engine's response (at most two edges
later, so the CPU's machine-cycle cadence is unaffected). The engine
writes OAM through the memory map's dedicated
[DMA write port](../memory/HAS.md#ppu-access-and-blocking), which never
meets a CPU OAM access because CPU OAM accesses are restricted while it
writes.

## Interface

[`n2m_dma`](../../../../src/nand2mario/rtl/dma/n2m_dma.sv):

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input | 25 MHz clock, active-high synchronous reset. |
| `machine_cycle_enable_i` | input | The timebase's one-cycle machine enable (a tick). |
| `io_request_i`, `io_response_o`, `io_selected_o` | peripheral port | The memory [peripheral port contract](../memory/HAS.md#peripheral-port) for `$FF46`: combinational decode and response, never a fault, a write lands on the edge that samples the response. |
| `cpu_request_i`, `cpu_response_o` | CPU bus | The CPU's request/response records ([core interface package](../core/HAS.md#project-interface-package)); the CPU holds a request until the response. |
| `mem_request_o`, `mem_response_i` | memory bus | The request presented to the memory map and its response; the block is a well-behaved requester (held until the response). |
| `oam_write_o`, `oam_address_o[7:0]`, `oam_data_o[7:0]` | output | One OAM byte per asserted edge into the memory map's DMA write port. |
| `active_o` | output | The transfer level: high during the 160 transfer cycles. |

## Consumers

[`n2m_system`](../system/HAS.md#composition-n2m_system) places the block
between the CPU and the memory map, attaches the register through the I/O
fan-out and connects the write port. The independent Python
[DMA model](../../../../src/nand2mario/dv/dma/dma_model.py) is the
verification oracle described in [DV.md](DV.md); the decomposition is in
[MAS.md](MAS.md).

## Out of scope here

OAM corruption, the DMG read-conflict values (`$FF` is returned instead),
a restart from a write during a running transfer (the write is a restricted
I/O access here),
CGB HDMA/GDMA, and the PPU's behavior when a transfer overlaps the OAM scan
beyond the sampling rule above.

These are known gaps, each with a reason:

- **OAM corruption.** The DMG OAM corruption bug (16-bit increment/decrement
  in `$FE00-$FEFF` during mode 2) is not modeled. No pinned game or passing
  Mooneye ROM depends on it, and modeling it needs per-row PPU scan state.
- **Conflict-read values.** A conflicting CPU read returns open-bus `$FF`, not
  the byte the DMA is moving. This is a project choice (#471). No passing
  Mooneye ROM or pinned game observes the difference.
- **Mooneye `oam_dma/sources-GS`.** It times out because its header declares
  cartridge type `$1B` (MBC5+RAM+BATTERY), and the cartridge implements
  ROM-only and MBC1 only. The sources it banks in are never mapped, so this
  gap is in the mapper, not in DMA. It is listed in Mooneye `known_failures`
  ([conformance DV](../conformance/DV.md#pinned-passing-set-and-known-failures)).

The DMA behavior that is modeled stays pinned by `n2m_dma` (level1) and by
the passing `oam_dma/` Mooneye ROMs.
