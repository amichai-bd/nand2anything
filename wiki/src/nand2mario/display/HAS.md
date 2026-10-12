# nand2mario display architecture

`n2m_display` turns the [PPU](../video/HAS.md) stream into a 640x480 VGA
raster: a frame bridge fills a three-bank store and a scanout shows the
displayed bank 3x scaled and centered on common
[`n2a_vga_timing`](../../common/vga/HAS.md), all at 25 MHz (no CDC). Out of
scope: colour themes, host blank, other scales, reading non-displayed banks.

## Required behavior

| ID | Requirement |
| --- | --- |
| DSP-R1 | **Raster**: 800x525 clocks at 25 MHz (59.52 Hz), 640x480 visible; active-low hsync 96 clocks starting 16 after the visible columns; active-low vsync 2 lines starting 10 after the visible lines. RGB, syncs and `pixel_start_o` leave two clocks after their coordinate, together. |
| DSP-R2 | **Window**: source `(sx, sy)` fills `x = 80 + 3 sx .. 82 + 3 sx`, `y = 24 + 3 sy .. 26 + 3 sy` (480x432 centered); outside it the border is black; blanking is black. |
| DSP-R3 | **Palette**: every 4-bit channel equal; shade 0 `F`, 1 `A`, 2 `5`, 3 `0`. |
| DSP-R4 | **Store**: three banks of 160x144 two-bit shades with roles writing, ready, displayed. Each pixel pulse writes the writing bank at its row-major index; `(159, 143)` completes a frame. A written bank is never scanned. |
| DSP-R5 | **Swap**: the displayed bank changes only at raster origin `(0, 0)` and only if the ready bank holds a *fresh* frame (completed since the last swap); ready and displayed exchange. A completion makes the writing bank ready; a still-fresh previous ready frame is **dropped**. An origin with nothing fresh **repeats**. A completion in the origin cycle is taken by that origin. No output frame mixes two source frames. |
| DSP-R6 | **Blank and LCD off**: the window is white before the first frame. With LCDC.7 low no ready frame is fresh: a frame completing with the LCD off is discarded that cycle even if the LCD turns on next cycle and whether or not an origin coincides (invalidation beats freshness; the completion pulse is still reported). The first origin with the LCD off blanks the window (border unchanged) until a frame completed with the LCD on is swapped in. LCD off ending before the next origin keeps the frame. |
| DSP-R7 | **Reset** blanks, returns the raster to the origin, resets roles, clears the pin and restarts frame IDs; store contents are untouched. |

**Rates.** PPU 70,224 dots = 16.742 ms (59.73 Hz); VGA 420,000 clocks =
16.8 ms. About one PPU frame in 290 (every 4.9 s) is dropped; repeats occur
only while nothing new completes. Two banks would force tearing or half
rate.

## Frame snapshot

