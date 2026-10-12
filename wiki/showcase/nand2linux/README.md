# Linux on the DE2-115

<!-- wiki-budget: two board deployments' evidence captions, reproduction commands and artifact hashes; the facts are not duplicated elsewhere -->

## OpenSBI boot and a live shell

![Board UART capture, not VGA: the OpenSBI v1.3 banner and boot tables, then the Linux kernel log up to the shell prompt](de2-115-uart-boot.gif)

**OpenSBI and boot: board UART capture, not VGA.** OpenSBI prints only to
the console UART; before Linux there is no path to VGA text memory, and the
font RAM stays empty until the Linux VGA console driver loads VGA8x16 about
0.9 s into the kernel, so the monitor is dark through OpenSBI.

- Replays the 7138 bytes the DE2-115 sent on its 2 Mbaud console UART from
  CPU release to the shell prompt (4.03 s), at their real host arrival times
  (which include USB serial adapter latency), drawn through an 80x30 terminal
  in bright green, a color no VGA readout uses.
- Nothing was sent to the board, so the boot is unperturbed.
- Real speed with editorial holds: 4 s on the complete OpenSBI banner, 3 s on
  its domain and hart table, 3 s on the final screen.
- The platform name and machine model read "nand2linux simulation SoC"
  because simulation and board share that device-tree model string; this is
  the physical board.

![A live shell on the DE2-115, typed at human speed and read out live from VGA text memory](de2-115-shell.gif)

**Shell, real time, from VGA.** Same session, after the boot.

- The recorder typed [a fixed script](../../../src/nand2linux/tools/n2l_vga_shell_demo.txt)
  through the JTAG keyboard into the board's PS/2 input: `clear`, `pwd`,
  `ls`, `ls /`, `uname -a`, `cat /proc/cpuinfo`, `free`, `top` for about 8 s,
  `q`. Keys are held 30 ms with seeded 120 to 220 ms gaps (seed 533); each
  command starts 0.8 s after its prompt.
- The 80x30 text memory was read at most every 30 ms: 1281 readouts, none
  lost, 0 resync bytes.
- The GIF starts just after `clear`, which removed the recorder's checked
  setup commands, and plays at real intervals with the final screen held 3 s.
- Each readout reads the 2400 cells in address order over about 14 ms while
  Linux writes: not an atomic raster capture, refresh rate or photograph; a
  readout during an update can mix old and new rows. Font RAM and color
  registers were checked as for the boot and donut below.

The board ran main `58334368` SOF `48692487…f7bd7498` with the same Linux
6.12.109 images as below, captured 2026-10-11 (UTC times in the
[manifest](de2-115-vga-manifest.json)). To reproduce on a freshly programmed
DE2-115 waiting in its loader:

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

**Boot, real time.** 2026-10-10, main `c9c2fa59`, SOF `e79cf4d0…3946f9f`,
Linux 6.12.109. Recording starts 1.0 s after CPU release, in early kernel boot
(OpenSBI hands over at about 0.3 s; the bridge did not answer the claim sent
at release, cause not investigated), and ends after the prompt. The first
frame is the screen just before the Linux VGA console takes over and redraws
the kernel log up to the `#` prompt. 16 distinct screens from 514 readouts,
delays are the real intervals between readouts that saw each change, final
screen held 3 s.

![The donut demo on the DE2-115, read out live from VGA text memory](de2-115-donut.gif)

**Donut, real time.** `donut 150 33` from current main's
[`donut.c`](../../../src/nand2linux/sw/demos/donut.c), staged and started from
the shell: about 2.6 frames per second on the 25 MHz CPU per its own HUD (wall
about 382 ms per frame). 501 frames from 2236 readouts over 60 s at real
intervals; some catch the demo mid-redraw, the actual memory state then.

