# Linux on the DE2-115

## OpenSBI boot and a live shell

![Board UART capture, not VGA: the OpenSBI v1.3 banner and boot tables, then the Linux kernel log up to the shell prompt](de2-115-uart-boot.gif)

**OpenSBI and boot: board UART capture, not VGA.** OpenSBI prints only to
the console UART in this design. Before Linux starts there is no path from
firmware output to the VGA text memory, and the font RAM stays empty until
the Linux VGA console driver loads VGA8x16 about 0.9 s into the kernel, so
the monitor is dark through OpenSBI. This GIF therefore replays the 7138 bytes
the DE2-115 sent on its 2 Mbaud console UART from CPU release to the shell
prompt (4.03 s), at their real host arrival times. They are drawn through an 80x30
terminal in bright green, a color no VGA readout uses. Arrival times include
the USB serial adapter's latency. Nothing was sent to the board, so the boot
is unperturbed. The capture runs at real speed with two editorial holds: 4 s on the
complete OpenSBI banner and 3 s on its domain and hart table. The final
screen is held 3 s. The OpenSBI platform name and the kernel's machine model read
"nand2linux simulation SoC" because that is the model string in the device
tree shared by simulation and the board; this is the physical board.

![A live shell on the DE2-115, typed at human speed and read out live from VGA text memory](de2-115-shell.gif)

**Shell, real time, from VGA.** In the same session, after the boot, the
recorder typed
[a fixed script](../../../src/nand2linux/tools/n2l_vga_shell_demo.txt) through
the JTAG keyboard into the board's PS/2 input: `clear`, `pwd`, `ls`, `ls /`,
`uname -a`, `cat /proc/cpuinfo`, `free`, then `top` for about 8 s and `q`. Each
key is held 30 ms with seeded 120 to 220 ms gaps (seed 533), and each command
starts 0.8 s after its prompt. Meanwhile the 80x30 VGA text memory was read
out at most every 30 ms: 1281 readouts, none lost, 0 resync bytes. The GIF
starts on the screen just after `clear`, which removed the recorder's own
checked setup commands. It plays at real intervals, with the final screen held 3 s. Each readout
reads the 2400 cells in address order over about 14 ms while Linux keeps
writing, so it is not an atomic raster capture, a measured refresh rate or a
photograph; a readout taken during an update can mix old and new rows.
The font RAM and color registers were checked against the kernel font, as
for the boot and donut below.

The board ran main `58334368` SOF `48692487…f7bd7498` with the same Linux
6.12.109 images as the recordings below, captured on 2026-10-11 (UTC times in
the [manifest](de2-115-vga-manifest.json)). To reproduce on a freshly
programmed DE2-115 waiting in its loader:

```bash
python3 -m src.nand2linux.tools.n2l_vga_record session --firmware fw_jump.bin \
    --kernel Image --dtb nand2linux_2m.dtb --boot-record uart \
    --script src/nand2linux/tools/n2l_vga_shell_demo.txt --interval 0.03 --quiet 3 --yes
python3 -m src.nand2linux.tools.n2l_vga_record render-uart workdir/vga-record/<run>/uart.jsonl \
    --out uart-boot.gif --hold 3000 --pause '        |_|=4000' \
    --pause 'MEDELEG         : 0x0000b109=3000'
python3 -m src.nand2linux.tools.n2l_vga_record render workdir/vga-record/<run>/script.jsonl \
    --start <first screen after clear> --hold 3000 --out shell.gif
```

## Live VGA text readouts on the DE2-115

![Linux booting on the DE2-115: VGA text memory read out live from the moment the Linux console takes over to the shell prompt](de2-115-boot.gif)

**Boot, real time.** Captured on 2026-10-10. The DE2-115 runs main `c9c2fa59`
SOF `e79cf4d0…3946f9f` and Linux 6.12.109. The recording starts 1.0 s after CPU release, in the early
kernel boot (OpenSBI hands over at about 0.3 s; the bridge did not answer the
claim sent at release, cause not investigated), and ends after the prompt. The first frame is the screen just
before the Linux VGA console takes over; the console then redraws the kernel log
and the boot continues to the `#` prompt. The loop has 16 distinct screens from
514 readouts. Delays are the real intervals between the readouts that saw each
screen change, and the final screen is held 3 s.

