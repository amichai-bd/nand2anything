# nand2doom indexed-framebuffer video architecture

## Purpose

nand2doom presents a 320x200 framebuffer with one eight-bit palette index
per pixel, stored at half horizontal resolution on the DE10-Lite. It does not
use character cells, glyph RAM, a text renderer, or a font path. A
programmable palette converts each index to four-bit red, green, and blue VGA
outputs.

The video block consumes the common VGA raster timing contract but owns all
nand2doom image geometry, framebuffer storage, palette state, scaling, border
policy, and software-visible video control.

## Framebuffer and palette

The framebuffer is double-buffered: two on-chip banks each hold a complete
image. Software draws a frame into the back bank while VGA scans the front
bank, then requests a swap. The swap takes effect at the next vertical-blank
boundary, so a displayed frame never mixes two images and never tears. The
CPU and host address one 320x200 row-major index image, `address = y * 320 +
x`, through a 64 KiB window; offsets 64,000 through 65,535 are reserved and
read as zero.

| Geometry | Bank contents | Board | Embedded RAM |
| --- | --- | --- | --- |
| Full width | 320x200 indices per bank | DE2-115 | two 64,000-byte banks |
| Half width | 160x200 indices per bank | DE10-Lite | two 32,000-byte banks, the size of one full-width image |

A geometry parameter on each board top selects the bank geometry; the
portable platform defaults to full width. At half width a bank stores only
even-x pixels: a write to an odd-x byte is dropped and a write to an even-x
byte stores the pixel that is displayed for both `x` and `x + 1`. Within a
32-bit word that is bytes 0 and 2, each under its own byte enable. A read of
any byte returns the stored pixel displayed at that position, so reads always
see a 320-wide image with each half-width pixel doubled. Scanout shows each
stored pixel for two source pixels, keeping the same 640x400 centered display.

The framebuffer request presents a word-aligned 16-bit byte offset, 32-bit
write data, four byte strobes, and a front-view select. It is always ready and
returns exactly one response on the clock after every accepted request. Writes
and ordinary reads use the back bank; reads are read-first relative to writes
on the same request. A front-view request reads the bank being scanned and
never writes. The front bank therefore cannot change while it is displayed.

A swap request is a one-clock pulse. It is retained until horizontal
coordinate zero of line 480, the first vertical-blank line, where the banks
exchange roles; a request on that exact clock also swaps. Status exposes the
front bank and whether a swap is pending. A write accepted before the swap
takes effect belongs to the bank that becomes visible; software waits for the
pending flag to clear before drawing the next frame.

Software stores complete without waiting: the port is always ready and its
one-clock response lands in the core's memory-completion slot, so the core
never holds for a framebuffer store and no write buffer is needed. Stores,
reads and swap requests take effect in program order.

The [memory-resource budget](../memory/HAS.md#de10-lite-embedded-memory-budget)
selects half width on the DE10-Lite, where two full-width banks do not fit.

Palette indices select twelve-bit RGB444 values. Software writes the inactive
256-entry palette bank through 32-bit entries whose low twelve bits are
`{red[3:0], green[3:0], blue[3:0]}` and whose upper bits read zero. A commit
request swaps active and inactive banks only at the next vertical-blank
boundary, making a palette update atomic to complete displayed frames. The
displayed image is black from reset until the first commit takes effect.
Palette storage is not cleared by reset: an entry not written since reset
reads an undefined value, so software writes every entry of a bank before
committing it, as the Doom platform does (all 256 entries per upload).

The palette request addresses one entry by its eight-bit index, is always
ready, and returns one response on the following clock. Byte strobes zero and
one update the stored twelve bits; strobes two and three have no stored bits.
Readback always names the inactive bank. `palette_commit_i` is a one-clock
request pulse. Status exposes the active bank and whether a commit is pending.
A palette commit and a framebuffer swap pending at the same vertical-blank
boundary take effect on the same clock. Requests armed on the same clock are
therefore always taken at the same vertical blank; the platform arms both
from one register write so a frame and its palette are never shown apart.

## VGA timing and scaling

The pixel clock is the 25 MHz system clock. The raster uses 800 total clocks by
525 total lines:

| Dimension | Active | Front porch | Active-low sync | Back porch | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Horizontal | 640 | 16 | 96 | 48 | 800 |
| Vertical | 480 | 10 | 2 | 33 | 525 |

At exactly 25 MHz this is approximately 59.52 frames per second. Source pixel
`(x, y)` is displayed as the 2x2 output square beginning at `(2*x, 40+2*y)`,
producing 640x400 image pixels with 40 black lines above and below. Porch,
sync, and border pixels drive RGB zero. Sync timing continues even when the
framebuffer is being modified.

The scan port reads the raster word on every clock and selects the source
byte for the current output pixel. The front bank is immutable during scanout,
so duplicated pixels need no hold register. Repeated horizontal and vertical
reads stay in embedded RAM and consume no SDRAM bandwidth. An implementation pipeline delays RGB, active indication,
and sync together so the externally observed coordinates remain aligned.
The implemented pipeline is exactly two 25 MHz clocks: one synchronous
front-bank read followed by one synchronous palette block-RAM read. Coordinates,
visibility, syncs, and frame events carry that same delay. There is no derived
pixel clock or pixel enable; each 25 MHz rising edge advances one VGA raster
position.

## Interfaces and ownership

| Interface | Direction from video | Contract |
| --- | --- | --- |
| CPU/host framebuffer port | input/output | Uncached back-bank word request with byte enables, front-bank read view, and one completion. |
| Bank control | input/output | Swap request pulse, front bank, and swap pending. |
| Palette/control port | input/output | Inactive-bank entries, palette commit, status, and frame counter. |
| VGA | output | RGB444, active-low HSYNC, and active-low VSYNC. |
| Frame observation | output | Frame-start/frame-complete pulse and displayed-frame sequence for DV. |

The [platform](../platform/HAS.md#address-map) owns the windows. The common VGA
block owns only counters and sync timing; it contains no nand2doom pixel memory
or palette policy.

## Verification obligations

Focused Python/Verilator tests cover both geometries: linear address
boundaries, every byte lane, half-width odd-byte dropping and read doubling,
reserved-tail zero/ignore behavior, the read-only front view, palette bank
isolation and frame-boundary commit, representative palette values, 2x
horizontal/vertical mapping, black borders, sync edges, pipeline alignment,
frame sequencing, and black output from reset until the first palette commit,
including after a warm reset over a written palette. Actual-geometry frame tests prove a
swap only at vertical blank, posted-write ordering against the swap request,
back-bank invisibility until the swap, and a deterministic RGB frame hash for
each geometry. Smaller parameterized timings may accelerate development but
cannot replace the actual 800x525 gate.

System tests take a frame at a bank swap: the front bank after the swap is
the complete frame software submitted.

## Owned implementation documents

- [Microarchitecture](MAS.md)
- [Verification plan](DV.md)
- RTL: `src/nand2doom/rtl/other/n2d_framebuffer_vga.sv`
