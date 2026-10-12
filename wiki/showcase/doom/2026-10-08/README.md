# Doom: fresh DE2-115 memory-readback gallery

These are **physical FPGA memory-readback samples** acquired on 2026-10-08
from production source `206b4f74d24cfe5522994757aa44e694f01e5e96` at 25 MHz.
A fresh SOF program and full verified firmware/Freedoom load preceded startup.
This is the executed source, not a claim that the gallery PR head ran on board.
The [historical DE10-Lite gallery](../README.md#uart-framebuffer-samples) retains
its original files, attribution and README references.

| Completed gameplay frame | Sequence | Native 320x200 PNG | Bytes |
| --- | --- | --- | --- |
| 41 | 1 | ![Starting room and HUD](frame-041.png) | 24,810 |
| 81 | 2 | ![Room after first Right tap](frame-081.png) | 26,338 |
| 126 | 3 | ![Side alcove after second Right tap](frame-126.png) | 24,277 |

![Three fresh sampled Doom frames](sampled.gif)

The GIF is **sampled animation**, in that order, with three 1000 ms frames and
loop=0; it is 83,862 bytes. These editorial durations do not measure FPS.
All four files total **159,287 bytes**. Together with the unchanged historical
164,970-byte set, memory-readback media totals **324,257 bytes**, below the
[finite 384 KiB exception](../../../bkm/bkm_devops.md#output-and-evidence).
Each individual set is below 256 KiB. The existing webcam has its separate
256 KiB bound; no new photograph is published here.

## Acquisition and qualification

The [capture specification](../../../tools/n2d-capture/SPEC.md) owns the ABI,
deadlines and failure handling. The actual 1120-byte mailbox at `0x9c900`,
request at `0x9c90c`, frozen palette at `0x9c960` and linked identity at `0x39e98`
were resolved from this manifest/ELF rather than copied from historical addresses.
The double-buffer seam completes the pending swap, copies displayed front to
back, settles palette coherence and waits two raster advances before publishing
READY last. Each capture reads 64,000 indices plus 1024 palette bytes in exactly
17 checked bulk exchanges. Maintained Halt writes back caches; release succeeds,
clock generation advances and the handle closes. No inactive palette-MMIO read
or host color substitution supplies pixels.

The physical operator verified the fresh load (29,194,492 bytes, zero skipped)
and a running Ping, acquired sequences 1/2/3 at completed gameplay frames
41/81/126, and reported successful release and close for all three. The two
intervening commands used `n2d_jtag_keyboard.py --seconds 5 --yes key
'Turn right' --mode tap --hold 0.35`, sending make `E0 74` and break `E0 F0 74`,
with requested 0.5-second neutral intervals afterward. Actual make-to-break
holds were not measured: whole commands took 1.82 and 1.57 seconds, including
transport overhead. No precise held duration is inferred from them.

A fifteen-minute replacement slot and final **HALTED** state were explicitly
agreed before delegation. Fresh programming/load/resume establishes the
conditional clock history; captures enforce entry age at most 10 seconds,
120-second operation deadline, 105-second new-command cutoff, 15-second
generation deadline and 30-second READY deadline. Observed generation triples
(before/READY/after) were 2/18698/18699, 18738/34600/34602 and
34646/72559/72562. Clock continuity depends on the operator's exclusive-history
attestation and observed service; the final maintained Halt ends that running
interval. Resources were released. No indefinite later Resume is qualified.

[provenance.json](provenance.json) records source/build/tool/artifact hashes,
raw report/index/palette/RGB hashes, frame metadata, release progress, input
limits and publication budgets without private machine paths. The reused SOF
was qualified against all 46 board source/constraint inputs, identical board
configuration and the original fit gate; no identical RTL was rebuilt.
Focused capture/helper/decoder tests passed (46), control tests passed (57),
and native Verilator `n2d_capture` and `n2d_capture_system` passed at seed 68.
The system gate covers real double-buffer captures, public VGA RGB/sync,
release and clock progress; simulation is separate from physical acquisition.

All three PNGs were visually inspected: room, wall/weapon, then side alcove
views are distinct. Only Freedoom scene/HUD pixels appear; no readable private
material or identifiable person appears. The HUD face is artwork. No cropping,
interpolation, recoloring or generated pixels were applied. Readback establishes
framebuffer contents, not physical VGA electrical/sync behavior or measured FPS.
Capture pauses execution. The samples are hardware memory readback, not a
photograph, an electrical VGA capture or measured real-time FPS.

## Reproducing qualified build and acquisition

These commands document the executed procedure; they grant no device access.
The authorized operator must reserve the board, verify device/wiring/voltages,
rehash the qualified inputs, supply the verified port/cable/device and agree
final state before using live options. Stop on failed or uncertain state;
there is no automatic reload, Resume or recovery. Use a fresh known load,
never Resume an old indefinitely halted image. The SOF hash and its original
fit evidence are recorded in provenance; reproduction may reuse it only after
all relevant source/configuration/constraint hashes match again.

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

Start the first capture within five seconds after fresh Resume/running Ping.
After successful capture/release, one Right command and a 0.5-second neutral
interval precede frame02. Repeat that input once before frame03, using distinct
output directories. The history attestation must remain truthful for each
capture. Confirm all three successful releases/handle closes before the agreed
final maintained Halt and resource release. Compiler/libc/source hashes and tool
versions in provenance pin the build; a later build must resolve its own ELF
addresses and identity rather than reuse these addresses.

## Offline reproduction and exact verification

Use Python 3.12.3 and Pillow 10.2.0 with authorized raw captures, without device
access:

```sh
python3 -B src/nand2doom/tools/n2d_frame_decode.py \
  --frame workdir/physical/captures/frame01/indices.bin workdir/physical/captures/frame01/palette.bin \
  --frame workdir/physical/captures/frame02/indices.bin workdir/physical/captures/frame02/palette.bin \
  --frame workdir/physical/captures/frame03/indices.bin workdir/physical/captures/frame03/palette.bin \
  --duration-ms 1000 1000 1000 --output workdir/fresh-media
```

Outputs `frame-000.png` through `frame-002.png` correspond to published frames
41/81/126. Raw palette entries are little-endian u32 RGB444 with upper bits zero;
each nibble expands by 17. Independent integer arithmetic compared every PNG
and GIF RGB pixel to the raw indices/palette, and checked count/order/durations,
loop, dimensions and hashes. Pairwise changed pixel counts are 42,700, 42,057
and 41,242. All checks passed, independently of decoder helper functions.

Raw reports and operation logs remain ignored evidence with the operator through
review; they are not publication assets. Exact raw pixels remain recoverable
from these indexed PNGs after disposable raw-output cleanup. From the repository
root, this independent check reconstructs each original index buffer and full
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
project. The existing [complete redistribution notice](../FREEDOOM-COPYING.txt)
applies to these rendered samples; contributors are credited in the upstream
`CREDITS.txt`. No endorsement is implied. No commercial WAD, firmware or engine
is published as gallery media.
