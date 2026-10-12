# nand2mario conformance verification

Compatibility of the unmodified `n2m_system` with the
[Mooneye Test Suite](https://github.com/Gekkio/mooneye-test-suite) (MIT,
Joonas Javanainen) acceptance ROMs and six licensed games. Nothing
downloaded is committed; it stays under `workdir/`.

## Mooneye pins and harness

[`cfg/mooneye.json`](../../../../src/nand2mario/cfg/mooneye.json) pins the
archive and licence (URL, sha256), 66 selected `acceptance/` ROMs with
sha256, and exclusions with reasons; `mooneye.py fetch` verifies every hash.

| Item | Contract |
| --- | --- |
| Target | `n2m_system_mooneye` ([`test_mooneye.py`](../../../../src/nand2mario/dv/conformance/test_mooneye.py)): 32 KiB on-chip cartridge, ROM preloaded in reset. |
| Verdict | ROMs end with `LD B,B` and loop. The retirement record is sampled every 100,000 cycles: B,C,D,E,H,L = 3,5,8,13,21,34 is PASS, all `$42` FAIL (cycle count at 100k resolution). |
| TIMEOUT | No verdict within `max_cycles` 12,000,000 (0.48 s DMG time). Records the last 8 polled PCs, their distinct count and the PCs retired in one extra 20,000-cycle window (a tight loop is not proof of a hang); a bound change needs source and trace justification. |
| Long target | A pin may name `target`: `timer/div_write` (65,535 iterations, about 21.5 M cycles) and `ppu/hblank_ly_scx_timing-GS` (18 cases, about 19.8 M) run on `n2m_system_mooneye_long` with a 40,000,000 bound. |
| ERROR | Harness failure (run-time hash mismatch, no result). |
| Run | `mooneye.py run [--jobs N<=4] [--resume] [--only GLOB]`: one model per lane, optional `N2M_SIM_LAUNCHER` slot wrapper; per-ROM JSON in `<output>/results/`, logs in `<output>/logs/`, table in `<output>/summary.json` and `<output>/table.md`. Exits non-zero for any ERROR and any FAIL/TIMEOUT outside `known_failures`, and prints known failures that now pass. |

