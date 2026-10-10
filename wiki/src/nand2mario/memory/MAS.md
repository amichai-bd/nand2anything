# nand2mario memory microarchitecture

## Memory map blocks

The map is three small modules plus one package:

- [`n2m_memory_pkg`](../../../../src/nand2mario/rtl/memory/n2m_memory_pkg.sv)
  holds the region bounds, store sizes, the open-bus byte and the
  `destination_t` encoding. It has no logic.
- [`n2m_memory_decode`](../../../../src/nand2mario/rtl/memory/n2m_memory_decode.sv)
  is total combinational logic: one priority chain over the inclusive region
  ends yields the destination and a 15-bit store offset. ROM uses
  `address[14:0]`; VRAM, WRAM and echo use `address[12:0]` (so the echo alias
  is a decode fact); OAM uses `address[7:0]`; HRAM and the peripheral port use
  `address[6:0]`. Two `N2A_ASSERT_PARAM` checks reject a package whose regions
  do not tile the 16-bit space or whose store sizes disagree with its bounds.
- [`n2m_memory`](../../../../src/nand2mario/rtl/memory/n2m_memory.sv) owns
  the request pipeline, the four stores, the IE register, the response mux,
  the peripheral port and the cartridge port.

## Request pipeline

`n2m_memory` keeps one `pending_q` flag and one held copy `held_q` of the
accepted request (both `N2A_DFF_RST*` registers). Two decoder instances run
in parallel: `u_decode_live` on the live `request_i.address` and
`u_decode_held` on `held_q.address`.

- `accept = request_i.valid && !pending_q` is the acceptance edge.
  `held_q` captures the request there and `pending_q` sets. `blocked_q`
  captures whether the live destination is VRAM with `vram_blocked_i` high
  or OAM with `oam_blocked_i` high; it gates the store read on this edge and
  the store write on the pending edge, and forces the response to open bus.
- Store **reads** use the live decode on the acceptance edge: the selected
  store samples `read_a_i` with the live offset, so its registered data is
  valid during the next cycle.
- During the pending cycle the response mux selects by the held destination:
  the store output, `ie_q`, `OPEN_BUS_DATA`, `io_response_i.read_data` or
  `cart_response_i.read_data`. `response_o.valid` is `pending_q` for
  internal destinations, `pending_q && io_response_i.valid` for the
  peripheral port and `pending_q && cart_response_i.valid` for the two
  cartridge windows.
- Store **writes** use the held decode on the pending edge:
  `store_write = pending_q && held_q.write && !held_io && !held_cart`, so the
  write lands on the edge that samples the response and never collides with
  a read of the same port on the same edge. Store addresses select the held
  offset while writing and the live offset otherwise; the requester holds
  the address, so both name the same byte.
- `pending_d = accept || (pending_q && !response_o.valid)` clears the flag on
  the sampling edge. For the peripheral port and the cartridge it stays set
  until that side's response arrives.
- Writes to the unusable window assert no store enable; they still consume
  the one-cycle pipeline and answer.
- **Cartridge port:** `cart_request_o` is `request_i` with
  `valid = request_i.valid && cart_dest && !cart_wait_q`, where `cart_dest`
  is the live decode to ROM or cartridge RAM. `cart_wait_q` (`N2A_DFF_RST`)
  sets on `cart_request_o.valid && cart_ready_i` and clears on
  `cart_response_i.valid`, so the live request is presented from the
  acceptance cycle until the cartridge accepts it and then withdrawn until
  the response has been sampled (the same edge clears `pending_q`).

Because `held_q`, `pending_q`, `cart_wait_q`, every store output and `ie_q`
are registers, the peripheral request is the held copy and the cartridge's
response is registered on its side, no `response_o` field depends
combinationally on `request_i`; only `cart_request_o` does, by design.
Verilator confirms the composed system has no combinational loop through the
CPU's read-data path.

## Stores

Every store is one single-clock `n2m_dual_port_ram` with `DATA_WIDTH=8`:

| Store | Depth | Port A | Port B |
| --- | --- | --- | --- |
| VRAM | 8192 | CPU read/write | PPU read port (`ppu_vram_*`) |
| WRAM | 8192 | CPU read/write | reserved |
| OAM | 256 (160 used) | CPU read/write, DMA write (`dma_oam_*`, selected when asserted) | PPU read port (`ppu_oam_*`) |
| HRAM | 128 (127 used) | CPU read/write | reserved |

Padding words of the OAM and HRAM stores are unreachable because the decode
never produces an offset beyond the region. Unused port outputs are left
unconnected (a documented `PINCONNECTEMPTY` waiver). The substrate's own
assertions remain active on every instance.

## IE register

`ie_q` is one eight-bit `N2A_DFF_RST_EN` register written from the held
write data when the held destination is IE on the pending edge; reset value
`$00`. The full byte feeds the response mux; `interrupt_enable_o` is
`ie_q[4:0]`.

## Assertions

