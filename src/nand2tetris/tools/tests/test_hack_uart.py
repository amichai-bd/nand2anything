"""Hack UART bridge host helper: protocol encode/decode, the block/frame
readout against a known bitmap, and the command line over a fake transport.
No test opens a serial port."""
import io
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))
from src.nand2tetris.tools import hack_emu, hack_uart  # noqa: E402

SCREEN_WORDS = hack_uart.SCREEN_WORDS


def screen_words(pixels: dict[tuple[int, int], int]) -> list[int]:
    """8192 screen words with the given (x, y) pixels set."""
    words = [0] * SCREEN_WORDS
    for (x, y), value in pixels.items():
        words[y * 32 + (x >> 4)] |= value << (x & 15)
    return words


def words_bytes(words: list[int]) -> bytes:
    return b"".join(word.to_bytes(2, "big") for word in words)


KNOWN_PIXELS = {(0, 0): 1, (15, 0): 1, (16, 0): 1, (511, 0): 1, (3, 1): 1,
                (100, 37): 1, (511, 255): 1, (496, 255): 1}
KNOWN_WORDS = screen_words(KNOWN_PIXELS)


class FakeTransport:
    """Records writes; serves scripted response bytes in order, at most
    ``chunk`` per read like a serial port that times out mid-block."""

    def __init__(self, responses: bytes = b"", chunk: int | None = None) -> None:
        self.written = bytearray()
        self.responses = bytearray(responses)
        self.chunk = chunk
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written += data

    def read(self, count: int) -> bytes:
        if self.chunk is not None:
            count = min(count, self.chunk)
        data = bytes(self.responses[:count])
        del self.responses[:count]
        return data

    def close(self) -> None:
        self.closed = True


class ProtocolTests(unittest.TestCase):
    def test_encode_peek_is_r_and_big_endian_address(self):
        self.assertEqual(hack_uart.encode_peek(0x6002), b"R\x60\x02")
        self.assertEqual(hack_uart.encode_peek(0), b"R\x00\x00")
        self.assertEqual(hack_uart.encode_peek(0x7FFF), b"R\x7f\xff")

    def test_encode_poke_is_w_address_value(self):
        self.assertEqual(hack_uart.encode_poke(100, 0x1234), b"W\x00\x64\x12\x34")
        self.assertEqual(hack_uart.encode_poke(0x4000, 0xFFFF), b"W\x40\x00\xff\xff")

    def test_encode_block_is_b_address_count(self):
        self.assertEqual(hack_uart.encode_block(0x4000, 8192), b"B\x40\x00\x20\x00")
        self.assertEqual(hack_uart.encode_block(0x00C8, 1), b"B\x00\xc8\x00\x01")
        self.assertEqual(hack_uart.encode_block(0x7FFF, 0xFFFF), b"B\x7f\xff\xff\xff")

    def test_encode_rejects_out_of_range(self):
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.encode_peek(0x8000)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.encode_peek(-1)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.encode_poke(0, 0x10000)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.encode_block(0x8000, 1)
        for count in (0, 0x10000):
            with self.assertRaises(hack_uart.BridgeError):
                hack_uart.encode_block(0, count)

    def test_decode_block_is_big_endian_words(self):
        self.assertEqual(hack_uart.decode_block(b"\x12\x34\xbe\xef\x00\x07", 3), [0x1234, 0xBEEF, 7])
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.decode_block(b"\x12\x34\xbe", 2)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.decode_block(b"\x12\x34\xbe\xef", 1)

    def test_screen_rows_bit0_is_leftmost(self):
        rows = hack_uart.screen_rows(KNOWN_WORDS)
        self.assertEqual((256, 512), (len(rows), len(rows[0])))
        self.assertEqual(sum(map(sum, rows)), len(KNOWN_PIXELS))
        for (x, y), value in KNOWN_PIXELS.items():
            self.assertEqual(rows[y][x], value, (x, y))
        self.assertEqual(rows[0][:17], [1] + [0] * 14 + [1, 1])
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.screen_rows(KNOWN_WORDS[:-1])

    def test_decode_word_and_ack(self):
        self.assertEqual(hack_uart.decode_word(b"\xbe\xef"), 0xBEEF)
        self.assertEqual(hack_uart.decode_word(b"\x00\x07"), 7)
        hack_uart.decode_ack(b"K")
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.decode_word(b"\xbe")
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.decode_ack(b"")
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.decode_ack(b"X")

    def test_parse_address_and_word(self):
        self.assertEqual(hack_uart.parse_address("0x6000"), 0x6000)
        self.assertEqual(hack_uart.parse_address("100"), 100)
        self.assertEqual(hack_uart.parse_address("kbd"), 0x6000)
        self.assertEqual(hack_uart.parse_address("FRAME"), 0x6002)
        self.assertEqual(hack_uart.parse_address("UART_TX"), 0x6001)
        self.assertEqual(hack_uart.parse_address("SCREEN"), 0x4000)
        self.assertEqual(hack_uart.parse_word("0xffff"), 0xFFFF)
        for bad in ("0x8000", "-1", "nope"):
            with self.assertRaises(hack_uart.BridgeError):
                hack_uart.parse_address(bad)
        for bad in ("0x10000", "-1", "nope"):
            with self.assertRaises(hack_uart.BridgeError):
                hack_uart.parse_word(bad)


