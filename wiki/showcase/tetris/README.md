# Tetris: emulator simulation evidence

## Simulation screen samples

These three images are **Hack emulator simulation** stills, not a physical
board capture or webcam photograph. They show the original nand2tetris Tetris
Jack program rendered from the 512x256 1-bit screen memory by
[`hack_emu.py`](../../../src/nand2tetris/tools/hack_emu.py). No game pixels were
traced, drawn or AI-generated. The separately labelled webcam photograph of the
DE2-115 run is added by the firstmate and is not part of this directory yet.

| Sequence | Simulation still | PNG |
| --- | --- | --- |
| 1 | Spawn: horizontal I at columns 3..6 | ![Simulation frame 1 spawn](frame-001.png) |
| 2 | After gravity: piece dropped three rows | ![Simulation frame 2 fell](frame-002.png) |
| 3 | After left: I at columns 2..5 | ![Simulation frame 3 left](frame-003.png) |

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

Label for every asset in this directory: **simulation** (software emulator),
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
