# Doom: fresh DE2-115 memory-readback gallery

**Physical FPGA memory-readback samples**, acquired 2026-10-08 from
production source `206b4f74d24cfe5522994757aa44e694f01e5e96` at 25 MHz after
a fresh SOF program and full verified firmware/Freedoom load. This is the
executed source, not a claim that the gallery PR head ran on the board. The
[historical DE10-Lite gallery](../README.md#uart-framebuffer-samples) keeps its
files and attribution.

| Completed gameplay frame | Sequence | Native 320x200 PNG | Bytes |
| --- | --- | --- | --- |
| 41 | 1 | ![Starting room and HUD](frame-041.png) | 24,810 |
| 81 | 2 | ![Room after first Right tap](frame-081.png) | 26,338 |
| 126 | 3 | ![Side alcove after second Right tap](frame-126.png) | 24,277 |

![Three fresh sampled Doom frames](sampled.gif)

**Sampled animation** in that order, three 1000 ms frames, loop=0, 83,862
bytes; editorial durations, not FPS. This set totals **159,287 bytes**; with
the unchanged 164,970-byte historical set, memory-readback media totals
**324,257 bytes**, within the
[finite 384 KiB exception](../../../bkm/bkm_devops.md#output-and-evidence)
and each set below 256 KiB. No new photograph is published here.

<!-- wiki-budget: verbatim acquisition commands and the exact-verification script are the reproduction record -->

## Acquisition and qualification

The [capture specification](../../../tools/n2d-capture/SPEC.md) owns the ABI,
deadlines and failure handling.

| Item | Value |
| --- | --- |
| Addresses (resolved from this manifest/ELF, not copied from history) | 1120-byte mailbox `0x9c900`, request `0x9c90c`, frozen palette `0x9c960`, linked identity `0x39e98` |
| Display seam | completes the pending swap, copies displayed front to back, settles palette coherence, waits two raster advances, publishes READY last |
| Per capture | 64,000 indices plus 1024 palette bytes in exactly 17 checked bulk exchanges; maintained Halt writes back caches; release succeeds, clock generation advances, handle closes; no inactive palette-MMIO read or host color substitution |
| Load | fresh, 29,194,492 bytes, zero skipped, then a running Ping |
| Sequences | 1/2/3 at completed gameplay frames 41/81/126; release and close succeeded for all three |
| Input between captures | `n2d_jtag_keyboard.py --seconds 5 --yes key 'Turn right' --mode tap --hold 0.35` (make `E0 74`, break `E0 F0 74`), then a requested 0.5 s neutral interval. Make-to-break holds were not measured; whole commands took 1.82 and 1.57 s including transport, so no held duration is inferred |
| Agreed envelope | fifteen-minute replacement slot and final **HALTED** state, agreed before delegation |
| Capture deadlines | entry age ≤ 10 s, 120 s operation, 105 s new-command cutoff, 15 s generation, 30 s READY |
| Generation triples (before/READY/after) | 2/18698/18699, 18738/34600/34602, 34646/72559/72562 |

Fresh programming, load and resume establish the conditional clock history;
continuity depends on the operator's exclusive-history attestation and
observed service. The final maintained Halt ends that interval and resources
were released; no later indefinite Resume is qualified.

[provenance.json](provenance.json) records source, build, tool and artifact
hashes; raw report, index, palette and RGB hashes; frame metadata, release
progress, input limits and publication budgets, without private paths. The
reused SOF was qualified against all 46 board source and constraint inputs,
identical board configuration and the original fit gate; no identical RTL was
rebuilt. Focused capture/helper/decoder tests (46) and control tests (57)
passed, as did native Verilator `n2d_capture` and `n2d_capture_system` at
seed 68; the system gate covers real double-buffer captures, public VGA
RGB/sync, release and clock progress, separately from physical acquisition.

All three PNGs were inspected: room, wall/weapon and side alcove views are
distinct; only Freedoom scene/HUD pixels appear (the HUD face is artwork), no
private material or identifiable person. No cropping, interpolation,
recoloring or generated pixels. Readback establishes framebuffer contents,
not VGA electrical/sync behavior or FPS; capture pauses execution. These are
not photographs or electrical VGA captures.

## Reproducing qualified build and acquisition

These commands document the executed procedure and grant no device access.
The authorized operator reserves the board, verifies device, wiring and
voltages, rehashes the qualified inputs, supplies the verified
port/cable/device and agrees the final state before any live option. Stop on
failed or uncertain state: no automatic reload, Resume or recovery. Use a
fresh known load, never Resume an old halted image. The SOF may be reused
only after all relevant source, configuration and constraint hashes match
provenance again.

```sh
python3 -B src/nand2doom/tools/n2d_doom.py build --variant production \
  --output workdir/software/n2d_doom --picolibc-prefix workdir/toolchain/usr
python3 -B src/nand2doom/tools/n2d_capture.py --dry-run --baud de2_115 \
  --manifest workdir/software/n2d_doom/manifest.json \
  --hardware-image workdir/bench/validated.sof --output workdir/captures/frame01
# Authorized operator only; verified variables are not public machine paths.
python3 -B src/nand2doom/tools/n2d_play.py --board de2_115 \
  --port "$N2D_CAPTURE_PORT" --sof workdir/bench/validated.sof \
  --manifest workdir/software/n2d_doom/manifest.json \
  --force-full --controls none --timeout 0.5 --budget 300
python3 -B src/nand2doom/tools/n2d_capture.py --baud de2_115 \
  --manifest workdir/software/n2d_doom/manifest.json \
  --hardware-image workdir/bench/validated.sof --output workdir/captures/frame01 \
  --port "$N2D_CAPTURE_PORT" --timeout 0.5 --clock-history-attested
python3 -B src/nand2doom/tools/n2d_jtag_keyboard.py \
  --cable "$N2D_CAPTURE_CABLE" --device "$N2D_CAPTURE_DEVICE" \
  --seconds 5 --yes key 'Turn right' --mode tap --hold 0.35
```

Start the first capture within five seconds of fresh Resume and running Ping.
After each successful capture and release, one Right command and a 0.5 s
neutral interval precede the next capture (frame02, then frame03), each in a
distinct output directory, with a truthful history attestation each time.
Confirm all three releases and handle closes before the agreed final Halt and
resource release. Provenance pins compiler, libc, source hashes and tool
versions; a later build resolves its own ELF addresses and identity.

## Offline reproduction and exact verification

With Python 3.12.3, Pillow 10.2.0 and authorized raw captures (no device
access):

```sh
python3 -B src/nand2doom/tools/n2d_frame_decode.py \
  --frame workdir/physical/captures/frame01/indices.bin workdir/physical/captures/frame01/palette.bin \
  --frame workdir/physical/captures/frame02/indices.bin workdir/physical/captures/frame02/palette.bin \
  --frame workdir/physical/captures/frame03/indices.bin workdir/physical/captures/frame03/palette.bin \
  --duration-ms 1000 1000 1000 --output workdir/fresh-media
```

Outputs `frame-000.png` to `frame-002.png` are published frames 41/81/126.
Palette entries are little-endian u32 RGB444, upper bits zero, each nibble
expanded by 17. Independent integer arithmetic compared every PNG and GIF RGB
pixel with the raw indices and palette and checked count, order, durations,
loop, dimensions and hashes; pairwise changed-pixel counts are 42,700, 42,057
and 41,242. All passed, independently of decoder helpers.

Raw reports and logs stay with the operator through review and are not
published; the indexed PNGs keep the exact raw pixels recoverable after
cleanup. From the repository root, this check rebuilds each index buffer and
palette, verifies their recorded hashes, then checks PNG/GIF RGB and budgets:

```python
from pathlib import Path
from hashlib import sha256
import json
from PIL import Image

base = Path('wiki/showcase/doom/2026-10-08')
p = json.loads((base / 'provenance.json').read_text())
rgb_frames = []
for f in p['frames']:
    path = base / f['png']
    assert path.stat().st_size == f['png_bytes']
    assert sha256(path.read_bytes()).hexdigest() == f['png_sha256']
    with Image.open(path) as im:
        assert im.mode == 'P' and im.size == (320, 200)
        indices = im.tobytes()
        channels = im.getpalette()
        assert len(channels) == 768 and all(c % 17 == 0 for c in channels)
        words = [(channels[i] // 17) * 256 +
                 (channels[i+1] // 17) * 16 + channels[i+2] // 17
                 for i in range(0, 768, 3)]
        palette = b''.join(w.to_bytes(4, 'little') for w in words)
        assert sha256(indices).hexdigest() == f['indices_sha256']
        assert sha256(palette).hexdigest() == f['palette_sha256']
        rgb = bytes(c for index in indices for c in channels[index*3:index*3+3])
        assert rgb == im.convert('RGB').tobytes()
        assert sha256(rgb).hexdigest() == f['rgb_sha256']
        rgb_frames.append(rgb)
gif = base / 'sampled.gif'
assert sha256(gif.read_bytes()).hexdigest() == p['gif']['sha256']
assert gif.stat().st_size == p['gif']['bytes']
with Image.open(gif) as im:
    assert im.size == (320, 200) and im.n_frames == 3 and im.info['loop'] == 0
    for i, rgb in enumerate(rgb_frames):
        im.seek(i)
        assert im.info['duration'] == 1000
        assert im.convert('RGB').tobytes() == rgb
old = base.parent
historical = sum((old / name).stat().st_size for name in
                 ['frame-005.png', 'frame-009.png', 'frame-013.png', 'sampled.gif'])
fresh = sum((base / f['png']).stat().st_size for f in p['frames']) + gif.stat().st_size
assert (historical, fresh, historical + fresh) == (164970, 159287, 324257)
assert historical <= 256*1024 and fresh <= 256*1024
assert historical + fresh <= 384*1024
print('PASS: raw hashes, exact RGB, GIF order/timing and finite media budgets')
```

## Artwork notice

Freedoom 0.13.0 artwork is copyright © 2001–2024 Contributors to the Freedoom
project. The [complete redistribution notice](../FREEDOOM-COPYING.txt) applies;
contributors are credited in the upstream `CREDITS.txt`; no endorsement is
implied. No commercial WAD, firmware or engine is published.
