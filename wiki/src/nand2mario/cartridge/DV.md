# nand2mario cartridge verification

## Oracle

The [MBC1 model](../../../../src/nand2mario/dv/cartridge/mbc1_model.py)
(from Pan Docs) gives `translate` (backing-level expectation) and a
`read`/`write` byte view for the memory and CPU oracles; undefined bytes
raise.
[`test_cartridge_model.py`](../../../../src/nand2mario/tools/tests/test_cartridge_model.py)
checks it against Pan Docs facts, including RAM size `$00` on RAM types and
ROM-only identity with stale registers.

## Mapper: `n2m_cartridge`

Cocotb, Verilator 5.052; the bench plays memory and backing (ready 0-3,
response 1-4); header registers start as garbage; seed 61. Each
transaction checks the backing request against `translate`, `ready_o`, one
fault-free response, latency (one local, else ready plus response), data and
0-2 quiet edges after.

| Area | Check |
| --- | --- |
| ROM-only | Identity on both banks; register and RAM writes local and inert; RAM `$FF`; non-header loads leave the header. Types `$05`, `$13`, `$1B`, `$FC` act ROM-only. |
| MBC1 2 MiB, no RAM | Reset bank 1; BANK1 0 → 1; bank 31; BANK2 reaches 127, 96 (mode-1 low), 32; only five BANK1 and one MODE bit stored; RAMG accepted, RAM local. |
| MBC1+RAM+BATTERY 256 KiB/32 KiB | `$10` → bank 0 high, `$12` → 2; BANK2 masked for ROM; RAM off after reset; `$0A`, `$1A`, `$FA` enable, `$0B`, `$A0`, `$00` disable; disabled write dropped; RAM window ends; bank 0 in mode 0, banks 2, 3 in mode 1. |
| RAM size | Types `$02`, `$03` with size `$00`, `$01`: RAMG accepted, RAM local `$FF`, writes dropped, ROM banks; `$02` one bank. |
| Stale header | Reload to ROM-only and unsupported with BANK1 2, BANK2 3, MODE 1, RAM on: identity, RAM and registers local; reloading MBC1 restores banking and RAM. |
| Masks | 1 MiB/8 KiB: one RAM bank in mode 1, BANK2 bit 0 only (96 & 63 = 32, 64 & 63 = 0). ROM codes `$07`, `$08`, `$52`, `$54`, `$FF` keep seven bits; `$00` one. |
| Reset | Registers to bank 1, mode 0, RAM off; header and RAM kept; reset with a backing request owed drops the response. |
| Stalls | Ready 6 plus response 6 gives latency 12; stalled write; slow read. |
| Random | 500 ops on 2 MiB/32 KiB, asserting at least 12 ROM banks, 3 mode-1 low remaps, 10 enabled and 10 disabled RAM accesses, two RAM banks, 50 register writes, latencies 1 and at least 5. |

```sh
python3 tools/build/build.py test n2m_cartridge [--seed <n>]
```

## On-chip backing: `n2m_cartridge_backing`

Directed cocotb (seed 67) on a 64 KiB/16 KiB instance set by registry
`parameters`; stores start as seeded garbage.

Checks: seeded ROM bytes (both ends, one during reset) via the load port
read back one edge after acceptance; high address bits ignored; same-edge
write and read return the old byte; RAM writes at ends and random offsets
leave ROM untouched; back-to-back writes of one byte; reset drops pending
responses and keeps stores; `initialized_o` is one; load writes are visible
to the mapper; load RAM on a mapper-RAM edge waits one edge while load ROM
does not.

`n2m_cartridge_backing_rom_write_fail` must fail on `rom_write_rejected`
(a Python-only failure is not evidence).

```sh
python3 tools/build/build.py test n2m_cartridge_backing
python3 tools/build/build.py test n2m_cartridge_backing_rom_write_fail # expected failure
```

## System coverage

The [memory test](../memory/DV.md) covers the cartridge-port forwarding.
[`n2m_system` MBC1](../system/DV.md#n2m_system-mbc1) runs a 64-bank owned
program through mapper and on-chip backing; smoke and background tests run
ROM-only images. SDRAM is owned by the [storage plan](../storage/DV.md) and
the [SDRAM boot test](../system/DV.md#n2m_system-sdram-boot). The
`n2m_library` contract test (seeded byte stalls, snapshot isolation, refusal
without reset, CRC-held reset, slot/window bounds, late-response drain on
HOLD) and `n2m_system_menu` are in [menu/library](../sw/HAS.md#verification).
