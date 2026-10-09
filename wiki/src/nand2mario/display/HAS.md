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

The tier is an **independent rewrite**: the pinned reference bridge, RAM,
scan and snapshot modules are behavior evidence only ([source lineage](../source-lineage.md)).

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
  the origin, resets the bank roles, clears a snapshot pin and restarts the
  frame identity count; store contents are untouched.

## Frame snapshot

A host reads back one complete **displayed** frame through a snapshot pin
and a byte read port; the [UART loader](../uart/HAS.md#frame-snapshot)
carries both over the serial link. The snapshot is the 160x144 frame-store
contents (DMG shades), not an electrical capture of the VGA pins.

- **Frame identity.** Every completion is numbered: the frame ID is a
  32-bit count of completions since reset, the first completion being 1
  (it would wrap after 2^32 frames, over two years at 59.7 Hz). Completions
  sampled with the LCD off are numbered too and are never displayed, so a gap
  between the IDs of two displayed frames counts the frames dropped or
  discarded in between. The displayed bank carries the ID of the frame it
  holds: a swap gives it the newest completion's ID.
- **Pin.** A pin request while the display is valid pins the displayed
  bank and its ID; a pin request while already pinned changes nothing (the
  pin is idempotent and keeps the original frame); a pin request while the
  display is not valid (before the first complete frame, after an LCD-off
  blank, in reset) has no effect. A pin and a raster origin in one cycle pin
  the frame displayed before that origin.
- **While pinned.** The pinned bank stays the displayed bank and is never
  written: an origin that would swap a fresh frame in **repeats** instead
  (repeat pulse, the ready frame stays fresh), so the **visible picture
  freezes** on the pinned frame for the whole pin (about 0.55 s for one
  record at 115200 baud) while the console keeps running and its frames
  are produced and dropped unseen. A sequence of snapshots is therefore a
  sampled, paused view, never a real-time recording. The producer side is unchanged: completions still exchange
  the writing and ready banks and a completion that replaces a fresh ready
  frame still drops it, so once a fresh frame is held every further
  completion is a drop: one per PPU frame, about 59.7 per second of pin
  (about 30 during a 0.55 s read). The LCD-off rules still apply: an origin with
  the LCD off blanks the window (`display_valid_o` low) without unpinning;
  the pinned bank and its ID stay readable. The snapshot is defined as the
  **last complete frame displayed before the pin**; whether it is still on
  screen is flagged in the record (below), so an LCD-off blank during a read
  is visible to the host.
- **Release.** A release request unpins; release and an origin in one cycle
  let that origin swap a fresh frame in. Releasing while not pinned is
  harmless. After the release the policy above resumes unchanged: the next
  origin swaps in the newest fresh frame or repeats.
- **Snapshot record.** While pinned, byte offset `k` of a 5,768-byte record
  reads as:

  | Offset | Content |
  | --- | --- |
  | 0, 1 | Magic `$4E $4D` (`"NM"`). |
  | 2 | Format version `$01`. |
  | 3 | Bits 1:0 the pinned bank (0 to 2); bit 7 **on screen**: the display was valid (the pinned frame was shown) when this byte was read; bits 6:2 zero. Once low it stays low until the release, because only a swap revalidates the display. |
  | 4 to 7 | Frame ID, least significant byte first. |
  | 8 to 5,767 | The 23,040 shades in row-major order (`y * 160 + x`), four per byte: pixel `4 m + j` in bits `[2 j + 1 : 2 j]` of byte `8 + m`. |

  A shade is the PPU's output shade after BGP/OBP (0 lightest, 3 darkest),
  shown on VGA with the [palette](#required-behavior) `F`, `A`, `5`, `0`
  per 4-bit channel. A read while not pinned is answered with `$00` (it
  carries no frame).
- **Read port.** A byte request is accepted when the port is ready and
  answered by one response some clocks later: a header byte one clock after
  acceptance, a pixel byte after four frame-store reads. The reads share
  the frame store's read port with the scanout and use only clocks the
  scanout does not consume (outside the 480x432 image window: at least 320
  of every 800 clocks), so the VGA output is unchanged and a pixel byte
  takes at most about 500 clocks. A reset during a request drops it (the
  caller must not wait for a response once the pin is gone).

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
| `snapshot_pin_i`, `snapshot_release_i` | input | One-cycle [snapshot](#frame-snapshot) pin and release requests; never both in one cycle. |
| `snapshot_pinned_o` | output | High while a frame is pinned. |
| `snapshot_request_i` (`snapshot_request_t`: `valid`, `offset[12:0]`), `snapshot_ready_o` | input, output | Snapshot byte request, accepted on an edge where both `valid` and ready are high; `offset < 5768`. |
| `snapshot_response_o` (`snapshot_response_t`: `valid`, `data[7:0]`) | output | One-cycle response per accepted request, in order, at most one outstanding. |

## Resources

Each bank is one common `n2a_sdp_ram` of 32,768 x 2 bits (the power-of-two
depth the contract requires; 23,040 entries are used): 65,536 bits declared
per bank, 196,608 bits for the three (138,240 used). On the DE10-Lite's
MAX 10 10M50 (182 M9K blocks, 1,677,312 bits) a 32,768 x 2 bank maps to
8 M9Ks in the 4,096 x 2 configuration: 24 M9Ks, 13 % of the device, leaving
158 for VRAM, WRAM, OAM, HRAM and later tiers. The fit is confirmed by the
[board report gate](../fpga/MAS.md#timing-and-report-gate), not here.
The snapshot adds no memory: it reads the pinned bank through the store's
existing read port in clocks the scanout leaves free, and its state is a
few dozen flip-flops plus the frame-ID registers.

## Consumers

[`n2m_system`](../system/HAS.md#composition-n2m_system) instantiates one
display, feeds it the PPU's pixel stream and LCD enable, exports the VGA
pins, `pixel_start_o`, the swap/drop/repeat pulses and `display_valid_o`,
and connects the snapshot ports to the UART loader. The offline
[snapshot decoder](../../../tools/n2m-board/SPEC.md#frame-snapshot) turns a
record into labelled PNG/GIF images with this palette and window.
The later DE10-Lite top maps the pins. The independent Python
[display model](../../../../src/nand2mario/dv/video/display_model.py) is
the verification oracle of [DV.md](DV.md); the decomposition is in
[MAS.md](MAS.md).

## Out of scope

Board pins and Quartus synthesis, physical monitor evidence, colour themes,
a host-controlled blank, scaling other than 3x, reading a frame other than
the displayed one (the ready or writing bank) and the CGB are not part of
this tier. Board pins and Quartus are the [board tier](../fpga/HAS.md);
physical snapshot acquisition is a separately authorized board action.

The [DE2-115 adapter](../fpga/DE2-115.md#adv7123-and-memory-family) expands
the existing 4-bit palette channels for its 8-bit ADV7123 inputs and owns
the DAC capture-clock relationship. The display and snapshot contracts do
not change.
