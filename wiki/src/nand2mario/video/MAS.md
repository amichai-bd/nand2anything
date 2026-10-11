# nand2mario video microarchitecture

## Decomposition

The PPU is seven small modules plus one package under
`src/nand2mario/rtl/video/`:

- [`n2m_ppu_pkg`](../../../../src/nand2mario/rtl/video/n2m_ppu_pkg.sv):
  register addresses, raster and object constants, the `mode_t` encoding,
  LCDC/STAT/attribute bit positions, the `object_t` line-buffer entry, the
  `background_fetch_state_t` and `object_scan_state_t` sequence encodings and
  the pure helpers `palette_shade`, `map_offset`, `tile_offset`,
  `object_offset`, `object_row` and `row_color`.
- [`n2m_ppu_registers`](../../../../src/nand2mario/rtl/video/n2m_ppu_registers.sv):
  the peripheral-port register file.
- [`n2m_ppu_timing`](../../../../src/nand2mario/rtl/video/n2m_ppu_timing.sv):
  dot/line counters, mode, LY=LYC, STAT line, VBlank entry, blocking levels.
- [`n2m_ppu_window`](../../../../src/nand2mario/rtl/video/n2m_ppu_window.sv):
  the WY latch, the per-line window decision and the window line counter.
- [`n2m_ppu_objects`](../../../../src/nand2mario/rtl/video/n2m_ppu_objects.sv):
  OAM scan, object row fetch, the ten-entry line buffer and the per-pixel
  candidate selection.
- [`n2m_ppu_background`](../../../../src/nand2mario/rtl/video/n2m_ppu_background.sv):
  the tile fetch for both tile layers and the tile-layer color per pixel.
- [`n2m_ppu_mix`](../../../../src/nand2mario/rtl/video/n2m_ppu_mix.sv):
  object/tile composition, palettes and the registered pixel outputs.
- [`n2m_ppu`](../../../../src/nand2mario/rtl/video/n2m_ppu.sv): structure,
  the VRAM port share, the line/frame markers and composition assertions.

Every register is a canonical macro form; next-state logic is blocking
combinational code. Nothing here owns a clock or a second domain.

## Dot convention

`dot_q` (0-455) and `ly_q` (0-153) name the **current** dot. A `dot_enable_i`
edge **ends** the current dot: the counters advance on it and every per-dot
event (fine-scroll latch, scan or fetch launch, pixel emission, VBlank
entry) is decided from the pre-edge counters. Observation outputs and the
mode are combinational from the current counters, so a CPU read during dot
`D` sees the state of dot `D`. Registered pulses (pixel, VBlank) are visible
in the cycle after the enable edge, when the counters already name dot
`D + 1`.

With `lcd_enable_i` low the counters load zero on every edge; the first edge
after LCDC.7 falls therefore still shows the old position for one cycle, and
the first enable edge after LCDC.7 rises ends dot 0 of line 0.

## Timing block

- `transfer_end = 252 + fine_q`; mode is combinational: VBlank for
  `ly >= 144`, else OAM scan for `dot < 80`, transfer for `dot < transfer_end`,
  else HBlank; HBlank with the LCD off. STAT and the blocking levels use it.
- `ly_read_o` is `ly_q` until dot 452, then the next line (`0` after 153).
  The mode-0 source is mode 0 from `transfer_end + 3` on a visible line.
- `fine_q` captures `scx_fine_i` at the edge ending dot 80 of a visible line
  and holds across lines; the renderer and the mode share it.
- `vblank_entry_q` is a one-cycle register set by the edge ending dot 455 of
  line 143. It is the VBlank pulse and the extra mode 2 source cycle.
- Coincidence is `ly_q == lyc_i` while on; a one-bit register tracks it so the
  value is retained while off.
- The mode-2 STAT source uses the visible STAT mode directly, including
  line 0; there is no CPU-latency or LY-read compensation. The existing
  VBlank-entry source and shared-line rising-edge detector are unchanged.
- `stat_line` is the OR of the enabled sources (mode sources gated by the LCD
  enable); `stat_irq_o = stat_line && !stat_line_q`.
- Blocking levels: `vram_blocked_o = lcd && mode == 3`,
  `oam_blocked_o = lcd && mode inside {2, 3}`.

