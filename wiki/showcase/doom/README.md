# Doom: physical display evidence

The [fresh DE2-115 gallery, 2026-10-08](2026-10-08/README.md) contains three
independently verified memory-readback samples from source `206b4f7`.
The historical DE10-Lite set below remains unchanged, including its attribution
and existing README references. Each set is below 256 KiB; together their eight
PNG/GIF files total 324,257 bytes under the finite
[384 KiB memory-readback exception](../../bkm/bkm_devops.md#output-and-evidence).
The webcam photograph retains its separate 256 KiB bound.

## UART framebuffer samples

These three images were read from the running DE10-Lite on 2026-09-18 using
the production [coherent capture tool](../../tools/n2d-capture/SPEC.md).
They show Freedoom 0.13.0 artwork rendered by the bare-metal Doom engine.
Two controlled Right-key holds separate the samples. No game pixels were
traced, drawn or AI-generated. The separate [webcam photograph](#webcam-photograph)
below observes the physical monitor rather than reconstructing its pixels.

| Completed gameplay frame | Capture sequence | PNG |
| --- | --- | --- |
| 5 | 1 | ![Physical framebuffer frame 5](frame-005.png) |
| 9 | 2 | ![Physical framebuffer frame 9 after Right input](frame-009.png) |
| 13 | 3 | ![Physical framebuffer frame 13 after another Right input](frame-013.png) |

![Three sampled physical Doom frames](sampled.gif)

The GIF loops these samples in order at **1000 ms per frame**. This is sampled
gameplay, not measured real-time FPS. Every image is 320x200 native framebuffer
pixels, without interpolation, cropping, VGA borders or reconstructed sync.
Framebuffer reconstruction does not prove physical VGA timing/electrical output.
Capture pauses execution; the firmware clock continues to account for elapsed
time. Captures took approximately 4.406, 3.500 and 3.266 seconds respectively.

## Provenance

The sole physical operator verified a fresh SRAM image and all 29,172,220 bytes
of firmware/game data before startup. Three production Capture/Client operations
returned complete snapshots, observed release clock generations 2020/5936/8900,
and ended with a running Ping and successful handle close. The firmware parks
at the completed gameplay display seam, settles its submitted palette bank,
waits two raster advances and publishes READY last. Maintained Halt writes back
the cache; each capture reads 64,000 row-major indices and the matching frozen
256-entry palette shadow in 17 checked bulk transfers. No inactive palette-MMIO
read or host palette swap supplies these colors.

[provenance.json](provenance.json) records exact hardware/consumer revisions,
SOF, firmware/ELF/WAD, raw frame/palette and curated-media SHA256 values, UTC
timestamps, sequence order and release generations. Raw dumps and private
operation logs remain ignored evidence; they are not repository assets. The
recorded hardware revision in `provenance.json` identifies the executed physical
source.
Clock continuity is conditional on the operator's fresh-start/exclusive-history
attestation and observed service before/after capture. These PNGs/GIF are UART
framebuffer readbacks, not photographs or Verilator screenshots.

## Webcam photograph

![Fresh real webcam still: Doom room, weapon and HUD on the physical monitor](webcam-vga.png)

This is a fresh **real OV02E10 webcam photograph**, captured as one no-audio
frame on 2026-09-18 between 14:08:20 and 14:08:24 UTC, after interactive play.
The monitor's Doom room, weapon and HUD are visible in a more central,
less tilted view than the earlier photograph. Exposure remains dim and the
screen is still slightly oblique; surrounding hardware is mostly dark. It is a
qualitative observation, not a clean pixel readback, a simulation image, an FPS
measurement or proof of VGA electrical/sync correctness. It is not claimed to
correspond to framebuffer frame 5, 9 or 13.

The original 640x360 PNG is reproduced **byte-for-byte**, without cropping,
rotation, exposure adjustment, retouching or generated pixels. Inspection found
no readable private material or identifiable person requiring removal; the face
in the HUD is game artwork. The owner explicitly requested this new single
game photograph for this repository's wiki. That does not authorize additional
camera operation, unrelated images or broader sharing.

[webcam-provenance.json](webcam-provenance.json) records the original/published
image hash, retained successful acquisition-log and operator-wrapper hashes,
run attribution, metadata limits and a link to the hardware/firmware provenance.
Times are the operator's acquisition interval, not an embedded camera timestamp.
The GUI was already closed. No UART, programming or reset operation accompanied
this capture. Hardware/software attribution uses the sole operator's retained
load history, not a new device query; it does not assert clock continuity after
interactive play or identify this photo with a recorded framebuffer sample.

## Reconstructing the media

With authorized captures saved as `workdir/captures/frame01` through `frame03`,
use the existing [offline decoder](../../../src/nand2doom/tools/n2d_frame_decode.py)
with Python and Pillow (no serial or hardware access):

```sh
python3 -B src/nand2doom/tools/n2d_frame_decode.py \
  --frame workdir/captures/frame01/indices.bin workdir/captures/frame01/palette.bin \
  --frame workdir/captures/frame02/indices.bin workdir/captures/frame02/palette.bin \
  --frame workdir/captures/frame03/indices.bin workdir/captures/frame03/palette.bin \
  --duration-ms 1000 1000 1000 --output workdir/doom-media
```

The palette is 256 little-endian u32 RGB444 words; upper bits must be zero.
Each 4-bit R/G/B channel expands by multiplication by 17. Decoder roundtrip
checks require every PNG and each GIF frame to equal those exact RGB bytes,
with the specified order/durations and loop=0. Decoder validation proves pixel
conversion; the separate capture provenance establishes acquisition/coherence.
Only the three decoded PNGs and one GIF, together below 256 KiB, are promoted
by that reconstruction recipe. The separately acquired webcam PNG is not a
decoder output and has its own 256 KiB bound.
Pillow 10.2.0 reproduced these encoded files; another version must still preserve
exact decoded pixels even if compression changes encoded hashes.

## Artwork notice

Freedoom artwork is copyright © 2001–2024 Contributors to the Freedoom project.
See [FREEDOOM-COPYING.txt](FREEDOOM-COPYING.txt) for the complete redistribution
conditions and disclaimer from the pinned `freedoom-0.13.0.zip` distribution.
Contributors are credited in that distribution's `CREDITS.txt`; no endorsement
is implied. Only rendered samples and the owner-authorized photograph showing
that artwork are reproduced here, not a WAD or engine.

## Architecture and tests

**Repository data, not board evidence.** The three panels are rendered by the
shared [showcase tool](../../tools/showcase/SPEC.md) from simulation, tooling
and synthesis records; `python3 -B tools/showcase/showcase.py check` fails when
one no longer matches its inputs.

![n2d_system elaborated hierarchy](system-hierarchy.svg)

`system-hierarchy.svg` draws the `system-simulation` profile of
[nand2doom-rtl-diagram.json](../../src/nand2doom/rtl-diagram/nand2doom-rtl-diagram.json).
Boxes are elaborated instances, lanes group them by RTL source, and no
connections are drawn.

![Regression replay](build-and-tests.svg)

`build-and-tests.svg` replays [regress-level0-summary.json](regress-level0-summary.json),
the summary of one real `python3 tools/build/regress.py run --area doom --level level0 --jobs 2`
at main commit `6749097` in the cloud agent container (17/18 PASS, 1 SKIPPED, exit 1, 15.5 s wall).
Entries are ordered by recorded duration on a compressed timeline. The SKIPPED entry is the real result in this container:
`test_n2d_doom.py` ran 32 tests and skipped 5, four because the Git LFS engine
archive is not checked out and one because Python's `compression.zstd` is
absent, and the runner counts skipped coverage as SKIPPED.

![nand2doom project stats](project-stats.svg)

`project-stats.svg` counts code and tests at commit `6749097` by the
[counting rules](../../tools/showcase/SPEC.md#counting-rules). Hardware size is
the same diagram profile; the FPGA fit is the latest recorded one, the 1024-entry fetch BTB fits in the
[#364 capacity study](../../src/nand2doom/performance-btb-capacity-364.md#resource-cost)
(recorded with [#539](https://github.com/amichai-bd/nand2anything/pull/539) on 2026-10-11:
DE10-Lite 25,895 LE and 174/182 M9K, DE2-115 27,715 LE and 320/432 M9K). That
study records no register count, so the panel says "registers not recorded";
device capacities come from the [fitted results](../../src/nand2doom/fpga/MAS.md#fitted-results). No fit was run for this
panel.
