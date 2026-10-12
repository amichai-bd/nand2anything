# nand2mario cartridge architecture

`n2m_cartridge` maps the ROM (`$0000-$7FFF`) and cartridge RAM
(`$A000-$BFFF`) windows onto a physical backing; the header selects
ROM-only or MBC1 (up to 2 MiB ROM, 32 KiB RAM). The variable-latency
backing port lets the [SDRAM backing](../storage/HAS.md#sdram-cartridge-backing)
replace the on-chip one. 25 MHz. Out of scope: MBC2/3/5, RTC, battery
persistence, MBC1M.

## Interface

| Contract | Signals | Rule |
| --- | --- | --- |
| [Cartridge port](../memory/HAS.md#cartridge-port) | `request_i`, `ready_o`, `response_o` | Live request while in a cartridge window, held until sampled with `ready_o`; one `bus_response_t`, `fault` low. |
| [Backing port](#backing-port) | `n2m_cartridge_pkg::backing_request_t`, ready, `backing_response_t` | Below. |
| [Load port](#load-port) | Backing's second channel | Used by the [UART loader](../uart/HAS.md) and preload. |
| Header capture | `load_write_i`, `load_address_i[20:0]`, `load_data_i[7:0]` | The accepted load ROM write for that edge, regardless of `reset_i`. |

## Requirements

### Header

| Offset | Meaning | Use |
| --- | --- | --- |
| `$0147` | Type | `$00` ROM-only; `$01` MBC1; `$02` MBC1+RAM; `$03` MBC1+RAM+BATTERY (battery as RAM). **Any other value is ROM-only without RAM.** |
| `$0148` | ROM size | `n` = 0..6: `2 << n` 16 KiB banks (32 KiB-2 MiB), masks the ROM bank. Above 6 (including `$52-$54`): all seven bank bits. |
| `$0149` | RAM size | `$00`, `$01`: none; `$02`: one 8 KiB bank; `$03`, `$04`, `$05`: four 8 KiB banks; other: none. RAM exists only when type **and** size declare it. |

Header registers have no reset or power-up value, hold the last bytes loaded
at those offsets and survive `reset_i` (a console reset keeps the
cartridge); loads elsewhere never change them.

### ROM-only

ROM-window reads return the backing byte at the same address (first 32 KiB)
whatever the MBC1 registers hold, so reloading a ROM-only or unsupported
header without reset selects the identity. ROM-window writes are answered
and ignored; RAM reads `$FF`, writes ignored.

### MBC1 (Pan Docs)

| CPU write | Register | Semantics |
| --- | --- | --- |
| `$0000-$1FFF` | RAMG | Enabled when the low nibble is `$A`. Reset disabled. |
| `$2000-$3FFF` | BANK1 | Five bits. Reset 1. |
| `$4000-$5FFF` | BANK2 | Two bits. Reset 0. |
| `$6000-$7FFF` | MODE | One bit. Reset 0. |

- BANK1 zero selects one, compared on all five bits before masking (`$10` on 256 KiB reaches bank 0 high).
- `$4000-$7FFF`: bank `{BANK2, BANK1'} & rom_mask`. `$0000-$3FFF`: bank 0 in mode 0, `(BANK2 << 5) & rom_mask` in mode 1.
- `$A000-$BFFF` with RAM present and enabled: bank 0 in mode 0, `BANK2 & ram_mask` in mode 1. Absent or disabled: `$FF`, writes dropped; RAMG writes always accepted.
- Physical ROM address `bank * 16 KiB + address[13:0]` (21 bits); RAM `bank * 8 KiB + address[12:0]` (15 bits).
- `reset_i` resets the four registers, keeping header and stores.

### Latency

A locally answered request (MBC1 register write, ignored ROM-only write,
disabled or absent RAM) is accepted at once and answered one edge later. A
backing request is accepted when the backing is ready and answered when it
responds. The on-chip backing answers one edge after acceptance, the same as
internal stores. Responses are registered.

## Backing port

| Signal | Contract |
| --- | --- |
| `request.valid`, `write`, `ram`, `address[20:0]`, `write_data[7:0]` | Held until sampled with `ready`. `ram` selects the RAM store (`[14:0]`); a ROM write is never presented. |
| `ready` | From backing state only, never the live request. |
| `response.valid`, `read_data[7:0]` | Exactly one per accepted request, at least one edge later, never combinational from the request. |

One request outstanding; address bits above the store size wrap. The
backing is in the system [reset domain](../system/HAS.md#reset-domains); a
response arriving during core reset is ignored (core reset outlasts any
backing latency). DMA reaches it in order through the memory map.

## Load port

| Signal | Contract |
| --- | --- |
| `load_request_i` (`valid`, `write`, `ram`, `address[20:0]`, `write_data[7:0]`) | Held until sampled with `load_ready_o`; ROM and RAM reads and writes allowed. |
| `load_ready_o` | From backing state and the mapper's live request (the mapper wins a shared edge). |
| `load_response_o` | Exactly one per accepted request, at least one edge later, with the read byte. |
| `initialized_o` | High once both ports can be served; constant one on-chip. |

One load request outstanding; the port works through core reset; only
system `reset_i` resets a backing (dropping a pending response, keeping
stores). The [system](../system/HAS.md#cartridge-backing) feeds accepted ROM
writes to header capture and routes responses.

## Architecture

**Package** [`n2m_cartridge_pkg`](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge_pkg.sv):
backing records, MBC1 reach, header offsets, type codes, register window
selects and helpers `is_mbc1`, `has_ram`, `rom_bank_mask`, `ram_bank_mask`.

**Mapper** [`n2m_cartridge`](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge.sv):

- Header: three `N2A_DFF_EN` bytes (no reset) enabled by a load write at `$0147-$0149`; `mbc1`, `ram_present` (`has_ram(type) && has_ram_capacity(size)`), `rom_mask` (7 bits), `ram_mask` (2 bits) combinational.
- Registers: `N2A_DFF_RST_EN` `bank1_q[4:0]` (reset 1), `bank2_q[1:0]`, `mode_q`, `ramg_q`, enabled by `accept && write && rom_window && mbc1`, selected by address `[14:13]`.
- Classification: `ram_enabled = ram_present && ramg_q`; `local_request = rom_window ? write : !ram_enabled`; `ready_o = local ? 1 : backing_ready_i`.
- Translation: `high_bank = mbc1 ? {bank2_q, bank1_effective} : 1`; `low_bank = (mbc1 && mode_q) ? {bank2_q, 5'd0} : 0`; `rom_bank = (address[14] ? high : low) & rom_mask`; `ram_bank = (mbc1 && mode_q ? bank2_q : 0) & ram_mask`. The backing request has `ram = ram_window`, the translated address and `valid = request_i.valid && !local_request`. CPU request to store address, and ready back, are combinational within one cycle.
- Response: `local_q` registers a local acceptance, `backing_wait_q` tracks a backing request; `valid = local_q || backing_response_i.valid`, `read_data = local_q ? $FF : backing data`, `fault = 0`.
- Assertions (fatal): known requests in the windows, none while a response is owed, no unrequested backing response, known backing response and ready, known load strobe.

**On-chip backing** [`n2m_cartridge_backing`](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge_backing.sv):
ROM and RAM `n2m_dual_port_ram` stores sized by `ROM_BYTES` (power of two,
32 KiB-2 MiB) and `RAM_BYTES` (8-32 KiB) (`N2A_ASSERT_PARAM`). `ready_o`
and `initialized_o` are one; every accepted request answers one edge later.
The load port uses ROM port A while the mapper reads port B (read-first);
RAM port A is shared, so `load_ready_o = !(load_request_i.ram && mapper RAM
access)`. Store ports are never reset. Assertions: `rom_write_rejected`, no
request while owed, read responses backed by `read_valid`. The
[board](../fpga/HAS.md#configuration) uses SDRAM only.

## Optional cartridge library

`CART_LIBRARY=1` inserts a catalogue/CRC copy engine and a private 64 KiB
active store (reusing this mapper and backing) in front of the mapper; its
ABI, bounds, status, reset and recovery are in [menu/library](../sw/HAS.md).
The ordinary contract above is unchanged.

## Files

| Path | Role |
| --- | --- |
| [`rtl/cartridge/`](../../../../src/nand2mario/rtl/cartridge/) | Package, mapper, on-chip backing |
| [`dv/cartridge/mbc1_model.py`](../../../../src/nand2mario/dv/cartridge/mbc1_model.py) | MBC1 model |
| [`dv/cartridge/test_cartridge.py`](../../../../src/nand2mario/dv/cartridge/test_cartridge.py), [`test_cartridge_backing.py`](../../../../src/nand2mario/dv/cartridge/test_cartridge_backing.py) | Tests |
| [`tools/mbc1_image.py`](../../../../src/nand2mario/tools/mbc1_image.py) | Image expander (unit-tested) |
