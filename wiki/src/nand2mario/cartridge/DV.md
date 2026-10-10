# nand2mario cartridge verification plan

## Oracle

The [Python MBC1 model](../../../../src/nand2mario/dv/cartridge/mbc1_model.py)
is written from [HAS.md](HAS.md) and Pan Docs and never reads the RTL. It
owns the header bytes seen on the load port, the four MBC1 registers, the
physical ROM and RAM images and which physical bytes are defined. Its
`translate` view gives the backing-level expectation of a CPU access (store
and physical address, or a local answer); its `read`/`write` view is the
byte-level behavior the [memory map model](../memory/DV.md) and the CPU
oracle consume. A header byte that was never loaded raises; a physical byte
read before it was defined raises. The model is unit-tested against Pan Docs
facts in
[`test_cartridge_model.py`](../../../../src/nand2mario/tools/tests/test_cartridge_model.py),
including RAM size `$00` on RAM-bearing types and the ROM-only identity with
stale MBC1 registers, so the two views cannot share those mistakes.

## `n2m_cartridge` (mapper)

A cocotb test on the mapper's public ports with Verilator 5.052 at the 25 MHz
clock contract. The bench plays the memory responder (the request is held
until sampled ready, then withdrawn until the response) and the backing
(ready after a randomized 0-3 edge delay, response after a randomized 1-4
edge delay, data from the bench's own copy of the physical image). Seed 61 is
the registry default; the run prints and accepts any seed.

Definedness rule: the header registers have no power-up value, so the bench
deposits seeded garbage into them before the first edge; every scenario
loads its header through the load port first.

Every transaction checks: the backing request fields (`write`, `ram`,
physical address, write data) equal the model's translation, or no backing
request appears for a local access; `ready_o` is one for a local access and
mirrors the backing's ready otherwise; exactly one response with `fault`
low; the latency is one edge for a local access and the played ready delay
plus response delay otherwise; the read data equals the model's byte; no
response or backing request appears for a random 0-2 idle edges afterwards.

Directed checks, in order:

- ROM-only: identity on both banks; register-window and RAM-window writes
  are local and change nothing; RAM reads `$FF`; loads at non-header
  offsets leave the header alone.
- Types `$05`, `$13`, `$1B`, `$FC` behave as ROM-only without RAM.
- MBC1 without RAM, 2 MiB: reset bank 1; BANK1 zero selects one; bank 31;
  BANK2 reaches banks 127 and 96 (mode 1 low window), 32; only five BANK1
  bits and one MODE bit are stored; RAMG accepted but RAM stays local.
- MBC1+RAM+BATTERY, 256 KiB / 32 KiB: `$10` reaches bank 0 in the high
  window, `$12` bank 2; BANK2 is masked away for ROM; RAM disabled after
  reset; `$0A`, `$1A`, `$FA` enable and `$0B`, `$A0`, `$00` disable; a
  disabled write is dropped; both RAM window ends; RAM bank 0 in mode 0
  regardless of BANK2, banks 2 and 3 in mode 1, and back.
- RAM-bearing types `$02` and `$03` with RAM size `$00` and `$01`: RAMG is
  accepted, an enabled RAM read is local `$FF`, writes are dropped (no
  backing request), the ROM side still banks; size `$02` gives one bank.
- Header reloaded to ROM-only and to an unsupported type without a reset
  while BANK1=2, BANK2=3, MODE=1 and RAM enabled: both windows translate to
  the identity, RAM is local, register writes are local; reloading the MBC1
  header restores the stale banking and RAM contents.
- MBC1+RAM, 1 MiB / 8 KiB: one RAM bank in mode 1; BANK2 bit 0 only
  (96 & 63 = 32, 64 & 63 = 0).
- ROM size codes `$07`, `$08`, `$52`, `$54`, `$FF` keep seven bank bits;
  code `$00` keeps one.
- Reset restores the registers (bank 1, mode 0, RAM disabled) and keeps the
  header and RAM contents; reset while a backing request is outstanding
  drops the response.
- Directed stalls: ready delay 6 plus response delay 6 gives latency 12; a
  stalled write; a slow read.
- A randomized phase of 500 operations on a 2 MiB / 32 KiB MBC1+RAM
  cartridge (register writes weighted towards valid RAMG nibbles and mode
  bits, reads across both ROM windows, RAM reads and writes) asserts its own
  coverage: at least 12 distinct ROM banks, 3 mode-1 low-window remaps, 10
  enabled and 10 disabled RAM accesses, two RAM banks, 50 register writes,
  and forwarded latencies that include 1 and at least 5.

The RTL assertions are active and fatal. Deliberate RTL mutations (no
zero-to-one translation, RAM bank ignoring MODE, a local response one edge
late) were each caught by the test during development; they are not
checked-in targets.

Run:

```sh
python3 tools/build/build.py test n2m_cartridge
python3 tools/build/build.py test n2m_cartridge --seed <n>
```

## `n2m_cartridge_backing` (on-chip backing)

A directed cocotb test (seed 67 recorded) on a 64 KiB / 16 KiB instance set
through the registry's `parameters`. Both stores are filled with seeded
garbage before the first edge. Checks: a sparse seeded set of ROM bytes
including both ends written through the load port (the first during reset,
where only the completion pulse is suppressed) reads back with the response
one edge after acceptance and `ready_o` constantly high; address bits above
each store size are ignored; a load write and a read of the same byte on one
edge return the old byte; RAM writes are answered one edge later and read
back at both ends and random offsets, leaving the ROM untouched;
back-to-back writes of one byte; reset drops a pending response, keeps both
stores and accepts a load. Load port: `initialized_o` is one; ROM and RAM
bytes read back through the load port one edge after acceptance; a RAM
write and a ROM write through the load port are visible to the mapper; a
load RAM request on an edge with a mapper RAM access is not ready and is
accepted on the next edge while a load ROM request on such an edge is
accepted at once; reset drops a pending load response.

`n2m_cartridge_backing_rom_write_fail` presents a ROM write through the port
and must fail with the named `rom_write_rejected` fatal; a Python-only
failure is not equivalent evidence.

Run:

```sh
python3 tools/build/build.py test n2m_cartridge_backing
python3 tools/build/build.py test n2m_cartridge_backing_rom_write_fail # expected failure
```

## Memory map and system coverage

The [memory map test](../memory/DV.md) plays the cartridge port with
randomized ready and response delays and checks the forwarding, hold and
pass-through contract of the memory responder. The
[`n2m_system` MBC1 test](../system/DV.md#n2m_system-mbc1) runs an owned
64-bank program through the mapper and the on-chip backing; the smoke and
background tests run their ROM-only images through the same path.

## Limits

These tests do not exercise the SDRAM backing (the [storage DV plan](../storage/DV.md)
owns it and the [system SDRAM boot test](../system/DV.md#n2m_system-sdram-boot)
runs the composed console from it), MBC1M wiring or other mappers.

## Optional cartridge library

The separate `n2m_library` contract test injects seeded byte-ready/response
stalls and checks snapshot isolation, refusal without reset, CRC-held reset,
slot/end-window bounds and late-response drain on host HOLD. The real-system
`n2m_system_menu` scenario checks independent source-pixel frames and direct/MBC1
switch/return. These supplement, rather than replace, the ordinary mapper
tests; see [menu/library verification](../sw/menu.md#verification-and-board-dependency).