Simulation-only fatal assertions (`N2A_ASSERT`) check: a valid request has
known fields; a request stays stable until its response (`request_held`);
while pending, the live request equals the held copy
(`request_matches_held`); the peripheral never responds without a forwarded
request and its response is known; the cartridge never responds without an
accepted request (`cart_response_requested`), its response and ready are
known while one is outstanding and it never faults (`cart_never_faults`);
every unblocked internal read response is backed by its store's `read_valid`
(`*_read_served`); the PPU ports and blocking inputs are known; and the DMA
write port never meets a CPU OAM store access on one edge
(`dma_oam_port_uncontended`). None of these change synthesis.

## Substrate storage and ports

`n2m_dual_port_ram` uses one unpacked array of `DATA_WIDTH`-bit words and only
canonical register/memory-port forms; it owns no clocked process. The array is
the conventional inferred true-dual-port template: one `N2A_MEM_WRITE_LANES`
write port on `clk_a_i` (enabled by `write_a_i && !reset_a_i`) and two
`N2A_MEM_READ` ports with **no read enable**, `array_a` at `address_a_i` on
`clk_a_i` and `array_b` at `address_b_i` on port B's clock, both read-first.
Block RAM cannot hold its output per port in true-dual-port mode (the MAX 10
M9K has no read enable there), so an array whose read registers carry the
contract's read enables cannot map to block RAM: Quartus then implements one
read port as a register copy of the whole array (an 8 KiB store fitted 117,503
logic elements and 65,546 registers). The enables, hold and bypass are
therefore small registers beside the array:

- port A: `bypass_a_q` and `write_data_a_q` register `write_a_i` and the
  write data every edge; `read_data_a_o` is `held_a_q` when
  `read_valid_a_o` is low, else `write_data_a_q` when `bypass_a_q` (the
  write-first same-port collision; an assertion requires all lanes enabled)
  else `array_a`; `held_a_q` registers `read_data_a_o` every edge;
- port B: `read_data_b_o` is `array_b` when `read_valid_b_o` is high, else
  `held_b_q`, which registers `read_data_b_o` every edge on port B's clock.

The output is thus the registered word of the edge that sampled the read and
holds until a later read, exactly the substrate contract, with one 2:1 (port
B) or 3:1 (port A) mux after the RAM output register. Quartus maps the array
as one block RAM copy per used read port (a single-port copy for A, a
simple-dual-port copy for B, both written by A); a port whose data output has
no consumer is pruned with its copy. The same 8 KiB store fits 36 logic
elements, 27 registers and 131,072 memory bits (two copies) in that probe.
There is no combinational array copy or read-modify-write path.

Port B's valid register, read and hold sit in a generate branch on `clk_a_i`
(single-clock) or `clk_b_i` (dual-clock). Because the A write port and the B
read port both use nonblocking assignments, the single-clock mixed-port
collision observes the old array word. Dual-clock same-address overlap is not
assigned a data value; two assertions enforce the owner precondition on both
observation clocks.

## Substrate valid and reset state

Each port registers its read request into `read_valid_*_o` with synchronous
reset priority. Reset gates the write enable, so a write presented during
reset never reaches the array, and it clears the valid register, so the
output selects its held word and the data does not change. Read data has no
reset and changes only on the edge after a sampled read. The memory array has
neither reset nor initialization, avoiding a reset sweep that would inhibit
block-memory inference.

## Substrate elaboration checks and assertions

Four `N2A_ASSERT_PARAM` checks (labels `g_invalid_data_width`,
`g_invalid_depth`, `g_invalid_addr_width`, `g_invalid_byte_lanes`) reject
unsupported width, depth, address-width, and lane configurations at time zero
with the same messages as before; the internal safe dimensions exist only so
the diagnostic is reached, never as a clamp. Common assertion macros require known controls and write data
outside reset. They reject partial same-port read/write and forbidden
dual-clock same-address overlap.
Assertions affect simulation only and do not change synthesis behavior.

## Provenance boundary

The [source lineage](../source-lineage.md#pinned-source-and-reproducibility) is
the sole owner of the pinned revision and exact hashes for the interface
package, Intel RAM wrapper, simulation RAM, memory package, decode, CPU port
and stores evidence. It classifies all of them as unlicensed behavior evidence
requiring an independent rewrite.

This RTL does not copy their generated-package body, vendor `altsyncram`
branch, preload parser, simulation randomization, macro layer, host peek,
OAM row machinery, WRAM clearing sequence, T4 commit handshake, or
implementation structure. The ROM store the reference kept among the memory
stores lives behind the [cartridge backing port](../cartridge/HAS.md#backing-port)
here. The narrowed contracts above and their fresh
Python/Verilator tests are the authoritative nand2anything implementation.

## Source ownership

- [Memory map package](../../../../src/nand2mario/rtl/memory/n2m_memory_pkg.sv),
  [decode](../../../../src/nand2mario/rtl/memory/n2m_memory_decode.sv) and
  [responder](../../../../src/nand2mario/rtl/memory/n2m_memory.sv)
- [Substrate RTL](../../../../src/nand2mario/rtl/memory/n2m_dual_port_ram.sv)
- [Python memory-map model](../../../../src/nand2mario/dv/memory/memory_model.py)
  and [public-port map test](../../../../src/nand2mario/dv/memory/test_memory.py)
- [Public-port substrate test](../../../../src/nand2mario/dv/memory/test_dual_port_ram.py)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