**How they were made.** The
[readout recorder](../../tools/n2l-capture/SPEC.md#live-readout-recording)
read the 2400 character cells with the bridge's FRAME readout over the 2 Mbaud
console UART while Linux ran, at most one readout per 30 ms (0 lost, 0 resync
bytes). The bridge cannot read font RAM or the color register, so frames use
the kernel VGA8x16 font and color `0x70` the driver loads; after boot, the
board's font RAM (all 4096 bytes, hashed on the guest in four quarters) and
CTRL/COLOR registers were read back and match. Each readout takes about 14 ms
in address order: not an atomic raster capture, refresh rate or photograph.
The palette is the exact digital IRGB mapping.

**The readout does not disturb the boot.** Three recorded and two unrecorded
boots reach the prompt 4.008 to 4.023 s after CPU release. printk times
interleave within normal spread (`Run /init` at 2.3466 and 2.3496 s
unrecorded; 2.3465, 2.3491 and 2.3465 s recorded). The recorded transcript
matches an unrecorded boot line for line without timestamps, except the VGA
STATUS value printed at probe, a raster level (visible, hblank, vblank)
sampled at that moment: `0x4` in both unrecorded boots, `0x1`, `0x2`, `0x1`
recorded.

| Monitor (DV20 USB webcam, unchanged) | Readout at that moment |
|---|---|
| ![Webcam photograph of the DE2-115 VGA monitor at the end of the boot](de2-115-webcam-boot.jpg) | Boot readout 270: the kernel log ending in `# [ 5.846314] random: crng init done` and the block cursor. The 160 readouts around it are identical. |
| ![Webcam photograph of the DE2-115 VGA monitor after the donut finished](de2-115-webcam-donut.jpg) | Donut readout 1992: the last torus frame, `avg ms: wall 382.5 render 304.4 output 35.8`, and the prompt. The 160 readouts around it are identical. |

The photographs are dim and oblique and show the same line layout, wraps, HUD
and prompt as the readouts. The [manifest](de2-115-vga-manifest.json) records
source revision, SOF, Linux image and donut hashes, capture UTC times, readout
counts, the font and color check, the timing comparison and media hashes;
see also the [Linux font source and GPL notice](LINUX-FONT-NOTICE.md).
Reproduce on a freshly programmed DE2-115 waiting in its loader:

```bash
python3 -m src.nand2linux.tools.n2l_vga_record session --firmware fw_jump.bin \
    --kernel Image --dtb nand2linux_2m.dtb --program donut --arguments '150 33' \
    --interval 0.03 --yes
python3 -m src.nand2linux.tools.n2l_vga_record render workdir/vga-record/<run>/boot.jsonl --out boot.gif
python3 -m src.nand2linux.tools.n2l_vga_record render workdir/vga-record/<run>/run.jsonl --out donut.gif
```

## Earlier DE10-Lite media

Historical evidence from the earlier DE10-Lite deployment, unchanged.

### DE10-Lite character/font-memory captures

![Linux sequential memory-derived digital reconstruction](linux-vga-text.png)

![Two actual sampled Linux memory-derived reconstructions](linux-vga-text-sampled.gif)

Sequential memory-derived digital reconstruction; not an atomic raster or photograph.

| Fact | Value |
| --- | --- |
| Image | qualified image003, Linux 6.12.109, programmed SOF `aa76a737…e4325d` |
| Per pass | 2400 character bytes, 4096 actual font bytes and controls |
| Stable samples | acquisition spans 64.010240 ms and 69.504160 ms; STATUS may vary and is not a raster-frame identifier |
| Difference | 890 cells; genuine command/status text and the second capture's `ls /` listing kept; no overlays or substituted glyphs |
| Helper | exit 0; metadata/hash checks and strict raw-body base64 retrieval each within their prospective 30 s bounds |
| Font | matches the loaded image's bit-reversed Linux VGA8x16 font |
| Media | both 640x480, together 17,756 bytes; GIF has exactly two 1000 ms editorial samples, looping, not measured FPS; digital IRGB mapped exactly to RGB8, no smoothing or monitor calibration |
| Review | every decoded PNG/GIF pixel compared independently with the raw samples |

[Sanitized capture provenance](linux-vga-text-provenance.json) records
source, loaded-artifact, raw-capture, timing, font, RGB and media hashes; the
[Linux font notice](LINUX-FONT-NOTICE.md) applies. The
[capture contract](../../tools/n2l-capture/SPEC.md) keeps the quiet-writer,
sequential/ABA/tearing and cross-clock limits. Decoding proves neither atomic
raster sampling, refresh behavior, host throughput nor input acceptance.
Failed attempts and wrapper results stay failures; separate artifact and
receipt reviews qualify these captures.

### Webcam and UART evidence

A separate deployment, not image003: destination-built nand2linux booted
Linux 6.12.109 on the real DE10-Lite with the cached CPU/MMU/TLB/SDRAM/VGA
composition, and the requested filesystem commands ran over UART. These
images supply no text-memory evidence; the captures above do.

### Webcam photograph

![Actual Linux VGA monitor, one webcam still](linux-vga-camera-004.png)

One owner-authorized, no-audio frame after the final checked command. The
dim, oblique photograph shows the Linux console with file contents, listing
and final directory/prompt. Original 640x360 PNG bytes unchanged (no crop,
enhancement or reconstruction). Qualitative physical-display evidence, not a
text-memory or framebuffer capture. Root inspected privacy and legibility
before promotion.

### UART replay

![UART transcript replay, time compressed, not VGA recording](nand2linux-uart-replay.gif)

A typeset replay of selected retained UART receive bytes from the actual boot
and commands, not a VGA recording, framebuffer image or real-time rate.

- All 12 frames say UART REPLAY/TIME COMPRESSED/not a VGA recording; frames
  1, 8 and 12 are marked editorial summaries.
- Loop 37.5 s: 3500, 2500, 2500, 3000, 3000, 2500, 3500, 3000, 3000, 3500,
  3500, 4000 ms. The load002 operation alone took 728.853 s.
- Raw NUL shows as `<NUL>`; echo wrapping and BusyBox color controls are
  represented; omitted kernel-log ranges and added wrapping are labelled.
- Fixed 12-color palette, no dithering, DejaVu Sans Mono 12 px, Pillow 10.2.0.
  Review verified every decoded frame against its source PNG and reproduced
  the exact GIF bytes; promotion copied the reviewed GIF.

### Demonstrated commands and preserved failures

| Command | Retained observation |
|---|---|
| `pwd` | `/`, status 0 |
| `ls` | Root entries checked against the built initramfs, status 0 |
| `mkdir /tmp/n2a-proof` | Status 0 |
| `cd /tmp/n2a-proof` | Status 0 |
| `pwd` | `/tmp/n2a-proof`, status 0 |
| `printf 'nand2anything FPGA Linux\n' > proof.txt` | Status 0; later content/size checks confirm it |
| `cat proof.txt` | Exact 25-byte payload `nand2anything FPGA Linux` plus newline, status 0 |
| `ls -la` | Dot/dotdot and regular 25-byte `proof.txt`, status 0 |
| final `pwd` | `/tmp/n2a-proof`, status 0 and fresh expected prompt |

The proof spans load002, console003 and console004 in a root-attested
uninterrupted boot epoch. **Load002 remains FAIL:** its strict checker
rejected the 80-column echo wrap on command06. **Console003 remains FAIL:**
its normalizer rejected BusyBox's redundant `ESC[0;0m` on command08.
Independent raw audits establish command effects and statuses without
altering those results. Console004 passed only the final directory check and
clean close (5.3696 s, 78 TX / 156 RX bytes). No single all-PASS run is
claimed.

### Source and artifact provenance

[Sanitized provenance](provenance.json) holds full hashes, run identities,
frame source byte ranges and review pins, without raw UART logs or machine
paths. Native execution used 46 tracked inputs plus the generated ROM.

| Artifact | SHA256 |
|---|---|
| Webcam PNG | `0eacf1a284f16863b5389c1812a08872e08c1b38918b8b01b860c9aff37d2996` |
| UART GIF | `6cf264c1f1213a0889251ba876346bb63e8dd2a9f57c9c112fa2d0903052a832` |
| Loaded SOF | `d7a67c2ef15c4f0408e39c02cf5f271bb5f372195d0312a68c175fdb8a0fe115` |
| Linux Image | `3cd7b81dcd45d106048c1f333d273767a450341f45439b0ade6d62a31584c202` |
| OpenSBI fw_jump | `e0a88a99c74e51b10b19be1f06790d3e4a4a53a1727247702e6741bfc77861f0` |
| DTB | `5e8bef0c0780d8e7bca84aa57d26cf529f50395c0bf086e2695ea070f9b4a50e` |

- 21,750,432 padded bytes read back independently before the explicit boot
  handoff. CPU/CLINT/controller 12.5 MHz, pixel 25 MHz; SRAM programming
  only, no CFM write.
- Quartus: 0 errors, 91 warnings, but the original wrapper remains exit 1 for
  an exact reviewed QSF metadata suffix change. Separate timing collection
  exited 0; review found all 1764 requested paths positive (minimum
  0.139 ns), with the documented CDC, electrical and board-interface limits.
  Do not relabel that failure or infer exhaustive cache/TLB coverage.

### Scope and notices

Text001 returned status 1 with no data; text002 timed out at 60 s with target
state unknown. Neither is a valid grid; the captures above supply text
values. The [platform DV plan](../../src/nand2linux/platform/DV.md) owns
evidence mapping and the [capture tool](../../tools/n2l-capture/SPEC.md)
reusable readout. The replay uses the
[DejaVu/Bitstream Vera notices](DEJAVU-NOTICE.txt) with exact pins in
provenance; no font binary or donor source is bundled. The
[Linux source provenance](../../../src/nand2linux/cfg/provenance.json) owns
donor code; the [media policy](../../bkm/bkm_devops.md#output-and-evidence)
names every asset here.

## Architecture and tests

**Repository data, not board evidence.** Rendered by the
[showcase tool](../../tools/showcase/SPEC.md) from simulation, tooling and
synthesis records; `python3 -B tools/showcase/showcase.py check` fails when a
panel no longer matches its inputs.

![n2l_de2_115 elaborated hierarchy](system-hierarchy.svg)

The `de2-115-synthesis` profile of
[nand2linux-rtl-diagram.json](../../src/nand2linux/rtl-diagram/nand2linux-rtl-diagram.json):
elaborated instances, lanes by RTL source, no connections. The board top's
`u_n2l_soc` is expanded into its blocks; board-level clock, reset, JTAG and
UART PHY instances form the last lane.

![Regression replay](build-and-tests.svg)

Replays [regress-level0-summary.json](regress-level0-summary.json): one real
`python3 tools/build/regress.py run --area linux --level level0 --jobs 2` at
main `6749097` in the cloud agent container (41/41 PASS, 12.9 s wall),
ordered by duration on a compressed timeline.

![nand2linux project stats](project-stats.svg)

Code and tests at `6749097` by the
[counting rules](../../tools/showcase/SPEC.md#counting-rules); hardware size
from the same profile; FPGA fit from the DE2-115 Quartus section of
[2026-10-11-pr0544.json](../../perf-history/n2l/records/2026-10-11-pr0544.json)
(fitted commit `40db2d6`), device totals from the fitter-report utilization
in the n2l [performance history](../../src/nand2linux/perf-history.json). No
fit was run for the panel.
