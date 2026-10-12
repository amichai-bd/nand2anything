# Doom: physical display evidence

| Set | Source | Page |
| --- | --- | --- |
| Fresh DE2-115 memory readback, 2026-10-08 | source `206b4f7` | [2026-10-08 gallery](2026-10-08/README.md) |
| Historical DE10-Lite memory readback, 2026-09-18 | recorded in [provenance.json](provenance.json) | [below](#uart-framebuffer-samples) |
| Webcam photograph, 2026-09-18 | operator load history | [below](#webcam-photograph) |

Size limits are owned by the
[DevOps output policy](../../bkm/bkm_devops.md#output-and-evidence).

## UART framebuffer samples

Read from the running DE10-Lite on 2026-09-18 with the production
[coherent capture tool](../../tools/n2d-capture/SPEC.md): Freedoom 0.13.0
artwork rendered by the bare-metal Doom engine, with two controlled
Right-key holds between samples. No pixels were traced, drawn or generated.

| Completed gameplay frame | Capture sequence | PNG |
| --- | --- | --- |
| 5 | 1 | ![Physical framebuffer frame 5](frame-005.png) |
| 9 | 2 | ![Physical framebuffer frame 9 after Right input](frame-009.png) |
| 13 | 3 | ![Physical framebuffer frame 13 after another Right input](frame-013.png) |

![Three sampled physical Doom frames](sampled.gif)

- **Sampled gameplay** at 1000 ms per frame, not real-time FPS.
- 320x200 native framebuffer pixels: no interpolation, cropping, VGA borders
  or reconstructed sync. Reconstruction does not prove VGA timing or
  electrical output.
- Capture pauses execution while the firmware clock keeps accounting for
  elapsed time. Captures took about 4.406, 3.500 and 3.266 s.

## Provenance

- The sole physical operator verified a fresh SRAM image and all 29,172,220
  bytes of firmware and game data before startup.
- Three production Capture/Client operations returned complete snapshots,
  observed release clock generations 2020/5936/8900, and ended with a running
  Ping and successful handle close.
- The firmware parks at the completed gameplay display seam, settles its
  submitted palette bank, waits two raster advances and publishes READY last.
  Maintained Halt writes back the cache; each capture reads 64,000 row-major
  indices and the matching frozen 256-entry palette shadow in 17 checked bulk
  transfers. No inactive palette-MMIO read or host palette swap supplies
  colors.
- [provenance.json](provenance.json) records hardware and consumer revisions
  (its hardware revision identifies the executed source), SOF,
  firmware/ELF/WAD, raw frame/palette and media SHA256s, UTC timestamps,
  sequence order and release generations. Raw dumps and private logs stay
  ignored.
- Clock continuity is conditional on the operator's fresh-start and
  exclusive-history attestation and observed service before and after
  capture. These are UART framebuffer readbacks, not photographs or
  Verilator screenshots.

## Webcam photograph

![Fresh real webcam still: Doom room, weapon and HUD on the physical monitor](webcam-vga.png)

A **real OV02E10 webcam photograph**: one no-audio frame captured on
2026-09-18 between 14:08:20 and 14:08:24 UTC (the operator's acquisition
interval, not a camera timestamp), after interactive play.

- Shows the monitor's Doom room, weapon and HUD, more central and less tilted
  than the earlier photograph; exposure is dim, the screen slightly oblique,
  surrounding hardware mostly dark.
- Qualitative only: not a pixel readback, simulation image, FPS measurement
  or proof of VGA electrical/sync correctness, and not claimed to match frame
  5, 9 or 13.
- The original 640x360 PNG is reproduced **byte-for-byte**: no crop,
  rotation, exposure change, retouching or generated pixels. No readable
  private material or identifiable person (the HUD face is game artwork).
- The owner explicitly requested this single photograph for the wiki; that
  authorizes no further camera use, images or sharing.
- [webcam-provenance.json](webcam-provenance.json) records original and
  published image hash, acquisition-log and operator-wrapper hashes, run
  attribution, metadata limits and a link to the hardware/firmware
  provenance. The GUI was already closed; no UART, programming or reset
  accompanied the capture. Attribution uses the operator's retained load
  history, not a new device query, and asserts neither clock continuity after
  play nor a match with a framebuffer sample.

## Reconstructing the media

With authorized captures in `workdir/captures/frame01` to `frame03`, run the
[offline decoder](../../../src/nand2doom/tools/n2d_frame_decode.py) (Python
and Pillow; no serial or hardware access):

```sh
python3 -B src/nand2doom/tools/n2d_frame_decode.py \
  --frame workdir/captures/frame01/indices.bin workdir/captures/frame01/palette.bin \
  --frame workdir/captures/frame02/indices.bin workdir/captures/frame02/palette.bin \
  --frame workdir/captures/frame03/indices.bin workdir/captures/frame03/palette.bin \
  --duration-ms 1000 1000 1000 --output workdir/doom-media
```

- The palette is 256 little-endian u32 RGB444 words, upper bits zero; each
  4-bit channel expands by multiplying by 17.
- Roundtrip checks require every PNG and GIF frame to equal those RGB bytes,
  with the specified order, durations and loop=0. The decoder proves pixel
  conversion; capture provenance proves acquisition and coherence.
- Only the three PNGs and one GIF (together < 256 KiB) are promoted; the
  webcam PNG is not a decoder output and has its own 256 KiB bound.
- Pillow 10.2.0 reproduced these files; another version must keep exact
  decoded pixels even if encoded hashes change.

## Artwork notice

Freedoom artwork is copyright © 2001–2024 Contributors to the Freedoom
project. [FREEDOOM-COPYING.txt](FREEDOOM-COPYING.txt) holds the complete
redistribution conditions and disclaimer from the pinned `freedoom-0.13.0.zip`;
contributors are credited in its `CREDITS.txt`; no endorsement is implied.
Only rendered samples and the owner-authorized photograph are reproduced, not
a WAD or engine.

## Architecture and tests

**Repository data, not board evidence.** Rendered by the
[showcase tool](../../tools/showcase/SPEC.md) from simulation, tooling and
synthesis records; `python3 -B tools/showcase/showcase.py check` fails when a
panel no longer matches its inputs.

![n2d_system elaborated hierarchy](system-hierarchy.svg)

The `system-simulation` profile of
[nand2doom-rtl-diagram.json](../../src/nand2doom/rtl-diagram/nand2doom-rtl-diagram.json):
elaborated instances, lanes by RTL source, no connections.

![Regression replay](build-and-tests.svg)

Replays [regress-level0-summary.json](regress-level0-summary.json): one real
`python3 tools/build/regress.py run --area doom --level level0 --jobs 2` at
main `6749097` in the cloud agent container (17/18 PASS, 1 SKIPPED, exit 1,
15.5 s wall), ordered by duration on a compressed timeline. The SKIPPED entry
is real: `test_n2d_doom.py` ran 32 tests and skipped 5 (four for the
unchecked-out Git LFS engine archive, one for missing Python
`compression.zstd`), and the runner counts skips as SKIPPED.

![nand2doom project stats](project-stats.svg)

Code and tests at `6749097` by the
[counting rules](../../tools/showcase/SPEC.md#counting-rules); hardware size
from the same profile. The FPGA fit is the latest recorded: the 1024-entry
fetch BTB fits in the
[#364 capacity study](../../src/nand2doom/performance-btb-capacity-364.md#resource-cost)
(recorded with [#539](https://github.com/amichai-bd/nand2anything/pull/539) on
2026-10-11: DE10-Lite 25,895 LE and 174/182 M9K, DE2-115 27,715 LE and
320/432 M9K). The study records no register count, so the panel says
"registers not recorded"; device capacities come from the
[fitted results](../../src/nand2doom/fpga/MAS.md#fitted-results). No fit was
run for the panel.