![The donut demo on the DE2-115, read out live from VGA text memory](de2-115-donut.gif)

**Donut, real time.** `donut 150 33` from current main's
[`donut.c`](../../../src/nand2linux/sw/demos/donut.c), staged and started from
the Linux shell. It renders about 2.6 frames per second on the 25 MHz CPU, as its
own HUD reports (wall about 382 ms per frame). The loop has 501 frames from 2236
readouts over 60 s, at real intervals. Some frames catch the demo halfway through
a redraw. That is the actual memory state at that moment.

How they were made: the
[readout recorder](../../tools/n2l-capture/SPEC.md#live-readout-recording) read
the 2400 character cells with the hardware bridge's FRAME readout over the
2 Mbaud console UART while Linux kept running, at most one readout every 30 ms.
None was lost (0 lost readouts, 0 resync bytes). The bridge cannot read the font
RAM or the color register. The frames are therefore drawn with the kernel
VGA8x16 font and color `0x70` that the Linux driver loads. After the boot, the
board's font RAM (all 4096 bytes, hashed on the guest in four quarters) and its
CTRL/COLOR registers were read back and match that assumption. Each readout takes
about 14 ms and reads memory in address order. It is not an atomic raster
capture, a measured refresh rate or a photograph, and the palette is the exact
digital IRGB mapping.

The readout does not disturb the boot. Three recorded boots and two unrecorded
boots reach the prompt 4.008 to 4.023 s after CPU release. Kernel printk times
of recorded and unrecorded boots interleave within the normal boot-to-boot
spread (`Run /init` at 2.3466 and 2.3496 s unrecorded, 2.3465, 2.3491 and
2.3465 s recorded). The recorded console transcript matches an unrecorded boot
line for line, with timestamps removed. The one exception is the VGA STATUS
value the driver prints at probe: a raster level (visible, hblank, vblank)
sampled at that moment, not console text. It read `0x4` in both unrecorded
boots and `0x1`, `0x2` and `0x1` in the recorded ones.

| Monitor (DV20 USB webcam, unchanged) | Readout at that moment |
|---|---|
| ![Webcam photograph of the DE2-115 VGA monitor at the end of the boot](de2-115-webcam-boot.jpg) | Boot readout 270: the kernel log ending in `# [ 5.846314] random: crng init done` and the block cursor. The 160 readouts around it are identical. |
| ![Webcam photograph of the DE2-115 VGA monitor after the donut finished](de2-115-webcam-donut.jpg) | Donut readout 1992: the last torus frame, `avg ms: wall 382.5 render 304.4 output 35.8`, and the prompt. The 160 readouts around it are identical. |

The two photographs are dim and oblique. They show the same line layout, wraps,
HUD and prompt as the readouts.

[Manifest](de2-115-vga-manifest.json): source revision, SOF, Linux image and
donut hashes, capture UTC times, readout counts, the font and color check, the
timing comparison and the media hashes.
[Linux font source and GPL notice](LINUX-FONT-NOTICE.md).

To reproduce on a freshly programmed DE2-115 waiting in its loader:

```bash
python3 -m src.nand2linux.tools.n2l_vga_record session --firmware fw_jump.bin \
    --kernel Image --dtb nand2linux_2m.dtb --program donut --arguments '150 33' \
    --interval 0.03 --yes
python3 -m src.nand2linux.tools.n2l_vga_record render workdir/vga-record/<run>/boot.jsonl --out boot.gif
python3 -m src.nand2linux.tools.n2l_vga_record render workdir/vga-record/<run>/run.jsonl --out donut.gif
```

## Earlier DE10-Lite media

The rest of this page is historical evidence from the earlier DE10-Lite
deployment. It is kept unchanged.

### DE10-Lite character/font-memory captures

![Linux sequential memory-derived digital reconstruction](linux-vga-text.png)

![Two actual sampled Linux memory-derived reconstructions](linux-vga-text-sampled.gif)

Sequential memory-derived digital reconstruction; not an atomic raster or photograph.

These two actual DE10-Lite captures use the qualified image003 Linux6.12.109
and programmed SOF `aa76a737…e4325d`. Each pass reads2400 character bytes,
4096 actual font bytes and controls. The helper's two stable samples are
64.010240ms and69.504160ms acquisition spans; STATUS may vary and is not a
raster-frame identifier. The two captures differ in890 cells. Genuine console
command/status text and the second capture's `ls /` listing are preserved;
there are no host overlays or substituted glyphs.

The reviewed helper exits0, metadata/hash checks and strict raw-body base64
retrieval each completed below their prospective30s bounds. Font memory matches
the actual loaded image's bit-reversed Linux VGA8x16 font. Independent review
compared every decoded PNG/GIF pixel against the raw samples. Both assets are
640x480 and total17756 bytes; the GIF has exactly two1000ms editorial samples,
looping indefinitely, not measured physical FPS. Digital IRGB is mapped exactly
to RGB8 without smoothing or monitor-color calibration.

[Sanitized capture provenance](linux-vga-text-provenance.json) records exact
source, loaded-artifact, raw-capture, operation-timing, font, RGB and media hashes.
[Linux font source and GPL notice](LINUX-FONT-NOTICE.md) accompany these assets.
The [capture contract](../../tools/n2l-capture/SPEC.md) retains quiet-writer,
sequential/ABA/tearing and cross-clock limitations. Successful decoding does not
prove atomic raster sampling or physical refresh behavior and does not establish
host throughput/input acceptance. Failed capture attempts and wrapper results
remain failures; separate actual artifact and receipt reviews qualify these captures.

### Webcam and UART evidence

The following evidence concerns a separate deployment, not image003.
Destination-built nand2linux booted Linux6.12.109 on the real DE10-Lite with the
cached CPU/MMU/TLB/SDRAM/VGA composition. The requested filesystem command
sequence was demonstrated over UART. These images do not supply ASCII
text-memory evidence; the captures above supply that separate result.

### Webcam photograph

![Actual Linux VGA monitor, one webcam still](linux-vga-camera-004.png)

One owner-authorized, no-audio webcam frame after the final checked command.
The dim, oblique photograph shows the monitor's Linux console, including the
file contents, listing and final directory/prompt. Original640x360 PNG bytes
are unchanged: no crop, enhancement or reconstruction. It is qualitative
physical-display evidence, not an atomic text-memory or framebuffer capture.
Root inspected privacy and legibility before approving promotion.

### UART replay

![UART transcript replay, time compressed, not VGA recording](nand2linux-uart-replay.gif)

This is a typeset replay of selected retained UART receive bytes from the actual
boot and commands, not a VGA recording, framebuffer image or real-time display
rate. All12 frames say UART REPLAY/TIME COMPRESSED/not a VGA recording;
frames1,8,12 are explicitly marked editorial summaries. It loops over37.5s:
3500,2500,2500,3000,3000,2500,3500,3000,3000,3500,3500,4000ms.
The load002 operation alone took728.853s; replay time is presentation time.

Raw NUL is shown as `<NUL>`; received echo wrapping and BusyBox color controls
remain represented. Omitted kernel-log ranges and additional presentation
wrapping are labelled. A fixed12-color palette, no dithering, and DejaVu Sans
Mono12px were used with Pillow10.2.0. Independent review verified every decoded
GIF frame against its retained source PNG and reproduced the exact GIF bytes.
This promotion copies the reviewed GIF; it does not regenerate it.

### Demonstrated commands and preserved failures

| Command | Retained observation |
|---|---|
| `pwd` | `/`, status0 |
| `ls` | Root entries checked against the built initramfs, status0 |
| `mkdir /tmp/n2a-proof` | Status0 |
| `cd /tmp/n2a-proof` | Status0 |
| `pwd` | `/tmp/n2a-proof`, status0 |
| `printf 'nand2anything FPGA Linux\n' > proof.txt` | Status0; later content/size checks confirm it |
| `cat proof.txt` | Exact25-byte payload `nand2anything FPGA Linux` plus newline, status0 |
| `ls -la` | Dot/dotdot and regular25-byte `proof.txt`, status0 |
| final `pwd` | `/tmp/n2a-proof`, status0 and fresh expected prompt |

The combined proof spans load002, console003 and console004 in a root-attested
uninterrupted boot epoch. **Load002 remains FAIL:** its strict checker rejected
the80-column echo wrap on command06. **Console003 remains FAIL:** its strict
normalizer rejected BusyBox's redundant `ESC[0;0m` on command08. Independent raw
audits establish the command effects/statuses without altering those results.
Console004 passed only the final fresh directory check and clean close
(5.3696s,78TX/156RX bytes). No single all-PASS run is claimed.

### Source and artifact provenance

[Sanitized provenance](provenance.json) contains full hashes, retained-run
identities, frame source byte ranges and review pins. No raw UART logs or local
machine paths are included. Native execution used 46 tracked inputs plus the
generated ROM; their identities are recorded in the provenance file.

| Artifact | SHA256 |
|---|---|
| Webcam PNG | `0eacf1a284f16863b5389c1812a08872e08c1b38918b8b01b860c9aff37d2996` |
| UART GIF | `6cf264c1f1213a0889251ba876346bb63e8dd2a9f57c9c112fa2d0903052a832` |
| Loaded SOF | `d7a67c2ef15c4f0408e39c02cf5f271bb5f372195d0312a68c175fdb8a0fe115` |
| Linux Image | `3cd7b81dcd45d106048c1f333d273767a450341f45439b0ade6d62a31584c202` |
| OpenSBI fw_jump | `e0a88a99c74e51b10b19be1f06790d3e4a4a53a1727247702e6741bfc77861f0` |
| DTB | `5e8bef0c0780d8e7bca84aa57d26cf529f50395c0bf086e2695ea070f9b4a50e` |

The21,750,432 padded bytes were independently read back before the explicit
boot handoff. CPU/CLINT/controller12.5MHz, pixel25MHz; SRAM programming only,
no CFM write. Quartus reported0errors/91warnings, but its original wrapper
remains exit1 for an exact reviewed QSF metadata suffix change. Separate timing
collection exited0; independent review found all1764 requested paths positive
(minimum0.139ns), with the documented CDC/electrical/board-interface limits.
Do not relabel that wrapper failure or infer exhaustive cache/TLB coverage.

### Scope and notices

Text001 returned status1/no data; text002 timed out at60s with target state
unknown. Neither supplies a valid grid; the character/font-memory captures above
supply the text values. The [platform DV plan](../../src/nand2linux/platform/DV.md)
owns the evidence-mapping obligations, and the
[capture tool](../../tools/n2l-capture/SPEC.md) owns reusable readout.

The replay uses [DejaVu/Bitstream Vera notices](DEJAVU-NOTICE.txt), with exact
font/license pins in provenance. No font binary or donor source is bundled with
these media. Donor-code provenance is owned by the
[Linux source provenance](../../../src/nand2linux/cfg/provenance.json).
The [media policy](../../bkm/bkm_devops.md#output-and-evidence) names every
Linux asset on this page and its sanitized provenance and notices.

## Architecture and tests

**Repository data, not board evidence.** The three panels are rendered by the
shared [showcase tool](../../tools/showcase/SPEC.md) from simulation, tooling
and synthesis records; `python3 -B tools/showcase/showcase.py check` fails when
one no longer matches its inputs.

![n2l_de2_115 elaborated hierarchy](system-hierarchy.svg)

`system-hierarchy.svg` draws the `de2-115-synthesis` profile of
[nand2linux-rtl-diagram.json](../../src/nand2linux/rtl-diagram/nand2linux-rtl-diagram.json).
Boxes are elaborated instances, lanes group them by RTL source, and no
connections are drawn. The board top's `u_n2l_soc` is expanded into its blocks; the board-level clock, reset, JTAG and UART PHY instances form the last lane.

![Regression replay](build-and-tests.svg)

`build-and-tests.svg` replays [regress-level0-summary.json](regress-level0-summary.json),
the summary of one real `python3 tools/build/regress.py run --area linux --level level0 --jobs 2`
at main commit `6749097` in the cloud agent container (41/41 PASS, 12.9 s wall).
Entries are ordered by recorded duration on a compressed timeline.

![nand2linux project stats](project-stats.svg)

`project-stats.svg` counts code and tests at commit `6749097` by the
[counting rules](../../tools/showcase/SPEC.md#counting-rules). Hardware size is
the same diagram profile; the FPGA fit is the DE2-115 Quartus section of the performance-history record [2026-10-11-pr0544.json](../../perf-history/n2l/records/2026-10-11-pr0544.json) (fitted commit `40db2d6`); the device totals come from the fitter-report utilization in the n2l [performance history](../../src/nand2linux/perf-history.json). No fit was run for this
panel.
