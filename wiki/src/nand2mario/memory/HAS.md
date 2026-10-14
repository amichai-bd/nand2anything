# nand2mario memory architecture

`n2m_memory` is the Game Boy memory map, the single CPU-bus responder (CPU
and DMA via [`n2m_system`](../system/HAS.md)), over the project dual-port
RAM `n2m_dual_port_ram`. 25 MHz, active-high synchronous reset. Banking,
DMA, registers, boot ROM and host peek belong elsewhere.

## System memory map

| Range | Destination | Size | Behavior |
| --- | --- | --- | --- |
| `$0000-$7FFF` | ROM window | 32 KiB | [Cartridge port](#cartridge-port): banked ROM reads; writes are MBC register writes. |
| `$8000-$9FFF` | VRAM | 8 KiB | Store; PPU port B; CPU blocked in mode 3. |
| `$A000-$BFFF` | Cartridge RAM | 8 KiB | [Cartridge port](#cartridge-port): banked RAM when present and enabled, else `$FF`, writes dropped. |
| `$C000-$DFFF` | WRAM | 8 KiB | Store. |
| `$E000-$FDFF` | Echo | alias | `$E000+n` is `$C000+n` both ways; `$DE00-$DFFF` have no alias. |
| `$FE00-$FE9F` | OAM | 160 B | Store; PPU port B; CPU blocked in modes 2-3; [DMA](../dma/HAS.md) write port. No corruption. |
| `$FEA0-$FEFF` | Unusable | none | `$FF`, writes ignored. |
| `$FF00-$FF7F` | [Peripheral port](#peripheral-port) | 128 B | Forwarded. |
| `$FF80-$FFFE` | HRAM | 127 B | Store. |
| `$FFFF` | IE | 1 B | All eight bits read back; `[4:0]` drive `interrupt_enable_o`; reset clears. |

Open bus `$FF` is the project value for every destination without storage.
Region bounds and sizes live in
[`n2m_memory_pkg`](../../../../src/nand2mario/rtl/memory/n2m_memory_pkg.sv)
(`ROM_BYTES` is the window); software placement in `cfg/cpu-software.json`
must agree (unit-tested).

## Bus protocol and latency

| ID | Requirement |
| --- | --- |
| MEM-R1 | A request is accepted on the first edge sampling `valid` with no response owed; the requester holds all fields until the response is sampled. |
| MEM-R2 | Internal destinations respond the cycle after acceptance (one-edge latency). A read returns the byte at the acceptance edge; a write applies once, on the response edge; a read after a write sees the new value. |
| MEM-R3 | Cartridge windows complete with the cartridge response: one edge plus the backing's delay (none on-chip). The core's early-response buffer absorbs latency shorter than a machine cycle. |
| MEM-R4 | Exactly one response per request, withdrawn once sampled; an idle bus sees none. Only the peripheral port can fault. |
| MEM-R5 | No response field depends combinationally on the live request; only `cart_request_o` does, by design. |
| MEM-R6 | Reset drops any pending response (including an awaited cartridge one) and clears IE; stores keep contents and have no reset or power-up value. Exception: while `vram_clear_i` is high, VRAM port A writes `$00` at `vram_clear_address_i` (reset lifted from that port), driven by the system's reset sweep. |

## PPU access and blocking

The PPU reads VRAM (`ppu_vram_read_i`, `ppu_vram_address_i[12:0]`,
`ppu_vram_data_o[7:0]`, `ppu_vram_valid_o`) and OAM (`ppu_oam_read_i`, `ppu_oam_address_i[7:0]`, `ppu_oam_data_o[7:0]`,
`ppu_oam_valid_o`) through port B: data and valid the cycle after a sampled read,
read-first against port A.

`vram_blocked_i` (mode 3) and `oam_blocked_i` (modes 2-3) are sampled at
acceptance: a blocked read returns `$FF`, a blocked write is dropped, both
answered once with one-edge latency; a level change after acceptance does
not alter the decision.

The DMA writes OAM through `dma_oam_write_i`, `dma_oam_address_i[7:0]`,
`dma_oam_data_i[7:0]` (one byte per sampled edge, any PPU level) on port A;
the [DMA restriction](../dma/HAS.md#cpu-access-during-a-transfer) keeps it
uncontended (asserted). DMA source reads obey every rule here.

## Peripheral port

`io_request_o`/`io_response_i` reach the [I/O fan-out](../system/HAS.md#io-fan-out).

- From the cycle after acceptance, `io_request_o` presents the held request (`valid`, `write`, `kind`, 16-bit `address`, `write_data`) unchanged until the response is sampled.
- The peripheral answers once, `valid` only while a request is presented; `read_data` and `fault` pass to the CPU in the same cycle, so a combinational responder gives one-edge latency.
- An unclaimed address gets the fan-out's default responder: same cycle, `$FF`, no fault, write ignored.

## Cartridge port

`cart_request_o`, `cart_ready_i`, `cart_response_i` attach the
[cartridge mapper](../cartridge/HAS.md).

- `cart_request_o` presents the **live** request from the acceptance cycle while it decodes to a cartridge window, so an immediately ready cartridge answers with one-edge latency.
- It stays presented until the edge sampling `cart_ready_i`, then `valid` is low until the response is sampled: at most one outstanding request.
- The cartridge answers once, only after acceptance and never combinationally; `fault` is always low (asserted).
- DMA is arbitrated in front of `n2m_memory` ([DMA](../dma/HAS.md#bus-ownership)).

## Architecture

**Decode.** `n2m_memory_decode` is a total priority chain giving
destination and 15-bit offset (ROM `[14:0]`; VRAM, WRAM, echo `[12:0]`; OAM
`[7:0]`; HRAM, peripheral `[6:0]`); two `N2A_ASSERT_PARAM` checks require
regions to tile 16 bits and sizes to match bounds.

### Request pipeline

Registers `pending_q`, `held_q` (accepted request), `blocked_q`,
`cart_wait_q`; decoders `u_decode_live` (live address) and `u_decode_held`.

- `accept = request_i.valid && !pending_q` captures `held_q` and sets `pending_q`. `blocked_q` captures a live VRAM/OAM destination with its blocking level; it gates the read now and the write later, and forces open bus.
- Store reads use the live decode on the acceptance edge; data is valid next cycle.
- The pending cycle muxes by held destination: store output, `ie_q`, `OPEN_BUS_DATA`, `io_response_i.read_data` or `cart_response_i.read_data`. `response_o.valid` is `pending_q`, `pending_q && io_response_i.valid` or `pending_q && cart_response_i.valid`.
- Store writes use the held decode: `store_write = pending_q && held_q.write && !held_io && !held_cart`, landing on the response edge and never colliding with a same-port read. Addresses use the held offset when writing, live otherwise (identical, as the request is held).
- `pending_d = accept || (pending_q && !response_o.valid)`.
- Unusable-window writes enable no store but still answer.
- `cart_request_o = request_i` with `valid = request_i.valid && cart_dest && !cart_wait_q`; `cart_wait_q` sets on `valid && cart_ready_i`, clears on `cart_response_i.valid`.

**Stores.** Single-clock 8-bit `n2m_dual_port_ram` instances:

| Store | Depth | Port A | Port B |
| --- | --- | --- | --- |
| VRAM | 8192 | CPU (and boot clear) | PPU `ppu_vram_*` |
| WRAM | 8192 | CPU | reserved |
| OAM | 256 (160 used) | CPU; DMA write selected when asserted | PPU `ppu_oam_*` |
| HRAM | 128 (127 used) | CPU | reserved |

Padding words are unreachable; unused outputs carry a documented
`PINCONNECTEMPTY` waiver. **IE** `ie_q` is an 8-bit `N2A_DFF_RST_EN`
written on the pending edge; `interrupt_enable_o = ie_q[4:0]`.

**Assertions** (simulation-only, fatal): known request fields;
`request_held`; `request_matches_held`; `io_response_requested` and known
peripheral responses; `cart_response_requested`, known cartridge ready and
response, `cart_never_faults`; `*_read_served`; known PPU ports and levels;
`dma_oam_port_uncontended`.

## Dual-port RAM substrate

Byte-enabled read/write port A plus read-only port B (use common
`n2a_sync_ram` for a one-port whole-word memory).

| Parameter | Rule |
| --- | --- |
| `DATA_WIDTH` | Positive multiple of 8. |
| `DEPTH` | Power of two, at least 2. |
| `ADDR_WIDTH` | `$clog2(DEPTH)`. |
| `BYTE_LANES` | `DATA_WIDTH / 8`; lane 0 is `[7:0]`. |
| `DUAL_CLOCK` | 0: both ports on `clk_a_i` (`clk_b_i` ignored). 1: port B on `clk_b_i`; the consumer owns the B-domain contract and ownership transfer. |

| ID | Requirement |
| --- | --- |
| RAM-R1 | A sampled read updates data and valid after the edge; data holds until the next read, valid falls without one. |
| RAM-R2 | A write changes only enabled lanes. Same-port read/write needs all lanes (write-first, returns `write_data_a_i`); a partial same-port read/write is rejected by assertion. |
| RAM-R3 | Single clock: same-address A write with B read is read-first on B. |
| RAM-R4 | Dual clock: any same-address A-write/B-read overlap is forbidden, asserted in both domains; different addresses are independent. |
| RAM-R5 | `reset_a_i`/`reset_b_i` (synchronous, per domain) suppress the port's request and clear valid, leaving data and array unchanged; no power-up value. |

### Substrate storage and ports

One array in canonical forms: an `N2A_MEM_WRITE_LANES` port on `clk_a_i`
(`write_a_i && !reset_a_i`) and two read-first `N2A_MEM_READ` ports with
**no read enable** (`array_a`, `array_b`), because MAX 10 M9K true-dual-port
mode has none and read enables made Quartus copy an 8 KiB store into
117,503 LEs and 65,546 registers. Enables, hold and bypass sit beside it:

- Port A: `bypass_a_q`, `write_data_a_q` register the write every edge; `read_data_a_o` is `held_a_q` when not valid, else `write_data_a_q` on bypass, else `array_a`; `held_a_q` registers the output.
- Port B: `array_b` when valid, else `held_b_q` (registered on B's clock).

Quartus maps one block-RAM copy per used read port and prunes unused ones;
the same 8 KiB store then fits 36 LEs, 27 registers and 131,072 bits (two
copies). Port B's logic is generated on `clk_a_i` or `clk_b_i`. Reset gates
the write enable; the array has no reset or initialization. Four
`N2A_ASSERT_PARAM` checks (`g_invalid_data_width`, `g_invalid_depth`,
`g_invalid_addr_width`, `g_invalid_byte_lanes`) reject bad configurations;
macros require known controls and write data outside reset.

## ASIC backend

[`n2m_dual_port_ram_asic.sv`](../../../../src/nand2mario/rtl/memory/n2m_dual_port_ram_asic.sv)
defines the same module and ports; only an ASIC source list (the
[chip](../chip/HAS.md) flow) or a DV target proving it selects it, never
with the portable file (unit-tested). It keeps RAM-R1 to RAM-R5 at the
ports, so `n2m_memory` is unchanged.

- **Shared single-port store** for single-clock byte stores of 8 KiB or more (VRAM, WRAM): one common write-through `n2a_sync_ram_wt` serves both ports; its [IHP backend](../../common/memory/HAS.md#ihp-sg13g2-sram-backends) packs each 8 KiB store into one `RM_IHPSG13_1P_4096x16` macro, two bytes per row. Port B owns the store on its read edges outside its reset. A port-A write on such an edge is **posted** (`pend_*_q`) and written on the next edge port B does not own; a later port-B read of that address before then is **forwarded** the posted byte; the port-B read on the write edge itself returns the old byte (RAM-R3). The valid registers, bypass and holds are the portable ones, so every output equals the portable backend's on every edge, in and out of reset.
- **Sharing rule** (asserted `shared_port_a_read_exclusive`, `shared_one_posted_write`): port A never reads on a port-B read edge or while a write is posted, and never writes while one is posted. `n2m_memory` meets it: the PPU reads VRAM only in mode 3, where every CPU access is blocked at acceptance, so the only overlap is a CPU write accepted on the last mode-2 edge and landing on a PPU read edge; the CPU's next access is a machine cycle later, after the posted write left. WRAM has no port-B reader. **Reset never drops a posted write.** A port-B read under `reset_b_i` is discarded (its valid register resets), so it does not own the store: a posted write retires on the first `reset_b_i` edge, and a port-A write on that edge (the VRAM boot clear) is posted behind it, so each clear write lands one edge late and none is lost. Under a port-A reset alone, a posted write retires on the next edge port B does not own, as outside reset. `pend_q` therefore has no reset; any edge port B does not own clears it. The sharing assertions are disabled under reset; under `reset_b_i` a port-A write may meet a posted one, which the rule otherwise excludes.
- **Read data on a write edge is never used** (asserted `shared_write_word_unused`, as the common contract requires of a write-through consumer): a same-edge port-A read and write returns the bypassed write byte, and a port-B read never shares an edge with a store write, so the store's write-through collision is never observed.
- **Two-port array** for every other store (OAM, HRAM, the loader buffer, any dual-clock instance): the portable array, flops in the ASIC flow. OAM must stay two-port: DMA writes OAM while the PPU reads it.

## Files

| Path | Role |
| --- | --- |
| [`rtl/memory/n2m_memory_pkg.sv`](../../../../src/nand2mario/rtl/memory/n2m_memory_pkg.sv), [`n2m_memory_decode.sv`](../../../../src/nand2mario/rtl/memory/n2m_memory_decode.sv), [`n2m_memory.sv`](../../../../src/nand2mario/rtl/memory/n2m_memory.sv) | Memory map |
| [`rtl/memory/n2m_dual_port_ram.sv`](../../../../src/nand2mario/rtl/memory/n2m_dual_port_ram.sv), [`n2m_dual_port_ram_asic.sv`](../../../../src/nand2mario/rtl/memory/n2m_dual_port_ram_asic.sv) | Substrate: portable and ASIC backends |
| [`dv/memory/`](../../../../src/nand2mario/dv/memory/) | Model and tests ([DV](DV.md)) |
