# Tetris: simulation samples and physical photographs

## Simulation screen samples

These three images are **Hack emulator simulation** stills, not a physical
board capture or webcam photograph. They show the original nand2tetris Tetris
Jack program rendered from the 512x256 1-bit screen memory by
[`hack_emu.py`](../../../src/nand2tetris/tools/hack_emu.py). No game pixels were
traced, drawn or AI-generated. The separately labelled
[webcam photographs](#physical-photographs) below are a different acquisition.

| Sequence | Simulation still | PNG |
| --- | --- | --- |
| 1 | Initialized spawn: I piece at row 0, columns 3..6 | ![Simulation frame 1 spawn](frame-001.png) |
| 2 | After three gravity drops: I piece at row 3, columns 3..6 | ![Simulation frame 2 fell](frame-002.png) |
| 3 | One left move and the next gravity drop: I piece at row 4, columns 2..5 | ![Simulation frame 3 left](frame-003.png) |

The captions are the `label` fields in [provenance.json](provenance.json). The
capture tool derives them from the screen pixels: every board cell is checked
against the [Tetris SPEC](../../tools/n2t-sw/SPEC.md#showcase-capture) block
geometry and the spawned piece is identified from the SPEC piece masks, so a
different `--seed` yields captions naming that seed's piece.

![Three sampled Tetris simulation frames](sampled.gif)

The GIF loops these samples in order at **1000 ms per frame**. This is
**sampled animation**, not measured real-time FPS or physical VGA sync. Every
image is native 512x256 Hack screen pixels (1 bpp), without interpolation,
cropping or reconstructed VGA borders. Emulator screen-memory PNG output does
not prove physical VGA timing or electrical output.

## Provenance

Seed **15** selects the documented first piece (horizontal I). Capture
starts only after the game reaches its frame-wait loop with the piece drawn.
Gravity is parked at 100 frames between samples except for a short directed
period of one frame between frames 1 and 2; that period still drops the piece
once more on the step that applies the left move of frame 3. Capture used the project-local
[`tetris_showcase_capture.py`](../../../src/nand2tetris/tools/tetris_showcase_capture.py)
helper, which builds the ROM from `src/nand2tetris/sw/{tetris,os}` and reuses
the existing emulator `screen_png` path.

[provenance.json](provenance.json) records the source commit, seed, exact
command, ROM and curated-media SHA256 values. Raw build trees and temporary
workdir outputs remain ignored evidence; they are not repository assets.

Label for the screen PNGs and sampled GIF: **simulation** (software emulator),
not Verilator RTL raster capture, not a photograph.

## Reconstructing the media

From the repository root, on the recorded `source_commit` (or any later commit
that still contains the same capture tool and Tetris sources):

```sh
python3 -B src/nand2tetris/tools/tetris_showcase_capture.py \
  --output workdir/n2t/tetris-showcase/capture --seed 15
```

Promote only the three PNGs, `sampled.gif` and `provenance.json` after checking
that the PNG/GIF SHA256 values match [provenance.json](provenance.json). The GIF
pixels are verified against the source PNGs by the capture tool; encoded GIF
bytes can vary with the Pillow version even when decoded pixels match.
`provenance.json` records the Pillow version that produced the committed GIF
bytes.

## Physical photographs

Physical media is labelled separately from the simulation samples above and
is never derived from them.

### DE2-115 webcam photograph (tracked in #230)

**Not captured.** A webcam photograph of the current Tetris image running on
the DE2-115 is tracked in
[issue #230](https://github.com/amichai-bd/nand2anything/issues/230), which owns
the deferred physical checks. This entry makes no physical claim: no image is
shown here and none of the simulation media stands in for it. #230 fills the
reserved slot:

| Field | Reserved value |
| --- | --- |
| Path | `wiki/showcase/tetris/webcam-de2-115.jpg` (unmodified DV20 USB still) |
| Provenance | `wiki/showcase/tetris/webcam-de2-115-provenance.json`: capture UTC time, source commit, programmed SOF SHA-256, photo SHA-256, size, board and observation |
| Caption | Physical DE2-115 VGA output photographed by the DV20 USB webcam, with the source commit and what the image does and does not establish |

Publishing it under #230 adds the exact file names to the
[DevOps output policy](../../bkm/bkm_devops.md#output-and-evidence) in the
same change.

### Historical webcam photograph

![Physical first Tetris board run](webcam-vga.jpg)

This unmodified DV20 USB still shows a physical VGA monitor with a Tetris
well, a falling piece and landed cells, with the bench board's LEDs visible
above. It is retained from the [first DE2-115 run in PR #97](https://github.com/amichai-bd/nand2anything/pull/97),
not a capture of today's software or a UART framebuffer read.
The image supports visible output only; it does not prove keyboard input.
The programmed SOF SHA-256 and original photo hash are in
[webcam-provenance.json](webcam-provenance.json). The evidence bundle did not
retain the original UTC capture timestamp, so it is explicitly unknown.

## Architecture and tests

**Repository data, not board evidence.** The three panels are rendered by the
shared [showcase tool](../../tools/showcase/SPEC.md) from simulation, tooling
and synthesis records; `python3 -B tools/showcase/showcase.py check` fails when
one no longer matches its inputs.

![hack_computer elaborated hierarchy](system-hierarchy.svg)

`system-hierarchy.svg` draws the `hack-computer` profile of
[nand2tetris-rtl-diagram.json](../../src/nand2tetris/rtl-diagram/nand2tetris-rtl-diagram.json).
Boxes are elaborated instances, lanes group them by RTL source, and no
connections are drawn.

![Regression replay](build-and-tests.svg)

`build-and-tests.svg` replays [regress-level0-summary.json](regress-level0-summary.json),
the summary of one real `python3 tools/build/regress.py run --area tetris --level level0 --jobs 2`
at main commit `6749097` in the cloud agent container (17/17 PASS, 37.5 s wall).
Entries are ordered by recorded duration on a compressed timeline.

![nand2tetris project stats](project-stats.svg)

`project-stats.svg` counts code and tests at commit `6749097` by the
[counting rules](../../tools/showcase/SPEC.md#counting-rules). Hardware size is
the same diagram profile; the FPGA fit is the DE2-115 [synthesis results](../../src/nand2tetris/fpga/DE2-115.md#synthesis-results) recorded with [#227](https://github.com/amichai-bd/nand2anything/pull/227) on 2026-10-06; that section names no source commit. No fit was run for this
panel.
