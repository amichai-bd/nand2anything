# nand2mario DMA architecture

`n2m_dma` is the DMG OAM DMA (`$FF46` register, 160-byte engine, CPU bus
gate) and the second bus master, between the [core](../core/HAS.md) and
the [memory map](../memory/HAS.md). Transfer state changes only on a *tick*
(`machine_cycle_enable_i`) in the 25 MHz domain. Independent rewrite from
Pan Docs.

## Register

| Register | Address | Read | Write |
| --- | --- | --- | --- |
| DMA | `$FF46` | Last written value (`$00` after reset). | Source page `$XX`: starts a transfer of `$XX00-$XX9F`. Pages `$E0-$FF` read the WRAM echo, page `$XX - $20`. |

## Transfer

| ID | Requirement |
| --- | --- |
| DMA-R1 | A write inside machine cycle `W` (ending at tick `T0`) arms at `T0`; the transfer starts at `T1` and copies byte `k` (0..159) during the cycle beginning at `T1 + k`, reading `$XX00 + k` and writing OAM `$FE00 + k` on the edge the read is answered; it ends at `T1 + 160` (160 M-cycles after a one-cycle setup). |
| DMA-R2 | Source reads use the memory map's CPU path and its rules: ROM and cartridge RAM go to the [cartridge port](../cartridge/HAS.md#interface) (banked, `$FF` while RAM disabled); a VRAM byte read while the [PPU blocks VRAM](../video/HAS.md#requirements) returns `$FF` (DMG bus conflict not modelled). OAM writes land in any PPU mode; an overlapping OAM scan sees whatever OAM holds ([video sampling](../video/HAS.md#sampling-and-simplifications)). |
| DMA-R3 | A write while **armed** restarts: the first transfer still copies byte 0, the restart begins at offset 0 one tick later; both read the last-written page, so 161 bytes are written over 161 restricted cycles. A write while **running** (the I/O window stays reachable) restarts two ticks later at offset 0 from the new page, with the restriction continuous. |
| DMA-R4 | Reset ends any transfer and clears the register; OAM is unchanged. |
| DMA-R5 | If a slow backing (SDRAM serving a load or refresh) still owes a byte at the next tick, the offset holds and the transfer stretches by that cycle; a pending (re)start also waits. Timing is exact whenever the backing answers within the cycle. |

## CPU access during a transfer

While active the CPU loses OAM and the bus the transfer reads (DMG separate
external and VRAM buses):

| Source page | Blocked for the CPU |
| --- | --- |
| VRAM `$80-$9F` | VRAM `$8000-$9FFF` |
| Any other | External bus: `$0000-$7FFF`, `$A000-$FDFF` |
| Always | OAM and unusable `$FE00-$FEFF` |

The other bus, the I/O window `$FF00-$FF7F` (so the register reads back and
restarts), HRAM and IE stay reachable. The DMA block answers a blocked
request itself: `$FF` read, write dropped, one-edge latency, one response.
Hardware returns the byte being moved; returning `$FF` is a project choice
(#471). The level is sampled at acceptance: a request accepted on the start
edge is served, one accepted on the end edge is restricted.

Programs start DMA from an HRAM routine that waits 160 machine cycles
(`LD A, 40`; `DEC A / JR NZ`).

## Bus ownership

Unrestricted CPU requests are forwarded unchanged. Engine reads use the
same path (kind `DATA`); CPU and engine never both hold the memory: an
engine read waits for an outstanding CPU response, and a CPU request waits
for the engine's (at most two edges). OAM is written through the memory's
[DMA write port](../memory/HAS.md#ppu-access-and-blocking).

## Interface

| Port | Direction | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | in | 25 MHz, active-high synchronous reset. |
| `machine_cycle_enable_i` | in | Tick. |
| `io_request_i`, `io_response_o`, `io_selected_o` | peripheral | [Peripheral port](../memory/HAS.md#peripheral-port) for `$FF46`. |
| `cpu_request_i`, `cpu_response_o` | CPU bus | [Interface records](../core/HAS.md#project-interface-package); held until response. |
| `mem_request_o`, `mem_response_i` | memory bus | Held until response. |
| `oam_write_o`, `oam_address_o[7:0]`, `oam_data_o[7:0]` | out | One OAM byte per asserted edge. |
| `active_o` | out | High during the transfer cycles. |

## Architecture

[`n2m_dma_pkg`](../../../../src/nand2mario/rtl/dma/n2m_dma_pkg.sv) holds
the address, length 160, `source_page` (`$E0-$FF` alias) and
`restricted(address, page)`. [`n2m_dma`](../../../../src/nand2mario/rtl/dma/n2m_dma.sv)
holds register, state, engine and gate; all registers use canonical macros.

- **Register.** `page_q` is `N2A_DFF_RST_EN`, written by a `$FF46` write; combinational response.
- **State (ticks only).** `pending_q` is set by a register write (winning over a same-edge tick) and moves to `armed_q` at the next tick. A tick with `armed_q` and no owed byte sets `active_q`, `offset_q = 0`, `need_q`. A tick with `active_q` and no owed byte ends at offset 159, else increments and sets `need_q`. A restart wins at its start tick. `active_o = active_q`.
- **Engine.** `engine_start = need_q && !cpu_busy_q` presents a read of `{source_page(page_q), offset_q}`; `busy_q` holds it to `mem_response_i.valid`, whose edge pulses `oam_write_o` with the response data (no data register). On the on-chip backing a byte takes about five of the 23-24 edges.
- **Gate.** `cpu_accept = cpu_request_i.valid && !cpu_busy_q && !engine_present` (`engine_present = engine_start || busy_q`). A restricted accept sets `blocked_q` for one cycle (`valid`, no fault, `$FF`) and is never forwarded, so neither memory nor the register sees it. Otherwise the request is forwarded until the memory response. The memory mux presents the engine read whenever `engine_present`.

Fatal simulation assertions: `byte_not_rearmed_while_owed`,
`one_master_outstanding`, `response_has_owner`, `offset_in_transfer`,
`cpu_request_held`, known controls.

## Out of scope

| Gap | Reason |
| --- | --- |
| OAM corruption (16-bit inc/dec in `$FE00-$FEFF` during mode 2) | No pinned game or passing Mooneye ROM needs it; needs per-row scan state. |
| Conflict-read values | `$FF` instead (#471); unobserved by passing ROMs and games. |
| CGB HDMA/GDMA; scan overlap beyond the sampling rule | Not DMG. |
| Mooneye `oam_dma/sources-GS` | Times out on cartridge type `$1B` (MBC5); a mapper gap ([conformance](../conformance/DV.md#pinned-passing-set-and-known-failures)). |

## Files

| Path | Role |
| --- | --- |
| [`rtl/dma/`](../../../../src/nand2mario/rtl/dma/) | Package and block |
| [`dv/dma/dma_model.py`](../../../../src/nand2mario/dv/dma/dma_model.py) | Python model |
| [`dv/dma/test_dma.py`](../../../../src/nand2mario/dv/dma/test_dma.py), [`n2m_dma_fixture.sv`](../../../../src/nand2mario/dv/dma/n2m_dma_fixture.sv) | Focused test, registry target `n2m_dma` |
