"""Source-only tests of the exact ROM image rule shared by the n2a_rom backends.

No simulator or Quartus: these pin the completeness contract (fail closed on
any deviation, naming the line), the pure representation change hex -> mif,
its round-trip proof, the staging record, and that the committed fixture
images are exactly what the generator produces.
"""
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "tools/build"))
import rom_image  # noqa: E402

IMAGES = REPO_ROOT / "src/common/dv/memory/rom_images"


def hex_lines(words, digits):
    return "".join(f"{w:0{digits}x}\n" for w in words)


class CompletenessTests(unittest.TestCase):
    def test_exact_image_parses(self):
        image = rom_image.parse_hex_text(hex_lines([1, 2, 3, 0xFF], 2), 8, 4)
        self.assertEqual(image.words, (1, 2, 3, 0xFF))
        self.assertEqual(image.digits, 2)

    def test_fail_closed_cases_name_the_line(self):
        good = [0x11, 0x22, 0x33, 0x44]
        cases = {
            "DEPTH-1 lines": (hex_lines(good[:3], 2), "3 data lines, DEPTH is 4"),
            "DEPTH+1 lines": (hex_lines(good + [0x55], 2), "5 data lines, DEPTH is 4"),
            "@ record": ("@0\n" + hex_lines(good[:3], 2), "line 1: address record"),
            "short line": ("11\n2\n33\n44\n", "line 2: 1 hex digits"),
            "long line": ("11\n222\n33\n44\n", "line 2: 3 hex digits"),
            "x digit": ("11\nxx\n33\n44\n", "line 2: only hex digits"),
            "z digit": ("11\n22\nzz\n44\n", "line 3: only hex digits"),
            "underscore": ("1_\n22\n33\n44\n", "line 1: only hex digits"),
            "comment": ("11 // c\n22\n33\n44\n", "line 1: only hex digits"),
            "blank line": ("11\n\n22\n33\n", "line 2: only hex digits"),
            "CRLF": ("11\r\n22\r\n33\r\n44\r\n", "line 1: only hex digits"),
            "no final newline": ("11\n22\n33\n44", "must end with a newline"),
        }
        for name, (text, message) in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(rom_image.RomImageError) as raised:
                    rom_image.parse_hex_text(text, 8, 4)
                self.assertIn(message, str(raised.exception))

    def test_widths_not_divisible_by_four_use_ceil_digits_and_reject_high_bits(self):
        # 1-bit words: one digit, only 0 or 1.
        self.assertEqual(rom_image.parse_hex_text("0\n1\n", 1, 2).words, (0, 1))
        with self.assertRaises(rom_image.RomImageError) as raised:
            rom_image.parse_hex_text("0\n2\n", 1, 2)
        self.assertIn("line 2: value 0x2 does not fit in 1 bits", str(raised.exception))
        # 13-bit words: four digits, value below 0x2000.
        self.assertEqual(rom_image.parse_hex_text("1fff\n0abc\n", 13, 2).words, (0x1FFF, 0xABC))
        with self.assertRaises(rom_image.RomImageError) as raised:
            rom_image.parse_hex_text("2000\n0abc\n", 13, 2)
        self.assertIn("line 1: value 0x2000 does not fit in 13 bits", str(raised.exception))
        with self.assertRaises(rom_image.RomImageError):
            rom_image.parse_hex_text("fff\nabc\n", 13, 2)  # three digits, needs four

    def test_geometry_rejected(self):
        for width, depth in ((0, 4), (8, 3), (8, 1)):
            with self.subTest(width=width, depth=depth):
                with self.assertRaises(rom_image.RomImageError):
                    rom_image.parse_hex_text("", width, depth)


