# nand2mario memory high-level architecture

## Purpose

The memory subsystem owns two things: the project-local inferred-memory
substrate `n2m_dual_port_ram`, and the Game Boy system memory map that
answers the CPU's compact bus. The [core HAS](../core/HAS.md#project-interface-package)
deliberately leaves address decoding and region ownership to this page.

The substrate serves blocks that need a byte-enabled write/read port A and an
independent read-only port B: the memory map stores here, and later PPU,
frame, snapshot and host-owned memories. It remains nand2mario-owned until
another real consumer proves the exact same latency, byte-lane, collision and
clock-domain contract.

## System memory map

`n2m_memory` is the single responder on the CPU bus. Every 16-bit address
decodes to exactly one destination:

| Address range | Destination | Size | Behavior |
| --- | --- | --- | --- |
| `$0000-$7FFF` | ROM window | 32 KiB window | Forwarded to the [cartridge port](#cartridge-port): the mapper serves reads from the banked ROM backing and consumes writes as MBC register writes (ignored on a ROM-only image). |
| `$8000-$9FFF` | VRAM | 8 KiB | Read/write store; the PPU reads it through a second port and blocks CPU access during mode 3 ([below](#ppu-access-and-blocking)). |
| `$A000-$BFFF` | Cartridge RAM window | 8 KiB window | Forwarded to the [cartridge port](#cartridge-port): banked cartridge RAM when the image has RAM and it is enabled, otherwise reads `$FF` and writes are dropped. |
| `$C000-$DFFF` | WRAM | 8 KiB | Read/write store. |
| `$E000-$FDFF` | Echo RAM | alias | `$E000+n` is the same byte as `$C000+n` in both directions; `$DE00-$DFFF` have no alias. |
| `$FE00-$FE9F` | OAM | 160 B | Read/write store; the PPU reads it through a second port and CPU access is blocked during PPU modes 2-3; the [DMA block](../dma/HAS.md) writes it through its own port ([below](#ppu-access-and-blocking)). No corruption behavior. |
| `$FEA0-$FEFF` | Unusable | none | Reads return `$FF`; writes are ignored. |
| `$FF00-$FF7F` | Peripheral port | 128 B | Forwarded to the peripheral request/response port below. |
| `$FF80-$FFFE` | HRAM | 127 B | Read/write store. |
| `$FFFF` | IE | 1 B | Eight-bit register; all bits read back, bits `[4:0]` drive the CPU's `interrupt_enable_i`. Reset clears it. IE stays here rather than in the [interrupt block](../interrupts/HAS.md#ie-stays-in-the-memory-map). |

The open-bus value `$FF` is the project choice for every destination without
storage. The region bounds and store sizes (`ROM_BYTES` is the ROM window
size; its storage is the cartridge's) are published in
[`n2m_memory_pkg`](../../../../src/nand2mario/rtl/memory/n2m_memory_pkg.sv);
the software placement facts in `cfg/cpu-software.json` must agree with them
(a unit test checks this) and remain software-only facts.

## Bus protocol and latency

The responder consumes `bus_request_t` and produces `bus_response_t` from the
[project interface package](../core/HAS.md#project-interface-package) in the
25 MHz system domain.

- A request is **accepted** on the first rising edge at which it is sampled
  with `valid` high while no earlier response is still owed. The requester
  holds every field stable from then until the edge that samples the response.
- **Internal destinations** (VRAM, WRAM/echo, OAM, unusable, HRAM, IE)
  present `response.valid` during the cycle after acceptance, so the
  requester samples the response exactly one edge after the acceptance edge.
  A read returns the byte captured on the acceptance edge; a write is applied
  exactly once, on the edge that samples the response. A read of the byte
  written by the previous request observes the new value.
- **Cartridge destinations** (the ROM and cartridge RAM windows) are
  completed by the cartridge's response ([below](#cartridge-port)): the
  latency is one edge plus whatever the cartridge backing adds, which is
  nothing for the on-chip backing. The CPU bus contract needs no change: the
  requester holds the request until the response, and the core's
  early-response buffer absorbs any latency shorter than a machine cycle
  without stretching an instruction.
- Exactly one response completes each request. The response is withdrawn as
  soon as it has been sampled; an idle bus never sees `response.valid`.
- Internal and cartridge destinations never raise `fault`. Only the
  peripheral port can pass a fault back to the CPU.
- No response field depends combinationally on the live request: the accepted
  request is held in a register and all response data comes from registered
  store outputs, registers, the peripheral's response or the cartridge's
  registered response. This keeps the CPU's read-data path free of
  combinational loops.
- `reset_i` (active-high, synchronous) drops any pending response (including
  one awaited from the cartridge), clears IE, and leaves every store's
  contents unchanged. Store contents have no reset or power-up value; the
  ROM is defined only after the cartridge has been loaded. The one
  exception is the boot VRAM clear: while `vram_clear_i` is asserted port A
  of the VRAM store writes `$00` at `vram_clear_address_i` (reset is lifted
  from that port), and the system drives it from its reset sweep.

## PPU access and blocking

The PPU reads VRAM through `ppu_vram_read_i`, `ppu_vram_address_i[12:0]`,
`ppu_vram_data_o[7:0]` and `ppu_vram_valid_o`, and OAM through
`ppu_oam_read_i`, `ppu_oam_address_i[7:0]`, `ppu_oam_data_o[7:0]` and
`ppu_oam_valid_o`: a read is sampled on every rising edge and its data and
valid are presented during the next cycle (the store's port B contract,
read-first against a same-edge write of the same byte on port A). The PPU
owns no copy of either store; the [video HAS](../video/HAS.md) guarantees
it reads only while the CPU is blocked.

`vram_blocked_i` and `oam_blocked_i` are the PPU's access levels (mode 3,
and modes 2-3). They are sampled with the CPU request on its acceptance
edge: a blocked VRAM or OAM read returns `$FF` and a blocked write is
dropped, each still answered exactly once with the ordinary one-edge
latency. Other destinations are unaffected. A level that changes between
acceptance and the response edge does not change the decision.

The DMA block writes OAM through `dma_oam_write_i`, `dma_oam_address_i[7:0]`
and `dma_oam_data_i[7:0]`: one byte lands on every edge where the write is
sampled high, regardless of the PPU levels. The port shares the store's
port A with the CPU; the DMA block is the bus owner in front of this
responder and restricts every CPU access outside HRAM while it transfers
([DMA HAS](../dma/HAS.md#cpu-access-during-a-transfer)), so the port is
never contended (an assertion checks it). The DMA's source bytes come
through the ordinary CPU request path, so they obey every rule of this
page, including PPU VRAM blocking and the cartridge port's one-outstanding
rule.

## Peripheral port

`io_request_o`/`io_response_i` is the attachment point of the register-mapped
peripherals. The [system I/O fan-out](../system/HAS.md#io-fan-out) owns the
register map inside `$FF00-$FF7F` and routes each access to the block that
claims it (today the [joypad](../joypad/HAS.md), the
[serial port](../serial/HAS.md), the [timer](../timer/HAS.md), the
[interrupt flags](../interrupts/HAS.md) and the
[PPU registers](../video/HAS.md#registers)); later register blocks join
there.

- From the cycle after acceptance, `io_request_o` presents the held request
  (`valid`, `write`, `kind`, full 16-bit `address`, `write_data`) while it
  decodes to `$FF00-$FF7F`. It stays presented, unchanged, until the peripheral's
  response is sampled.
- The peripheral answers with exactly one `io_response_i` whose `valid` is high
  only while a forwarded request is presented. Its `read_data` and `fault` are
  passed through to the CPU in the same cycle, so the CPU's latency for a
  peripheral access is one edge plus the peripheral's own response delay. A
  combinational responder therefore gives the same one-edge latency as the
  internal stores.
- For an address no block claims, the fan-out's **default responder**
  answers in the same cycle with `$FF`, no fault, and ignores the write.

## Cartridge port

`cart_request_o`, `cart_ready_i` and `cart_response_i` attach the
[cartridge mapper](../cartridge/HAS.md), which owns the ROM and cartridge RAM
behavior and the backing store behind it.

- `cart_request_o` presents the **live** request (`bus_request_t`, all
  fields) from the acceptance cycle on while it decodes to one of the two
  cartridge windows. The requester holds the request, so the held copy is
  identical; presenting the live request lets an immediately ready cartridge
  answer with the internal one-edge latency.
- The request stays presented until the edge that samples `cart_ready_i`
  high (the cartridge's acceptance); from then on `valid` is low until the
  response has been sampled. A new cartridge request is never presented while
  one is outstanding, so the cartridge sees at most one request at a time.
- The cartridge answers with exactly one `cart_response_i` whose `valid` is
  high only after acceptance and never combinationally from the request; its
  `read_data` completes the CPU response in the same cycle. `fault` is
  always low (an assertion checks it).
- The memory responder is the port's only requester. The second memory-map
  requester, OAM DMA, is arbitrated in front of `n2m_memory` by the
  [DMA block](../dma/HAS.md#bus-ownership), never on the cartridge port
  itself ([cartridge HAS](../cartridge/HAS.md#backing-port)).

The former ROM load port now belongs to the cartridge: `n2m_system` fans the
load signals to the cartridge backing and mapper.

## Substrate configuration

- `DATA_WIDTH` is a positive multiple of eight and at least eight bits.
- `DEPTH` is a power of two and at least two words.
- `ADDR_WIDTH` equals `$clog2(DEPTH)` and `BYTE_LANES` equals
  `DATA_WIDTH / 8`.
- Port A reads and writes. Port B reads only.
- `DUAL_CLOCK=0` clocks both ports from `clk_a_i`; `clk_b_i` is ignored.
- `DUAL_CLOCK=1` clocks port A from `clk_a_i` and port B from `clk_b_i`.

The default project system clock is 25 MHz. A consumer using the dual-clock
mode owns the need and frequency contract for its B domain and must provide
domain-safe ownership outside this RAM.

## Substrate access and latency contract

Each request is sampled on its port's rising edge. When `read_*_i` is sampled
high, the corresponding data and valid outputs update after that edge and
remain stable until a later read. When no read is sampled, valid becomes low
and data holds.

Port A byte enables map lane zero to bits `[7:0]`, lane one to `[15:8]`, and so
on. A write changes only enabled lanes. A simultaneous port-A read/write is
supported only when every byte lane is enabled; it is write-first and returns
`write_data_a_i`. A partial write is supported when `read_a_i` is low, and a
later read observes the enabled-lane merge. An assertion rejects a partial
same-port read/write because common FPGA memories do not give the disabled
lanes one portable collision value.

In single-clock mode, a simultaneous port-A write and port-B read of the same
address is read-first on B: B returns the complete pre-write word. Reads and
writes of different addresses proceed independently.

In dual-clock mode, any overlap between an A write request and a B read request
to the same address is forbidden, independent of exact edge coincidence. The
owner must arbitrate or transfer ownership before presenting that window; RTL
assertions on both domains reject it. Different-address overlap is supported.

## Substrate reset and initialization

`reset_a_i` and `reset_b_i` are active-high synchronous resets in their
respective domains. Reset suppresses that port's request, clears its valid
output, and leaves its data output and the entire array unchanged. There is no
power-up initialization contract. Consumers and tests establish known data
through port A before reading it.

There is no vendor primitive or simulation replacement in the functional RTL;
Verilator and Quartus see the same inferred array, which maps to block RAM
([MAS](MAS.md#substrate-storage-and-ports)). The board build's
[report gate](../fpga/MAS.md#timing-and-report-gate) accounts for every
fitted store; preload policy belongs to the cartridge loader.

## Reuse boundary

Use common `n2a_sync_ram` for a one-clock, one-address, whole-word read-first
memory. Use the project substrate only when the second port, byte enables,
valid strobes, or explicit dual-clock ownership is required. Common reset
release, scalar CDC, and assertion definitions come from `src/common/`.

Consumers of the memory map are the CPU and the DMA block through
[`n2m_system`](../system/HAS.md), the [cartridge](../cartridge/HAS.md) on
the cartridge port and the focused tests. Source lineage and the
independent-rewrite requirement are recorded in the
[source lineage](../source-lineage.md). The microarchitecture and focused
verification are specified in [MAS.md](MAS.md) and [DV.md](DV.md).

## Out of scope here

MBC banking and cartridge RAM behavior (owned by the
[cartridge block](../cartridge/HAS.md) behind the cartridge port), SDRAM and
the UART cartridge loader; the DMA engine and the CPU restriction during a
transfer (owned by the [DMA HAS](../dma/HAS.md)) and OAM corruption; every register
inside `$FF00-$FF7F` (owned by the blocks behind the peripheral port); the
boot ROM; and host peek. Each belongs to its own issue and attaches through
the ports above without changing the CPU.
