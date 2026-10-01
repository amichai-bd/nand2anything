# Linux text display architecture

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/display/HAS.md`; describes the retained implementation (verification-only under `src/nand2linux/dv/retained/`; its obligations stay listed in `src/nand2linux/cfg/consolidation_map.json` until canonical tests prove retirement). Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

This page owns the existing capture-capable display implementation. The first
#85 [cached baseline](../../platform/HAS.md) instead preserves the donor VGA and VT
driver together. These extra snapshot interfaces are not connected to that
baseline; reuse needs a subsequent ABI/coherence adaptation. Final #85 still
requires genuine coherent display capture and physical imagery.

## Scope

Issue #85 owns the DE10-Lite Linux UART-mirrored VGA console and coherent
display-memory capture. Issue #74 retains PS/2. Python decoder tests alone
do not establish RTL, kernel,
synthesis or physical completion. The [board profile](../../fpga/HAS.md) owns
the cacheless CPU, SDRAM and N2A1 loader. The fixed-memory #60 profile remains
separate and unchanged.

## Display and memory

The bus clock is 12.5 MHz and the pixel clock is 25 MHz. Reuse the
[common raster](../../../common/vga/HAS.md): 640x480 active pixels in an 800x525
frame, active-low sync, 16.8 ms per frame. Two synchronous memory reads align
text, font, pixel position, enable/color, visibility and sync. Runtime disable
blanks RGB but does not stop sync or frame progress. Reset blanks outputs and
invalidates capture; RAM contents are unspecified until software initializes
all bytes. PLL loss resets both domains through their own common reset
synchronizers. Independent domain reset during operation is unsupported.

The data-only 16 KiB aperture at 0x30000000 contains control registers,
4096 text bytes at +0x1000 and 4096 font bytes at +0x2000. The first 2400 text
bytes describe 80x30 cells, each 8x16 pixels. Font address is glyph*16+row;
bit zero is the leftmost pixel. All 4096 bytes of each memory are readable.
There are no per-cell attributes. Foreground is color[7:4], background is
color[3:0], each IRGB. Intensity selects levels 15/5 instead of 10/0 for
set/clear RGB bits. The host maps 4-bit DAC components to RGB8 by multiplying
by 17. A software cursor substitutes glyph 0xdb over a blank cell; readback
already includes it and reconstruction must not draw another cursor.

CPU accesses preserve byte lanes, signed loads, retained Q104 responses and
ready-qualified exactly-once effects. Fetches and device atomics fault before
issuing. The maintenance port remains excluded throughout capture and the
whole lifetime of retained core responses, not just simultaneous request edges.
The physical board ties that host port off continuously. Reserved
registers and +0x3000 read zero and ignore writes. Local dual-clock RAM permits
live writes, but a simultaneous cross-port read/write collision has unspecified
pixel data. Capture acceptance therefore requires a proven interval without
writers; simulator read ordering is not physical collision evidence.

## Software and capture

One built-in GPL-2.0-only VT driver uploads the exact built kernel VGA8x16
font with each byte bit-reversed, initializes text, and owns every display
mutation. The destination Buildroot external tree enables VT, the driver,
font, Unix98 PTYs/devpts and BusyBox script. A single shell on a PTY is mirrored
to tty1 while interacting through ttyS0. A UART fallback preserves access but
does not satisfy VGA acceptance. No PS/2 or early font preload is required.
The display-only board DTS selects `console=tty0 console=ttyS0,115200 earlycon=sbi`
to request kernel messages on both displays, retaining serial as `/dev/console`.
This request is distinct from the shell mirror; real boot output remains a
physical acceptance check.

Capture uses a read-only, root-only per-open immutable record. All writers,
including cursor, scroll, font and blanking callbacks, share console locking
and a generation counter. Acquisition proves unchanged generation, committed
pixel settings and modular frame progress4..300 with a complete stable raster
inside the protected interval, as defined by the earlier-anchor proof in MAS.
Unexpected writers, reset, stopped raster, cancellation and deadlines fail
without publishing partial success. Acquisition does not hold the console lock
while waiting for a frame or transferring serial data.

A prearmed exporter writes diagnostics to tmpfs and sends the completed record
directly to ttyS0, bypassing the shell PTY and its VGA typescript. Host input
pauses during export. Unexpected serial interleaving fails integrity checks;
it must not be stripped away. The sampled demonstration remains on screen.
Snapshot bytes are evidence only when bound to destination source, loaded SOF,
ROM, firmware, kernel, DTB and the firstmate's physical run manifest. The
capture tool specification (`wiki/tools/n2l-display/SPEC.md`, retired by #102) owns the ABI.

## Acceptance

The [DV plan](DV.md) requires independent complete active-pixel and sync checks,
driver/transport race negatives, exact-font reconstruction, unchanged loader
and flat-profile compatibility, fresh strict Quartus closure and actual
destination Linux proof. UART replay, memory PNG and webcam photograph are
distinct evidence products. Only the firstmate operates physical devices.
