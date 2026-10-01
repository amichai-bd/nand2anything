# nand2doom indexed-framebuffer video architecture

## Purpose

nand2doom presents a true 320x200 framebuffer with one eight-bit palette index
per pixel. It does not use character cells, glyph RAM, a text renderer, or a
font path. A programmable palette converts each index to the DE10-Lite's
four-bit red, green, and blue VGA outputs.

The video block consumes the common VGA raster timing contract but owns all
nand2doom image geometry, framebuffer storage, palette state, scaling, border
policy, and software-visible video control.

## Framebuffer and palette

The first implementation has one 64 KiB on-chip dual-port framebuffer. The
first 64,000 byte addresses map row-major pixels as `address = y * 320 + x`;
the remaining 1,536 bytes are reserved and read as zero. CPU and halted-host
accesses support byte, halfword, and word operations with byte enables. The
scan port is read-only.

The framebuffer request presents a 16-bit byte offset, 32-bit write data, and
four byte strobes. It is always ready and returns exactly one response on the
clock after every accepted request. Reads are read-first relative to writes on
the same request. Each lane whose offset is below 64,000 accesses its row-major
pixel; lanes in the 1,536-byte reserved tail read zero and ignore writes.

One framebuffer is intentionally selected by the
[memory-resource budget](../memory/HAS.md#de10-lite-embedded-memory-budget).
Software may write while scanout is active, so a partially updated frame may
tear. This is defined first-milestone behavior, not an underrun. A same-address
CPU write and scan read may show either the old or new byte for that one pixel;
all other accesses retain their specified order.

Palette indices select twelve-bit RGB444 values. Software writes the inactive
256-entry palette bank through 32-bit entries whose low twelve bits are
`{red[3:0], green[3:0], blue[3:0]}` and whose upper bits read zero. A commit
request swaps active and inactive banks only at the next vertical-blank
boundary, making a palette update atomic to complete displayed frames. Both
banks reset to black.

The palette request addresses one entry by its eight-bit index, is always
ready, and returns one response on the following clock. Byte strobes zero and
one update the stored twelve bits; strobes two and three have no stored bits.
Readback always names the inactive bank. `palette_commit_i` is a one-clock
request pulse. Status exposes the active bank and whether a commit is pending.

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

The scan port fetches each source byte once for a horizontal pixel pair and
retains it for the second pixel. It may reread the source row for the vertically
duplicated output line; all of that traffic stays in embedded RAM and consumes
no SDRAM bandwidth. An implementation pipeline delays RGB, active indication,
and sync together so the externally observed coordinates remain aligned.
The implemented pipeline is exactly two 25 MHz clocks: one synchronous
framebuffer read followed by one synchronous palette lookup. Coordinates,
visibility, syncs, and frame events carry that same delay. There is no derived
pixel clock or pixel enable; each 25 MHz rising edge advances one VGA raster
position.

## Interfaces and ownership

| Interface | Direction from video | Contract |
| --- | --- | --- |
| CPU/host framebuffer port | input/output | Uncached word request with byte enables and one completion. |
| Palette/control port | input/output | Inactive-bank entries, palette commit, status, and frame counter. |
| VGA | output | RGB444, active-low HSYNC, and active-low VSYNC. |
| Frame observation | output | Frame-start/frame-complete pulse and displayed-frame sequence for DV. |

The [platform](../platform/HAS.md#address-map) owns the windows. The common VGA
block owns only counters and sync timing; it contains no nand2doom pixel memory
or palette policy.

## Verification obligations

Focused Python/Verilator tests check linear address boundaries, every byte lane,
palette bank isolation and frame-boundary commit, representative palette
values, 2x horizontal/vertical mapping, black borders, sync edges, pipeline
alignment, frame sequencing, and reset-black output. A complete actual-geometry
frame test computes a deterministic RGB frame hash. Smaller parameterized
timings may accelerate development but cannot replace the actual 800x525 gate.

System tests capture only after the software completion marker and a subsequent
frame boundary, avoiding an accidental hash of a partially written permitted-
tearing frame.

## Owned implementation documents

- [Microarchitecture](MAS.md)
- [Verification plan](DV.md)
- RTL: `src/nand2doom/rtl/other/n2d_framebuffer_vga.sv`
