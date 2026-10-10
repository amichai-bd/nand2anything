# nand2linux simulation showcase

Animated terminal SVGs of one recorded **Verilator RTL simulation** of the
nand2linux SoC (`n2l_halt_fixture`, public ports only) at the canonical
25 MHz clock: OpenSBI banner, Linux boot, then scripted `pwd`, `echo`, `top`
and the repository's `donut` demo at the BusyBox root shell. Tracking issue:
[#435](https://github.com/amichai-bd/nand2anything/issues/435).

**This is simulation, not board evidence.** Physical captures live in the
[hardware showcase](../README.md) and are owned by #357/#358.

## Shortcuts used (all disclosed in every caption)

| Shortcut | What it skips | What stays real |
| --- | --- | --- |
| SDRAM preload (`image_load` port of the fixture) | The boot ROM's UART/DMA image load and its `n2l-boot` banner — the ROM-to-Linux handoff is covered separately by `n2l_linux_rom_shell` | OpenSBI, kernel and initramfs execute from the SDRAM model on the real CPU/cache/MMU RTL |
| `SDRAM_FAST=1` | Slow SDRAM controller crossing (same configuration as `n2l_linux_shell_fast`) | Pin-level SDRAM model and memory controller |
| Donut baked into an external initramfs (newc cpio with `/usr/bin/donut`) preloaded at `0x83000000`; DTB `/chosen` gains `linux,initrd-start/end` | Rebuilding the kernel's built-in initramfs, or uploading 21 KiB over UART | The kernel unpacks it over its built-in rootfs; the guest prints `sha256sum /usr/bin/donut` (checked against the host build) before running it |
| Three runs | One long continuous session | Banner and Linux boot from run 1; pwd, echo, top from the paced run; donut from the donut run. Each run boots the same image (runs 2-3 add the initrd) |
| Scripted UART injector | A human typing | Bytes enter through the SoC UART receive port; the shell's own echo is recorded |
| Time compression | Hours of wall clock | Each SVG states the exact simulated cycle span; frame pacing is editorial |

## Media

| Stage | SVG / GIF |
| --- | --- |
| OpenSBI banner | [boot-banner.svg](boot-banner.svg) · [boot-banner.gif](boot-banner.gif) |
| Linux boot | [linux-boot.svg](linux-boot.svg) · [linux-boot.gif](linux-boot.gif) |
| `pwd` | [pwd.svg](pwd.svg) · [pwd.gif](pwd.gif) |
| `echo` | [echo.svg](echo.svg) · [echo.gif](echo.gif) |
| `top -b -n 1` | [top.svg](top.svg) · [top.gif](top.gif) |
| `donut 4 1` | [donut.svg](donut.svg) · [donut.gif](donut.gif) |

SVGs animate with CSS and show their first frame where animation is off; GIFs
are rasterised from the same keyframes with cairosvg (4-colour palette, 3–8
sampled keyframes per stage to keep all six under 256 KiB) and loop with
editorial timing.

**Input pacing:** the scripted injector waits for the shell's echo of each
byte plus 20k idle cycles. An earlier unpaced run dropped three `echo` bytes;
its pwd/echo/top clips were replaced by the paced run.

Measured cycles, wall clock and hashes: [provenance.json](provenance.json).

## Reproduce

```sh
T=src/nand2linux/tools/n2l_sim_showcase.py
python3 $T prepare --images <dir with memory.hex/manifest.json from linux_software.py> \
        --cc <buildroot host>/bin/riscv32-buildroot-linux-musl-gcc
nohup python3 $T run --verilator <pinned verilator> [--test-dir NAME] &   # ~1.7 h each; prepare --steps donut for the donut-only run
python3 $T render --runs test-run1,test-paced,test-donut --gif     # SVGs + GIFs (GIF needs cairosvg, pillow)
```

The run is a showcase recipe, not a regression target; it is not registered in
`targets.json` and asserts nothing beyond reaching each prompt.
