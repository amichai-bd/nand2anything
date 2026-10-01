# nand2doom indexed-framebuffer video microarchitecture

## Storage and software ports

`n2d_framebuffer_vga` owns four interleaved `16,384 x 8` byte banks. The
CPU/host side rotates four adjacent bytes across those banks, giving each
bank one synchronous read/write access even for unaligned requests. Registered
lane rotation and validity restore the requested 32-bit order after the edge.
Only offsets 0 through 63,999 are live pixels. Per-lane bounds checks force the
reserved tail to zero and prevent a request at the end of the active image from
wrapping into another pixel. A same-clock read and write is read-first.

Each bank is physically replicated into two identical RAMs, one for software
OLD_DATA readback and one for scanout, through the
[common memory contracts](../../common/memory/SHARED_CONTRACTS.md): the
software copy `g_framebuffer[b].u_cpu_ram` is a single-port `n2a_sync_ram`
(its read address is the write address) and the scan copy
`g_framebuffer[b].u_scan_ram` is a simple-dual-port `n2a_sdp_ram`, both
16,384x8. Every write updates both; there remains exactly one logical
framebuffer. This preserves read-first
behavior on MAX 10 M9K without a new software latency or a second frame.
The [FPGA MAS](../fpga/MAS.md) owns packing and resource evidence.

Each bank's scan copy has a read-only scanout port. It reads the same row
from all banks and selects the registered byte lane. Reads run unconditionally
on the system clock to preserve single-clock OLD_DATA inference. The source
address is `((output_y - 40) >> 1) * 320 + (output_x >> 1)` and stays the same
for each even/odd output-column pair. Lane selection changes on even columns
within lines 40 through 439. A delayed fetch flag selects that registered
RAM byte for the first pixel, then an eight-bit hold register retains the
same byte for the second pixel. Thus a same-address CPU write cannot split
a horizontal pair, despite unconditional physical reads. Border values are
masked by the output pipeline.
Vertically duplicated lines reread the same source row. The RAM instances
have no reset or initialization; reset-black behavior comes from the output
pipeline.

Software-port bookkeeping, palette control, the two-stage pixel pipeline and
the frame counter are packed register structs with blocking next-state logic
and one common register macro each. The palette is a reset-cleared flop array
whose next image is computed combinationally (the addressed entry's 8-bit and
4-bit lanes replaced under their strobes) and registered per bank with the
common array macro; the reset sweep keeps priority over writes.

Two `256 x 12` RGB444 palette banks reset to black. Software reads and writes
only the bank opposite `active_palette_bank_o`. The low two byte strobes update
bits 7:0 and 11:8 respectively. A commit request is retained until horizontal
coordinate zero of vertical line 480, the first vertical-blank line. A request
on that exact clock also swaps. This boundary occurs after all active pixels,
so one active frame cannot mix palette banks.

## Timing and pipeline

The common `n2a_vga_timing` instance runs directly from the 25 MHz system
clock with its production 640x480 defaults. No generated clock or clock enable
exists. Its raster is 800 clocks by 525 lines with active-low syncs.

Scanout has two fixed stages:

1. synchronous indexed-pixel fetch from the framebuffer;
2. synchronous RGB444 lookup from the active palette.

Coordinates, visibility, syncs, frame start, and frame end pass through two
matching registers. RGB is forced black unless the aligned position is within
the 640x400 image rectangle. Therefore output lines 0 through 39 and 440
through 479 are black borders, and all blanking positions are black. Each
source pixel appears as an aligned 2x2 square.

The 32-bit frame sequence increments when the aligned frame-start event enters
the second pipeline stage. It wraps naturally and is observational status, not
flow control.

## Reset and invariants

Reset is active-high and synchronous. It clears palette contents, palette
control, software response state, scan pipeline state, and frame sequence. It
does not clear framebuffer storage. Outputs are black and syncs idle while the
pipeline refills. A local assertion checks that the common timing block's
frame-end event always coincides with its line-end event.

The video block has no SDRAM or memory-controller interface. CPU writes may
race scan reads at one byte as allowed by the architecture, but scanout can
never consume external-memory bandwidth.

## Source map

| Contract | Path |
| --- | --- |
| Architecture | `wiki/src/nand2doom/video/HAS.md` |
| RTL | `src/nand2doom/rtl/other/n2d_framebuffer_vga.sv` |
| Python DV | `src/nand2doom/dv/video/test_n2d_framebuffer_vga.py` |
| Declarative targets | `src/nand2doom/cfg/targets.json` targets `n2d_framebuffer_vga*` |