class ConversionTests(unittest.TestCase):
    def test_mif_is_deterministic_and_version_stamped(self):
        text = hex_lines([0xDEAD, 0xBEEF, 0, 0x1234], 4)
        first, record = rom_image.convert_hex_to_mif(text, 16, 4)
        second, _ = rom_image.convert_hex_to_mif(text, 16, 4)
        self.assertEqual(first, second)
        self.assertIn(rom_image.CONVERTER_VERSION, first.splitlines()[0])
        self.assertEqual(record["converter_version"], rom_image.CONVERTER_VERSION)
        self.assertEqual(record["converter_source_sha256"], rom_image.converter_source_sha256())
        self.assertEqual(len(record["converter_source_sha256"]), 64)

    def test_mif_header_and_entries_are_exact(self):
        text = hex_lines([0xDEAD, 0xBEEF, 0, 0x1234], 4)
        mif, _ = rom_image.convert_hex_to_mif(text, 16, 4)
        lines = mif.splitlines()
        self.assertEqual(lines[1:6], ["WIDTH=16;", "DEPTH=4;", "ADDRESS_RADIX=HEX;",
                                      "DATA_RADIX=HEX;", "CONTENT BEGIN"])
        self.assertEqual(lines[6:10], ["  0 : dead;", "  1 : beef;", "  2 : 0000;", "  3 : 1234;"])
        self.assertEqual(lines[10], "END;")

    def test_round_trip_and_record_for_committed_images(self):
        for name, width, depth in (("rom_16x8.hex", 8, 16), ("rom_4096x32.hex", 32, 4096)):
            with self.subTest(image=name):
                path = IMAGES / name
                text = rom_image.read_text_exact(path)
                image = rom_image.parse_hex_text(text, width, depth)
                mif, record = rom_image.convert_hex_to_mif(text, width, depth)
                self.assertEqual(rom_image.parse_mif_text(mif), image)
                self.assertEqual(record["line_count"], depth)
                self.assertEqual(record["completeness_check"], "pass")
                self.assertEqual(record["hex_sha256"], rom_image.sha256_text(text))
                self.assertEqual(record["mif_sha256"], rom_image.sha256_text(mif))
                self.assertNotEqual(image.words[-1], 0)

    def test_cached_line_format_round_trips_byte_for_byte(self):
        # 128-bit rows, 256 lines, exactly the cached boot ROM geometry; the
        # word value is what $readmemh loads, no byte reordering anywhere.
        image = rom_image.fixture_image(128, 256)
        # Every 32-bit lane carries pattern bits, plus explicit full-width
        # sentinels at both ends of the byte order.
        words = list(image.words)
        words[0] = 0x00112233445566778899AABBCCDDEEFF
        words[1] = 0xFFEEDDCCBBAA99887766554433221100
        for lane in range(0, 128, 32):
            self.assertTrue(any((w >> lane) & 0xFFFFFFFF for w in words[2:]), f"lane {lane} unexercised")
        image = rom_image.RomImage(128, 256, tuple(words))
        text = rom_image.format_hex_text(image)
        self.assertEqual(len(text.splitlines()), 256)
        self.assertTrue(all(len(line) == 32 for line in text.splitlines()))
        self.assertEqual(text.splitlines()[:2], ["00112233445566778899aabbccddeeff",
                                                 "ffeeddccbbaa99887766554433221100"])
        mif, _ = rom_image.convert_hex_to_mif(text, 128, 256)
        back = rom_image.parse_mif_text(mif)
        self.assertEqual(back, image)
        self.assertEqual(rom_image.format_hex_text(back), text)

    def test_mif_parser_fails_closed(self):
        good, _ = rom_image.convert_hex_to_mif(hex_lines([1, 2], 2), 8, 2)
        for name, bad in {
            "missing END": good.replace("END;\n", ""),
            "out of order": good.replace("  0 : 01;", "  1 : 01;"),
            "wrong radix": good.replace("DATA_RADIX=HEX;", "DATA_RADIX=BIN;"),
            "extra word": good.replace("END;", "  2 : 03;\nEND;"),
            "junk header": good.replace("WIDTH=8;", "WIDTH=8;\nFOO=1;"),
            "duplicate header": good.replace("WIDTH=8;", "WIDTH=8;\nWIDTH=8;"),
            "comment after END": good + "-- trailing\n",
            "blank after END": good + "\n",
            "late comment": good.replace("CONTENT BEGIN", "-- c\nCONTENT BEGIN"),
            "no final newline": good.rstrip("\n"),
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(rom_image.RomImageError):
                    rom_image.parse_mif_text(bad)

    def test_committed_fixtures_match_generator(self):
        for name, width, depth in (("rom_16x8.hex", 8, 16), ("rom_4096x32.hex", 32, 4096)):
            with self.subTest(image=name):
                expected = rom_image.format_hex_text(rom_image.fixture_image(width, depth))
                self.assertEqual(rom_image.read_text_exact(IMAGES / name), expected)

    def test_read_text_exact_preserves_bytes(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "crlf.hex"
            path.write_bytes(b"11\r\n22\r\n")
            self.assertEqual(rom_image.read_text_exact(path), "11\r\n22\r\n")
            with self.assertRaises(rom_image.RomImageError):
                rom_image.parse_hex_file(path, 8, 2)
            path.write_bytes(b"11\n\xff\n")
            with self.assertRaises(rom_image.RomImageError) as raised:
                rom_image.read_text_exact(path)
            self.assertIn("non-ASCII", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
