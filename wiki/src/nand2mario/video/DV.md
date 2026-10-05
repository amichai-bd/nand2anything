# nand2mario video verification plan

## Oracle

The independent Python [PPU model](../../../../src/nand2mario/dv/video/ppu_model.py)
is written from [HAS.md](HAS.md) and never reads the RTL: `render_background`
maps VRAM plus LCDC/SCY/SCX/BGP to the 144x160 frame of shades; `PpuTiming`
walks the raster one dot at a time (mode schedule, fine-scroll latch at the
end of dot 80, pixel emission, VBlank entry); `stat_line` and `stat_edges`
give the STAT line level per dot and the `(LY, dot)` positions where it
rises in an enabled frame.

## Focused target `n2m_ppu`

The cocotb target elaborates
[`n2m_ppu_fixture`](../../../../src/nand2mario/dv/video/n2m_ppu_fixture.sv):
the real `n2m_timebase` (so dots are 5 or 6 system edges apart), a project
dual-port RAM as the VRAM store with its port A as the test's load port, and
the PPU with every port exposed. The test drives only fixture ports; it
fills the store with seeded garbage first because VRAM has no power-up value.
Seed 71 is the registry default; the random phases accept any seed and print
their choices.

Checks, in order:

1. Reset and register file with the LCD off: LCDC, LY and STAT read `$00`,
   `$00`, `$80`; SCY, SCX, LYC and BGP keep every bit; LCDC keeps bits 6:0;
   a STAT write of `$FF` reads `$F8`; a LY write is ignored; the unclaimed
   addresses `$FF46`, `$FF48-$FF4B`, `$FF00`, `$FF7F` are not selected and
   get no response; no pixel, pulse, mode or LY change over 2000 edges and
   both blocking levels are low.
2. Frame 1: seeded VRAM loaded through port A, random SCY/SCX, a random
   BGP whose color-0 entry is forced nonzero (so raw color 0 visibly passes
   through the palette while the background is enabled), random LYC, every
   STAT source enabled, random LCDC map/data selects with the background on. The LCD is enabled and every one of the 70,224 dots is
   walked: before its enable edge LY, dot, mode and both blocking levels
   equal the model; after the edge the pixel pulse, coordinates, shade (from
   the renderer), line/frame markers and the VBlank pulse equal the model.
   At about 47 probe dots (random plus the LYC line ends, the VBlank entry and
   the transfer start) LY or STAT is read through the port and compared.
   The frame has exactly 23,040 pixels, VBlank pulses once at (144, 0) and
   the recorded STAT pulses equal the model's edge list. STAT pulses are
   recorded cumulatively with their raster position and consumed phase by
   phase; the rise at the first dot of the following frame may be recorded
   before or after a frame walk returns, so it is attributed to the next
   phase when the model predicts it. A negative control
   flips one expected pixel and requires the frame comparison to fail.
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
   color 0 elsewhere, which separates the disabled-background path from the
   enabled color-0 path of frame 1. The STAT edge list starts from the line
   level the LCD-off period left.

The RTL assertions (`fetch_fits_in_dot`, `vram_answers_reads`,
`vram_reads_in_mode3`, `pixels_in_frame`, `dot_in_range`, `line_in_range`,
`lcd_off_holds_origin`, known controls) are active and fatal. Captured
frames are written as `frame1.png` and `frame3.png` under the target's test
directory in `workdir/`.

Bounds: 2,000,000 counted edges, the builder's 300-second wall timeout, a
400 ms simulated-time guard. The run is about 970,000 edges.

Run:

```sh
python3 tools/build/build.py test n2m_ppu
python3 tools/build/build.py test n2m_ppu --seed <n>
```

## System frame test

The [`n2m_system_background`](../system/DV.md#n2m_system-background-frame)
target runs an owned program that draws a scrolled background through the
CPU bus and compares one complete captured frame with `render_background`
over the oracle's VRAM; it is the integration consumer of this block, with
the memory map's [blocking checks](../memory/DV.md#memory-map-target).

## Limits

Window, objects, OAM DMA, the DMG STAT-write glitch, LY 153 early wrap, the
first-frame LCD-on quirks and mid-line register changes beyond the HAS
sampling rules are not covered; the VGA bridge and board are later tiers.