## Register block

Ten `N2A_DFF_RST_EN` registers (LCDC, STAT[6:3], SCY, SCX, LYC, BGP, OBP0,
OBP1, WY, WX) written when `io_request_i.valid && write && io_selected_o`
and the address matches. Because the memory presents the held request for
exactly one cycle when the responder answers combinationally, the write
lands exactly once. The read mux composes STAT from the stored enables and
the timing inputs; the default read value is never forwarded because the
response is valid only when selected.

## Window block

- `wy_hit_q`: set at the edge ending dot 0 of a visible line when LCDC.5 is
  set and `ly == wy`; cleared at the edge ending dot 455 of line 153 and
  whenever the LCD is off.
- At the edge ending dot 80 of a visible line (the same edge as the fine
  scroll) three registers latch the line decision: `active_q = LCDC.5 &&
  wy_hit_q && wx <= 166`, `first_pixel_q = max(0, wx - 7)` and `wx_q = wx`.
- `drawn_q` collects the renderer's `window_drawn_o` (a window pixel
  emitted with LCDC.0 set) over the line and clears at the line end.
- `line_q` (the window line counter): increments at the edge ending dot 455
  of a visible line whose `drawn_q` is set; cleared at the frame wrap and
  with the LCD off. The tile fetch reads `line_q` while the line is drawn,
  so the increment after the line never reaches its own tiles, and a line
  whose window pixels were all blanked by LCDC.0 keeps the counter.

## Object block

**Scan.** A six-state machine launched at the edge ending dot `2n`
(`n = 0..39`, dots 0, 2, ..., 78) of a visible line reads OAM entry `n`:

| Cycle after launch edge `E` | State | OAM port |
| --- | --- | --- |
| `E` | `Y` | read `4n` |
| `E + 1` | `X` | Y valid, captured; read `4n + 1` |
| `E + 2` | `TILE` | X valid, captured; read `4n + 2` |
| `E + 3` | `ATTR` | tile valid, captured; read `4n + 3` |
| `E + 4` | `DECIDE` | attributes valid: keep when `(LY + 16 - Y)[7:0] < height` and `count_q < 10` |

`height` is 8 or 16 from LCDC.2 as read in the decide cycle. A kept entry
is written to `objects_q[count_q]` as `{X, object_row(tall, flip_y,
distance[3:0]), tall, tile, attributes, 0, 0}` and `count_q` increments;
`count_q` clears at the edge ending dot 455 and with the LCD off. The next
launch is at least ten edges later (`scan_fits_in_two_dots`).

**Row fetch.** At the edge ending dot 80 of a visible line with
`count_q != 0` a step counter runs `2 * count_q + 1` steps: step `s`
(`s < 2 * count_q`) presents the VRAM read of plane `s[0]` of object
`s[4:1]` at `object_offset(tall, tile, row, plane)`; step `s` also captures
the data of step `s - 1` into that object's low or high byte. The fetch
owns the VRAM port while it runs (`fetch_busy_o`) and ends after at most 21
cycles, before the first tile fetch at the edge ending dot 91
(`fetch_before_tiles`).

**Candidate.** For the pixel x about to be emitted, every kept object `i`
computes `dx = (x + 8 - X)[7:0]`; it is a candidate when `dx < 8` and
`row_color(low, high, dx[2:0], flip_x) != 0`. A ten-stage chain keeps the
candidate with the smallest X, replacing only on a strictly smaller X so
the lowest index wins a tie. The outputs are the winner's color and
attributes plus a valid.

## Tile renderer

One five-state fetch machine serves background and window tiles. A launch
at the edge ending dot `D` of a visible line happens when either:

- **background:** `D = 91 + 8k` with `k <= last_tile` (`8k <= 159 + fine`)
  and the tile is needed: no window on the line, or `first_pixel > 0` and
  `8k < first_pixel + fine` (the tile has a pixel left of the window);
- **window:** the line draws the window, `p = D - 91 - fine` is in
  `[first_pixel, 159]` and `p == 0` or `(p + 7 - WX) mod 8 == 0` (a window
  tile boundary).

