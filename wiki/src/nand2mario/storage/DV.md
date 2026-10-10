# nand2mario storage verification plan

## Oracles

- The owned [SDRAM device model](../../../../src/nand2mario/dv/storage/n2m_sdram_model.sv)
  (simulation only) implements the IS42S16320D at the controller-edge
  abstraction of the board relationship the [HAS](HAS.md#device-and-board-assumptions)
  states, with fatal checks of the datasheet minimums (tRCD, tRP, tRC, tRAS,
  tRFC, tMRD, tWR, READ to PRECHARGE, 100 us power-up, PRECHARGE ALL first,
  eight refreshes before the mode register set, the exact mode register,
  bus turnaround) and the 195-clock refresh interval, CL2 data placed on
  exactly one controller edge and a poison word at every other time, byte
  masks on writes, and storage filled at time zero with seeded nonzero
  garbage (`FILL_SEED`): SDRAM contents are undefined at power-up and no
  check may rely on zeros.
- The Python [pin monitor](../../../../src/nand2mario/dv/storage/sdram_pin_monitor.py)
  decodes every clock's command independently of both the controller and
  the SV model: initialization sequence and command clocks, open rows,
  refresh gaps, command counts, DQ drive only with WRITE.
- The benches keep a byte shadow of what they wrote; an unwritten lane is
  compared with the model's storage read through the simulator hierarchy.

## `n2m_sdram_ctrl`

Fixture [`n2m_sdram_ctrl_fixture`](../../../../src/nand2mario/dv/storage/n2m_sdram_ctrl_fixture.sv)
(controller plus model) under
[`test_sdram_ctrl.py`](../../../../src/nand2mario/dv/storage/test_sdram_ctrl.py)
with Verilator 5.052 at the 25 MHz clock contract; seed 73 is the registry
default, the random phase prints and accepts any seed. Checks, in order:

- Initialization: the pin sequence is PRECHARGE, eight REFRESH, MRS at the
  contract clocks (5000, 5003 + 4k, 5035), `initialized_o` from 5036,
  `idle_o` from 5038, both DQM high until then and low afterwards outside
  writes.
- Idle refresh cadence: refreshes 162 clocks apart with ready low for
  exactly five clocks each.
- Directed accesses: a full word, each lane masked (the other lane keeps the
  model's garbage), every bank, row and column extremes; reads respond at
  clock 9 and idle at 10, writes at 10 and 11, exactly.
- Back-to-back traffic: acceptance delays are 0 or exactly 5 (a due
  refresh), refresh gaps stay at most 195 and exceed the idle 162.
- Randomized phase of 240 word and single-lane writes and reads over six
  regions against the shadow, with coverage: at least 10 of each lane mask,
  60 reads, 60 writes, 5 refresh stalls and 10 refreshes within the phase,
  every gap at most 195; 24 readbacks afterwards; no stray response.

`n2m_sdram_refresh_fail` runs the fixture with `REFRESH_INTERVAL` 220 and
`REFRESH_DEADLINE_CLOCKS` 250 and must end with the model's
`n2m_sdram_model: refresh interval exceeded` fatal (the model's timing
checks are live; the controller's own deadline assertion is moved out of
the way for this target). A Python-only failure is not equivalent evidence.

Run:

```sh
python3 tools/build/build.py test n2m_sdram_ctrl
python3 tools/build/build.py test n2m_sdram_ctrl --seed <n>
python3 tools/build/build.py test n2m_sdram_refresh_fail   # expected failure
```

## `n2m_sdram_backing`

Fixture [`n2m_sdram_backing_fixture`](../../../../src/nand2mario/dv/storage/n2m_sdram_backing_fixture.sv)
(adapter, controller, model) under
[`test_sdram_backing.py`](../../../../src/nand2mario/dv/storage/test_sdram_backing.py),
seed 79. The bench plays the mapper on the backing port and the loader on
the load port. Checks, in order:

- Initialization stall: a load write presented from reset release is
  accepted in clock 5038, the mapper port is not ready before that,
  `initialized_o` rises at 5036.
- ROM through the load port (both lanes, both ends, 48 random bytes) reads
  back through both ports with the exact latencies and sits at device
  address = ROM offset in the model's storage; cartridge RAM through the
  mapper port and the load port at both ends reads back through both, sits
  at 2 MiB + offset, leaves the ROM untouched, and a 21-bit RAM address wraps
  to the 32 KiB store.
- Arbitration: both ports presented on one edge; the mapper is accepted,
  the load port is not ready until the mapper's read completed (ten clocks,
  or fifteen across a refresh), each port receives its own byte; a mapper
  request presented while a load write is in flight waits for its completion
  and then reads the byte that write stored.
- Randomized phase of 300 operations over both ports and both stores (seven
  kinds, at least 15 each) against the shadow, with both lanes of both
  regions written and at least five refresh stalls; no stray response.

`n2m_sdram_backing_rom_write_fail` presents a ROM write on the mapper port
and must fail with the adapter's `rom_write_rejected` fatal.

Run:

```sh
python3 tools/build/build.py test n2m_sdram_backing
python3 tools/build/build.py test n2m_sdram_backing_rom_write_fail   # expected failure
```

## System coverage

The [`n2m_system` SDRAM boot test](../system/DV.md#n2m_system-sdram-boot)
runs the composed console from this backing: the loader fills it over the
UART, the program executes from switched banks at the unstretched machine
cadence, and the cartridge RAM is read back.

## Limits

These tests do not exercise a board clock phase other than the inverted
system clock, DQM-masked reads, auto-precharge, a second requester class,
power-down or self-refresh, or physical SDRAM; the model fills with
pseudo-random garbage, not with the retention behavior of a real device.
