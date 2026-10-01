# nand2doom offline frame decoder specification

## Implementation and format

[`n2d_frame_decode.py`](../../../src/nand2doom/tools/n2d_frame_decode.py) is a pure
format/encoding API with a small local-file CLI. The video
[HAS](../../src/nand2doom/video/HAS.md#framebuffer-and-palette) owns the fixed
format: 320x200 pixels, one row-major index byte per pixel, 256 palette entries
each represented by a little-endian uint32 with only low 12 bits used as RGB444.
All other bits must be zero. The decoder requires exactly 64,000 and 1,024 bytes,
respectively; the framebuffer's reserved tail is not part of an input snapshot.

Palette nibble expansion is `R = ((word >> 8) & 15) * 17`,
`G = ((word >> 4) & 15) * 17`, `B = (word & 15) * 17`.
Output images are 320x200 with no resizing, borders, interpolation, annotations,
transparency, gamma metadata or dithering. They are not physical VGA captures.

## API

- `decode_frame(indices: bytes, palette: bytes) -> bytes`: validates immutable
  byte inputs and returns 192,000 row-major RGB888 bytes; standard library only.
- `encode_frames(frames, durations_ms) -> EncodedFrames`: accepts a list/tuple
  of 1..16 `(indices, palette)` pairs and a list/tuple of equally many durations.
  Returns `.pngs` (tuple of encoded byte strings) and `.gif` (encoded bytes).
  No files, ports, clocks or hardware are accessed. Invalid inputs raise
  `ValueError`; image encoding requires Pillow, imported lazily.

Durations must be integers (not booleans), multiples of 10 ms, in 10..60,000 ms.
They specify sampled presentation pacing, not measured game FPS. Each sample is
retained, including repeated identical or black frames. GIF loops indefinitely.

Pillow's public `GifImagePlugin.getheader` / `getdata` helpers encode full-frame
rectangles with local palettes and disposal 1; this avoids high-level GIF save's
automatic merging of identical adjacent samples. PNG compression is fixed at
level 9 without optimization. No palette quantization is performed. Every encode
independently reopens all PNGs and the GIF to check exact RGB pixels, sample count,
durations and loop setting. Encoder behavior changes fail rather than silently
alter output. These helpers are legacy public APIs: dependency upgrades require
the focused regression. Verified dependency baseline is Pillow 10.2.0; no package
is installed automatically. Byte-level determinism is within the same Pillow/
compression-library environment, not promised across dependency versions.

Per-PNG output is bounded to 256 KiB and the entire GIF to 4 MiB. Maximum raw
input is 16 x (64,000 + 1,024) bytes; validation rejects an excessive frame count
before reading image files. The fixed image size and count bound encoder memory.

## CLI

Use Python 3.10 or newer. Repeat `--frame INDICES PALETTE` in desired order and
give one duration per frame. Inputs are explicit local regular files (input
symlinks to regular files are allowed) and reads are bounded to expected length
plus one byte. Examples assume snapshots already exist:

```text
python src/nand2doom/tools/n2d_frame_decode.py --help
python src/nand2doom/tools/n2d_frame_decode.py --frame workdir/scene.idx workdir/scene.pal --frame workdir/turn.idx workdir/turn.pal --duration-ms 500 500 --output workdir/doom-frames --dry-run
python src/nand2doom/tools/n2d_frame_decode.py --frame workdir/scene.idx workdir/scene.pal --frame workdir/turn.idx workdir/turn.pal --duration-ms 500 500 --output workdir/doom-frames
```

`--output` is mandatory and relative to the owning checkout root, not the current
working directory. It must be a fresh directory strictly below `workdir/`.
Absolute paths, traversal, drive/backslash forms, any symlink in the output path,
any existing non-directory component (including `workdir` itself), and any
already-existing leaf are rejected. Parents are checked again after
encoding. This is protection against erroneous paths, not a security boundary
against concurrent adversarial filesystem changes. Never run in an untrusted
shared output directory. No pre-existing artifact is overwritten or deleted.

`--dry-run` validates all local bytes/durations/output paths and prints a plan
without importing Pillow, creating directories, or writing outputs. Help also
works without site packages. Exit 0 means success; validation, dependency and
filesystem errors return 2. Argument-parser errors also return 2.

A successful encode writes `frame-000.png`, etc., `sampled.gif`, and finally
`decode.json`. The JSON contains dimensions, ordered input SHA-256 values,
durations, output names and image SHA-256 values. It explicitly says that
hardware provenance/coherence were not verified. It contains no automatic time,
host details or game assets. An I/O failure may leave partial output; absence of
the final JSON means incomplete publication. Choose a new directory to retry;
the tool never deletes artifacts or retries writes automatically.

## Verification

The [focused tests](../../../src/nand2doom/tools/tests/test_n2d_frame_decode.py)
use only generated synthetic bytes under ignored workdir output, never source
game assets. They cover channels/endianness, row and index boundaries, high bits,
length/type/count/duration failures, per-frame palette changes, identical/black
frames, exact PNG/GIF pixel readback, deterministic bytes, size limits, output
confinement, missing Pillow, and help/dry-run without site packages.

```text
python3 -B -m unittest discover -s src/nand2doom/tools/tests -p test_n2d_frame_decode.py -v
```

No RTL changes, Verilator run, camera use or physical hardware acceptance is
implied by these tests. The [UART tool](../n2d-uart/SPEC.md) remains the separate
transport owner; this decoder does not import it.
