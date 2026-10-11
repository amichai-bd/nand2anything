# nand2mario video verification plan

## Oracle

The independent Python [PPU model](../../../../src/nand2mario/dv/video/ppu_model.py)
is written from [HAS.md](HAS.md) and never reads the RTL: `render_frame`
maps VRAM, OAM and the LCD registers to the 144x160 frame of shades
(background, window lines from `window_lines`, line objects from
`line_objects` with the ten-entry limit, the candidate from `object_pixel`
with smallest-X-then-lowest-index ordering, the priority attribute and the
palettes) and fills a coverage dictionary (window pixels, object pixels,
priority-covered pixels, ties, lower-X wins, overflow lines, flips, OBP1);
`render_background` is the same frame with the window and objects
disabled. `PpuTiming` walks the raster one dot at a time (mode schedule,
fine-scroll latch at the end of dot 80, pixel emission, VBlank entry);
`stat_line` and `stat_edges` give the STAT line level per dot and the
`(LY, dot)` positions where it rises in an enabled frame.

## Fixture

Both focused targets elaborate
[`n2m_ppu_fixture`](../../../../src/nand2mario/dv/video/n2m_ppu_fixture.sv):
the real `n2m_timebase` (so dots are 5 or 6 system edges apart), two project
dual-port RAMs as the VRAM and OAM stores with their port A as the test's
load ports, and the PPU with every port exposed. The tests drive only
fixture ports; they fill both stores with seeded garbage first because
neither has a power-up value. The shared bench
([`test_ppu.py`](../../../../src/nand2mario/dv/video/test_ppu.py)) walks
dots: before each enable edge LY, dot, mode and both blocking levels must
equal the model; after the edge the pixel pulse, coordinates, shade, markers
and the VBlank pulse must equal the model and the expected frame.

## Focused target `n2m_ppu` (background)

Seed 71 is the registry default; the random phases accept any seed and
print their choices. Objects and the window stay disabled (LCDC.1 and
LCDC.5 clear) although OAM holds garbage, so the frames are
`render_background`. Checks, in order:

1. Reset and register file with the LCD off: LCDC, LY and STAT read `$00`,
   `$00`, `$80`; SCY, SCX, LYC, BGP, OBP0, OBP1, WY and WX keep every bit;
   LCDC keeps bits 6:0; a STAT write of `$FF` reads `$F8`; a LY write is
   ignored; the unclaimed addresses `$FF46`, `$FF4C`, `$FF4F`, `$FF00`,
   `$FF7F` are not selected and get no response; no pixel, pulse, mode or
   LY change over 2000 edges and both blocking levels are low.
2. Frame 1: seeded VRAM loaded through port A, random SCY/SCX, a random
   BGP whose color-0 entry is forced nonzero (so raw color 0 visibly passes
   through the palette while the background is enabled), random LYC, every
   STAT source enabled, random LCDC map/data selects with the background on.
   The LCD is enabled and every one of the 70,224 dots is walked. At about
   47 probe dots (random plus the LYC line ends, the VBlank entry and the
   transfer start) LY or STAT is read through the port and compared. The
   frame has exactly 23,040 pixels, VBlank pulses once at (144, 0) and the
   recorded STAT pulses equal the model's edge list. STAT pulses are
   recorded cumulatively with their raster position and consumed phase by
   phase; the rise at the first dot of the following frame may be recorded
   before or after a frame walk returns, so it is attributed to the next
   phase when the model predicts it. A negative control flips one expected
   pixel and requires the frame comparison to fail.
3. Frame 2 runs to a random dot of a random visible line and the LCD is
   switched off there: the STAT pulses so far equal the model (including an
   edge created by the retained coincidence), no VBlank occurred, the raster
   returns to (0, 0) in mode 0 one edge later, both blocking levels fall, no
   pixel/VBlank/LY/mode activity appears for 3000 edges, LY reads 0, STAT
   reads the retained coincidence, and a LYC write while off changes neither
   the flag nor the pulse count.
4. Frame 3: new VRAM and registers while off (a random subset of STAT
   enables, the STAT write itself checked for the edge the retained flag
   predicts, a BGP whose color-0 entry is again forced nonzero and LCDC.0
   clear); the LCD is enabled and a complete frame is walked and compared as
   in frame 1: every pixel must be shade 0 (white) although BGP would map
   color 0 elsewhere. The STAT edge list starts from the line level the
   LCD-off period left.

