# Common VGA raster timing

`n2a_vga_timing` generates raster coordinates, blanking, sync levels and
boundary events, separate from framebuffer, pixel format, palette, clock
generation and pins. Consumers: nand2mario display, nand2doom framebuffer
scanout, nand2linux display, nand2tetris `hack_vga` and the common composition
smoke (not the nand2fabric mesh); each keeps scaling, buffering and output in a
thin wrapper ([inventory](../README.md#candidate-classification)).

## Interface

`clk_i` advances one position per rising edge (normally 25 MHz). `reset_i` is
synchronous active high: a reset edge sets position `(0, 0)`; boundary events
are low while `reset_i` is high, while sync and visibility describe position 0.

Each axis has four positive segment lengths `*_VISIBLE`, `*_FRONT_PORCH`,
`*_SYNC`, `*_BACK_PORCH` summing to its total. `H_COORD_WIDTH` and
`V_COORD_WIDTH` must equal `$clog2` of the totals. `H_SYNC_ACTIVE` and
`V_SYNC_ACTIVE` set the asserted level. Defaults: 640x480 at about 60 Hz from
25 MHz.

| Axis | Visible | Front | Sync | Back | Total | Active |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Horizontal | 640 | 16 | 96 | 48 | 800 clocks | low |
| Vertical | 480 | 10 | 2 | 33 | 525 lines | low |

| Output | Contract for the current position |
| --- | --- |
| `pixel_x_o`, `pixel_y_o` | Zero-based coordinates across the whole raster, including blanking. |
| `visible_o` | Both coordinates within their visible segments. |
| `hsync_o` | `H_SYNC_ACTIVE` from `VISIBLE+FRONT_PORCH` for `SYNC` clocks; inverse otherwise. |
| `vsync_o` | `V_SYNC_ACTIVE` for the vertical sync lines. |
| `line_start_o` / `line_end_o` | One clock at horizontal 0 / `H_TOTAL-1`. |
| `frame_start_o` / `frame_end_o` | One clock at `(0, 0)` / `(H_TOTAL-1, V_TOTAL-1)`. |

Any zero segment or wrong coordinate width terminates simulation at time zero
(`N2A_ASSERT_PARAM` labels `g_invalid_horizontal_timing`,
`g_invalid_vertical_timing`, `g_invalid_horizontal_width`,
`g_invalid_vertical_width`). Clock generation and tolerance against the nominal
25.175 MHz mode are consumer policy.

## Architecture

One horizontal and one vertical counter, each `N2A_DFF_RST` with next values
in one `always_comb`: horizontal wrap increments vertical, the final position
wraps both, reset zeroes both. Every output is a combinational function of the
counters: positions map `0..VISIBLE-1 | FRONT_PORCH | SYNC | BACK_PORCH`, and
events are equality tests gated low by `reset_i`. Defensive minimum totals keep
malformed parameter sets elaborating until their diagnostics fire. No pipeline,
generated clock, clock enable, RAM, pixel input, RGB, CDC, PLL or pin mapping;
consumers align registered RGB or storage latency outside the block.

## Files

| Path | Role |
| --- | --- |
| `src/common/rtl/n2a_vga_timing.sv` | RTL |
| `src/common/dv/vga/n2a_vga_timing_short_fixture.sv` | Short-frame fixture |
| `src/common/dv/vga/test_vga_timing.py` | Python oracle |
| `src/common/dv/vga/n2a_vga_timing_invalid_*_fixture.sv` | Invalid-parameter probes |
| `cfg/targets.json` `common_vga_timing*` | Targets |
