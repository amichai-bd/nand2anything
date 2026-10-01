# Common VGA raster timing verification plan

## Strategy

The `common_vga_timing` cocotb target instantiates a shortened `8 x 6` total
raster at 25 MHz. Its visible area is `4 x 3`; horizontal sync is active high
and vertical sync is active low so one run proves both polarity choices. An
independent Python oracle calculates expected outputs from segment boundaries
for every one of the 48 positions, then checks the next origin after wrap.

The test is deterministic with seed 9, bounded to 49 checked positions and a
20 microsecond cocotb timeout, and keeps generated output under `workdir/`
through the repository builder.

## Behavioral coverage

| Requirement | Check |
| --- | --- |
| Coordinates | Compare both public coordinates at every position of one complete frame. |
| Visible boundary | Compare the Cartesian visible-region predicate at every position. |
| Sync windows | Compare every active and idle clock for an active-high horizontal and active-low vertical configuration. |
| Line events | Require one start at coordinate zero and one end at coordinate seven on each of six lines. |
| Frame events | Require one start at `(0,0)`, one end at `(7,5)`, and no extra pulses. |
| Counter wrap | After the complete frame, require the next observed position and events to be the next frame origin. |
| Reset | Hold synchronous reset over two rising edges, then begin the oracle at the specified origin. |

The `common_vga_timing_640x480` native compile target elaborates the production
defaults and treats every Verilator warning as a failure.

## Configuration failures

Four native probes compile warning-clean and then must fail at time zero with
their matching diagnostic:

| Target | Invalid configuration | Required diagnostic |
| --- | --- | --- |
| `common_vga_timing_invalid_horizontal` | horizontal front porch is zero | `horizontal segments must be at least 1` |
| `common_vga_timing_invalid_vertical` | vertical front porch is zero | `vertical segments must be at least 1` |
| `common_vga_timing_invalid_h_width` | horizontal width cannot encode the total | `H_COORD_WIDTH must equal $clog2(H_TOTAL)` |
| `common_vga_timing_invalid_v_width` | vertical width cannot encode the total | `V_COORD_WIDTH must equal $clog2(V_TOTAL)` |

## Limits

The focused test proves raster timing, not framebuffer latency, RGB values,
clock-domain transfer, nominal VGA monitor tolerance, Quartus synthesis, or
physical DE10-Lite output. Each consumer owns those integration checks.
