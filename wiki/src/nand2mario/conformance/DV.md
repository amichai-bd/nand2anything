# nand2mario conformance verification plan (Mooneye acceptance)

## Purpose

Measure the unmodified `n2m_system` against the freely licensed [Mooneye Test Suite](https://github.com/Gekkio/mooneye-test-suite) (MIT, Joonas Javanainen) acceptance ROMs. The output is a per-ROM conformance table and a regression gate against the pinned passing set. Known FAIL and TIMEOUT rows are measured gaps, each triaged to an issue (parent #419); unexpected non-PASS results make the full-suite command fail. The downloaded full suite is separate from the default regression levels.

## Pins and provenance

[`src/nand2mario/cfg/mooneye.json`](../../../../src/nand2mario/cfg/mooneye.json) pins the release archive (URL, sha256), the licence member and its sha256, 66 selected `acceptance/` ROMs with per-ROM sha256, and the excluded ROMs, each with its reason (CGB/SGB/MGB-only, or needs the boot ROM). No ROM is committed. `mooneye.py fetch` downloads the archive, verifies every hash and extracts the selected ROMs and the licence below `workdir/`.

## Harness

- Target `n2m_system_mooneye` ([`test_mooneye.py`](../../../../src/nand2mario/dv/conformance/test_mooneye.py)) is the system at the 25 MHz contract with a 32 KiB on-chip cartridge. The bench preloads the ROM through the direct load port and releases reset.
- **Verdict:** Mooneye ROMs end with the `LD B,B` breakpoint and then loop. The bench samples the CPU's public retirement record every 100,000 cycles. B,C,D,E,H,L = 3,5,8,13,21,34 is PASS; all `$42` is FAIL. The recorded cycle count has that 100k resolution.
- **TIMEOUT:** no verdict within the 12,000,000-cycle bound (`max_cycles`). At 25 MHz that is 0.48 s of DMG time: about 2.0 M T-cycles (dots), or 0.5 M machine cycles. This is the regular-target bound, not a claim that every selected ROM finishes within it; the explicitly routed long targets below have a 40 M bound. A timeout result records the PC sampled at each poll (the last 8 and the distinct count). It then counts retirements over one extra 20,000-cycle window and lists the PCs retired in it. A small window PC set with many retirements identifies a tight loop, which may be legitimate polling, an unsupported mapper response or a CPU error; it does not by itself prove a hung CPU. A wide PC spread can motivate investigation of a short bound, but the pinned source and trace must justify any class-specific bound change. A pin entry may name `target`: `timer/div_write` (65,535 DIV-write iterations, about 21.5 M cycles) runs on `n2m_system_mooneye_long`, the same harness with a 40,000,000-cycle bound. `ppu/hblank_ly_scx_timing-GS` (18 SCX/line cases, about 19.8 M cycles) uses it too.

## PPU timing trace

`n2m_system_ppu_trace` (`src/nand2mario/dv/conformance/test_ppu_trace.py`) is a debugging aid; level1 keeps it working through [trace-smoke](#regression-classification). It loads one ROM like the harness, then writes one JSON line per CPU retirement, STAT mode change and STAT interrupt pulse, with the cycle, dot and LY, while LY is inside `N2M_TRACE_LINES`. The fitted CPU-visible PPU offsets in the [video HAS](../video/HAS.md#cpu-visible-timing) come from these traces. Run it with `N2M_SYSTEM_IMAGE=<rom> N2M_TRACE_OUT=workdir/<file>.jsonl N2M_TRACE_LINES=66,67 bin/build test n2m_system_ppu_trace`.
- **ERROR:** the harness failed (image hash mismatch at run time, or the simulation exited without a result). `mooneye.py run` exits non-zero for any ERROR and for FAIL/TIMEOUT outside the known-failure list. Known FAIL/TIMEOUT outcomes remain visible in the table.
- `mooneye.py run [--jobs N<=4] [--resume] [--only GLOB]` uses one compiled model per lane. `N2M_SIM_LAUNCHER` optionally prefixes each simulation with a host slot wrapper. Per-ROM JSON goes to `<output>/results/`, logs to `<output>/logs/`, and the table to `<output>/summary.json` and `<output>/table.md`. Source-bound complete tables belong on this page; historical PR tables retain their original source attribution.

## Regression classification

- `python:src/nand2mario/tools/tests/test_mooneye.py` (pins, archive verification, verdict decoding, protocol ROM layout) is level0.
- `registry:n2m_system_mooneye:test` runs `mooneye.py smoke`, not the suite. Smoke builds two protocol ROMs in Python that contain no Mooneye code: one loads the PASS registers, one loads the FAIL registers, and each stops at `LD B,B`. It runs both through the same harness and target and requires the PASS and FAIL verdicts back. That checks the image path, the breakpoint protocol and the result plumbing on the RTL, without a download. Its level is set from a box measurement.
- `registry:n2m_system_ppu_trace:test` runs `mooneye.py trace-smoke`: the trace aid on a generated protocol ROM for one pass of line 0, which must report the STAT mode changes at dots 0, 80 and 252 (SCX 0). It keeps the aid working and pins the fitted mode-3 window. Its level is set from a box measurement.
- `registry:n2m_system_mooneye_long:test` is the long-bound target used by `mooneye.py run` for `timer/div_write` and `hblank_ly_scx_timing`; it is tool-driven and tracked in #394.
- The full suite is tool-driven (`mooneye.py run`) and is outside the default levels.

## Pinned passing set and known failures

`known_failures` in `src/nand2mario/cfg/mooneye.json` lists the explicitly owned exceptions to the selected passing set, each with its owning issue. Every other selected ROM is the pinned passing set. `mooneye.py run` exits non-zero when a ROM outside `known_failures` fails, times out or errors, so the full run is a regression check. It also prints any known failure that now passes, so the entry can be removed. The #530 baseline measured 58 PASS, 6 FAIL and 2 TIMEOUT of 66. With #497 the full run measures 61 PASS, 3 FAIL and 2 TIMEOUT: the three CPU interrupt-timing ROMs now pass and nothing else changes. The remaining gaps are:

| ROM | Result | Gap | Issue |
|---|---|---|---|
| `oam_dma/sources-GS` | TIMEOUT | Cartridge type `$1B` (MBC5+RAM+BATTERY). The cartridge implements ROM-only and MBC1 ([cartridge HAS](../cartridge/HAS.md)), so the ROM's MBC5 source banks are never mapped. Out of scope until an MBC5 mapper exists ([DMA HAS](../dma/HAS.md#out-of-scope-here)). | #496 |
| `ppu/intr_2_mode0_timing_sprites` | FAIL | Mode-3 extension per object (fetch penalty); [video DV limits](../video/DV.md#limits) | #483 |
| `ppu/lcdon_timing-GS` | FAIL | Shortened first line after LCD on | #483 |
| `ppu/lcdon_write_timing-GS` | TIMEOUT | Access windows on the first line after LCD on | #483 |
| `ppu/stat_lyc_onoff` | FAIL | LY=LYC on the delayed LY and the line-153 quirk | #483 |

## CPU/STAT timing contract

The pinned [`halt_ime1_timing2-GS` source](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/halt_ime1_timing2-GS.s) requires IME=1 HALT dispatch to
match NOP-wait timing. [`intr_1_2_timing-GS`](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/ppu/intr_1_2_timing-GS.s) synchronizes both counting cases
through that HALT before comparing five-NOP D=`$14` and four-NOP E=`$15`.
The corrected CPU's five-NOP JR retires at line0/dot4 and four-NOP JR at
line0/dot0. A source pulse that rises after a clock edge reaches the stored
IF on the next system edge; it cannot affect a retirement on the same edge.
The modeled uniform dot0 mode2 source therefore satisfies both cases without
adding a CPU wake cycle. This constrains sampling order, not an independently
measured physical dot0 versus dots1-3; see the [video contract](../video/HAS.md#cpu-visible-timing)
and [literal public-port checks](../video/DV.md#focused-target-n2m_ppu_stat-literal-stat-boundaries).

The three-control diagnosis and the rejected combined dot4 candidate are
recorded in [PR #535](https://github.com/amichai-bd/nand2anything/pull/535).
Removing the extra HALT wake cycle also moves a mode-2 STAT wake one machine
cycle earlier. `intr_2_*` and `hblank_ly_scx_timing` measure the line from
that wake, so the CPU-visible mode-3, transfer-end, mode-0 and LY-read points
move four dots earlier with it (see the [video contract](../video/HAS.md#cpu-visible-timing)).
ROM bytes, hashes, licences, long-target routing and the known-failure
regression rule are unchanged.
