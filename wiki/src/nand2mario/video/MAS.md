# nand2mario video microarchitecture

## Decomposition

The PPU is four small modules plus one package under
`src/nand2mario/rtl/video/`:

- [`n2m_ppu_pkg`](../../../../src/nand2mario/rtl/video/n2m_ppu_pkg.sv):
  register addresses, raster constants, the `mode_t` encoding, LCDC/STAT bit
  positions and the pure helpers `palette_shade`, `map_offset` and
  `tile_offset`.
- [`n2m_ppu_registers`](../../../../src/nand2mario/rtl/video/n2m_ppu_registers.sv):
  the peripheral-port register file.
- [`n2m_ppu_timing`](../../../../src/nand2mario/rtl/video/n2m_ppu_timing.sv):
  dot/line counters, mode, LY=LYC, STAT line, VBlank entry, blocking levels.
- [`n2m_ppu_background`](../../../../src/nand2mario/rtl/video/n2m_ppu_background.sv):
  tile fetch and pixel emission.
- [`n2m_ppu`](../../../../src/nand2mario/rtl/video/n2m_ppu.sv): structure,
  the line/frame markers and two composition assertions.

Every register is a canonical macro form; next-state logic is blocking
combinational code. Nothing here owns a clock or a second domain.

## Dot convention

`dot_q` (0-455) and `ly_q` (0-153) name the **current** dot. A `dot_enable_i`
edge **ends** the current dot: the counters advance on it and every per-dot
event (fine-scroll latch, fetch launch, pixel emission, VBlank entry) is
decided from the pre-edge counters. Observation outputs and the mode are
combinational from the current counters, so a CPU read during dot `D` sees
the state of dot `D`. Registered pulses (pixel, VBlank) are visible in the
cycle after the enable edge, when the counters already name dot `D + 1`.

With `lcd_enable_i` low the counters load zero on every edge; the first edge
after LCDC.7 falls therefore still shows the old position for one cycle, and
the first enable edge after LCDC.7 rises ends dot 0 of line 0.

## Timing block

- `transfer_end = 252 + fine_q`; mode is combinational: VBlank for
  `ly >= 144`, else OAM scan for `dot < 80`, transfer for `dot < transfer_end`,
  else HBlank; HBlank with the LCD off.
- `fine_q` captures `scx_fine_i` at the edge ending dot 80 of a visible line
  and holds across lines; the renderer and the mode share it.
- `vblank_entry_q` is a one-cycle register set by the edge ending dot 455 of
  line 143. It is the VBlank pulse and the extra mode 2 source cycle.
- Coincidence is `ly_q == lyc_i` while on; a one-bit register tracks it so the
  value is retained while off.
- `stat_line` is the OR of the enabled sources (mode sources gated by the LCD
  enable); `stat_irq_o = stat_line && !stat_line_q`.
- Blocking levels: `vram_blocked_o = lcd && mode == 3`,
  `oam_blocked_o = lcd && mode inside {2, 3}`.

## Register block

Six `N2A_DFF_RST_EN` registers (LCDC, STAT[6:3], SCY, SCX, LYC, BGP) written
when `io_request_i.valid && write && io_selected_o` and the address matches.
Because the memory presents the held request for exactly one cycle when the
responder answers combinationally, the write lands exactly once. The read
mux composes STAT from the stored enables and the timing inputs; the default
read value is never forwarded because the response is valid only when
selected.

## Background renderer

Tile `k` of a visible line (k = 0..20) is fetched by a five-state machine
launched at the edge ending dot `91 + 8k`, only when the tile has a visible
pixel (`8k <= 159 + fine`, so tile 20 exists only with a nonzero fine
scroll):

| Cycle after launch edge `E` | State | VRAM port |
| --- | --- | --- |
| `E` | `MAP` | read `map_offset(LCDC.3, (SCY + LY)[7:3], SCX[7:3] + k)` |
| `E + 1` | `LOW` | map byte valid; read the low plane of row `(SCY + LY)[2:0]`; capture the tile id |
| `E + 2` | `HIGH` | low byte valid, captured; read the high plane from the captured id |
| `E + 3` | `LAST` | high byte valid, captured |
| `E + 4` | `IDLE` | row registers hold tile `k` |

The map address, tile row and LCDC.4 are sampled at the launch edge. The
dot enable arrives at the earliest five edges after `E`, so the row registers
are stable before the edge that emits the tile's first pixel (the end of dot
`92 + 8k`). The previous tile's last pixel was emitted at `E` itself, so no
double buffer is needed. `fetch_fits_in_dot` rejects a dot enable while a
fetch is busy and `vram_answers_reads` rejects a missing store response.

Pixel emission at the edge ending dot `D` with `92 + fine <= D <= 251 + fine`:
`x = D - 92 - fine`, bit `7 - ((D - 92) mod 8)` of the row registers gives
the raw color; the shade is `palette_shade(BGP, color)` with LCDC.0 set and
0 (white, bypassing BGP) with it clear, registered with `x`, `LY` and a
one-cycle valid. All fetches of a line
therefore end before dot 252 + fine, inside mode 3; `vram_reads_in_mode3` in
the top checks that every VRAM read happens while `vram_blocked_o` is high.
LCD off returns the state machine to idle and suppresses any read in flight.

## Composition and consumers

`n2m_ppu` wires the three blocks, derives `line_start_o`/`frame_start_o`
from the pixel pulse and exports `dot_o`, `ly_o`, `mode_o`. The system
connects `dot_enable_i` to the timebase, the register port to the peripheral
fan-out, the VRAM port and blocking levels to the memory map and the pixel
stream and interrupt pulses to its outputs
([system MAS](../system/MAS.md#current-n2m_system-structure)).

## Source ownership

- [Package](../../../../src/nand2mario/rtl/video/n2m_ppu_pkg.sv),
  [registers](../../../../src/nand2mario/rtl/video/n2m_ppu_registers.sv),
  [timing](../../../../src/nand2mario/rtl/video/n2m_ppu_timing.sv),
  [background renderer](../../../../src/nand2mario/rtl/video/n2m_ppu_background.sv)
  and [top](../../../../src/nand2mario/rtl/video/n2m_ppu.sv)
- [Python model](../../../../src/nand2mario/dv/video/ppu_model.py),
  [focused test](../../../../src/nand2mario/dv/video/test_ppu.py) and
  [fixture](../../../../src/nand2mario/dv/video/n2m_ppu_fixture.sv)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
