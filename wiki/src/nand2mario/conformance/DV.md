# nand2mario conformance verification plan (Mooneye acceptance)

## Purpose

Measure the unmodified `n2m_system` against the freely licensed [Mooneye Test Suite](https://github.com/Gekkio/mooneye-test-suite) (MIT, Joonas Javanainen) acceptance ROMs. The output is a per-ROM conformance table, not a pass/fail gate. FAIL and TIMEOUT rows are measured gaps, each triaged to an issue (parent #419). They never turn the default regression levels red.

## Pins and provenance

[`src/nand2mario/cfg/mooneye.json`](../../../../src/nand2mario/cfg/mooneye.json) pins the release archive (URL, sha256), the licence member and its sha256, 66 selected `acceptance/` ROMs with per-ROM sha256, and the excluded ROMs, each with its reason (CGB/SGB/MGB-only, or needs the boot ROM). No ROM is committed. `mooneye.py fetch` downloads the archive, verifies every hash and extracts the selected ROMs and the licence below `workdir/`.

## Harness

- Target `n2m_system_mooneye` ([`test_mooneye.py`](../../../../src/nand2mario/dv/conformance/test_mooneye.py)) is the system at the 25 MHz contract with a 32 KiB on-chip cartridge. The bench preloads the ROM through the direct load port and releases reset.
- **Verdict:** Mooneye ROMs end with the `LD B,B` breakpoint and then loop. The bench samples the CPU's public retirement record every 100,000 cycles. B,C,D,E,H,L = 3,5,8,13,21,34 is PASS; all `$42` is FAIL. The recorded cycle count has that 100k resolution.
- **TIMEOUT:** no verdict within the 12,000,000-cycle bound (`max_cycles`). At 25 MHz that is 0.48 s of DMG time: about 2.0 M T-cycles (dots), or 0.5 M machine cycles. Every PASS so far lands at or below 9.3 M cycles, and most at 4 M. A timeout result records the PC sampled at each poll (the last 8 and the distinct count). It then counts retirements over one extra 20,000-cycle window and lists the PCs retired in it. A handful of window PCs with many retirements means a hung CPU (a tight loop such as RST $38 on open bus). A wide PC spread with steady progress means the bound is too short, and the bound is raised for that ROM class. A pin entry may name `target`: `timer/div_write` (65,535 DIV-write iterations, about 21.5 M cycles) runs on `n2m_system_mooneye_long`, the same harness with a 40,000,000-cycle bound. `ppu/hblank_ly_scx_timing-GS` (18 SCX/line cases, about 19.8 M cycles) uses it too.

## PPU timing trace

`n2m_system_ppu_trace` (`src/nand2mario/dv/conformance/test_ppu_trace.py`) is a debugging aid; level1 keeps it working through [trace-smoke](#regression-classification). It loads one ROM like the harness, then writes one JSON line per CPU retirement, STAT mode change and STAT interrupt pulse, with the cycle, dot and LY, while LY is inside `N2M_TRACE_LINES`. The fitted CPU-visible PPU offsets in the [video HAS](../video/HAS.md#cpu-visible-timing) come from these traces. Run it with `N2M_SYSTEM_IMAGE=<rom> N2M_TRACE_OUT=workdir/<file>.jsonl N2M_TRACE_LINES=66,67 bin/build test n2m_system_ppu_trace`.
- **ERROR:** the harness failed (image hash mismatch at run time, or the simulation exited without a result). `mooneye.py run` exits non-zero if any ROM is ERROR. FAIL and TIMEOUT exit 0.
- `mooneye.py run [--jobs N<=4] [--resume] [--only GLOB]` uses one compiled model per lane. `N2M_SIM_LAUNCHER` optionally prefixes each simulation with a host slot wrapper. Per-ROM JSON goes to `<output>/results/`, logs to `<output>/logs/`, and the table to `<output>/summary.json` and `<output>/table.md`. The latest full table is posted on the harness PR (#462) and on #419.

## Regression classification

- `python:src/nand2mario/tools/tests/test_mooneye.py` (pins, archive verification, verdict decoding, protocol ROM layout) is level0.
- `registry:n2m_system_mooneye:test` runs `mooneye.py smoke`, not the suite. Smoke builds two protocol ROMs in Python that contain no Mooneye code: one loads the PASS registers, one loads the FAIL registers, and each stops at `LD B,B`. It runs both through the same harness and target and requires the PASS and FAIL verdicts back. That checks the image path, the breakpoint protocol and the result plumbing on the RTL, without a download. Its level is set from a box measurement.
- `registry:n2m_system_ppu_trace:test` runs `mooneye.py trace-smoke`: the trace aid on a generated protocol ROM for one pass of line 0, which must report the STAT mode changes at dots 0, 84 and 256 (SCX 0). It keeps the aid working and pins the fitted mode-3 window. Its level is set from a box measurement.
- `registry:n2m_system_mooneye_long:test` is the long-bound target used by `mooneye.py run` for `timer/div_write` and `hblank_ly_scx_timing`; it is tool-driven and tracked in #394.
- The full suite is tool-driven (`mooneye.py run`) and is outside the default levels.

## Pinned passing set and known failures

`known_failures` in `src/nand2mario/cfg/mooneye.json` lists every selected ROM that does not PASS today, each with its owning issue. Every other selected ROM is the pinned passing set. `mooneye.py run` exits non-zero when a ROM outside `known_failures` fails, times out or errors, so the full run is a regression check. It also prints any known failure that now passes, so the entry can be removed. Measured at #530 (58 PASS, 6 FAIL, 2 TIMEOUT of 66):

| ROM | Result | Gap | Issue |
|---|---|---|---|
| `di_timing-GS` | FAIL | CPU interrupt timing | #497 |
| `halt_ime1_timing2-GS` | FAIL | CPU interrupt timing | #497 |
| `interrupts/ie_push` | FAIL | CPU interrupt timing | #497 |
| `oam_dma/sources-GS` | TIMEOUT | Cartridge type `$1B` (MBC5+RAM+BATTERY). The cartridge implements ROM-only and MBC1 ([cartridge HAS](../cartridge/HAS.md)), so the ROM's MBC5 source banks are never mapped. Out of scope until an MBC5 mapper exists ([DMA HAS](../dma/HAS.md#out-of-scope-here)). | #496 |
| `ppu/intr_2_mode0_timing_sprites` | FAIL | Mode-3 extension per object (fetch penalty); [video DV limits](../video/DV.md#limits) | #483 |
| `ppu/lcdon_timing-GS` | FAIL | Shortened first line after LCD on | #483 |
| `ppu/lcdon_write_timing-GS` | TIMEOUT | Access windows on the first line after LCD on | #483 |
| `ppu/stat_lyc_onoff` | FAIL | LY=LYC on the delayed LY and the line-153 quirk | #483 |