The host reads one complete **displayed** frame (store shades, not an
electrical VGA capture) through a pin and a byte port carried by the
[UART loader](../uart/HAS.md#frame-snapshot).

| ID | Requirement |
| --- | --- |
| SNP-R1 | **Identity**: a 32-bit count of completions since reset, first = 1 (wraps after 2^32, over two years). LCD-off completions are numbered but never shown, so ID gaps count dropped or discarded frames. A swap gives the displayed bank the newest completion's ID. |
| SNP-R2 | **Pin** while the display is valid pins the displayed bank and ID; a second pin keeps the original; a pin while not valid (before the first frame, after LCD-off blank, in reset) does nothing. A pin in an origin cycle holds the frame shown before it. |
| SNP-R3 | **While pinned** the pinned bank stays displayed and unwritten: a would-be swap repeats instead (the ready frame stays fresh), so the picture freezes (about 0.55 s per record at 115200 baud) while the console runs. Completions still exchange writing and ready banks and drop fresh frames (about 59.7 per second of pin). An LCD-off origin blanks (`display_valid_o` low) without unpinning; the pinned bank and ID stay readable. The snapshot is the last complete frame displayed before the pin. |
| SNP-R4 | **Release** unpins; a release in an origin cycle lets that origin swap. Releasing unpinned is harmless. |
| SNP-R5 | **Read port**: a request is accepted when ready; a header byte answers one clock after acceptance, a pixel byte after four store reads taken only in clocks the scanout does not consume (at least 320 of every 800), so VGA output is unchanged and a pixel byte takes at most about 500 clocks. A read while unpinned answers `$00`. Reset drops a request. |

Record (5,768 bytes, read while pinned):

| Offset | Content |
| --- | --- |
| 0, 1 | Magic `$4E $4D` (`"NM"`). |
| 2 | Version `$01`. |
| 3 | `[1:0]` pinned bank (0-2); `[7]` **on screen** (display valid when this byte was read; once low, low until release); `[6:2]` zero. |
| 4-7 | Frame ID, LSB first. |
| 8-5,767 | 23,040 shades row-major (`y * 160 + x`), pixel `4m + j` in bits `[2j+1:2j]` of byte `8 + m`; shade after BGP/OBP, 0 lightest. |

## Interface

[`n2m_display`](../../../../src/nand2mario/rtl/video/n2m_display.sv):

| Port | Dir | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | in | 25 MHz, active-high synchronous. |
| `lcd_enable_i` | in | PPU `lcd_enable_o` (LCDC.7), sampled every edge. |
| `pixel_valid_i`, `pixel_shade_i[1:0]`, `pixel_x_i[7:0]`, `pixel_y_i[7:0]` | in | PPU [pixel stream](../video/HAS.md#interface): one-cycle pulses in raster order, any gaps. |
| `vga_red_o`, `vga_green_o`, `vga_blue_o` `[3:0]` | out | 4:4:4 RGB, zero in blanking. |
| `vga_hsync_o`, `vga_vsync_o` | out | Active-low, delayed with RGB. |
| `pixel_start_o` | out | One clock with output `(0, 0)`, two clocks after the origin. |
| `frame_complete_o`, `frame_swapped_o`, `frame_dropped_o`, `frame_repeated_o` | out | Registered one-cycle pulses the cycle after the edge that applied the event; a drop accompanies its completion. |
| `display_valid_o` | out | Displayed bank holds a complete frame. |
| `snapshot_pin_i`, `snapshot_release_i` | in | One-cycle requests, never together. |
| `snapshot_pinned_o` | out | A frame is pinned. |
| `snapshot_request_i` (`valid`, `offset[12:0]`), `snapshot_ready_o` | in, out | Accepted when both high; `offset < 5768`. |
| `snapshot_response_o` (`valid`, `data[7:0]`) | out | One per request, in order, one outstanding. |

## Architecture

Modules: `n2m_snapshot_pkg` (record facts, ID, offset and port types,
`snapshot_header_byte`, `snapshot_range_valid`; shared with the
[UART loader](../uart/HAS.md#architecture)), `n2m_display_pkg` (geometry,
window, register structs, `frame_index`, `shade_rgb`), `n2m_frame_bridge`,
`n2m_frame_ram`, `n2m_vga_scanout`, `n2m_frame_snapshot` and the top
`n2m_display`.

**Frame bridge.** `frame_bridge_state_t`: `write_bank`, `ready_bank`,
`display_bank` (reset 0, 1, 2), `ready_fresh`, `display_valid`, `pinned`,
32-bit `frame_count` and `display_id`. Per cycle:

1. `complete = pixel_valid_i && x == 159 && y == 143`.
2. On `complete`: `dropped = ready_fresh` (registered); write and ready exchange; `ready_fresh = 1`; `frame_count++`.
3. `lcd_enable_i` low clears `ready_fresh`.
4. Release clears `pinned`; pin sets it when `display_valid` (registered).
5. On `vga_frame_start_i`: LCD off → `display_valid = 0`; else fresh and not pinned → ready and display exchange, `display_id = frame_count`, `ready_fresh = 0`, `display_valid = 1`, `swapped`; else `repeated = display_valid`.

A fresh frame is always the newest completion, so no per-bank ID is
stored. Assertions: roles distinct, display bank and ID change only at the
origin and never while pinned, no display-bank write, pin and release
exclusive, pixels in frame.

**Frame store.** `g_banks[k]` is `n2a_sdp_ram #(2, 32768)` (23,040 used)
written when `write_bank_i == k`; all banks read each edge and
`read_bank_q` selects (the writing bank's collision is never selected). On
the 10M50 each bank is 8 M9K, 24 in all (13 %).

**Scanout.** `scanout_address_t` avoids a divider: `column`/`repeat_x`
count inside `80 <= x < 560` and `line_base`/`repeat_y` (`+= 160`) inside
`24 <= y < 456`, so `read_index = line_base + column`.

| Stage | Edge `t+1` | Edge `t+2` |
| --- | --- | --- |
| Timing | `in_image`, `visible`, `hsync`, `vsync`, `frame_start` | `hsync`, `vsync`, `frame_start` → `pixel_start_o` |
| Pixel | Store read of `read_index(t)` | `rgb`: blank if not visible, border outside image, else `shade_rgb(display_valid ? shade : 0)` |

`read_busy_o` is the unregistered `in_image`: only those reads are
consumed.

**Snapshot reader.** `ready = !busy`. Unpinned (checked first): `$00` next
cycle; offset below 8: `snapshot_header_byte(offset, bank, display_valid, id)`
next cycle; else `index = 4 * (offset - 8)` and each cycle with
`issued < 4` and `scan_busy_i` low reads `index + issued`, the shade landing
a cycle later in bits `[2c+1:2c]`. Assertions: reads only while pinned and
scanout idle, ranges, one outstanding.

**Composition.** One 15-bit 2:1 mux gives the reader the read index when
`read_enable`; the bank is always the scanout's. Assertions: write and read
banks differ; the reader never takes a consumed cycle.


## Files

| Path | Role |
| --- | --- |
| [`rtl/video/`](../../../../src/nand2mario/rtl/video/) `n2m_display*`, `n2m_frame_*`, `n2m_snapshot_pkg`, `n2m_vga_scanout` | RTL |
| Common [`n2a_vga_timing.sv`](../../../../src/common/rtl/n2a_vga_timing.sv), [`n2a_sdp_ram_portable.sv`](../../../../src/common/rtl/n2a_sdp_ram_portable.sv) | Shared blocks |
| [`dv/video/display_model.py`](../../../../src/nand2mario/dv/video/display_model.py) | Model ([DV](DV.md)) |
| Offline [snapshot decoder](../../../tools/n2m-board/SPEC.md#frame-snapshot) | PNG/GIF from records |
