"""Synthetic artifacts only: no device, retained capture or publication claim."""
import struct
import inspect
import unittest
from src.nand2linux.tools import n2l_capture_media as media


def artifact(cell=1):
    font = bytearray(4096)
    font[16:32] = bytes([1] * 16)  # glyph1 left column; glyph2 right column
    font[32:48] = bytes([128] * 16)
    sample = struct.pack('<4I', 1, 0x70, 1, 0x10081e50)
    sample += bytes([cell]) * 2400 + font + struct.pack('<4I', 1, 0x70, 6, 0x10081e50)
    header = media.MAGIC + struct.pack('<II4Q', media.CAPTURE_BYTES, 2, 100, 200, 50_000_200, 50_000_300) + bytes(16)
    return header + sample * 2, bytes(font)


class CaptureTests(unittest.TestCase):
    def test_mixed_full_screen_independent_oracle_and_mutants(self):
        # Distinct high glyphs and every row/bit; cell 2399 is intentionally 255.
        cells = bytes((n * 73 + n // 256) % 256 for n in range(2399)) + b'\xff'
        font = bytes(((glyph * 29 + row * 53) ^ (glyph >> 1) ^ (row << 3)) & 255
                     for glyph in range(256) for row in range(16))
        capture = media.Capture((0, 1, 50_000_001, 50_000_002), 1, 0xf2, cells, font, (0,)*4)
        expected = bytearray(640 * 480)
        # Tile traversal is independent of the renderer's scanline traversal.
        for cell, glyph in enumerate(cells):
            tile_y, tile_x = divmod(cell, 80)
            for row in range(16):
                bits = f'{font[16 * glyph + row]:08b}'[::-1]
                start = (tile_y * 16 + row) * 640 + tile_x * 8
                expected[start:start+8] = bytes(15 if bit=='1' else 2 for bit in bits)
        self.assertEqual(set(cells), set(range(256)))
        self.assertEqual(media.indices(capture), bytes(expected))
        source = inspect.getsource(media.indices)
        for old, new in (
            ('glyph * 16', '(glyph & 127) * 16'),
            ('capture.cells[(y // 16) * 80 + column]', 'capture.cells[0]'),
            ('+ y % 16', '+ 0'),
        ):
            self.assertEqual(source.count(old), 1)
            namespace = dict(vars(media))
            exec(source.replace(old, new), namespace)
            with self.subTest(mutant=new):
                self.assertNotEqual(namespace['indices'](capture), bytes(expected))
        second = media.Capture(capture.ticks, 1, 0x2f, cells, font, capture.statuses)
        png, gif = media.encode_media(capture, second)
        colors = bytes.fromhex('000000 0000aa 00aa00 00aaaa aa0000 aa00aa aaaa00 aaaaaa '
                               '555555 5555ff 55ff55 55ffff ff5555 ff55ff ffff55 ffffff')
        self.assertEqual(media.palette(), colors)
        first_rgb = b''.join(colors[n*3:n*3+3] for n in expected)
        second_rgb = b''.join(colors[(2 if n==15 else 15)*3:(2 if n==15 else 15)*3+3] for n in expected)
        media.verify_media(png, gif, (first_rgb, second_rgb), (1000, 1000))

    def test_every_irgb_index_as_foreground_and_background(self):
        colors = bytes.fromhex('000000 0000aa 00aa00 00aaaa aa0000 aa00aa aaaa00 aaaaaa '
                               '555555 5555ff 55ff55 55ffff ff5555 ff55ff ffff55 ffffff')
        for color in range(16):
            capture = media.Capture((0, 1, 50_000_001, 50_000_002), 1,
                                    (color << 4) | (15-color), bytes(2400), bytes([1])*4096, (0,)*4)
            pixels = media.rgb(capture)
            expected = colors[color*3:color*3+3] + colors[(15-color)*3:(16-color)*3]*7
            self.assertEqual(pixels, expected * (80*480))

    def test_exact_pixels_orientation_and_palette(self):
        raw, font = artifact()
        capture = media.decode(raw, font)
        self.assertEqual(capture.statuses, (1, 6, 1, 6))
        pixels = media.rgb(capture)
        self.assertEqual(pixels[:24], bytes([170] * 3) + bytes(21))
        self.assertEqual(pixels[640*3:640*3+24], pixels[:24])
        self.assertEqual(media.palette()[8*3:9*3], bytes([85] * 3))
        self.assertEqual(media.palette()[15*3:16*3], bytes([255] * 3))

    def test_adverse_artifacts(self):
        raw, font = artifact()
        for offset in (0, 8, 12, 48, 64, 68, 72, 76, 64+6512,
                       64+media.SAMPLE_BYTES+16, 64+media.SAMPLE_BYTES+2416):
            bad = bytearray(raw)
            bad[offset] ^= 0x80
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                media.decode(bytes(bad), font)
        for bad in (raw[:-1], raw + b'0'):
            with self.assertRaises(ValueError): media.decode(bad, font)
        with self.assertRaises(ValueError): media.decode(raw, bytes(4096))
        for ticks in ((2, 1, 50_000_001, 50_000_002), (0, 1, 50_000_000, 50_000_001), (0, 1, 50_000_001, 2_000_000_000)):
            bad = bytearray(raw); struct.pack_into('<4Q', bad, 16, *ticks)
            with self.assertRaises(ValueError): media.decode(bytes(bad), font)

    def test_disabled_is_black(self):
        raw, font = artifact(); raw = bytearray(raw)
        for offset in (64, 64+6512, 64+media.SAMPLE_BYTES, 64+media.SAMPLE_BYTES+6512):
            struct.pack_into('<I', raw, offset, 0)
        self.assertEqual(media.rgb(media.decode(bytes(raw), font)), bytes(640*480*3))

    def test_png_gif_exact_decode_and_negatives(self):
        a, font = artifact(1); b, _ = artifact(2)
        first, second = media.decode(a, font), media.decode(b, font)
        png, gif = media.encode_media(first, second, durations=(200, 300))
        media.verify_media(png, gif, (media.rgb(first), media.rgb(second)), (200, 300))
        with self.assertRaises(ValueError): media.verify_media(png, gif, (media.rgb(second), media.rgb(first)), (200, 300))
        with self.assertRaises(ValueError): media.verify_media(png, gif, (media.rgb(first), media.rgb(second)), (300, 200))
        with self.assertRaises(ValueError): media.encode_media(first, first)
        with self.assertRaises(ValueError): media.encode_media(first, second, durations=(201, 300))


if __name__ == '__main__': unittest.main()