Bounds: 2,000,000 counted edges, the builder's 300-second wall timeout, a
400 ms simulated-time guard. The run is about 970,000 edges. Captured
frames are written as `frame1.png` and `frame3.png` under the target's
test directory in `workdir/`.

## Focused target `n2m_ppu_stat` (literal STAT boundaries)

[`test_ppu_stat.py`](../../../../src/nand2mario/dv/video/test_ppu_stat.py)
uses the same public fixture and register driver, but no `stat_line`,
`stat_edges`, mode schedule model or RTL timing constants for its expectations.
Seed 71 initializes the unspecified RAM contents; register stimulus and edge
lists are deterministic. Every IRQ-high system edge is counted, so duplicate
or widened pulses fail the exact lists.

- Isolated mode2 starts at modeled LCD-enable origin `(0,0)`, every visible
  `(line,0)`, VBlank entry `(144,0)`, and the next frame's `(0,0)`.
- Mode1 plus mode2 keeps the shared line high across VBlank and frame wrap,
  suppressing a wrap edge; line1 rearms after line0's low interval.
- LYC0 plus mode2 blocks the adjacent line1 edge and rearms at line2.
- For every `SCX[2:0]` residue on lines 0 and 1, sampled with a held
  register read on the same edge as the public ports: STAT and `mode_o` read
  mode 2 at dot 79 and mode 3 at dot 80 with VRAM blocked; mode 3 and both
  blocks hold at `251 + fine` and release at `252 + fine`; the mode-0 source
  edges are exactly `(0, 255 + fine)` and `(1, 255 + fine)`; LY reads 1 at
  dot 451 of line 1 and 2 from dot 452 through dot 4 of line 2.
- LY reads 144 from dot 452 of line 143 and 0 from dot 452 of line 153.
- Enabling mode2 inside its active interval gives one edge; LCD off returns
  the raster to origin, clears blocking and suppresses further mode pulses.

The bound is 1,000,000 system edges and a 50ms simulated-time guard, covering
two complete frame walks plus short phases (889,900 edges at seed 71). The
original randomized background target and its 2M-edge bound are unchanged.
Source mutations restoring only the line0 dot4 gate, only the dot-84 mode-3
start, or only the old dot-0..3 LY lag must each fail a literal assertion.
The independent composed oracle remains the pinned `intr_1_2_timing-GS` ROM's
D=`$14`/E=`$15`; it constrains sampling order rather than uniquely proving a
physical dot0 source position.

## Focused target `n2m_ppu_objects` (window and objects)

[`test_ppu_objects.py`](../../../../src/nand2mario/dv/video/test_ppu_objects.py),
seed 73 by default, walks four complete frames with the same per-dot
checks; each frame asserts the renderer's coverage counts for the rules it
exercises, so a seed that happened to draw nothing would fail. OAM is
built by `random_oam`: twelve entries share the Y of one line (more than
ten on a line), two sit at X 0 or beyond 167 (slots without pixels), two
pairs share an X on a common line (ties), the rest are random with random
attributes.

1. Frame A: 8x8 objects over background and window, LCDC.1/0/5 set with
   random map/data selects, random palettes whose entries 1-3 are nonzero
   and not all equal, WX 8-165, WY 0-71, every STAT source enabled with a
   random LYC and 20 random LY/STAT probes. Coverage: at least one overflow
   line, 200 object pixels, 160 window pixels, one priority-covered pixel,
   one tie, one lower-X win, one X flip, one Y flip, one OBP1 pixel; the
   window starts exactly at line WY with window line 0. Negative controls:
   a changed window pixel and a changed object pixel are both rejected.
2. Frame B (LCD off in between, new VRAM/OAM): 8x16 objects, LCDC.0 clear
   with the window enabled at a random WX 8-165. Coverage: an overflow
   line, 200 object pixels, no priority-covered pixel; every pixel without
   a candidate object is white (shade 0) although BGP and the window would
   draw. The window's geometry is deliberately not observable here (both
   tile layers are white); the window target below owns it.
3. Frame C: the same stores with the background enabled and LCDC.1 and
   LCDC.5 clear: zero object and window pixels, and the frame equals
   `render_background`.
4. Frame D: objects and window enabled with WX 7 and WY 0: all 23,040
   pixels are window pixels, at least 100 object pixels and one tie.

Bounds: 3,000,000 counted edges, the builder's 300-second wall timeout, a
500 ms guard. The run is about 1.7 million edges. Frames are written as
`frame_a.png` to `frame_d.png` under the target's test directory.