class BridgeTests(unittest.TestCase):
    def test_peek_writes_command_and_decodes_two_bytes(self):
        transport = FakeTransport(b"\x12\x34")
        self.assertEqual(hack_uart.Bridge(transport).peek(5), 0x1234)
        self.assertEqual(bytes(transport.written), b"R\x00\x05")

    def test_poke_writes_command_and_checks_ack(self):
        transport = FakeTransport(b"K")
        hack_uart.Bridge(transport).poke(0x4007, 0xBEEF)
        self.assertEqual(bytes(transport.written), b"W\x40\x07\xbe\xef")

    def test_read_block_writes_command_and_gathers_chunked_reads(self):
        transport = FakeTransport(b"\x12\x34\xbe\xef\x00\x07", chunk=4)
        self.assertEqual(hack_uart.Bridge(transport).read_block(0x00C8, 3), [0x1234, 0xBEEF, 7])
        self.assertEqual(bytes(transport.written), b"B\x00\xc8\x00\x03")

    def test_read_screen_and_read_frame_decode_a_known_bitmap(self):
        transport = FakeTransport(words_bytes(KNOWN_WORDS), chunk=1000)
        self.assertEqual(hack_uart.Bridge(transport).read_screen(), KNOWN_WORDS)
        self.assertEqual(bytes(transport.written), b"B\x40\x00\x20\x00")
        transport = FakeTransport(words_bytes(KNOWN_WORDS), chunk=1000)
        rows = hack_uart.read_frame(transport)
        self.assertEqual(bytes(transport.written), b"B\x40\x00\x20\x00")
        self.assertEqual(rows, hack_uart.screen_rows(KNOWN_WORDS))
        self.assertEqual(rows[37][100], 1)

    def test_short_or_wrong_response_is_an_error(self):
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.Bridge(FakeTransport(b"\x12")).peek(5)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.Bridge(FakeTransport(b"?")).poke(5, 1)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.Bridge(FakeTransport(b"\x12\x34\xbe", chunk=2)).read_block(0, 2)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.read_frame(FakeTransport(words_bytes(KNOWN_WORDS)[:-2]))

    def test_stream_copies_bytes_until_idle(self):
        sink = io.StringIO()
        count = hack_uart.Bridge(FakeTransport(b"Hi\n")).stream(sink)
        self.assertEqual(count, 3)
        self.assertEqual(sink.getvalue(), "Hi\n")


