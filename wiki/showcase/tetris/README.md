# Tetris: simulation samples and physical photographs

## Simulation screen samples

**Label: Hack emulator simulation**, not a board capture or photograph. The
nand2tetris Tetris Jack program rendered from the 512x256 1-bit screen memory
by [`hack_emu.py`](../../../src/nand2tetris/tools/hack_emu.py); no pixels were
traced, drawn or generated. The [photographs](#physical-photographs) are a
separate acquisition.

| Sequence | Simulation still | PNG |
| --- | --- | --- |
| 1 | Initialized spawn: I piece at row 0, columns 3..6 | ![Simulation frame 1 spawn](frame-001.png) |
| 2 | After three gravity drops: I piece at row 3, columns 3..6 | ![Simulation frame 2 fell](frame-002.png) |
| 3 | One left move and the next gravity drop: I piece at row 4, columns 2..5 | ![Simulation frame 3 left](frame-003.png) |

Captions are the `label` fields of [provenance.json](provenance.json). The
capture tool derives them from pixels: every board cell is checked against
the [Tetris SPEC](../../tools/n2t-sw/SPEC.md#showcase-capture) block geometry
and the piece is identified from the SPEC masks, so another `--seed` names
its own piece.

![Three sampled Tetris simulation frames](sampled.gif)

**Sampled animation** at 1000 ms per frame, not real-time FPS or VGA sync.
Native 512x256 1-bpp pixels, no interpolation, cropping or VGA borders.
Screen-memory output proves neither VGA timing nor electrical output.

## Provenance

- Seed **15** selects the documented first piece (horizontal I). Capture
  starts once the game reaches its frame-wait loop with the piece drawn.
- Gravity is parked at 100 frames between samples, except a one-frame
  directed period between frames 1 and 2; that period drops the piece once
  more on the step applying frame 3's left move.
- [`tetris_showcase_capture.py`](../../../src/nand2tetris/tools/tetris_showcase_capture.py)
  builds the ROM from `src/nand2tetris/sw/{tetris,os}` and reuses the
  emulator's `screen_png` path.
- [provenance.json](provenance.json) records source commit, seed, exact
  command, ROM and media SHA256s, and the Pillow version that produced the
  GIF. Raw build trees stay in ignored `workdir/`.

## Reconstructing the media

On the recorded `source_commit`, or any later commit with the same capture
tool and Tetris sources:

```sh
python3 -B src/nand2tetris/tools/tetris_showcase_capture.py \
  --output workdir/n2t/tetris-showcase/capture --seed 15
```

Promote only the three PNGs, `sampled.gif` and `provenance.json`, after their
SHA256s match provenance. The tool verifies GIF pixels against the PNGs;
encoded GIF bytes may differ across Pillow versions with identical pixels.

## Physical photographs

Physical media is labelled apart from, and never derived from, the
simulation samples.

### DE2-115 webcam photograph (tracked in #230)

**Not captured.** [Issue #230](https://github.com/amichai-bd/nand2anything/issues/230)
owns a webcam photograph of the current Tetris image on the DE2-115 and the
deferred physical checks; nothing here stands in for it. Reserved slot:

| Field | Reserved value |
| --- | --- |
| Path | `wiki/showcase/tetris/webcam-de2-115.jpg` (unmodified DV20 USB still) |
| Provenance | `wiki/showcase/tetris/webcam-de2-115-provenance.json`: capture UTC time, source commit, programmed SOF SHA-256, photo SHA-256, size, board and observation |
| Caption | Physical DE2-115 VGA output photographed by the DV20 USB webcam, with the source commit and what the image does and does not establish |

Publishing it adds the file names to the
[DevOps output policy](../../bkm/bkm_devops.md#output-and-evidence) in the same
change.

### Historical webcam photograph

![Physical first Tetris board run](webcam-vga.jpg)

Unmodified DV20 USB still of a physical VGA monitor showing a Tetris well, a
falling piece and landed cells, with the bench board's LEDs above. From the
[first DE2-115 run in PR #97](https://github.com/amichai-bd/nand2anything/pull/97),
not today's software or a UART framebuffer read. It shows visible output only,
not keyboard input. [webcam-provenance.json](webcam-provenance.json) holds the
programmed SOF SHA-256 and photo hash; the capture UTC time was not retained
and is explicitly unknown.

## Architecture and tests

**Repository data, not board evidence.** Rendered by the
[showcase tool](../../tools/showcase/SPEC.md) from simulation, tooling and
synthesis records; `python3 -B tools/showcase/showcase.py check` fails when a
panel no longer matches its inputs.

![hack_computer elaborated hierarchy](system-hierarchy.svg)

The `hack-computer` profile of
[nand2tetris-rtl-diagram.json](../../src/nand2tetris/rtl-diagram/nand2tetris-rtl-diagram.json):
elaborated instances, lanes by RTL source, no connections.

![Regression replay](build-and-tests.svg)

Replays [regress-level0-summary.json](regress-level0-summary.json): one real
`python3 tools/build/regress.py run --area tetris --level level0 --jobs 2` at
main `6749097` in the cloud agent container (17/17 PASS, 37.5 s wall),
ordered by duration on a compressed timeline.

![nand2tetris project stats](project-stats.svg)

Code and tests at `6749097` by the
[counting rules](../../tools/showcase/SPEC.md#counting-rules); hardware size
from the same profile; FPGA fit from the DE2-115
[synthesis results](../../src/nand2tetris/fpga/DE2-115.md#synthesis-results)
recorded with [#227](https://github.com/amichai-bd/nand2anything/pull/227) on
2026-10-06 (no source commit named there). No fit was run for the panel.
