# nand2doom indexed-framebuffer video verification plan

## Strategy

All targets use Verilator and cocotb 2.1.0 at the repository-default 25 MHz.
Every test body runs in both bank geometries: the `n2d_framebuffer_vga*`
targets elaborate `FULL_WIDTH=1` and the `n2d_framebuffer_vga_half*` targets
`FULL_WIDTH=0`. A Python bank model holds each bank as the displayed 320x200
index image: a half-width write stores only bytes 0 and 2 and fills both
source pixels each represents. The model independently computes read-first
responses, the known-pattern pixel index, RGB444 palette values, VGA segment
boundaries, 2x scaling, borders, and CRC32. Tests access only public RTL
ports and keep all generated output below `workdir/`.

## Focused contract

`n2d_framebuffer_vga` and `n2d_framebuffer_vga_half` are the fast edit-loop
targets, seeded with `32` and bounded to 128 cycles. They check:

- reset front bank zero, no swap pending, and black RGB output;
- full-word and individual-byte back-bank writes with read-first responses
  against the model, including half-width odd-byte dropping and read doubling;
- the last active word and the zero-reading, write-ignoring reserved tail;
- a write presented on the read-only front view changing nothing;
- inactive palette RGB444 write/read with ignored upper entry bits;
- palette commit and swap request both pending before the next vertical
  blank, and a write while the swap is pending still targeting the back bank.

## Actual-frame contract

`n2d_framebuffer_vga_frame` and `n2d_framebuffer_vga_half_frame` are seeded
with `32`, bounded to 2,300,000 cycles and a 600-second wall timeout. Each
writes all 16,000 image words of the back bank through the public 32-bit CPU
port and all 256 inactive palette entries through the public palette port.
Source pixel `(x, y)` receives index `(3*x + 5*y) mod 256`; palette index `i`
maps to red=`i[7:4]`, green=`i[3:0]`, and blue=red XOR green.

Posted-write ordering: the last image word is rewritten on the same clock as
the swap request, with a palette commit, and word zero is rewritten twice on
the following clocks while the swap is pending. The swap must happen exactly
at the first vertical-blank line (public coordinates `(799, 479)` on the flip
edge, pending held every clock before it), the palette must flip with it, and
front-view reads must return all of those writes.

The test then observes one real 800x525 frame. Every cycle checks aligned
coordinates, visibility, active-low sync windows, frame events, border black,
the 2x source mapping, and RGB444. CRC32 is accumulated over each 12-bit RGB
value encoded as two big-endian bytes across all 420,000 raster clocks. The
fixed expected CRC is `0xc3aeaaef` at full width and `0x39e9750f` at half
width, where each stored pixel spans four output pixels.

Back-bank invisibility: words at row, lane and image-end boundaries of the new
back bank are then rewritten; back reads return the new values, front-view
reads return the old ones, and a second complete frame must reproduce the
same CRC. A final swap exposes the rewritten bank through the front view.

Warm-reset black: all 256 entries of inactive palette bank 0 are then written
white and reset is pulsed for one clock. Reset makes bank 0 active again over
the retained front image, yet no commit has taken effect, so every output
pixel must be black through the first two image lines (1,280 visible image
pixels). Palette entries never written since reset are undefined and no test
reads them.

## Swap and palette vertical-blank contract

`n2d_framebuffer_vga_vblank` and `n2d_framebuffer_vga_half_vblank` (seed `32`,
1,800,000 cycles) arm a swap and a palette commit on the same clock one clock
before, exactly on, and one clock after the first vertical-blank clock. Both
must stay pending together and flip on the same edge: one clock later, on
that clock, and one raster later respectively.

## Limits

These tests prove portable RTL behavior and embedded-memory isolation, not
Quartus M9K packing, board pins, 25 MHz monitor tolerance, physical display
quality, or a renderer. FPGA resource/timing evidence and physical
observation remain separate.

The [native state-qualified rendering gate](../platform/DV.md#native-performance-harness)
selects full or half geometry explicitly. Half pixels are independently projected
from the hash-pinned full baseline; both geometries retain all state, compiled
call/mode and zero swap-guard checks. This no-input verification workload does
not replace production input assertions or timing-faithful FPS measurement.