class CommandLineTests(unittest.TestCase):
    def run_main(self, argv, responses):
        transport = FakeTransport(responses)
        opened = []

        def open_transport(port, timeout):
            opened.append((port, timeout))
            return transport

        out = io.StringIO()
        status = hack_uart.main(argv, open_transport=open_transport, out=out)
        return status, out.getvalue(), transport, opened

    def test_peek_prints_hex_word(self):
        status, text, transport, opened = self.run_main(
            ["--port", "fake-port", "peek", "FRAME"], b"\x00\x2a")
        self.assertEqual(status, 0)
        self.assertEqual(text, "0x002a\n")
        self.assertEqual(bytes(transport.written), b"R\x60\x02")
        self.assertEqual(opened, [("fake-port", 2.0)])
        self.assertTrue(transport.closed)

    def test_poke_prints_ack(self):
        status, text, transport, _ = self.run_main(
            ["--port", "fake-port", "--timeout", "0.5", "poke", "100", "0x1234"], b"K")
        self.assertEqual(status, 0)
        self.assertEqual(text, "K\n")
        self.assertEqual(bytes(transport.written), b"W\x00\x64\x12\x34")

    def test_stream_prints_program_output(self):
        status, text, transport, _ = self.run_main(
            ["--port", "fake-port", "stream"], b"Hello\n")
        self.assertEqual(status, 0)
        self.assertEqual(text, "Hello\n")
        self.assertEqual(bytes(transport.written), b"")

    def test_frame_writes_png_of_the_screen_words(self):
        with tempfile.TemporaryDirectory(dir=REPO_ROOT / "workdir") as directory:
            png = Path(directory) / "frame.png"
            status, text, transport, _ = self.run_main(
                ["--port", "fake-port", "frame", str(png)], words_bytes(KNOWN_WORDS))
            self.assertEqual(status, 0)
            self.assertEqual(text, f"{png}: 512x256, {len(KNOWN_PIXELS)} white pixels\n")
            self.assertEqual(bytes(transport.written), b"B\x40\x00\x20\x00")
            data = png.read_bytes()
        self.assertEqual(data, hack_emu.screen_words_png_bytes(KNOWN_WORDS))
        # Decode the PNG: 1-bit rows of 64 bytes after a filter byte, MSB first.
        chunks, offset = {}, 8
        while offset < len(data):
            length, kind = struct.unpack(">I4s", data[offset:offset + 8])
            chunks[kind] = data[offset + 8:offset + 8 + length]
            offset += 12 + length
        self.assertEqual((512, 256, 1, 0), struct.unpack(">IIBB", chunks[b"IHDR"][:10]))
        rows = zlib.decompress(chunks[b"IDAT"])
        self.assertEqual(256 * 65, len(rows))
        for (x, y), value in KNOWN_PIXELS.items():
            self.assertEqual((rows[y * 65 + 1 + (x >> 3)] >> (7 - (x & 7))) & 1, value, (x, y))
        self.assertEqual(sum(bin(b).count("1") for y in range(256) for b in rows[y * 65 + 1:y * 65 + 65]),
                         len(KNOWN_PIXELS))

    def test_frame_short_block_is_a_failure_status(self):
        with tempfile.TemporaryDirectory(dir=REPO_ROOT / "workdir") as directory:
            png = Path(directory) / "frame.png"
            status, text, _, _ = self.run_main(
                ["--port", "fake-port", "frame", str(png)], words_bytes(KNOWN_WORDS)[:100])
            self.assertEqual(status, 1)
            self.assertEqual(text, "")
            self.assertFalse(png.exists())

    def test_bad_address_fails_before_opening_the_port(self):
        opened = []
        status = hack_uart.main(["--port", "fake-port", "peek", "0x8000"],
                                open_transport=lambda *args: opened.append(args),
                                out=io.StringIO())
        self.assertEqual(status, 1)
        self.assertEqual(opened, [])

    def test_timeout_below_bridge_idle_limit_is_rejected(self):
        opened = []
        status = hack_uart.main(["--port", "fake-port", "--timeout", "0.0001", "peek", "0"],
                                open_transport=lambda *args: opened.append(args),
                                out=io.StringIO())
        self.assertEqual(status, 1)
        self.assertEqual(opened, [])
        self.assertAlmostEqual(hack_uart.BRIDGE_IDLE_LIMIT_SECONDS, 32 / 115200)

    def test_timeout_just_above_bridge_idle_limit_is_accepted(self):
        status, text, _, opened = self.run_main(
            ["--port", "fake-port", "--timeout", "0.001", "peek", "0"], b"\x00\x07")
        self.assertEqual(status, 0)
        self.assertEqual(text, "0x0007\n")
        self.assertEqual(opened, [("fake-port", 0.001)])

    def test_short_response_is_a_failure_status(self):
        status, text, _, _ = self.run_main(["--port", "fake-port", "peek", "0"], b"\x00")
        self.assertEqual(status, 1)
        self.assertEqual(text, "")


if __name__ == "__main__":
    unittest.main()
