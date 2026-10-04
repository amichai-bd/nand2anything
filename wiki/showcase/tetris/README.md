# Tetris: simulation samples and a physical photograph

## Simulation screen samples

These three images are **Hack emulator simulation** stills, not a physical
board capture or webcam photograph. They show the original nand2tetris Tetris
Jack program rendered from the 512x256 1-bit screen memory by
[`hack_emu.py`](../../../src/nand2tetris/tools/hack_emu.py). No game pixels were
traced, drawn or AI-generated. The separately labelled historical webcam photograph below shows the
DE2-115 first board run; it is a different acquisition.

| Sequence | Simulation still | PNG |
| --- | --- | --- |
| 1 | Spawn: horizontal I at columns 3..6 | ![Simulation frame 1 spawn](frame-001.png) |
| 2 | After gravity: piece dropped three rows | ![Simulation frame 2 fell](frame-002.png) |
| 3 | One left move and the next gravity drop: I at row 4, columns 2..5 | ![Simulation frame 3 left](frame-003.png) |

![Three sampled Tetris simulation frames](sampled.gif)

The GIF loops these samples in order at **1000 ms per frame**. This is
**sampled animation**, not measured real-time FPS or physical VGA sync. Every
image is native 512x256 Hack screen pixels (1 bpp), without interpolation,
cropping or reconstructed VGA borders. Emulator screen-memory PNG output does
not prove physical VGA timing or electrical output.

## Provenance

Seed **15** selects the documented first piece (horizontal I). Gravity is
parked at 100 frames between samples except for a short directed drop between
frames 1 and 2. Capture used the project-local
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
Pillow 12.3.0 produced the committed GIF bytes recorded here.

## Historical webcam photograph

![Physical first Tetris board run](webcam-vga.jpg)

This unmodified DV20 USB still shows a physical VGA monitor with a Tetris
well, a falling piece and landed cells, with the bench board's LEDs visible
above. It is retained from the [first DE2-115 run in PR #97](https://github.com/amichai-bd/nand2anything/pull/97),
not a capture of today's software or a UART framebuffer read.
The image supports visible output only; it does not prove keyboard input.
The programmed SOF SHA-256 and original photo hash are in
[webcam-provenance.json](webcam-provenance.json). The evidence bundle did not
retain the original UTC capture timestamp, so it is explicitly unknown.
