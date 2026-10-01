# Common VGA raster timing microarchitecture

## Selected structure

`n2a_vga_timing` contains one horizontal counter and one vertical counter,
each an `N2A_DFF_RST` register whose next value is computed in one blocking
`always_comb` block. Horizontal wrap increments the vertical counter;
final-line wrap returns both counters to zero. Synchronous active-high reset
also returns both counters to zero. The rollover, hold, and reset timing and
the combinational outputs are unchanged from the former single clocked process.

All public outputs are combinational functions of the current counters and
parameters. The block has no pipeline, generated clock, clock enable, RAM, or
consumer-specific pixel path. A consumer that needs registered RGB or storage
latency aligns that policy outside this block.

## Coordinate and segment mapping

For either axis, positions map in this order:

```text
0 ... VISIBLE-1 | FRONT_PORCH | SYNC | BACK_PORCH | wrap to 0
```

Visibility is the Cartesian intersection of the two visible segments. Sync is
asserted only in its segment, using the configured active level. Boundary
events are direct equality tests against zero or the final total coordinate
and are gated low by `reset_i`.

## Parameters and defensive elaboration

The default parameters encode `800 x 525` total timing with a `640 x 480`
visible area and active-low sync. Derived implementation widths use defensive
minimum totals only so malformed parameter sets remain syntactically valid
long enough for their `N2A_ASSERT_PARAM` time-zero `$fatal` diagnostics
(labels `g_invalid_horizontal_timing`, `g_invalid_vertical_timing`,
`g_invalid_horizontal_width`, `g_invalid_vertical_width`). Those defensive
dimensions do not expand the supported configuration space.

Every visible, porch, and sync segment is positive. Exact derived coordinate
widths are part of the public contract and prevent silent coordinate
truncation. Counter comparisons cast final coordinates to those proven widths.

## Reset and output timing

Reset is sampled on `clk_i`. Following a reset edge, the coordinate is zero,
sync is idle for the default mode, and visibility is asserted. Start/end event
outputs remain low whenever `reset_i` itself is high. Once reset is low, the
zero coordinate produces the first line and frame start pulses; every
subsequent rising edge advances exactly one coordinate.

## Source mapping

| Contract | Path |
| --- | --- |
| RTL | `src/common/rtl/n2a_vga_timing.sv` |
| Short-frame behavioral fixture | `src/common/dv/vga/n2a_vga_timing_short_fixture.sv` |
| Exact Python oracle | `src/common/dv/vga/test_vga_timing.py` |
| Invalid-parameter probes | `src/common/dv/vga/n2a_vga_timing_invalid_*_fixture.sv` |
| Declarative targets | `cfg/targets.json` targets beginning `common_vga_timing` |
