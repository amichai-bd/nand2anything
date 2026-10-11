# nand2mario video high-level architecture

## Purpose

The video subsystem is the DMG picture processing unit (PPU). This page owns
the picture: LCD mode and line timing at the 4,194,304 Hz dot rate, the
LCDC/STAT/SCY/SCX/LY/LYC/BGP/OBP0/OBP1/WY/WX registers, the background,
window and object layers, the VBlank and STAT interrupt sources, the CPU
access-blocking levels the memory map consumes, and the 160x144 two-bit
pixel stream with line and frame markers. OAM DMA is the
[DMA subsystem](../dma/HAS.md); the VGA frame bridge and board top are later
system tiers.

The PPU is an **independent rewrite** from public Game Boy hardware
documentation (Pan Docs behavior descriptions). The pinned reference PPU is
behavior evidence only; the [source lineage](../source-lineage.md) records
that no reference code is copied and that its GPL license code is not
exercised.

## Required behavior

- All state is in the 25 MHz system domain. The PPU advances one dot per
  `dot_enable_i` pulse from the [timebase](../core/HAS.md#initial-timebase-interface);
  it never generates or gates a clock.
- A line is 456 dots and a frame 154 lines (70,224 dots). Lines 0-143 are
  visible: the renderer scans OAM for dots 0-79 and transfers from dot 80
  to dot `252 + SCX[2:0]` (exclusive), then mode 0 to dot 455. Lines 144-153
  are mode 1 (VBlank). STAT reports this schedule; the CPU-readable LY and
  the mode-0 source are offset from it (see
  [CPU-visible timing](#cpu-visible-timing)). Mode 3 has this fixed length; window and object fetches
  do not stretch it (a documented simplification, see
  [sampling and simplifications](#sampling-and-simplifications)).
- Each visible line emits exactly 160 pixels in x order; a frame emits 144
  lines in y order. Pixel `(x, y)` is composed from three layers:
  - **Background:** position `((SCX + x) mod 256, (SCY + y) mod 256)` in the
    32x32 tile map selected by LCDC.3 through the tile data selected by
    LCDC.4.
  - **Window:** on a line that draws the window, pixels `x >= WX - 7` show
    window position `(x + 7 - WX, window line)` in the map selected by
    LCDC.6 through the same tile data. A line draws the window when LCDC.5
    is set, the frame's WY latch is set and `WX <= 166`. The WY latch sets at
    the start of a visible line's mode 2 when LCDC.5 is set and `LY == WY`,
    and clears at the frame wrap (and with the LCD off). The window line
    counter is 0 at the frame start and advances after every line on which
    at least one window pixel was actually drawn, so a line without the
    window, including a line hidden by LCDC.0 (which blanks both tile
    layers) or by LCDC.5 at its decision point, consumes no window row and
    the window resumes with the row after the last drawn one. WX below 7
    starts the window at pixel 0 with its leftmost `7 - WX` columns cut
    off; WX 166 draws one window pixel per line, at pixel 159; WX above
    166 draws no window. Pan Docs marks WX 0 and 166 as unreliable on DMG
    hardware; those hardware quirks are not modeled, the clipped and
    single-pixel windows above are the contract.
  - **Objects:** OAM holds 40 entries of Y, X, tile, attributes. An object
    covers lines `Y - 16 .. Y - 16 + height - 1` (height 8, or 16 with
    LCDC.2) and pixels `X - 8 .. X - 1`. The first ten entries in OAM order
    whose Y range covers the line are the line's objects, regardless of X
    (so X 0 or X at least 168 still count). The pixel's candidate is the
    line object with a nonzero tile color at that pixel with the smallest X,
    and on a tie the lowest OAM index. Attribute bit 5 mirrors the tile
    horizontally, bit 6 vertically (over 16 rows for 8x16 objects, whose
    tile id uses bit 0 clear for the upper half and set for the lower half),
    bit 4 selects OBP1 instead of OBP0. Objects always use `$8000` tile
    addressing.
  - **Composition:** the candidate is drawn (through its palette) when
    LCDC.1 is set and either its attribute bit 7 is clear or the tile-layer
    color under it is 0. Otherwise the tile-layer color is drawn through
    BGP. LCDC.0 clear makes both tile layers color 0 and white (shade 0)
    regardless of BGP, the DMG behavior Pan Docs gives for LCDC.0 in non-CGB
    mode; a priority object is then never covered.
- With LCDC.7 clear the PPU holds LY 0, dot 0 and mode 0, emits no pixel, raises
  no VBlank or mode interrupt, blocks no CPU access, leaves the LY=LYC flag
  retained and clears the WY latch and the window line counter. Setting
  LCDC.7 starts at line 0, dot 0 with the normal mode schedule.
- VBlank is a one-system-cycle pulse starting at the edge where LY becomes 144.
  STAT is the rising edge of one shared line: the OR of the enabled sources
  mode 0, mode 1, mode 2 (also asserted during the VBlank-entry cycle) and
  LY=LYC. Both are one-cycle set requests for IF bits 0 and 1 of the
  [interrupt-flag register](../interrupts/HAS.md#flags).
- CPU VRAM access is blocked during mode 3 and CPU OAM access during modes 2
  and 3: the [memory map](../memory/HAS.md#ppu-access-and-blocking) returns `$FF`
  for a blocked read and drops a blocked write.
- The PPU reads VRAM and OAM only while the CPU is blocked from them, through
  one read port each into the memory map's stores; it owns no copy of either.
  OAM is read during mode 2 (the scan), VRAM during mode 3 (object rows,
  then tiles).

## Interface

[`n2m_ppu`](../../../../src/nand2mario/rtl/video/n2m_ppu.sv):

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input | 25 MHz clock, active-high synchronous reset. Reset leaves the registers in the DMG post-boot state, since there is no boot ROM (Pan Docs): LCDC `$91` (LCD on, background on, `$8000` tiles), BGP `$FC`, every other register zero. It also clears the raster, window and object state, so the raster starts at LY 0. |
| `dot_enable_i` | input | One-cycle dot enable; pulses are at least five system cycles apart (the timebase gives five or six). |
| `io_request_i`, `io_response_o`, `io_selected_o` | peripheral port | The memory [peripheral port contract](../memory/HAS.md#peripheral-port). `io_selected_o` is the combinational decode of `io_request_i.address` into the register set below, independent of `valid`; the response is combinational from the presented request with `valid = io_request_i.valid && io_selected_o` and never faults; a write lands on the edge that samples the response. |
| `vram_read_o`, `vram_address_o[12:0]`, `vram_valid_i`, `vram_data_i[7:0]` | VRAM read port | Read sampled on a rising edge, data and valid presented during the next cycle (store port B). |
| `oam_read_o`, `oam_address_o[7:0]`, `oam_valid_i`, `oam_data_i[7:0]` | OAM read port | Same contract into the OAM store's port B. |
| `vram_blocked_o`, `oam_blocked_o` | output | CPU access blocking levels: the renderer's mode 3 (dots 80 to `252 + SCX[2:0]`), and modes 2-3 (from dot 0), while the LCD is on. |
| `vblank_irq_o`, `stat_irq_o` | output | One-cycle interrupt-source pulses. |
| `pixel_valid_o`, `pixel_shade_o[1:0]`, `pixel_x_o[7:0]`, `pixel_y_o[7:0]` | output | One-cycle pulse per pixel with its shade (0 lightest, 3 darkest) and coordinates. |
| `line_start_o`, `frame_start_o` | output | `pixel_valid_o && pixel_x_o == 0`, and that with `pixel_y_o == 0`. |
| `lcd_enable_o` | output | The stored LCDC.7 level, for the [display tier's](../display/HAS.md#required-behavior) blank policy. |
| `dot_o[8:0]`, `ly_o[7:0]`, `mode_o[1:0]` | output | Raster observation: current dot, line and STAT mode. |

## Registers

The PPU claims these addresses of `$FF00-$FF7F`; the system's peripheral
fan-out routes them here and every other address keeps its own block or the
default responder (`$FF`, writes ignored). `$FF46` is the
[DMA register](../dma/HAS.md#register).

| Address | Register | Read | Write |
| --- | --- | --- | --- |
| `$FF40` | LCDC | stored byte | all bits stored; bit 7 LCD enable, bit 6 window map (`0`: `$9800`, `1`: `$9C00`), bit 5 window enable, bit 4 tile data (`1`: `$8000` unsigned ids, `0`: `$8800` signed ids), bit 3 background map (`0`: `$9800`, `1`: `$9C00`), bit 2 object size (`0`: 8x8, `1`: 8x16), bit 1 object enable, bit 0 background and window enable |
| `$FF41` | STAT | bit 7 reads 1; bits 6:3 the stored enables (LYC, mode 2, mode 1, mode 0); bit 2 LY=LYC; bits 1:0 the mode | bits 6:3 stored, others ignored |
| `$FF42` | SCY | stored | stored |
| `$FF43` | SCX | stored | stored |
| `$FF44` | LY | current line 0-153 (0 with the LCD off); the next line (153 wraps to 0) from dot 452 | ignored |
| `$FF45` | LYC | stored | stored |
| `$FF47` | BGP | stored | stored; bits 1:0 shade of color 0 ... bits 7:6 shade of color 3 |
| `$FF48` | OBP0 | stored | stored; object palette 0 in the BGP layout (entry 0 is never used: color 0 is transparent) |
| `$FF49` | OBP1 | stored | stored; object palette 1 |
| `$FF4A` | WY | stored | stored; window top line |
| `$FF4B` | WX | stored | stored; window left pixel plus 7 |

Reset leaves the DMG post-boot values, since no boot ROM runs: LCDC `$91`
(the LCD starts on), BGP `$FC`, and `$00` in every other register.

## CPU-visible timing

These offsets are fitted to the Mooneye `ppu/` timing ROMs on the composed
system (#483; traces from `src/nand2mario/dv/conformance/test_ppu_trace.py`)
and stay within the Pan Docs mode bounds. They cover the CPU's view, after
interrupt dispatch and halt-wake latency:

- STAT bits 1:0 read mode 2 for dots 0-79 and mode 3 from dot 80 to
  `252 + SCX[2:0]`. VRAM/OAM blocking follows the same mode: OAM is blocked
  from dot 0 and VRAM from dot 80, both until `252 + SCX[2:0]`.
- The mode-0 STAT interrupt source rises at dot `255 + SCX[2:0]`, 3 dots after
  STAT first reads mode 0. With the four-dot machine cycle this gives the
  measured one extra machine cycle for `SCX[2:0]` 1-4 and two for 5-7
  (`hblank_ly_scx_timing`).
- LY reads the next line from dot 452 of the current one, wrapping 153 to 0;
  the raster line used for LY=LYC, VBlank and rendering still changes at dot 0.
- The modeled mode-2 STAT source starts at dot 0 on every visible line,
  independently of the LY read point and CPU interrupt latency. With
  IME=1 HALT wake dispatching on the sampling boundary (no discarded fetch),
  the Mooneye `intr_2_*` and `hblank_ly_scx_timing` ROMs measure the points
  above from that dot-0 wake; they fix the mode-3, transfer-end, mode-0 and
  LY-read offsets relative to it. With
  NOP-equivalent IME=1 HALT dispatch, the pinned `intr_1_2_timing-GS`
  five-/four-NOP cases require D=`$14`/E=`$15`. That composed measurement
  constrains an interrupt-sampling interval; it does not uniquely establish
  a physical dot-0 boundary rather than dots 1-3. The uniform modeled
  boundary and shared-line blocking are checked separately through public
  PPU ports. VBlank entry remains line 144, dot 0.

Still open in #483: object penalties (`intr_2_mode0_timing_sprites`), LCD-on
first-line timing (`lcdon_timing`, `lcdon_write_timing`), `stat_lyc_onoff`.

## Sampling and simplifications

The DMG dot-level behaviors this page models or deliberately excludes:

- Mode 3 length is fixed (`172 + SCX[2:0]` dots, as both STAT and the
  blocking levels report it). `SCX[2:0]` is sampled once
  per visible line at the end of dot 80. The DMG lengthens mode 3 by about
  six dots when the window starts and by up to eleven dots per object
  fetched; this project does not, so mode 0 starts earlier than on hardware
  on such lines. Programs that count on the exact mode 0 length of a line
  with objects or the window are outside the contract.
- SCY, `SCX[7:3]`, the window line and the LCDC map/data selects are sampled
  at each tile fetch (the end of dot `91 + 8k` for background tile `k`, the
  end of dot `91 + SCX[2:0] + p` for the window tile starting at pixel `p`);
  BGP, OBP0, OBP1, LCDC.0 and LCDC.1 at each pixel emission. A change inside
  a line therefore takes effect from the next tile or pixel; a change while
  the LCD is off or during VBlank affects the whole next frame.
- LCDC.5 and WX are sampled once per line at the end of dot 80 (with the
  fine scroll); LCDC.5 and WY are compared at the end of dot 0 of each
  visible line for the WY latch. A mid-line change of LCDC.5 or WX affects
  the next line.
- OAM entries are read during the scan of mode 2: entry `n` at dots `2n`
  and `2n + 1`, all four bytes, and the size select LCDC.2 at that time; a
  CPU-visible OAM write cannot happen then (the CPU is blocked), but a DMA
  write landing during the scan is observed by later entries only. The ten
  line objects are fixed at the end of mode 2; their tile rows are fetched
  at the start of mode 3 from the tile ids and attributes read in the scan.
  Objects with X 0 or above 167 occupy a slot but draw nothing.
- The LY=LYC flag follows the counters while the LCD is on and is retained
  while it is off; LYC and STAT writes while off store their values without
  changing the retained flag. The STAT line is sampled every system cycle, so
  a STAT write that enables an active source raises an interrupt.
- Not modeled: the DMG STAT-write glitch, the LY 153 early wrap, the
  first-line mode 0 and blank first frame after LCD enable, OAM corruption,
  the DMG WX 0 and WX 166 glitches, the mode 3 stretch by window and objects, and the
  PPU reading garbage while OAM DMA runs during mode 2 (the scan reads the
  bytes OAM holds at that moment). They belong to later issues if gameplay
  needs them.

## Consumers

[`n2m_system`](../system/HAS.md#composition-n2m_system) consumes the
dot enable, attaches the registers through its [I/O fan-out](../system/HAS.md#io-fan-out),
connects the VRAM and OAM ports and blocking levels to the memory map, feeds the
VBlank and STAT pulses to the interrupt-flag register, exports the pixel
stream and feeds it with `lcd_enable_o` to the
[display tier](../display/HAS.md). The independent Python
[model](../../../../src/nand2mario/dv/video/ppu_model.py) is the verification
oracle described in [DV.md](DV.md); the decomposition is in [MAS.md](MAS.md).
