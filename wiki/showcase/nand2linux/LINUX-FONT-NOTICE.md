# Linux VGA 8x16 font

The digital reconstructions use the actual captured Linux VGA 8x16 font from
Linux 6.12.109, not a host substitute. Its source is `lib/fonts/font_8x16.c`,
provided unchanged as [linux-font-8x16.c](linux-font-8x16.c), including the
original `SPDX-License-Identifier: GPL-2.0` and generated-by-cpi2fnt comment.
The corresponding version-2-only license and upstream usage notice are copied
unchanged in [LINUX-FONT-GPL-2.0.txt](LINUX-FONT-GPL-2.0.txt).

Source SHA256: `786c901bd04e74ad7c81627146df2384622e874cea4b3bb76c2e4b35be4af2e6`.
License SHA256: `f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79`.
Upstream release: https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.109.tar.xz

The actual image's VGA driver reverses each source row's eight bits for the
hardware's bit-zero-leftmost convention. Both captured 4096-byte fonts equal
that independently checked mapping, SHA256
`503e5eead5a450625cceb8d3870ab285ebd2719cb6bcf78b96ea979b0b3e4f88`.
No font source modifications, substituted glyphs or smoothing were applied.
This notice concerns the font contribution to `linux-vga-text.png`,
`linux-vga-text-sampled.gif`, `de2-115-boot.gif`, `de2-115-donut.gif`,
`de2-115-shell.gif` and `de2-115-uart-boot.gif`. The DE2-115 VGA GIFs are rendered from live text-memory readouts with this
reference font in the same bit-reversed mapping (SHA256 `503e5eea…` above),
because the bridge cannot read the font RAM. On that board the font RAM was
read back after the boot as four 1 KiB quarters with BusyBox `devmem`, and all
four matched the mapping ([manifest](de2-115-vga-manifest.json)). The UART
boot GIF draws the board's console bytes with the same font, in a terminal
rendering rather than a VGA readout. The UART
replay's DejaVu notice is
separate and unchanged. The GPL-covered font/source contribution is conveyed
under GPL version 2; no broader exclusive or proprietary rights are asserted
over it or the reconstructions.
