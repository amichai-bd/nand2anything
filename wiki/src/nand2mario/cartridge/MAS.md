# nand2mario cartridge microarchitecture

## Blocks

- [`n2m_cartridge_pkg`](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge_pkg.sv)
  holds the backing port records, the MBC1 reach (21-bit ROM and 15-bit
  RAM addresses), the header offsets, the implemented type codes, the MBC1
  register window selects and the pure helpers `is_mbc1`, `has_ram`,
  `rom_bank_mask` and `ram_bank_mask`. It has no logic.
- [`n2m_cartridge`](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge.sv)
  is the mapper: header capture, the MBC1 registers, combinational
  translation and the two-sided handshake.
- [`n2m_cartridge_backing`](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge_backing.sv)
  is the on-chip backing: a ROM and a RAM `n2m_dual_port_ram` behind the
  backing port and the load port. The [SDRAM backing](../storage/MAS.md#backing-adapter)
  implements the same two ports.

## Mapper

Header capture is three `N2A_DFF_EN` byte registers (no reset) enabled by a
load write whose address equals `$0147`, `$0148` or `$0149`. The derived
facts `mbc1`, `ram_present` (`has_ram(type) && has_ram_capacity(size)`),
`rom_mask` (7 bits) and `ram_mask` (2 bits) are combinational package-helper
results on those registers.

The MBC1 registers are `N2A_DFF_RST_EN` registers (`bank1_q[4:0]` reset
`1`, `bank2_q[1:0]`, `mode_q`, `ramg_q` reset `0`) enabled by
`register_write = accept && write && rom_window && mbc1` decoded on the
request address bits `[14:13]`. `ramg_d` is the low write nibble compared
with `$A`; the other registers store the low bits of the write data.

Request classification is combinational on the live request: `rom_window`
(`address <= $7FFF`), `ram_window` (`$A000-$BFFF`), `ram_enabled =
ram_present && ramg_q` and `local_request = rom_window ? write :
!ram_enabled`. `ready_o` is `1` for a local request and `backing_ready_i`
otherwise, so the backing's acceptance is the mapper's acceptance.

Translation: `bank1_effective` is `bank1_q` or `1` when it is zero;
`high_bank = mbc1 ? {bank2_q, bank1_effective} : 1`, `low_bank = (mbc1 &&
mode_q) ? {bank2_q, 5'd0} : 0`; `rom_bank = (address[14] ? high_bank :
low_bank) & rom_mask`; `ram_bank = (mbc1 && mode_q ? bank2_q : 0) &
ram_mask`. The `mbc1` qualifiers make a ROM-only or unsupported header the
identity even while the registers hold values from an earlier MBC1 header. The backing request carries
`ram = ram_window`, `address = ram_window ? {ram_bank, address[12:0]} :
{rom_bank, address[13:0]}`, and `valid = request_i.valid && !local_request`.
The whole path from the CPU request through the memory decode and the mapper
to the backing's store address is combinational within one 25 MHz cycle;
`ready` returns the same way.

Response: `local_q` (`N2A_DFF_RST`) is the registered acceptance of a local
request and `backing_wait_q` tracks an accepted backing request until its
response. `response_o.valid = local_q || backing_response_i.valid`,
`read_data = local_q ? $FF : backing_response_i.read_data`, `fault = 0`. No
response field depends combinationally on the request.

Assertions (simulation only, fatal): known requests inside the two
cartridge windows; no request while a response is outstanding (the memory
withdraws `valid` once accepted); no backing response without an accepted
request; known backing response and ready while one is outstanding; a known
load strobe.

## On-chip backing

`ready_o` and `initialized_o` are constant one; `load_ready_o =
!(load_request_i.ram && mapper RAM access)`. On the acceptance edge the ROM
store samples a port-B read (`!ram && !write`) from the mapper and a port-A
read or write from the load port; the RAM store's port A is shared, driven
by the mapper's RAM access when present and by the load port's RAM access
otherwise. `valid_q` registers the mapper's acceptance, `ram_q` and
`read_q` the request's store and direction; `response_o.valid = valid_q`
and `read_data` selects the RAM or ROM store output. `load_valid_q`,
`load_ram_q` and `load_read_q` do the same for the load port, whose read
data comes from the ROM store's port A or the shared RAM port. Neither store
port is reset (the load port keeps working through any reset; only the
response registers reset). Address bits above `$clog2` of each store size
are dropped before the store. Two `N2A_ASSERT_PARAM` checks reject sizes
outside the documented ranges or not a power of two. Assertions reject a
ROM write through the backing port (`rom_write_rejected`, proven by the
expected-fatal target), a mapper request while its response is
outstanding, a load request while a load read response is outstanding, and
a read response without its store's `read_valid`.

## Provenance boundary

The [source lineage](../source-lineage.md) classifies the reference MBC1
profile, ROM-port and storage arbiters as unlicensed behavior evidence
requiring an independent rewrite. The reference MBC1 is a 64 KiB,
no-RAM profile; this block implements the full MBC1 register semantics from
Pan Docs, the header-driven mapper selection, cartridge RAM and the backing
port, and copies none of the reference structure, assertions or
generated-range checks.

## Source ownership

- [Package](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge_pkg.sv),
  [mapper](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge.sv) and
  [on-chip backing](../../../../src/nand2mario/rtl/cartridge/n2m_cartridge_backing.sv)
- [Python MBC1 model](../../../../src/nand2mario/dv/cartridge/mbc1_model.py),
  [mapper test](../../../../src/nand2mario/dv/cartridge/test_cartridge.py) and
  [backing test](../../../../src/nand2mario/dv/cartridge/test_cartridge_backing.py)
- [Model unit test](../../../../src/nand2mario/tools/tests/test_cartridge_model.py)
- [Image expander](../../../../src/nand2mario/tools/mbc1_image.py) and its
  [unit test](../../../../src/nand2mario/tools/tests/test_mbc1_image.py)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)

## Optional cartridge library

`n2m_library` reuses the mapper and on-chip backing as its private active
cartridge. Its catalogue, snapshot-copy and CRC-gated image transition state
machine is specified in [menu/library](../sw/menu.md#native-integration-and-timing);
its source port consumes the same variable-latency backing interface above.
