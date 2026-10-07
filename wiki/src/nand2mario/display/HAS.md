# nand2mario display high-level architecture

## Purpose

The display tier turns the [PPU](../video/HAS.md) pixel stream into a
640x480 VGA raster: a project-owned frame bridge writes complete frames into
a three-bank frame store, and a scanout shows the displayed bank scaled 3x
and centered, with the DMG shades on 4:4:4 RGB and the common
[`n2a_vga_timing`](../../common/vga/HAS.md) owning sync and coordinates.
Everything is in the 25 MHz system domain; the PPU and the raster share the
clock, so there is no clock-domain crossing. This is the frame-bridge/VGA
tier of the [system HAS](../system/HAS.md#composition-n2m_system); the
DE10-Lite top, pins and Quartus evidence are a later tier.

The tier is an **independent rewrite**: the pinned reference bridge, RAM and
scan modules are behavior evidence only ([source lineage](../source-lineage.md)).

## Required behavior

- **Raster.** The output is the common timing's default mode: 800x525
  clocks per frame at 25 MHz (59.52 Hz), 640x480 visible, active-low
  horizontal sync for 96 clocks starting 16 clocks after the visible
  columns, active-low vertical sync for 2 lines starting 10 lines after the
  visible lines. The output pins (RGB, syncs, `pixel_start_o`) leave two
  clocks after the timing coordinate they describe, all delayed together,
  so the picture sits exactly where the syncs put it.
- **Image window.** Source pixel `(sx, sy)` of the displayed frame fills
  the 3x3 output pixels `x = 80 + 3 sx .. 82 + 3 sx`, `y = 24 + 3 sy .. 26 + 3 sy`:
  a 480x432 image centered in the visible area. Outside the window the
  visible area is the border colour; blanking is black.
- **Palette.** DMG shade to grey, every channel the same 4-bit level:
  shade 0 (lightest) `F`, 1 `A`, 2 `5`, 3 `0`. The border is black (`000`).
  Colour themes are out of scope.
- **Frame store.** Three banks of 160x144 two-bit shades with the roles
  writing, ready and displayed. The PPU writes every pixel pulse into the
  writing bank at its row-major index; the pixel `(159, 143)` completes a
  frame. A bank being written is never the bank being scanned.
- **Swap policy.** The displayed bank changes only at the raster origin
  (coordinate `(0, 0)` of the VGA frame), and only when the ready bank holds
  a *fresh* complete frame (completed since the last swap): the ready and
  displayed banks exchange roles. A completion makes the writing bank the
  ready bank; if the previous ready frame was still fresh it is **dropped**
  (never shown). An origin with nothing fresh **repeats** the displayed
  frame. A completion in the origin cycle is picked up by that origin.
  Because swaps happen only at the origin and a scanned bank is never
  written, no output frame mixes two source frames (no tearing).
- **Rates.** A PPU frame is 70,224 dots = 16.742 ms (59.73 Hz); a VGA
  frame is 420,000 clocks = 16.8 ms (59.52 Hz). The PPU gains one frame on
  the raster every 290 frames, so about one PPU frame in 290 (every 4.9 s)
  is dropped; repeats occur only while no new frame completes (startup,
  LCD off and on). The policy needs three banks: with two, the PPU would
  overwrite the only complete frame during its VBlank before most raster
  origins could pick it up, forcing either tearing or a halved update rate.
- **Blank and LCD off.** Before the first complete frame the image window
  is white (shade 0), never the undefined store contents. While the LCD
  (LCDC.7) is off, no ready frame counts as fresh: a frame whose last pixel
  is sampled with the LCD off is discarded in that same cycle, even if the
  LCD is enabled on the next cycle and whether or not an origin coincides
  with that cycle (LCD-off invalidation has priority over completion
  freshness; the completion pulse is still reported). The first origin
  with the LCD off blanks the display (white window, border unchanged) and
  it stays blank until a frame that completed with the LCD on is swapped
  in. An LCD-off period that ends before the next origin keeps the
  displayed frame (the origin repeats it). The DMG's blank first frame
  after LCD-on is not modelled beyond this.
- **Reset.** Synchronous reset blanks the display, returns the raster to
  the origin and resets the bank roles; store contents are untouched.

## Interface

[`n2m_display`](../../../../src/nand2mario/rtl/video/n2m_display.sv):

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input | 25 MHz clock, active-high synchronous reset. |
| `lcd_enable_i` | input | LCDC.7 level from the PPU (`lcd_enable_o`), sampled every edge. |
| `pixel_valid_i`, `pixel_shade_i[1:0]`, `pixel_x_i[7:0]`, `pixel_y_i[7:0]` | input | The PPU [pixel stream](../video/HAS.md#interface): one-cycle pulses in raster order, `x < 160`, `y < 144`. Any gap between pulses is allowed. |
| `vga_red_o[3:0]`, `vga_green_o[3:0]`, `vga_blue_o[3:0]` | output | 4:4:4 RGB, zero during blanking. |
| `vga_hsync_o`, `vga_vsync_o` | output | Active-low syncs of the common contract, delayed with the RGB. |
| `pixel_start_o` | output | One clock, high together with output coordinate `(0, 0)` (two clocks after the raster origin). |
| `frame_complete_o`, `frame_swapped_o`, `frame_dropped_o`, `frame_repeated_o` | output | Registered one-cycle observation pulses: high in the cycle after the edge that applied a completion, a swap, a drop, a repeat. A drop accompanies the completion that replaced the fresh frame. |
| `display_valid_o` | output | High while the displayed bank holds a complete frame (the window shows shades, not white). |

## Resources

Each bank is one common `n2a_sdp_ram` of 32,768 x 2 bits (the power-of-two
depth the contract requires; 23,040 entries are used): 65,536 bits declared
per bank, 196,608 bits for the three (138,240 used). On the DE10-Lite's
MAX 10 10M50 (182 M9K blocks, 1,677,312 bits) a 32,768 x 2 bank maps to
8 M9Ks in the 4,096 x 2 configuration: 24 M9Ks, 13 % of the device, leaving
158 for VRAM, WRAM, OAM, HRAM and later tiers. The fit is confirmed by the
[board report gate](../fpga/MAS.md#timing-and-report-gate), not here.

## Consumers

[`n2m_system`](../system/HAS.md#composition-n2m_system) instantiates one
display, feeds it the PPU's pixel stream and LCD enable and exports the VGA
pins, `pixel_start_o`, the swap/drop/repeat pulses and `display_valid_o`.
The later DE10-Lite top maps the pins. The independent Python
[display model](../../../../src/nand2mario/dv/video/display_model.py) is
the verification oracle of [DV.md](DV.md); the decomposition is in
[MAS.md](MAS.md).

## Out of scope

Board pins and Quartus synthesis, physical monitor evidence, colour themes,
a frame snapshot/readback path, a host-controlled blank, scaling other
than 3x and the CGB are not part of this tier.
