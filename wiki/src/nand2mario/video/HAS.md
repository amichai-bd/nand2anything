# nand2mario video architecture

`n2m_ppu` is the DMG PPU: LCD timing at the 4,194,304 Hz dot rate, LCD
registers, background, window and object layers, VBlank and STAT sources,
CPU blocking levels and a 160x144 two-bit pixel stream. It advances one dot per
[`dot_enable_i`](../core/HAS.md#initial-timebase-interface) in the 25 MHz
domain. Independent rewrite from Pan Docs.

## Requirements

| ID | Requirement |
| --- | --- |
| PPU-R1 | A line is 456 dots, a frame 154 lines (70,224 dots). Lines 0-143: OAM scan dots 0-79, transfer from 80 to `252 + SCX[2:0]` (exclusive), mode 0 to 455. Lines 144-153: mode 1. Mode 3 has this fixed length; window and objects do not stretch it. |
| PPU-R2 | Each visible line emits exactly 160 pixels in x order; a frame 144 lines in y order. |
| PPU-R3 | **Background**: `((SCX + x) mod 256, (SCY + y) mod 256)` in the 32x32 map selected by LCDC.3 through tile data selected by LCDC.4. |
| PPU-R4 | **Window**: pixels `x >= WX - 7` show `(x + 7 - WX, window line)` from the LCDC.6 map on lines with LCDC.5, the frame's WY latch and `WX <= 166`. The latch sets at a visible line's mode-2 start when LCDC.5 and `LY == WY`, and clears at frame wrap and LCD off. The window line starts at 0 and advances only after a line that drew a window pixel (lines hidden by LCDC.0 or LCDC.5 consume no row). WX below 7 clips `7 - WX` columns; WX 166 draws only pixel 159. |
| PPU-R5 | **Objects**: 40 OAM entries (Y, X, tile, attributes) cover lines `Y - 16 .. Y - 16 + height - 1` (height 8, or 16 with LCDC.2) and pixels `X - 8 .. X - 1`. The first ten in OAM order covering the line count regardless of X. The candidate has nonzero colour and smallest X, ties to lowest index. Attribute bit 5 flips X, bit 6 Y (over 16 rows for 8x16, tile bit 0 selecting the half), bit 4 selects OBP1; `$8000` addressing. |
| PPU-R6 | **Composition**: the candidate is drawn through its palette when LCDC.1 and (attribute bit 7 clear or tile colour 0); else the tile colour through BGP. LCDC.0 clear makes both tile layers colour 0 and shade 0 regardless of BGP; a priority object is then never covered. |
| PPU-R7 | **LCD off** (LCDC.7 clear): LY 0, dot 0, mode 0; no pixel, VBlank or mode interrupt, no blocking; LY=LYC flag retained; WY latch and window line cleared. Setting LCDC.7 starts at line 0, dot 0. |
| PPU-R8 | **Interrupts**: VBlank is a one-cycle pulse at the edge where LY becomes 144. STAT is the rising edge of the OR of enabled sources mode 0, mode 1, mode 2 (also asserted in the VBlank-entry cycle) and LY=LYC. Both are set requests for IF bits 0 and 1 ([interrupts](../interrupts/HAS.md#flags)). |
| PPU-R9 | **Blocking**: CPU VRAM blocked in mode 3, OAM in modes 2-3; the [memory map](../memory/HAS.md#ppu-access-and-blocking) answers `$FF` and drops writes. |
| PPU-R10 | The PPU reads VRAM and OAM only while the CPU is blocked, through one port each into the memory stores (no copies): OAM in mode 2, VRAM in mode 3 (object rows, then tiles). |
| PPU-R11 | Reset leaves the DMG post-boot registers (LCDC `$91`, BGP `$FC`, others `$00`) and clears raster, window and object state (LY 0). |

## Interface

[`n2m_ppu`](../../../../src/nand2mario/rtl/video/n2m_ppu.sv):

| Port | Dir | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | in | 25 MHz, active-high synchronous. |
| `dot_enable_i` | in | One-cycle dot enable, at least five cycles apart. |
| `io_request_i`, `io_response_o`, `io_selected_o` | peripheral | [Peripheral port](../memory/HAS.md#peripheral-port): combinational decode and response, never faults, write on the sampling edge. |
| `vram_read_o`, `vram_address_o[12:0]`, `vram_valid_i`, `vram_data_i[7:0]` | VRAM | Read sampled on an edge, data next cycle (store port B). |
| `oam_read_o`, `oam_address_o[7:0]`, `oam_valid_i`, `oam_data_i[7:0]` | OAM | Same. |
| `vram_blocked_o`, `oam_blocked_o` | out | Mode 3 (dots 80 to `252 + SCX[2:0]`); modes 2-3 (from dot 0); LCD on only. |
| `vblank_irq_o`, `stat_irq_o` | out | One-cycle pulses. |
| `pixel_valid_o`, `pixel_shade_o[1:0]`, `pixel_x_o[7:0]`, `pixel_y_o[7:0]` | out | One pulse per pixel; shade 0 lightest. |
| `line_start_o`, `frame_start_o` | out | `pixel_valid_o && x == 0`; and `y == 0`. |
| `lcd_enable_o` | out | LCDC.7 for the [display](../display/HAS.md#required-behavior). |
| `dot_o[8:0]`, `ly_o[7:0]`, `mode_o[1:0]` | out | Raster observation. |

## Registers

Other `$FF00-$FF7F` addresses belong to other blocks or the default
responder; `$FF46` is the [DMA register](../dma/HAS.md#register).

| Address | Register | Read | Write |
| --- | --- | --- | --- |
| `$FF40` | LCDC | stored | All bits: 7 LCD on; 6 window map (`$9800`/`$9C00`); 5 window on; 4 tile data (1 `$8000` unsigned, 0 `$8800` signed); 3 background map; 2 object 8x16; 1 objects on; 0 background and window on. |
| `$FF41` | STAT | `[7]` 1; `[6:3]` enables (LYC, mode 2, 1, 0); `[2]` LY=LYC; `[1:0]` mode | `[6:3]` stored |
| `$FF42`, `$FF43` | SCY, SCX | stored | stored |
| `$FF44` | LY | Line 0-153 (0 LCD off); next line from dot 452 (153 wraps to 0) | ignored |
| `$FF45` | LYC | stored | stored |
| `$FF47` | BGP | stored | `[1:0]` shade of colour 0 ... `[7:6]` colour 3 |
| `$FF48`, `$FF49` | OBP0, OBP1 | stored | BGP layout; entry 0 unused (transparent) |
| `$FF4A`, `$FF4B` | WY, WX | stored | Window top line; left pixel plus 7 |

## CPU-visible timing

Fitted to Mooneye `ppu/` ROMs via the [PPU trace](../conformance/DV.md#mooneye-pins-and-harness)
(#483), within Pan Docs bounds, as seen after dispatch and wake latency
(blocking and STAT mode follow PPU-R1):

- The mode-0 STAT source rises at dot `255 + SCX[2:0]`, three dots after STAT reads mode 0: one extra machine cycle for `SCX[2:0]` 1-4, two for 5-7 (`hblank_ly_scx_timing`).
- LY reads the next line from dot 452; LY=LYC, VBlank and rendering change at dot 0.
- The mode-2 source starts at dot 0 of every visible line, independent of the LY read point. With IME = 1 HALT wake dispatching on the boundary, `intr_2_*` and `hblank_ly_scx_timing` fix the mode-3, transfer-end, mode-0 and LY offsets relative to that wake. With NOP-equivalent dispatch, `intr_1_2_timing-GS` five-/four-NOP cases need D = `$14`/E = `$15`; that constrains a sampling interval, not a physical dot 0 rather than dots 1-3. VBlank entry is line 144, dot 0.

Open in #483: object penalties (`intr_2_mode0_timing_sprites`), LCD-on
first-line timing (`lcdon_timing`, `lcdon_write_timing`), `stat_lyc_onoff`.

## Sampling and simplifications

| Item | Rule |
| --- | --- |
| Mode 3 length | Fixed `172 + SCX[2:0]`, sampled at the end of dot 80; the DMG's window (about 6 dots) and object (up to 11 each) stretch is not modelled. |
| Sampling | SCY, `SCX[7:3]`, window line and map/data selects at each tile fetch (end of dot `91 + 8k`, or `91 + SCX[2:0] + p` for a window tile at `p`); palettes, LCDC.0 and LCDC.1 at each emission. |
| Window decisions | LCDC.5 and WX at the end of dot 80; LCDC.5 and WY at the end of dot 0 for the latch; mid-line changes affect the next line. |
| OAM scan | Entry `n` at dots `2n`, `2n + 1`, all four bytes, LCDC.2 then; a DMA write during the scan is seen by later entries only. Ten objects fixed at the end of mode 2; rows fetched at the start of mode 3. X 0 or above 167 occupies a slot but draws nothing. |
| LY=LYC | Follows the counters while on, retained while off; LYC and STAT writes while off do not change it. The STAT line is sampled every cycle, so enabling an active source interrupts. |
| Not modelled | STAT-write glitch, LY 153 early wrap, first-line mode 0 and blank first frame after LCD on, OAM corruption, WX 0/166 glitches, scan garbage during DMA. |

## Architecture

Modules: `n2m_ppu_pkg` (constants, types, `palette_shade`, `map_offset`,
`tile_offset`, `object_offset`, `object_row`, `row_color`),
`n2m_ppu_registers`, `n2m_ppu_timing`, `n2m_ppu_window`, `n2m_ppu_objects`,
`n2m_ppu_background` (tile fetch for both layers), `n2m_ppu_mix` and the top
`n2m_ppu`.

**Dot convention.** `dot_q` (0-455) and `ly_q` (0-153) name the current
dot; a `dot_enable_i` edge ends it and per-dot events use pre-edge counters.
Mode is combinational (a read in dot `D` sees dot `D`); pulses appear the
cycle after the edge. LCD off loads zero each edge.

**Timing.** `transfer_end = 252 + fine_q` (`fine_q` latched at the edge
ending dot 80); mode is VBlank for `ly >= 144`, scan below dot 80, transfer
below `transfer_end`, else HBlank (also with LCD off). The mode-0 source
starts at `transfer_end + 3`; `ly_read_o` switches at dot 452.
`vblank_entry_q` is set by the edge ending dot 455 of line 143.
`stat_irq_o = stat_line && !stat_line_q`; `vram_blocked_o = lcd && mode == 3`,
`oam_blocked_o = lcd && mode inside {2, 3}`. Ten `N2A_DFF_RST_EN` registers
hold LCDC, STAT[6:3], SCY, SCX, LYC, BGP, OBP0, OBP1, WY, WX.

**Window.** `wy_hit_q` is the WY latch. At the edge ending dot 80:
`active_q = LCDC.5 && wy_hit_q && wx <= 166`, `first_pixel_q = max(0, wx - 7)`.
`drawn_q` collects `window_drawn_o` (window pixel with LCDC.0 set);
`line_q` increments after a line with `drawn_q`.

**Object scan.** Launched at the edge ending dot `2n` (`n` = 0..39); from
launch edge `E`: `E` read `4n` (Y); `E+1` capture Y, read `4n+1`; `E+2`
capture X, read `4n+2`; `E+3` capture tile, read `4n+3`; `E+4` keep when
`(LY + 16 - Y)[7:0] < height` and `count_q < 10`, writing
`{X, object_row(tall, flip_y, distance[3:0]), tall, tile, attributes, 0, 0}`.
`count_q` clears at dot 455 and LCD off; launches are at least ten edges
apart (`scan_fits_in_two_dots`).

**Object row fetch.** From the edge ending dot 80, step `s` (`< 2 * count_q`)
reads plane `s[0]` of object `s[4:1]` and captures step `s - 1`: at most 21
cycles, before the first tile fetch at dot 91 (`fetch_before_tiles`).

**Candidate.** For pixel x each kept object computes `dx = (x + 8 - X)[7:0]`;
it competes when `dx < 8` and `row_color(low, high, dx[2:0], flip_x) != 0`.
A ten-stage chain replaces only on strictly smaller X.

**Tile fetch.** One five-state machine; launch at the edge ending dot `D`
of a visible line for a background tile when `D = 91 + 8k`, `8k <= 159 + fine`
and the tile is needed (no window, or `first_pixel > 0` and
`8k < first_pixel + fine`), or for a window tile when the line draws the
window, `p = D - 91 - fine` is in `[first_pixel, 159]` and `p == 0` or
`(p + 7 - WX) mod 8 == 0` (`one_launch_per_dot`). The launch samples the map
address (background `map_offset(LCDC.3, (SCY + LY)[7:3], SCX[7:3] + k)`,
window `map_offset(LCDC.6, line[7:3], (p + 7 - WX)[7:3])`), the row and
LCDC.4. States `MAP` (read map) → `LOW` (capture id, read low plane) →
`HIGH` (read high plane) → `LAST` (capture) → `IDLE`. The next dot enable is
at least five edges after launch, and the previous tile's last pixel left at
the launch edge, so no double buffer is needed (`fetch_fits_in_dot`,
`vram_answers_reads`).

**Emission** at the edge ending dot `D`, `92 + fine <= D <= 251 + fine`:
`x = D - 92 - fine`; column `(D - 92) mod 8` (background) or
`(x + 7 - WX) mod 8` (window). All fetches end before `252 + fine`
(`vram_reads_in_mode3`); LCD off idles the machine.

**Mixer.** `object_shown = LCDC.1 && candidate_valid && !(attributes[7] && color != 0)`,
then `palette_shade` through OBP0/OBP1 or BGP; shade, `x`, `LY` registered.

**Top.** `objects_fetch_busy` selects the VRAM address (`one_vram_reader`,
`oam_reads_while_blocked`).

## Files

| Path | Role |
| --- | --- |
| [`rtl/video/n2m_ppu*.sv`](../../../../src/nand2mario/rtl/video/) | RTL |
| [`dv/video/ppu_model.py`](../../../../src/nand2mario/dv/video/ppu_model.py) | Model ([DV](DV.md)) |
| [`dv/video/n2m_ppu_fixture.sv`](../../../../src/nand2mario/dv/video/n2m_ppu_fixture.sv), `test_ppu*.py` | Tests |
