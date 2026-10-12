# Common VGA raster timing verification

## Strategy

`common_vga_timing` runs an `8 x 6` raster (visible `4 x 3`) at 25 MHz with
active-high horizontal and active-low vertical sync; a Python oracle checks all
48 positions and the next origin. Seed 9, 49 positions, 20 us.

## Test map

| Requirement | Check |
| --- | --- |
| Coordinates, visible region, sync windows | Compared at every position of one frame |
| Line events | One start at x=0 and one end at x=7 on each of six lines |
| Frame events | One start at `(0,0)`, one end at `(7,5)`, no extra pulses |
| Wrap | Next position and events after the frame are the next origin |
| Reset | Synchronous reset over two edges, then the oracle starts at the origin |
| Production defaults | `common_vga_timing_640x480` native compile, warnings fatal |

| Negative target | Invalid configuration | Required diagnostic |
| --- | --- | --- |
| `common_vga_timing_invalid_horizontal` | horizontal front porch zero | `horizontal segments must be at least 1` |
| `common_vga_timing_invalid_vertical` | vertical front porch zero | `vertical segments must be at least 1` |
| `common_vga_timing_invalid_h_width` | width cannot encode the total | `H_COORD_WIDTH must equal $clog2(H_TOTAL)` |
| `common_vga_timing_invalid_v_width` | width cannot encode the total | `V_COORD_WIDTH must equal $clog2(V_TOTAL)` |

Each compiles warning-clean and must fail at time zero with its diagnostic.

## Gaps

Framebuffer latency, RGB, CDC, monitor tolerance, Quartus and physical output
are each consumer's integration checks.