`n2m_system_ppu_trace` (`src/nand2mario/dv/conformance/test_ppu_trace.py`)
loads one ROM and writes a JSON line per retirement, STAT mode change and
STAT pulse (cycle, dot, LY) while LY is in `N2M_TRACE_LINES`; the
[CPU-visible PPU offsets](../video/HAS.md#cpu-visible-timing) were fitted
from it:
`N2M_SYSTEM_IMAGE=<rom> N2M_TRACE_OUT=workdir/<file>.jsonl N2M_TRACE_LINES=66,67 bin/build test n2m_system_ppu_trace`.

## Regression classification

| Entry | Level and role |
| --- | --- |
| `python:src/nand2mario/tools/tests/test_mooneye.py` | level0: pins, archive verification, verdict decoding, protocol ROM layout. |
| `registry:n2m_system_mooneye:test` | `mooneye.py smoke`: two generated protocol ROMs (no Mooneye code) load PASS and FAIL registers and stop at `LD B,B`; both verdicts must return. Level from a box measurement. |
| `registry:n2m_system_ppu_trace:test` | `mooneye.py trace-smoke`: one pass of line 0 on a protocol ROM must show STAT mode changes at dots 0, 80, 252 (SCX 0). Level from a box measurement. |
| `registry:n2m_system_mooneye_long:test` | Long-bound target used by `run`; tool-driven (#394). |
| Full suite | `mooneye.py run`; outside default levels. |

## Pinned passing set and known failures

`known_failures` in `mooneye.json` lists owned exceptions; every other
selected ROM must pass. Current result: 61 PASS, 3 FAIL, 2 TIMEOUT of 66.

| ROM | Result | Gap | Issue |
|---|---|---|---|
| `oam_dma/sources-GS` | TIMEOUT | Cartridge type `$1B` (MBC5); only ROM-only and MBC1 exist ([cartridge](../cartridge/HAS.md)), so its source banks are never mapped ([DMA](../dma/HAS.md#out-of-scope)). | #496 |
| `ppu/intr_2_mode0_timing_sprites` | FAIL | Mode-3 object fetch penalty ([video limits](../video/DV.md#limits)). | #483 |
| `ppu/lcdon_timing-GS` | FAIL | Shortened first line after LCD on. | #483 |
| `ppu/lcdon_write_timing-GS` | TIMEOUT | Access windows on the first line after LCD on. | #483 |
| `ppu/stat_lyc_onoff` | FAIL | LY=LYC on the delayed LY, line-153 quirk. | #483 |

## CPU/STAT timing contract

[`halt_ime1_timing2-GS`](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/halt_ime1_timing2-GS.s)
requires IME = 1 HALT dispatch to match NOP-wait timing;
[`intr_1_2_timing-GS`](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/ppu/intr_1_2_timing-GS.s)
then compares five-NOP D = `$14` and four-NOP E = `$15` (JR retiring at line
0 dots 4 and 0). A source pulse reaches IF on the next edge, so the uniform
dot-0 mode-2 source satisfies both without an extra wake cycle; this
constrains sampling order, not physical dot 0 versus 1-3
([video contract](../video/HAS.md#cpu-visible-timing),
[literal checks](../video/DV.md#focused-target-n2m_ppu_stat-literal-stat-boundaries),
[PR #535](https://github.com/amichai-bd/nand2anything/pull/535)).

## Licensed game qualification

Six unmodified licensed ROM-only programs with direct entry at `$0100`.
[`cfg/games.json`](../../../../src/nand2mario/cfg/games.json) owns versions,
URLs, authors, licences, SHA256, scenarios, `reference_frames` and
`reference_dmg_entry`; `fetch` verifies binary, licence, length, DMG
compatibility, header bytes and checksums, failing closed on change.

| Program | Author | Release | Terms | Scenario |
| --- | --- | --- | --- | --- |
| Max Pirate | Marcel Wehrstedt | v1.0 | MIT | Wait for intro/title; Start enters the first room; Right moves. |
| Square Fall | bjorn_nah (Bjorn) | v0.3 | MIT | Start enters the field; Right moves the cursor. |
| Unstoppable Knight | Rafagars (Rafael Garcia) | 2.2.2 | MIT | Start leaves title; Right changes lane. |
| Libbet and the Magic Floor | Damian Yerrick (pinobatch) | v0.08 | Zlib | Wait 600 frames to the title; Start enters play; background clean after the power-on VRAM clear (#453). |
| Airaki | furrtek | gbdev/database pin | GPL-3.0-or-later | Wait 720 frames for the intro before Start (#455). |
| GB Wordyl 0.85 (English) | bbbbbr | gbdev/database pin | GPL-3.0-only | Wait 480 frames for PRESS START; 300-frame play window covers the load screen (#454). |

Square Fall's later licence notice is pinned separately. Knight (CGB flag
`$80`) needs the reference forced to DMG. Preserve upstream credits (Max
Pirate: GibbonGL GB Oracles art, beatscribe audio; Knight: an edited
Twilight Drive track). Wyrmhole and Rex Run poll VBlank before enabling the
LCD and are not claimed.

**Run.** Verilator 5.052 first in PATH, Python and the cocotb pin from
`tools/build/requirements-dv.txt`:

```sh
python3 src/nand2mario/tools/game_qualification.py fetch square-fall \
  --output workdir/games/square-fall
python3 src/nand2mario/tools/game_qualification.py run square-fall \
  --image workdir/games/square-fall/game.gb --output workdir/qualification-square
```

`run all --output workdir/qualification-all` runs every game on one model
with separate evidence (a failure stays failed; later games run); output
paths must be fresh. Target `n2m_system_games` uses the ordinary system
closure: no ROM patch, seeded state, acceleration or pixel injection; RAM
starts as seed-42 garbage; the image loads through the direct port.

**Acceptance.** Each sample keeps cycles, retirements, frame count, button
mask, recent retirements, shade histogram, SHA256, raw shades and a PNG of
a completed frame. A scenario needs three distinct nonblank samples, CPU
progress, no fault, lock or unexpected STOP, and JOYP reads showing the held
buttons.

**Title oracle.** PyBoy 2.7.0 in DMG mode (palette white/170/85/black,
frames 351-440, no input) gives pinned full-frame shade hashes, never
learned from the RTL; the RTL title sample must be in the set. PyBoy's boot
enters with `A = $11` even with `cgb=False`, so `reference_dmg_entry`
presents `A = $01` for CGB-aware carts (Wordyl); Libbet, Airaki and Wordyl
pin their own `reference_frames`. Reproduce with `pyboy==2.7.0` and Pillow:

```sh
timeout 30 python3 src/nand2mario/tools/game_qualification.py reference square-fall \
  --image workdir/games/square-fall/game.gb --output workdir/reference-square
```

Later samples show execution and input under one scenario, not full game
rules, audio, cycle accuracy or physical qualification.

**Hardware handoff (#356).** The verified `game.gb` files are the board
input set; #356 owns device, wiring, voltage, access, SOF identity, timing,
programming and capture. Per game: check the digest, UART load/readback,
then neutral through title, Start, neutral, Right; use visible checkpoints
(a frame is `70224 / 4194304` s; host timing is not dot-exact) and record
UTC spans. Max Pirate's intro is 240 frames plus 1,000 ms.

```sh
python3 src/nand2mario/tools/n2m_board.py load workdir/games/square-fall/game.gb
python3 src/nand2mario/tools/n2m_board.py joypad start --hold 0.1
python3 src/nand2mario/tools/n2m_board.py joypad right --hold 0.2
python3 src/nand2mario/tools/n2m_board.py snapshot --out workdir/board-square/title
```

(without the action-enabling `--yes`; [board runbook](../../../tools/n2m-board/SPEC.md)).
Capture title, initial and moved play into fresh stems, label raw 160x144
and reconstructed 640x480 images, and keep receipts, frame IDs, hashes and
comparisons. This plan is not board evidence.
