# nand2mario video verification

## Oracle

The [PPU model](../../../../src/nand2mario/dv/video/ppu_model.py) never
reads the RTL. `render_frame` maps VRAM, OAM and registers to the shade
frame (`window_lines`, ten-entry `line_objects`, `object_pixel`) and counts
coverage (window, object, covered pixels, ties, lower-X wins, overflow
lines, flips, OBP1); `render_background` omits window and objects;
`PpuTiming` walks dots; `stat_line`/`stat_edges` give STAT level and rises.

## Fixture

[`n2m_ppu_fixture`](../../../../src/nand2mario/dv/video/n2m_ppu_fixture.sv):
real `n2m_timebase` (dots 5 or 6 edges apart), dual-port RAMs as VRAM and
OAM (port A loads), the PPU fully exposed; stores start as seeded garbage.
The shared bench [`test_ppu.py`](../../../../src/nand2mario/dv/video/test_ppu.py)
checks LY, dot, mode and blocking before each enable edge and pixel,
markers and VBlank after it. RTL assertions (`fetch_fits_in_dot`, `one_launch_per_dot`, `vram_answers_reads`,
`scan_fits_in_two_dots`, `fetch_before_tiles`, `oam_answers_reads`,
`object_vram_answers_reads`, `count_in_range`, `entry_in_range`,
`object_candidate_opaque`, `vram_reads_in_mode3`,
`oam_reads_while_blocked`, `one_vram_reader`, `pixels_in_frame`,
`dot_in_range`, `line_in_range`, `lcd_off_holds_origin`,
`window_first_pixel_in_line`, `drawn_only_when_active`, known controls) are
fatal in every target.

| Target | Seed | Bounds (edges, wall, sim) | Typical |
| --- | --- | --- | --- |
| `n2m_ppu` | 71 | 2,000,000, 300 s, 400 ms | 970,000; `frame1.png`, `frame3.png` |
| `n2m_ppu_stat` | 71 | 1,000,000, 50 ms | 889,900 |
| `n2m_ppu_objects` | 73 | 3,000,000, 300 s, 500 ms | 1.7 M; `frame_a.png`-`frame_d.png` |
| `n2m_ppu_window` | 83 | 300,000, 120 s, 20 ms | 90,000 |

```sh
python3 tools/build/build.py test n2m_ppu
python3 tools/build/build.py test n2m_ppu_stat
python3 tools/build/build.py test n2m_ppu_objects [--seed <n>]
python3 tools/build/build.py test n2m_ppu_window
```

## Focused target `n2m_ppu` (background)

Objects and window disabled (OAM garbage), frames are `render_background`.

| Step | Requirement | Check |
| --- | --- | --- |
| 1 | PPU-R7, registers | LCD off: LCDC, LY, STAT read `$00`, `$00`, `$80`; SCY, SCX, LYC, BGP, OBP0, OBP1, WY, WX keep every bit, LCDC `[6:0]`; STAT `$FF` reads `$F8`; LY write ignored; `$FF46`, `$FF4C`, `$FF4F`, `$FF00`, `$FF7F` unclaimed; 2000 quiet edges, blocking low. |
| 2 | PPU-R1-R3, R8 | Seeded VRAM, random SCY/SCX/LYC/selects, BGP colour 0 nonzero, all STAT sources: 70,224 dots walked; ~47 LY/STAT probes (random, LYC line ends, VBlank entry, transfer start); 23,040 pixels; one VBlank at (144, 0); STAT pulses equal the model. One flipped pixel must fail. |
| 3 | PPU-R7 | LCD off at a random visible dot: pulses so far match, no VBlank; (0, 0) mode 0 next edge; blocking falls; 3000 quiet edges; LY 0; retained coincidence; LYC write while off changes nothing. |
| 4 | PPU-R6 | LCDC.0 clear with BGP colour 0 nonzero: a full frame all shade 0. |

## Focused target `n2m_ppu_stat` (literal STAT boundaries)

[`test_ppu_stat.py`](../../../../src/nand2mario/dv/video/test_ppu_stat.py)
uses no model, mode schedule or RTL constant for expectations; seed 71 only
fills RAM. Every IRQ-high edge is counted, so widened or duplicate pulses
fail.