The two never coincide: the last needed background tile launches before
the first window tile (`one_launch_per_dot`). The launch samples the map
address (background: `map_offset(LCDC.3, (SCY + LY)[7:3], SCX[7:3] + k)`;
window: `map_offset(LCDC.6, line[7:3], (p + 7 - WX)[7:3])`), the tile row
(`(SCY + LY)[2:0]` or `line[2:0]`) and LCDC.4, then:

| Cycle after launch edge `E` | State | VRAM port |
| --- | --- | --- |
| `E` | `MAP` | read the map byte |
| `E + 1` | `LOW` | map byte valid; read the low plane; capture the tile id |
| `E + 2` | `HIGH` | low byte valid, captured; read the high plane from the captured id |
| `E + 3` | `LAST` | high byte valid, captured |
| `E + 4` | `IDLE` | row registers hold the tile |

The dot enable arrives at the earliest five edges after `E`, so the row
registers are stable before the edge that emits the tile's first pixel. The
previous tile's last pixel was emitted at `E` itself, so no double buffer is
needed. `fetch_fits_in_dot` rejects a dot enable while a fetch is busy and
`vram_answers_reads` rejects a missing store response.

Pixel emission at the edge ending dot `D` with `92 + fine <= D <= 251 + fine`:
`x = D - 92 - fine`; the tile column is `(D - 92) mod 8` for a background
pixel and `(x + 7 - WX) mod 8` for a window pixel (`x >= first_pixel` on a
window line); `row_color` of the row registers gives the raw color, forced
to 0 when LCDC.0 is clear. The renderer outputs the emission strobe, `x`,
the color and `window_drawn_o` (a window pixel with LCDC.0 set, for the
window line counter); the mixer registers the pixel. All fetches of a line end
before dot 252 + fine, inside mode 3; `vram_reads_in_mode3` in the top
checks that every VRAM read happens while `vram_blocked_o` is high. LCD off
returns the state machine to idle and suppresses any read in flight.

## Mixer

At the emission strobe: `covered = attributes[7] && color != 0`,
`object_shown = LCDC.1 && candidate_valid && !covered`, the object shade is
`palette_shade(attributes[4] ? OBP1 : OBP0, object_color)`, the tile shade
`palette_shade(BGP, color)` with LCDC.0 set and 0 with it clear. The chosen
shade, `x` and `LY` are registered with a one-cycle valid.

## Composition and consumers

`n2m_ppu` wires the blocks, shares the VRAM port (`objects_fetch_busy`
selects the object address, the read strobe is the OR, `one_vram_reader`
rejects an overlap), derives `line_start_o`/`frame_start_o` from the pixel
pulse and exports `lcd_enable_o` (LCDC.7), `dot_o`, `ly_o`, `mode_o`.
`oam_reads_while_blocked` checks the scan reads OAM only in modes 2-3. The
system connects `dot_enable_i` to the timebase, the register port to the
peripheral fan-out, the VRAM and OAM ports and blocking levels to the memory
map, the interrupt pulses to the flag register, and the pixel stream and
LCD enable to its outputs and to the display tier
([system MAS](../system/MAS.md#current-n2m_system-structure)).

## Source ownership

- [Package](../../../../src/nand2mario/rtl/video/n2m_ppu_pkg.sv),
  [registers](../../../../src/nand2mario/rtl/video/n2m_ppu_registers.sv),
  [timing](../../../../src/nand2mario/rtl/video/n2m_ppu_timing.sv),
  [window](../../../../src/nand2mario/rtl/video/n2m_ppu_window.sv),
  [objects](../../../../src/nand2mario/rtl/video/n2m_ppu_objects.sv),
  [tile renderer](../../../../src/nand2mario/rtl/video/n2m_ppu_background.sv),
  [mixer](../../../../src/nand2mario/rtl/video/n2m_ppu_mix.sv)
  and [top](../../../../src/nand2mario/rtl/video/n2m_ppu.sv)
- [Python model](../../../../src/nand2mario/dv/video/ppu_model.py),
  [background test](../../../../src/nand2mario/dv/video/test_ppu.py),
  [objects test](../../../../src/nand2mario/dv/video/test_ppu_objects.py),
  [window test](../../../../src/nand2mario/dv/video/test_ppu_window.py) and
  [fixture](../../../../src/nand2mario/dv/video/n2m_ppu_fixture.sv)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
