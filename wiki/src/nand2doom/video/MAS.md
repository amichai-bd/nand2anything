# nand2doom indexed-framebuffer video microarchitecture

## Storage and software ports

`n2d_framebuffer_vga` has a `FULL_WIDTH` parameter and two banks. Each bank
holds `LANES` byte RAMs of 16,384 entries indexed by framebuffer word
(`address[15:2]`): four lanes holding word bytes 0 through 3 at full width,
or two lanes holding bytes 0 and 2 (the even-x pixels) at half width. A
half-width word thus stores source pixels `x` and `x + 2` of the row, and a
stored pixel's word is the same as its source pixel's word at both widths.
Only words 0 through 15,999 are live; a request at or above word 16,000 reads
zero and writes nothing. Requests are word aligned, as both the core's data
port and the debug line bridge issue them; an assertion checks it.

Each lane is physically replicated into two identical RAMs through the
[common memory contracts](../../common/memory/SHARED_CONTRACTS.md): the
software copy `g_framebuffer[k].u_cpu_ram` is a single-port `n2a_sync_ram`
(its read address is the write address) and the scan copy
`g_framebuffer[k].u_scan_ram` is a simple-dual-port `n2a_sdp_ram`, both
16,384x8, where RAM index `k` holds bank `k / LANES`, lane `k % LANES`. Every write updates both copies of its lane. This gives read-first
software reads and an independent scan read port without a new software
latency. The full-width geometry has 16 such RAMs; the half-width geometry
has 8, the same embedded memory as one full-width bank. The
[FPGA MAS](../fpga/MAS.md) owns packing and resource evidence.

A write enables a lane when the request is a back-bank write, the lane's
byte strobe is set and the word is live. The back bank is the one opposite
the registered front bank; a front-view request selects the front bank for
its read and never writes. The registered response selects the bank and, for
each response byte, lane `i` at full width or lane `i / 2` at half width, so
a half-width read returns each stored pixel in both bytes it represents.

The scan copy reads the raster word `(((output_y - 40) >> 1) * 320 +
(output_x >> 1)) >> 2` on every clock. A registered lane select, the source
pixel's low two address bits at full width or bit 1 at half width, picks the
byte of the front bank's scan copy after the edge. Because the CPU never
writes the front bank, scanout has no read/write collision and needs no pixel
hold register. Border values are masked by the output pipeline. The RAM
instances have no reset or initialization; reset-black behavior comes from
the output pipeline.

The bank-control register holds the front bank and a swap-pending flag. A
swap request is retained until the first vertical-blank line, where the front
bank toggles and pending clears; a request on that clock also toggles. A
write accepted on the toggle clock uses the old front bank, so it lands in
the bank that becomes visible.

Software-port bookkeeping and bank control, palette control, the two-stage
pixel pipeline and the frame counter are packed register structs with blocking next-state logic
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

1. synchronous indexed-pixel fetch from the front bank;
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
control, software response state, the front bank (bank 0) and swap pending,
scan pipeline state, and frame sequence. It does not clear framebuffer
storage. Outputs are black and syncs idle while the
pipeline refills. A local assertion checks that the common timing block's
frame-end event always coincides with its line-end event, and another that
every framebuffer request is word aligned.

The video block has no SDRAM or memory-controller interface, so scanout can
never consume external-memory bandwidth.

## Source map

| Contract | Path |
| --- | --- |
| Architecture | `wiki/src/nand2doom/video/HAS.md` |
| RTL | `src/nand2doom/rtl/other/n2d_framebuffer_vga.sv` |
| Python DV | `src/nand2doom/dv/video/test_n2d_framebuffer_vga.py` |
| Declarative targets | `src/nand2doom/cfg/targets.json` targets `n2d_framebuffer_vga*` (full width) and `n2d_framebuffer_vga_half*` (half width) |