- Mode 2 alone rises at LCD-enable `(0,0)`, every visible `(line,0)`, `(144,0)` and the next `(0,0)`.
- Mode 1 plus mode 2 stays high across VBlank and wrap (no wrap edge); line 1 rearms after line 0's low interval.
- LYC 0 plus mode 2 blocks line 1's edge and rearms at line 2.
- For every `SCX[2:0]` on lines 0 and 1, with a held register read on the port edge: mode 2 at dot 79, mode 3 at 80 with VRAM blocked; mode 3 and both blocks at `251 + fine`, released at `252 + fine`; mode-0 edges exactly `(0, 255 + fine)`, `(1, 255 + fine)`; LY 1 at dot 451 of line 1, 2 from dot 452 through dot 4 of line 2.
- LY 144 from dot 452 of line 143; 0 from dot 452 of line 153.
- Enabling mode 2 inside its interval gives one edge; LCD off returns to origin, clears blocking, stops mode pulses.

Mutations restoring the line-0 dot-4 gate, a dot-84 mode-3 start or a
dot-0..3 LY lag each fail.

## Focused target `n2m_ppu_objects` (window and objects)

[`test_ppu_objects.py`](../../../../src/nand2mario/dv/video/test_ppu_objects.py)
walks four frames, each asserting coverage. `random_oam` puts twelve entries
on one line, two at X 0 or beyond 167, two X-tied pairs, the rest random.

| Frame | Setup | Asserted |
| --- | --- | --- |
| A | 8x8 over background and window; random selects; palettes 1-3 nonzero, not all equal; WX 8-165, WY 0-71; all STAT sources, random LYC, 20 probes | Overflow line, 200 object and 160 window pixels, one covered, one tie, one lower-X win, X and Y flip, OBP1; window starts at WY with line 0. Changed window and object pixels must fail. |
| B | 8x16, LCDC.0 clear, window on (WX 8-165) | Overflow line, 200 object pixels, none covered; every non-object pixel white. |
| C | Background on, LCDC.1 and .5 clear | No object or window pixel; equals `render_background`. |
| D | WX 7, WY 0 | All 23,040 window pixels; 100 object pixels; one tie. |

## Focused target `n2m_ppu_window` (window geometry and line counter)

[`test_ppu_window.py`](../../../../src/nand2mario/dv/video/test_ppu_window.py)
walks the first three lines per phase (LCD cycled between), OAM at Y 0.
Static phases (seeded VRAM, random scroll and selects) assert exact window
pixel counts differing from the background beneath:

| Phase | Expected |
| --- | --- |
| WX 0, random WX 1-6 | All 480 pixels window, `7 - WX` columns clipped. |
| WX 7 | All 480 window. |
| WX 166 | Exactly 3, one per line at 159. |
| WX 167, 255 | None. |
| WY 1, WX 8-159 | None on line 0; window lines 0 and 1 on lines 1, 2 from `WX - 7`. |

Stateful phase (WX 7, WY 0, directed tiles): LCDC written at dot 300 of
lines 0-3 (LCDC.0 off, on; LCDC.5 off, on) gives window row 0, white, row 1,
background, rows 2 and 3; substituting row 2 on line 2 must fail.

## System frame tests

[`n2m_system_background`](../system/DV.md#n2m_system-background-frame),
[`n2m_system_objects`](../system/DV.md#n2m_system-objects-frame) and
[`n2m_system_vga`](../system/DV.md#n2m_system-vga-frame) are the integration
consumers.

## Limits

Not covered: STAT-write glitch, LY 153 early wrap, LCD-on first-frame
quirks, mid-line changes beyond the sampling rules, mode 3 stretch, WX 0/166
hardware glitches, DMA overlapping the scan. Failing Mooneye `ppu/` ROMs:
`intr_2_mode0_timing_sprites` (object penalty), `lcdon_timing-GS`,
`lcdon_write_timing-GS` (first line after LCD on), `stat_lyc_onoff` (LY=LYC
on the delayed LY, line-153 quirk); every other `ppu/` ROM passes
([conformance](../conformance/DV.md#pinned-passing-set-and-known-failures)).
