# Common VGA raster timing architecture

## Purpose and consumers

`n2a_vga_timing` generates project-neutral raster coordinates, blanking state,
sync levels, and boundary events. It separates scan timing from framebuffer,
pixel-format, palette, clock-generation, and board-pin policy.

Named consumers are nand2mario display integration #49, nand2doom indexed
framebuffer scanout #32, nand2linux display integration after its shell
milestone, and common composition smoke #18 (not the nand2fabric mesh). Each consumer supplies pixels and
keeps scaling, buffering, and physical output in a thin project wrapper.

## Clock and reset

`clk_i` advances one raster position per rising edge and normally runs at the
repository-default 25 MHz. `reset_i` is active high and synchronous. A reset
edge places the current position at `(0, 0)`. Boundary-event outputs are low
while `reset_i` is asserted; sync and visibility still describe position zero.

## Parameters

The horizontal and vertical axes each have four positive unsigned segment
lengths: `*_VISIBLE`, `*_FRONT_PORCH`, `*_SYNC`, and `*_BACK_PORCH`. Their sums
are the horizontal and vertical totals. Every segment must be at least one
clock or line. `H_COORD_WIDTH` and `V_COORD_WIDTH` must equal the ceiling base-2
logarithm of their respective totals.

`H_SYNC_ACTIVE` and `V_SYNC_ACTIVE` select the asserted sync level. Defaults
describe standard 640x480 timing at approximately 60 Hz from a 25 MHz pixel
clock:

| Axis | Visible | Front porch | Sync | Back porch | Total | Active level |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Horizontal | 640 | 16 | 96 | 48 | 800 clocks | low |
| Vertical | 480 | 10 | 2 | 33 | 525 lines | low |

Clock generation and tolerance relative to the nominal 25.175 MHz VGA mode are
consumer and FPGA-wrapper policy; this block divides or synthesizes no clock.

## Outputs and cycle contract

| Output | Contract for the current raster position |
| --- | --- |
| `pixel_x_o`, `pixel_y_o` | Zero-based coordinates across the complete raster, including blanking. |
| `visible_o` | High exactly when both coordinates are within their visible segments. |
| `hsync_o` | `H_SYNC_ACTIVE` from horizontal `VISIBLE+FRONT_PORCH` through the following `SYNC` clocks; inverse otherwise. |
| `vsync_o` | `V_SYNC_ACTIVE` for the equivalent vertical sync lines; inverse otherwise. |
| `line_start_o` | One clock at horizontal coordinate zero on every active-reset-free line. |
| `line_end_o` | One clock at horizontal coordinate `H_TOTAL-1`. |
| `frame_start_o` | One clock at coordinate `(0, 0)`. |
| `frame_end_o` | One clock at `(H_TOTAL-1, V_TOTAL-1)`. |

At each non-reset rising edge, horizontal position advances. Horizontal wrap
advances vertical position, and the final position wraps both axes to zero.

## Configuration failures

Simulation terminates with an actionable diagnostic when any segment is zero
or either coordinate width differs from the required total width. Supported
configurations therefore represent every raster coordinate without truncation.

## Exclusions

The block has no pixel input or RGB output, framebuffer, palette, renderer,
scaler, storage latency, clock-domain crossing, PLL, DE10-Lite pin mapping, or
Quartus-generated model.

## Owned documents

- [Microarchitecture](MAS.md)
- [Verification plan](DV.md)
- [Common inventory](../README.md#candidate-classification)
- [RTL BKM](../../../bkm/bkm_rtl.md)