## Focused target `n2m_ppu_window` (window geometry and line counter)

[`test_ppu_window.py`](../../../../src/nand2mario/dv/video/test_ppu_window.py),
seed 83 by default, keeps every phase short (the first three lines of a
frame, with the LCD switched off and on between phases) and requires
visible window pixels wherever the phase claims them. OAM holds entries at
Y 0, so objects never draw. Static phases, each walked dot by dot against
`render_frame` with seeded VRAM, random SCX/SCY and random LCDC map/data
selects, and each asserting the exact number of window pixels in its three
lines (and that those pixels differ from the background they cover):

- WX 0 and a random WX 1-6: all 480 pixels are window pixels, the window's
  leftmost `7 - WX` columns cut off;
- WX 7: all 480 pixels are window pixels;
- WX 166: exactly 3 window pixels, one per line at pixel 159;
- WX 167 and WX 255: no window pixel, the lines are background;
- WY 1 with a random WX 8-159: no window on line 0, window lines 0 and 1
  on lines 1 and 2 from pixel `WX - 7`.

The stateful phase uses a directed VRAM (window map of one tile whose row
`r` is color `r mod 3 + 1`, background map of a tile with alternating
columns of colors 3 and 0), WX 7, WY 0, identity BGP, and collects the
first six lines while writing LCDC at dot 300 (HBlank) of lines 0-3: LCDC.0
off after line 0, on after line 1, LCDC.5 off after line 2, on after line
3. Every pixel of the six lines must equal the hand-built expectation:
window row 0, a white line, window row 1 (the hidden line consumed no
row), a background line (LCDC.5 clear at the decision point), window rows
2 and 3. A negative control substitutes window row 2 for line 2 (the stale
accounting) and must be rejected.

Bounds: 300,000 counted edges, the builder's 120-second wall timeout, a
20 ms guard. The run is about 90,000 edges.

## Assertions

The RTL assertions (`fetch_fits_in_dot`, `one_launch_per_dot`,
`vram_answers_reads`, `scan_fits_in_two_dots`, `fetch_before_tiles`,
`oam_answers_reads`, `object_vram_answers_reads`, `count_in_range`,
`entry_in_range`, `object_candidate_opaque`, `vram_reads_in_mode3`,
`oam_reads_while_blocked`, `one_vram_reader`, `pixels_in_frame`,
`dot_in_range`, `line_in_range`, `lcd_off_holds_origin`,
`window_first_pixel_in_line`, `drawn_only_when_active`, known controls)
are active and fatal in all three targets.

Run:

```sh
python3 tools/build/build.py test n2m_ppu
python3 tools/build/build.py test n2m_ppu_objects
python3 tools/build/build.py test n2m_ppu_window
python3 tools/build/build.py test n2m_ppu_objects --seed <n>
```

## System frame tests

The [`n2m_system_background`](../system/DV.md#n2m_system-background-frame)
target runs an owned program that draws a scrolled background through the
CPU bus and compares one complete captured frame with `render_background`;
[`n2m_system_objects`](../system/DV.md#n2m_system-objects-frame) draws
background, window and sprites whose OAM arrives by DMA and compares the
frame with `render_frame`. They are the integration consumers of this
block, with the memory map's [blocking checks](../memory/DV.md#memory-map-target).
The [`n2m_system_vga`](../system/DV.md#n2m_system-vga-frame) target carries
the background frame through the [display tier](../display/DV.md) to the
VGA pins.

## Limits

The DMG STAT-write glitch, LY 153 early wrap, the first-frame LCD-on
quirks, mid-line register changes beyond the HAS sampling rules, the mode 3
stretch by window and objects, the DMG WX 0 and WX 166 hardware glitches
(the clipped and single-pixel windows are the contract) and OAM DMA
overlapping the scan are not covered; the [display tier](../display/DV.md)
owns the VGA bridge checks and the board is a later tier.

Mooneye `ppu/` ROMs that still fail are the known gaps of this block:
`intr_2_mode0_timing_sprites` (object fetch penalty in mode 3),
`lcdon_timing-GS` and `lcdon_write_timing-GS` (first line after LCD on) and
`stat_lyc_onoff` (LY=LYC on the delayed LY, line-153 quirk). They are pinned as
`known_failures` and every other `ppu/` ROM is pinned as passing; see the
[conformance DV](../conformance/DV.md#pinned-passing-set-and-known-failures).
