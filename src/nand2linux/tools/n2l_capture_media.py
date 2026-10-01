"""Offline #79 sequential memory-derived digital reconstruction, not a raster/photo.

No transport or device API. Capture/loaded-image provenance requires separate
review; accepting this fixed artifact does not authenticate its producer.
"""
from dataclasses import dataclass
from io import BytesIO
import struct

MAGIC = b'N2LCAP01'
SAMPLE_BYTES = 6528
CAPTURE_BYTES = 64 + 2 * SAMPLE_BYTES
LABEL = 'Sequential memory-derived digital reconstruction; not an atomic raster or photograph'


@dataclass(frozen=True)
class Capture:
    ticks: tuple[int, int, int, int]
    ctrl: int
    color: int
    cells: bytes
    font: bytes
    statuses: tuple[int, int, int, int]


def decode(data: bytes, font_reference: bytes) -> Capture:
    """Reject incomplete/unstable samples and a font unlike the qualified build."""
    if len(data) != CAPTURE_BYTES or data[:8] != MAGIC:
        raise ValueError('capture magic/size')
    total, count = struct.unpack_from('<II', data, 8)
    if (total, count) != (CAPTURE_BYTES, 2) or any(data[48:64]):
        raise ValueError('capture header/reserved fields')
    ticks = struct.unpack_from('<4Q', data, 16)
    a, b, c, d = ticks
    if not (a <= b <= c <= d and c - b >= 50_000_000 and d - a < 2_000_000_000):
        raise ValueError('capture monotonic bounds/separation')
    passes = []
    statuses = []
    for offset in (64, 64 + SAMPLE_BYTES):
        part = data[offset:offset + SAMPLE_BYTES]
        pre, post = struct.unpack_from('<4I', part), struct.unpack_from('<4I', part, 6512)
        for ctrl, color, status, geometry in (pre, post):
            if ctrl & ~1 or color & ~255 or status & ~7 or geometry != 0x10081e50:
                raise ValueError('register mask/geometry')
        if pre[:2] + pre[3:] != post[:2] + post[3:]:
            raise ValueError('settings changed during sample')
        passes.append((pre[0], pre[1], part[16:2416], part[2416:6512]))
        statuses.extend((pre[2], post[2]))
    if passes[0] != passes[1]:
        raise ValueError('cells/font/settings changed between samples')
    ctrl, color, cells, font = passes[0]
    if len(font_reference) != 4096 or font != font_reference:
        raise ValueError('captured font differs from qualified reference')
    return Capture(ticks, ctrl, color, cells, font, tuple(statuses))


def palette() -> bytes:
    """Exact digital IRGB -> RGB8 by nibble replication, not monitor calibration."""
    result = bytearray()
    for index in range(16):
        on, off = (255, 85) if index & 8 else (170, 0)
        result.extend(on if index & bit else off for bit in (4, 2, 1))
    return bytes(result)


def indices(capture: Capture) -> bytes:
    result = bytearray(640 * 480)
    if not capture.ctrl:
        return bytes(result)
    foreground, background = capture.color >> 4, capture.color & 15
    for y in range(480):
        for column in range(80):
            glyph = capture.cells[(y // 16) * 80 + column]
            row = capture.font[glyph * 16 + y % 16]
            at = y * 640 + column * 8
            for bit in range(8):
                result[at + bit] = foreground if row & (1 << bit) else background
    return bytes(result)


def rgb(capture: Capture) -> bytes:
    colors = palette()
    return b''.join(colors[i * 3:i * 3 + 3] for i in indices(capture))


def encode_media(first: Capture, second: Capture, *, durations=(1000, 1000)) -> tuple[bytes, bytes]:
    """Return a PNG + exactly two GIF frames; decode and compare before return.

    Durations are editorial samples, not acquisition timing/FPS. Pillow is used
    only offline; this function neither writes files nor publishes media.
    """
    from PIL import Image
    if len(durations) != 2 or any(type(n) is not int or not 10 <= n <= 10000 or n % 10 for n in durations):
        raise ValueError('two 10ms-granular editorial durations required')
    expected = (rgb(first), rgb(second))
    if expected[0] == expected[1]:
        raise ValueError('two genuinely distinct reconstructed frames required')
    frames = []
    for capture in (first, second):
        frame = Image.frombytes('P', (640, 480), indices(capture))
        frame.putpalette(palette() + bytes(256 * 3 - 48))
        frames.append(frame)
    png, gif = BytesIO(), BytesIO()
    frames[0].convert('RGB').save(png, format='PNG')
    frames[0].save(gif, format='GIF', save_all=True, append_images=frames[1:],
                   duration=list(durations), loop=0, optimize=False, disposal=2)
    verify_media(png.getvalue(), gif.getvalue(), expected, durations)
    return png.getvalue(), gif.getvalue()


def verify_media(png: bytes, gif: bytes, expected: tuple[bytes, bytes], durations) -> None:
    from PIL import Image
    with Image.open(BytesIO(png)) as still:
        if still.format != 'PNG' or still.size != (640, 480) or still.convert('RGB').tobytes() != expected[0]:
            raise ValueError('PNG decoded pixels differ')
    with Image.open(BytesIO(gif)) as movie:
        if movie.format != 'GIF' or movie.n_frames != 2 or movie.info.get('loop') != 0:
            raise ValueError('GIF framing differs')
        for n in range(2):
            movie.seek(n)
            if movie.size != (640, 480) or movie.info.get('duration') != durations[n] or movie.convert('RGB').tobytes() != expected[n]:
                raise ValueError('GIF decoded pixels/duration differ')
