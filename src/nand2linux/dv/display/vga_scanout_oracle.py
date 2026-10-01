"""Independent public-output oracle, shared geometry with the retained test.

No parsing/import of production RTL and no device-derived expected bytes.
The explicit IRGB table and text/font stimulus retain test_display.py's
reference. Canonical reset/settings semantics are intentionally separate.
"""

WIDTH = 800
HEIGHT = 525
FRAME = WIDTH * HEIGHT
PIXEL_NS = 40
MAX_CYCLES = 2_000_000
VSYNC_TO_FRAME = 35 * WIDTH
PALETTE = (
    (0, 0, 0), (0, 0, 10), (0, 10, 0), (0, 10, 10),
    (10, 0, 0), (10, 0, 10), (10, 10, 0), (10, 10, 10),
    (5, 5, 5), (5, 5, 15), (5, 15, 5), (5, 15, 15),
    (15, 5, 5), (15, 5, 15), (15, 15, 5), (15, 15, 15),
)


def contents():
    return (bytes((i * 13 + i // 80) % 256 for i in range(4096)),
            bytes(((g * 29) ^ (r * 17)) & 255
                  for g in range(256) for r in range(16)))


def coordinate(since_vsync):
    """Output coordinate relative to the PUBLIC falling VSYNC sample."""
    return since_vsync % WIDTH, (490 + since_vsync // WIDTH) % HEIGHT


def expected(since_vsync, text, font, *, enabled=1, color=0x70):
    x, y = coordinate(since_vsync)
    rgb = (0, 0, 0)
    if enabled and x < 640 and y < 480:
        glyph = text[80 * (y // 16) + x // 8]
        bit = (font[16 * glyph + y % 16] >> (x % 8)) & 1
        rgb = PALETTE[color >> 4] if bit else PALETTE[color & 15]
    return (int(not 656 <= x < 752), int(not 490 <= y < 492), *rgb)


def boundary_schedule(before, old, new):
    """Write >=1us away; active changes at the selected OUTPUT frame start.

    This margin exceeds the specified two-stage settings sample and two-read
    output tail. It makes no assertion about an asynchronous setup aperture.
    """
    write_at = VSYNC_TO_FRAME + (-25 if before else 25)
    active_at = VSYNC_TO_FRAME + (0 if before else FRAME)
    return write_at, active_at, lambda n: new if n >= active_at else old
