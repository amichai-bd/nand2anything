# nand2mario conformance verification plan (Mooneye acceptance)

## Purpose

Measure the unmodified `n2m_system` against the freely licensed [Mooneye Test Suite](https://github.com/Gekkio/mooneye-test-suite) (MIT, Joonas Javanainen) acceptance ROMs. The output is a per-ROM conformance table, not a pass/fail gate. FAIL and TIMEOUT rows are measured gaps, each triaged to an issue (parent #419). They never turn the default regression levels red.

## Pins and provenance

[`src/nand2mario/cfg/mooneye.json`](../../../../src/nand2mario/cfg/mooneye.json) pins the release archive (URL, sha256), the licence member and its sha256, 66 selected `acceptance/` ROMs with per-ROM sha256, and the excluded ROMs, each with its reason (CGB/SGB/MGB-only, or needs the boot ROM). No ROM is committed. `mooneye.py fetch` downloads the archive, verifies every hash and extracts the selected ROMs and the licence below `workdir/`.

## Harness

- Target `n2m_system_mooneye` ([`test_mooneye.py`](../../../../src/nand2mario/dv/conformance/test_mooneye.py)) is the system at the 25 MHz contract with a 32 KiB on-chip cartridge. The bench preloads the ROM through the direct load port and releases reset.
- **Verdict:** Mooneye ROMs end with the `LD B,B` breakpoint and then loop. The bench samples the CPU's public retirement record every 100,000 cycles. B,C,D,E,H,L = 3,5,8,13,21,34 is PASS; all `$42` is FAIL. The recorded cycle count has that 100k resolution.
- **TIMEOUT:** no verdict at the selected target's `max_cycles` bound. The default `n2m_system_mooneye` bound is 12,000,000 **25 MHz system cycles**, or 0.48 s of simulated time: about 2.0 M DMG T-cycles (dots), or 0.5 M machine cycles. A pin entry may name `target`: `timer/div_write` runs on `n2m_system_mooneye_long` with a 40,000,000-system-cycle bound. Its 65,535 DIV-write iterations passed at 21.5 M system cycles in the [recorded snapshot](#recorded-conformance-snapshot).
- **Timeout diagnostics:** a timeout records the PC sampled at each poll (the last 8 and the distinct count), then counts retirements and lists PCs over one extra 20,000-system-cycle diagnostic window. A repeated-PC loop is a clue, not proof of a hang: finite work such as `timer/div_write` also loops. Inspect the ROM and progress before classifying the cause or increasing its target's bound. The diagnostic window is included in the timeout result's cycle count.
- **ERROR:** the harness failed (image hash mismatch at run time, or the simulation exited without a result). `mooneye.py run` exits non-zero if any ROM is ERROR. FAIL and TIMEOUT exit 0.
- `mooneye.py run [--jobs N<=4] [--resume] [--only GLOB]` uses one compiled model per lane. `N2M_SIM_LAUNCHER` optionally prefixes each simulation with a host slot wrapper. Per-ROM JSON goes to `<output>/results/`, logs to `<output>/logs/`, and the table to `<output>/summary.json` and `<output>/table.md`. The source-bound [recorded snapshot](#recorded-conformance-snapshot) below is the committed per-ROM table; future runs retain their own revision and output files.

## Regression classification

- `python:src/nand2mario/tools/tests/test_mooneye.py` (pins, archive verification, verdict decoding, protocol ROM layout) is level0.
- `registry:n2m_system_mooneye:test` runs `mooneye.py smoke`, not the suite. Smoke builds two protocol ROMs in Python that contain no Mooneye code: one loads the PASS registers, one loads the FAIL registers, and each stops at `LD B,B`. It runs both through the same harness and target and requires the PASS and FAIL verdicts back. That checks the image path, the breakpoint protocol and the result plumbing on the RTL, without a download. Its level is set from a box measurement.
- The full suite is tool-driven (`mooneye.py run`) and is outside the default levels.

## Recorded conformance snapshot

**52 PASS / 12 FAIL / 2 TIMEOUT**, all 66 selected DMG acceptance ROMs.
This is the full-suite result reported in [PR #481](https://github.com/amichai-bd/nand2anything/pull/481),
measured on `e5d9e54555015bccd1d125ea6311906ea8b9b6b3` with Verilator
(box profile, via `simslot`) and [independently reviewed](https://github.com/amichai-bd/nand2anything/pull/481#issuecomment-6099985178).
That change was merged as [`7fd17a1`](https://github.com/amichai-bd/nand2anything/commit/7fd17a18edebf73fd9fff7e346111df2c390120c).
This documentation transcribes that reviewed evidence; it does not claim a
fresh run of the documentation commit or later RTL.

The input is release `mts-20260714-0944-31510e1`, with the archive, licence and
individual ROM hashes in the [measured revision's pins](https://github.com/amichai-bd/nand2anything/blob/e5d9e54555015bccd1d125ea6311906ea8b9b6b3/src/nand2mario/cfg/mooneye.json).
The table enumerates that complete selection: #481 names all 12 FAIL and two
TIMEOUT ROMs and reports the other 52 as PASS, including the four improvements
`boot_div-dmgABCmgb`, `boot_hwio-dmgABCmgb`, `serial/boot_sclk_align-dmgABCmgb`
and `timer/div_write`. Per-ROM cycle counts are omitted because the source
report only publishes the individual count for `timer/div_write`.
ROM names below are relative to `acceptance/` and retain their `.gb` suffix.

Every non-PASS row links to its existing follow-up owner. CPU/interrupt timing
is tracked by [#477](https://github.com/amichai-bd/nand2anything/issues/477),
PPU mode/STAT timing by [#483](https://github.com/amichai-bd/nand2anything/issues/483),
and DMA sources by [#442](https://github.com/amichai-bd/nand2anything/issues/442)
with the unresolved timeout triage in #477. These links assign follow-up work;
they do not claim a proven root cause for either timeout. This is simulation
conformance evidence. SameBoy differential testing remains a later step under
[#419](https://github.com/amichai-bd/nand2anything/issues/419).

| ROM | Verdict | Follow-up issue |
| --- | --- | --- |
| `add_sp_e_timing.gb` | PASS | None |
| `bits/mem_oam.gb` | PASS | None |
| `bits/reg_f.gb` | PASS | None |
| `bits/unused_hwio-GS.gb` | PASS | None |
| `boot_div-dmgABCmgb.gb` | PASS | None |
| `boot_hwio-dmgABCmgb.gb` | PASS | None |
| `boot_regs-dmgABC.gb` | PASS | None |
| `call_cc_timing.gb` | PASS | None |
| `call_cc_timing2.gb` | PASS | None |
| `call_timing.gb` | PASS | None |
| `call_timing2.gb` | PASS | None |
| `di_timing-GS.gb` | FAIL | [#477](https://github.com/amichai-bd/nand2anything/issues/477) |
| `div_timing.gb` | PASS | None |
| `ei_sequence.gb` | PASS | None |
| `ei_timing.gb` | PASS | None |
| `halt_ime0_ei.gb` | PASS | None |
| `halt_ime0_nointr_timing.gb` | PASS | None |
| `halt_ime1_timing.gb` | PASS | None |
| `halt_ime1_timing2-GS.gb` | FAIL | [#477](https://github.com/amichai-bd/nand2anything/issues/477) |
| `if_ie_registers.gb` | PASS | None |
| `instr/daa.gb` | PASS | None |
| `interrupts/ie_push.gb` | FAIL | [#477](https://github.com/amichai-bd/nand2anything/issues/477) |
| `intr_timing.gb` | PASS | None |
| `jp_cc_timing.gb` | PASS | None |
| `jp_timing.gb` | PASS | None |
| `ld_hl_sp_e_timing.gb` | PASS | None |
| `oam_dma/basic.gb` | PASS | None |
| `oam_dma/reg_read.gb` | PASS | None |
| `oam_dma/sources-GS.gb` | TIMEOUT | [#442](https://github.com/amichai-bd/nand2anything/issues/442); [#477](https://github.com/amichai-bd/nand2anything/issues/477) |
| `oam_dma_restart.gb` | PASS | None |
| `oam_dma_start.gb` | PASS | None |
| `oam_dma_timing.gb` | PASS | None |
| `pop_timing.gb` | PASS | None |
| `ppu/hblank_ly_scx_timing-GS.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/intr_1_2_timing-GS.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/intr_2_0_timing.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/intr_2_mode0_timing.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/intr_2_mode0_timing_sprites.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/intr_2_mode3_timing.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/intr_2_oam_ok_timing.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/lcdon_timing-GS.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/lcdon_write_timing-GS.gb` | TIMEOUT | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/stat_irq_blocking.gb` | PASS | None |
| `ppu/stat_lyc_onoff.gb` | FAIL | [#483](https://github.com/amichai-bd/nand2anything/issues/483) |
| `ppu/vblank_stat_intr-GS.gb` | PASS | None |
| `push_timing.gb` | PASS | None |
| `rapid_di_ei.gb` | PASS | None |
| `ret_cc_timing.gb` | PASS | None |
| `ret_timing.gb` | PASS | None |
| `reti_intr_timing.gb` | PASS | None |
| `reti_timing.gb` | PASS | None |
| `rst_timing.gb` | PASS | None |
| `serial/boot_sclk_align-dmgABCmgb.gb` | PASS | None |
| `timer/div_write.gb` | PASS | None |
| `timer/rapid_toggle.gb` | PASS | None |
| `timer/tim00.gb` | PASS | None |
| `timer/tim00_div_trigger.gb` | PASS | None |
| `timer/tim01.gb` | PASS | None |
| `timer/tim01_div_trigger.gb` | PASS | None |
| `timer/tim10.gb` | PASS | None |
| `timer/tim10_div_trigger.gb` | PASS | None |
| `timer/tim11.gb` | PASS | None |
| `timer/tim11_div_trigger.gb` | PASS | None |
| `timer/tima_reload.gb` | PASS | None |
| `timer/tima_write_reloading.gb` | PASS | None |
| `timer/tma_write_reloading.gb` | PASS | None |
