"""Independent Python model of the nand2mario background PPU.

Written from the video HAS, not from the RTL: the background renderer maps
VRAM plus the LCDC/SCY/SCX/BGP registers to a 160x144 frame of two-bit
shades, and the timing model walks the 456-dot, 154-line raster, the STAT
mode schedule (mode 3 is 172 dots plus the SCX fine scroll latched at the end
of dot 80), the LY=LYC coincidence, the STAT interrupt line and the VBlank
entry. Nothing here reads RTL state.
"""
import struct
import zlib

DOTS_PER_LINE = 456
LINES_PER_FRAME = 154
VISIBLE_LINES = 144
VISIBLE_PIXELS = 160
MODE2_DOTS = 80
MODE3_BASE_DOTS = 172
PIXEL_DOT = 92            # pixel 0 is emitted at the end of dot 92 + fine
DOTS_PER_FRAME = DOTS_PER_LINE * LINES_PER_FRAME

HBLANK, VBLANK, OAM_SCAN, TRANSFER = 0, 1, 2, 3

LCDC, STAT, SCY, SCX, LY, LYC, BGP = 0xFF40, 0xFF41, 0xFF42, 0xFF43, 0xFF44, 0xFF45, 0xFF47
PPU_REGISTERS = (LCDC, STAT, SCY, SCX, LY, LYC, BGP)

# STAT enable bits as stored in STAT[6:3].
STAT_LYC, STAT_MODE2, STAT_MODE1, STAT_MODE0 = 0x40, 0x20, 0x10, 0x08


def palette_shade(bgp, color):
    return (bgp >> (2 * color)) & 3


def map_offset(lcdc, row, column):
    """VRAM offset ($8000-relative) of a tile-map entry."""
    base = 0x1C00 if lcdc & 0x08 else 0x1800
    return base + (row & 31) * 32 + (column & 31)


def tile_offset(lcdc, tile, row, high_plane):
    """VRAM offset of one plane byte of one tile row."""
    if lcdc & 0x10:
        base = tile * 16
    else:
        base = 0x1000 + (tile - 256 if tile >= 128 else tile) * 16
    return base + row * 2 + int(high_plane)


def background_color(vram, lcdc, bx, by):
    """Raw two-bit color of background position (bx, by) in the 256x256 map."""
    bx &= 0xFF
    by &= 0xFF
    tile = vram[map_offset(lcdc, by >> 3, bx >> 3)]
    low = vram[tile_offset(lcdc, tile, by & 7, False)]
    high = vram[tile_offset(lcdc, tile, by & 7, True)]
    bit = 7 - (bx & 7)
    return ((high >> bit) & 1) << 1 | ((low >> bit) & 1)


def render_background(vram, lcdc, scy, scx, bgp):
    """The 144 rows of 160 shades the LCD shows for static registers. A
    disabled background (LCDC.0 clear) is white, shade 0, regardless of BGP."""
    assert len(vram) == 8192
    if not lcdc & 0x01:
        return [[0] * VISIBLE_PIXELS for _ in range(VISIBLE_LINES)]
    frame = []
    for y in range(VISIBLE_LINES):
        row = []
        for x in range(VISIBLE_PIXELS):
            color = background_color(vram, lcdc, scx + x, scy + y)
            row.append(palette_shade(bgp, color))
        frame.append(row)
    return frame


def write_png(path, frame):
    """Save a frame as a grayscale PNG (pure standard library); DMG shade 0 is white."""
    levels = (255, 170, 85, 0)
    raw = b''.join(b'\x00' + bytes(levels[shade] for shade in row) for row in frame)

    def chunk(kind, data):
        body = kind + data
        return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack('>IIBBBBB', len(frame[0]), len(frame), 8, 0, 0, 0, 0)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b'')
    path.write_bytes(png)


def transfer_end(fine):
    """First HBlank dot of a visible line given its latched fine scroll."""
    return MODE2_DOTS + MODE3_BASE_DOTS + fine


def mode_at(ly, dot, fine, lcd_on=True):
    if not lcd_on:
        return HBLANK
    if ly >= VISIBLE_LINES:
        return VBLANK
    if dot < MODE2_DOTS:
        return OAM_SCAN
    if dot < transfer_end(fine):
        return TRANSFER
    return HBLANK


class PpuTiming:
    """Dot-stepped raster model.

    ``dot`` and ``ly`` name the current dot; ``end_dot(scx)`` applies the
    events of the enable edge that ends it (fine-scroll latch at dot 80 of a
    visible line, pixel emission, VBlank entry) and advances to the next dot.
    The fine scroll is retained across lines until the next latch, like the
    hardware register it models.
    """

    def __init__(self):
        self.lcd_on = False
        self.ly = 0
        self.dot = 0
        self.fine = 0

    def enable(self):
        self.lcd_on = True
        self.ly = 0
        self.dot = 0

    def disable(self):
        self.lcd_on = False
        self.ly = 0
        self.dot = 0

    @property
    def mode(self):
        return mode_at(self.ly, self.dot, self.fine, self.lcd_on)

    @property
    def vram_blocked(self):
        return self.lcd_on and self.mode == TRANSFER

    @property
    def oam_blocked(self):
        return self.lcd_on and self.mode in (OAM_SCAN, TRANSFER)

    def end_dot(self, scx):
        """Events at the edge ending the current dot: (pixel or None, vblank_entry)."""
        assert self.lcd_on
        visible = self.ly < VISIBLE_LINES
        if visible and self.dot == MODE2_DOTS:
            self.fine = scx & 7
        pixel = None
        if visible and PIXEL_DOT + self.fine <= self.dot < PIXEL_DOT + self.fine + VISIBLE_PIXELS:
            pixel = (self.dot - PIXEL_DOT - self.fine, self.ly)
        vblank = self.ly == VISIBLE_LINES - 1 and self.dot == DOTS_PER_LINE - 1
        if self.dot == DOTS_PER_LINE - 1:
            self.dot = 0
            self.ly = 0 if self.ly == LINES_PER_FRAME - 1 else self.ly + 1
        else:
            self.dot += 1
        return pixel, vblank


def stat_line(ly, dot, fine, enables, lyc, lcd_on=True, vblank_entry=False):
    """Level of the STAT interrupt line for one dot (the mode-2 source also
    covers the VBlank entry cycle at line 144, dot 0)."""
    mode = mode_at(ly, dot, fine, lcd_on)
    sources = False
    if lcd_on:
        sources = ((enables & STAT_MODE0 and mode == HBLANK)
                   or (enables & STAT_MODE1 and mode == VBLANK)
                   or (enables & STAT_MODE2 and (mode == OAM_SCAN or vblank_entry)))
    coincidence = (ly == lyc) if lcd_on else False
    return bool(sources or (enables & STAT_LYC and coincidence))


def stat_edges(enables, lyc, scx, start_line_low=True):
    """(ly, dot) positions where the STAT line rises during one enabled frame
    starting at line 0, dot 0 with the fine scroll of the register value."""
    fine = scx & 7
    edges = []
    previous = not start_line_low
    for ly in range(LINES_PER_FRAME):
        for dot in range(DOTS_PER_LINE):
            level = stat_line(ly, dot, fine, enables, lyc,
                              vblank_entry=(ly == VISIBLE_LINES and dot == 0))
            if level and not previous:
                edges.append((ly, dot))
            previous = level
    return edges
