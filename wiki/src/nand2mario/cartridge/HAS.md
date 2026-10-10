# nand2mario cartridge high-level architecture

## Purpose

The cartridge block gives the memory map a Game Boy cartridge: a mapper that
turns CPU accesses to the ROM window (`$0000-$7FFF`) and the cartridge RAM
window (`$A000-$BFFF`) into reads and writes of a physical backing store,
and the backing store itself. The mapper kind and bank masks come from the
loaded image's header, so a ROM-only image and an MBC1 image of up to 2 MiB
with up to 32 KiB of banked cartridge RAM run through the same composition.
The backing sits behind a documented port with variable latency, so a later
SDRAM-backed implementation replaces only the backing, not the mapper or the
memory map.

## Interfaces

The block has three contracts in the 25 MHz system domain:

1. The memory map's [cartridge port](../memory/HAS.md#cartridge-port)
   (`request_i`, `ready_o`, `response_o` of `n2m_cartridge`): the live CPU
   request (`bus_request_t`) while it decodes to one of the two cartridge
   windows, held until the mapper samples it with `ready_o` high, then
   exactly one `bus_response_t` with `fault` always low.
2. The **backing port** (`n2m_cartridge_pkg::backing_request_t`, `ready`,
   `backing_response_t`), [below](#backing-port).
3. The **load port** of the backing ([below](#load-port)): ROM and RAM
   reads and writes by the [UART loader](../uart/HAS.md) and by the
   simulation preload path. The system feeds every accepted ROM write to
   the mapper's header capture (`load_write_i`, `load_address_i[20:0]`,
   `load_data_i[7:0]`, the accepted write's fields for that one edge),
   regardless of `reset_i`.

### Mapper selection from the header

The mapper reads three header bytes on the load port:

| Offset | Meaning | Use |
| --- | --- | --- |
| `$0147` | cartridge type | `$00` ROM-only; `$01` MBC1; `$02` MBC1+RAM; `$03` MBC1+RAM+BATTERY (battery treated as RAM). **Every other value behaves as ROM-only without cartridge RAM**; later mappers extend this table. |
| `$0148` | ROM size code | `n` in `0..6` means `2 << n` banks of 16 KiB (32 KiB to 2 MiB) and masks the effective ROM bank to that count. Codes above `6` (including `$52-$54`) keep all seven bank bits (the MBC1 reach). |
| `$0149` | RAM size code | `$00` (and the unused `$01`) declare **no RAM**; `$02` is one 8 KiB bank; `$03` (32 KiB) and the larger codes `$04`/`$05` bank the RAM in four 8 KiB banks; any other code also means no RAM. Cartridge RAM exists only when the type has RAM **and** the size code declares capacity. |

The header registers have no reset or power-up value: they hold the last
bytes loaded at those offsets, survive `reset_i` (a console reset keeps the
inserted cartridge), and the block is defined only after a header has been
loaded. Loads at other offsets never change them.

### ROM-only behavior

Reads of `$0000-$7FFF` return the backing byte at the same physical
address (the first 32 KiB), regardless of what the MBC1 registers hold: a
header reloaded to a ROM-only or unsupported type without an intervening
reset selects the identity translation explicitly. Writes inside the ROM
window are answered and ignored. Cartridge RAM reads return `$FF` and
writes are ignored.

### MBC1 behavior (Pan Docs)

Four registers, written through the ROM window (the write data byte never
reaches the backing):

| CPU write address | Register | Semantics |
| --- | --- | --- |
| `$0000-$1FFF` | RAMG | RAM enabled when the written low nibble is `$A`, disabled otherwise. Reset: disabled. |
| `$2000-$3FFF` | BANK1 | Five bits stored. Reset: `1`. |
| `$4000-$5FFF` | BANK2 | Two bits stored. Reset: `0`. |
| `$6000-$7FFF` | MODE | One bit stored. Reset: `0`. |

Translation, with `rom_mask` and `ram_mask` from the header:

- `BANK1` of zero selects bank one; the comparison uses the whole five-bit
  register, before masking (so `$10` on a 256 KiB image reaches bank 0 in
  the high window).
- `$4000-$7FFF` reads bank `{BANK2, BANK1'} & rom_mask`.
- `$0000-$3FFF` reads bank `0` in mode 0 and bank `(BANK2 << 5) & rom_mask`
  in mode 1.
- `$A000-$BFFF` with RAM present (type and size code both declare it) and
  enabled reads/writes RAM bank `0` in mode 0 and `BANK2 & ram_mask` in
  mode 1. With RAM absent (including a RAM-bearing type whose size code is
  `$00`) or disabled, reads return `$FF` and writes are dropped; RAMG writes
  are accepted even without RAM.
- The physical ROM address is `bank * 16 KiB + address[13:0]` (21 bits);
  the physical RAM address is `bank * 8 KiB + address[12:0]` (15 bits).

`reset_i` returns the four registers to their reset values and leaves the
header and both stores unchanged. MBC1M multicart wiring, MBC2/3/5, RTC and
battery persistence are out of scope.

### Latency

A request the mapper answers itself (an MBC1 register write, an ignored
ROM-only write, a disabled or absent RAM access) is accepted immediately and
answered on the edge after acceptance. A request that reaches the backing is
accepted when the backing is ready and answered when the backing responds,
so the CPU-side latency is the backing's acceptance delay plus its response
delay. With the on-chip backing every request is answered one edge after
acceptance, the same latency as the memory map's internal stores; the system
smoke's cadence check proves no instruction is stretched. The response is
registered (never combinational from the request).

## Backing port

The port is one request/response channel with a ready handshake:

| Signal | Contract |
| --- | --- |
| `request.valid`, `write`, `ram`, `address[20:0]`, `write_data[7:0]` | Presented by the mapper and held stable until the edge that samples `ready` high (acceptance). `ram` selects the cartridge RAM store (address bits `[14:0]`), otherwise the ROM store. A ROM write is never presented. |
| `ready` | A function of the backing's state, never of the live request; sampled with the request on every edge. |
| `response.valid`, `read_data[7:0]` | Exactly one response per accepted request, on an edge at least one after acceptance; `read_data` is meaningful for reads only. The response never depends combinationally on the request. |

At most one request is outstanding: the mapper presents the next request
only after the response was sampled. Address bits above a backing's store
size are ignored (the store wraps). A backing never responds without an
accepted request. The mapper and the backing may sit in different reset
domains ([system HAS](../system/HAS.md#reset-domains)): the backing keeps
serving its load port while the core is held in reset, and a response to a
request accepted just before the core reset may arrive during that reset,
where the reset mapper ignores it; the core reset lasts longer than any
backing latency, so no response crosses its release.

**Sharing:** the memory map is the port's only requester. The second
memory-map requester, OAM DMA, reads through the memory map and is
arbitrated in front of `n2m_memory` by the
[DMA block](../dma/HAS.md#bus-ownership), so the cartridge port still sees
one in-order request at a time; the one-outstanding rule and the latency
above then apply to the DMA byte as well, which leaves it well inside its
machine cycle with the on-chip backing. The backing arbitrates the load port
against this port ([below](#load-port)); the loader runs while the core is
held in reset, so in practice the two never contend.

## Load port

Every backing implements a second channel with the same records
(`load_request_i`, `load_ready_o`, `load_response_o`) and an `initialized_o`
level:

| Signal | Contract |
| --- | --- |
| `load_request_i.valid`, `write`, `ram`, `address[20:0]`, `write_data[7:0]` | Held until the edge that samples `load_ready_o` high. ROM and RAM reads and writes are all allowed (this is how an image gets in and is read back). |
| `load_ready_o` | May depend on the backing's state and on the mapper's live request (the mapper wins a shared edge), never on the load request itself except as documented for the on-chip RAM store. |
| `load_response_o` | Exactly one response per accepted request, on an edge at least one after acceptance, with the read byte for reads. |
| `initialized_o` | High once the backing can serve requests; both ports stall until then. Constant one for the on-chip backing. |

At most one load request is outstanding: the requester presents the next
only after the response was sampled. The load port is accepted regardless of
any core reset; only the system `reset_i` resets a backing, and reset drops
a pending response without touching the stores. The composition feeds each
accepted ROM write (`valid && write && !ram && ready`) to the mapper's
header capture on that edge, and routes each response to the requester
that owns the accepted request ([system HAS](../system/HAS.md#cartridge-backing)).

## On-chip backing

`n2m_cartridge_backing` implements both ports with two inferred stores sized
by `ROM_BYTES` (power of two, 32 KiB to 2 MiB) and `RAM_BYTES` (power of
two, 8 KiB to 32 KiB): the backing port is always ready and every accepted
request on either port is answered one edge later. The load port writes and
reads the ROM store on port A while the mapper reads it on port B
(read-first on the same byte); it is ready for ROM on every edge, and for
RAM except on an edge where the mapper accesses the RAM store (the load
request is then accepted on the next edge). Store contents have no reset or
power-up value. `n2m_system` sizes both by parameter for simulation (default
the full MBC1 reach; the registry's system targets choose smaller backings
where the image allows). The [board top](../fpga/HAS.md#configuration)
uses the SDRAM backing only; the on-chip backing is a simulation option. The [SDRAM backing](../storage/HAS.md#sdram-cartridge-backing)
implements the same two ports with the SDRAM latencies.

## Consumers and verification

The memory map ([memory HAS](../memory/HAS.md#cartridge-port)) is the
requester; [`n2m_system`](../system/HAS.md#composition-n2m_system) composes
the mapper with the on-chip or the [SDRAM backing](../storage/HAS.md),
arbitrates the [UART loader](../uart/HAS.md) and the direct preload path in
front of the load port and feeds accepted ROM writes to the header capture.
The microarchitecture is in [MAS.md](MAS.md) and the verification
obligations in [DV.md](DV.md).
Source lineage and the independent-rewrite requirement are recorded in the
[source lineage](../source-lineage.md).

## Out of scope here

The SDRAM backing and controller ([storage](../storage/HAS.md)) and the
UART cartridge loader ([uart](../uart/HAS.md)) attach through the ports
above without changing the mapper's CPU-side contract. MBC2/3/5, RTC,
battery save persistence and MBC1M multicarts are not implemented.

## Optional cartridge library

The optional `CART_LIBRARY=1` system configuration inserts a catalogue/CRC copy
engine and a private 64 KiB active store in front of this mapper. The complete
menu-required ABI, capacity bounds, status, reset and recovery contract is in
[menu/library](../sw/menu.md). The default ordinary-cartridge contract above
remains unchanged.
