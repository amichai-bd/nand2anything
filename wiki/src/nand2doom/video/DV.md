# nand2doom indexed-framebuffer video verification plan

Banking coverage checks all four unaligned byte rotations, masks, old-data
write responses, and the `0xffff` non-wrapping boundary. Before the complete
frame check, selected words at row/bank/tail boundaries are corrupted using
full writes and restored using unaligned individual byte strobes. CPU
readback and the unchanged full-frame CRC prove both physical framebuffer
copies receive those partial writes coherently.

## Strategy

Both targets use Verilator and cocotb 2.1.0 at the repository-default 25 MHz.
The Python model independently computes row-major source addresses, the
known-pattern pixel index, RGB444 palette values, VGA segment boundaries, 2x
scaling, borders, and CRC32. Tests access only public RTL ports and keep all
generated output below `workdir/`.

## Focused contract

`n2d_framebuffer_vga` is the fast edit-loop target, seeded with `32` and
bounded to 128 cycles. It checks:

- full-word and individual-byte framebuffer writes and synchronous readback;
- last active pixels, a request crossing offset 63,999, and reserved-tail
  zero/ignore behavior;
- inactive palette RGB444 write/read with ignored upper entry bits;
- commit-pending state before the next vertical blank;
- reset bank selection and black RGB output.

## Actual-frame contract

`n2d_framebuffer_vga_frame` is seeded with `32`, bounded to 900,000 cycles and
a 180-second wall timeout. It writes all 64,000 active framebuffer bytes
through the public 32-bit CPU port and all 256 inactive palette entries through
the public palette port. Source pixel `(x, y)` receives index
`(3*x + 5*y) mod 256`; palette index `i` maps to red=`i[7:4]`, green=`i[3:0]`,
and blue=red XOR green.

After requesting a palette commit, the test proves that pending status clears
and the active bank changes only at vertical blank. It then observes one real
800x525 frame. Every cycle checks aligned coordinates, visibility, active-low
sync windows, frame events, border black, the 2x source mapping, and RGB444.
CRC32 is accumulated over each 12-bit RGB value encoded as two big-endian
bytes across all 420,000 raster clocks. The fixed expected CRC is
`0xc3aeaaef`. The next cycle must be the following aligned frame start.
The test then writes source byte 5 at its first scan fetch, checking CPU
read-first response and identical old RGB for output `(10,40)`/`(11,40)`.
The next vertically duplicated line must display the new byte for both
pixels, and software readback must agree. This exercises both replicated
views and pair retention during a same-address write without changing the
frame CRC oracle or the two-cycle pipeline.

## Limits

These tests prove portable RTL behavior and embedded-memory isolation, not
Quartus M9K packing, board pins, 25 MHz monitor tolerance, physical display
quality, a renderer, or software-driven tearing. FPGA resource/timing evidence
and physical observation remain separate issues.
