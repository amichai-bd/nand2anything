# nand2mario storage verification

## Oracles

- The owned [SDRAM device model](../../../../src/nand2mario/dv/storage/n2m_sdram_model.sv) implements the IS42S16320D at the controller-edge abstraction of the [board relationship](HAS.md#device-and-board-assumptions), with fatal datasheet checks (tRCD, tRP, tRC, tRAS, tRFC, tMRD, tWR, READ to PRECHARGE, 100 us power-up, PRECHARGE ALL first, eight refreshes before the exact mode register, bus turnaround, 195-clock refresh interval), CL2 data on exactly one controller edge and poison otherwise, write byte masks, and storage filled with seeded nonzero garbage (`FILL_SEED`).
- The Python [pin monitor](../../../../src/nand2mario/dv/storage/sdram_pin_monitor.py) independently decodes every command: init sequence and clocks, open rows, refresh gaps, counts, DQ driven only with WRITE.
- Benches keep a byte shadow; unwritten lanes are compared with the model's storage via the hierarchy.

## `n2m_sdram_ctrl`

[`n2m_sdram_ctrl_fixture`](../../../../src/nand2mario/dv/storage/n2m_sdram_ctrl_fixture.sv)
(controller plus model) under
[`test_sdram_ctrl.py`](../../../../src/nand2mario/dv/storage/test_sdram_ctrl.py),
Verilator 5.052, 25 MHz; registry seed 73, any seed accepted.

| Check | Expectation |
| --- | --- |
| Initialization | PRECHARGE, eight REFRESH, MRS at 5000, 5003 + 4k, 5035; `initialized_o` from 5036, `idle_o` from 5038; DQM high until then, low outside writes. |
| Idle refresh | 162 clocks apart, ready low exactly five clocks. |
| Directed | Full word, each lane masked (other lane keeps garbage), every bank, row and column extremes; reads respond at 9 and idle at 10, writes at 10 and 11. |
| Back-to-back | Acceptance delay 0 or exactly 5; refresh gaps at most 195 and above 162. |
| Random | 240 word and single-lane accesses over six regions: at least 10 per lane mask, 60 reads, 60 writes, 5 refresh stalls, 10 refreshes, gaps at most 195; 24 readbacks; no stray response. |

`n2m_sdram_refresh_fail` (`REFRESH_INTERVAL` 220, `REFRESH_DEADLINE_CLOCKS`
250) must end with the model's `n2m_sdram_model: refresh interval exceeded`
fatal; a Python-only failure is not evidence.

```sh
python3 tools/build/build.py test n2m_sdram_ctrl [--seed <n>]
python3 tools/build/build.py test n2m_sdram_refresh_fail   # expected failure
```

## `n2m_sdram_backing`

[`n2m_sdram_backing_fixture`](../../../../src/nand2mario/dv/storage/n2m_sdram_backing_fixture.sv)
(adapter, controller, model) under
[`test_sdram_backing.py`](../../../../src/nand2mario/dv/storage/test_sdram_backing.py),
seed 79; the bench plays the mapper and the loader.

| Check | Expectation |
| --- | --- |
| Init stall | A load write presented from reset is accepted in clock 5038; mapper not ready before; `initialized_o` at 5036. |
| Placement | ROM via the load port (both lanes, both ends, 48 random bytes) reads back through both ports at exact latencies at device address = offset; RAM via both ports at both ends at 2 MiB + offset, ROM untouched; a 21-bit RAM address wraps to 32 KiB. |
| Arbitration | Both ports on one edge: mapper accepted, load not ready until the mapper's read completes (10 clocks, 15 across refresh), each gets its own byte; a mapper request during a load write waits and reads the stored byte. |
| Random | 300 operations, seven kinds (at least 15 each), both lanes of both regions, at least five refresh stalls; no stray response. |

`n2m_sdram_backing_rom_write_fail` must fail on `rom_write_rejected`.

```sh
python3 tools/build/build.py test n2m_sdram_backing
python3 tools/build/build.py test n2m_sdram_backing_rom_write_fail   # expected failure
```

## System coverage

The [SDRAM boot test](../system/DV.md#n2m_system-sdram-boot) loads over
UART, executes from switched banks at full cadence and reads cartridge RAM
back. Not exercised: other pin-clock phases, DQM-masked reads,
auto-precharge, other requesters, power-down, self-refresh, physical SDRAM
or real retention behavior.
