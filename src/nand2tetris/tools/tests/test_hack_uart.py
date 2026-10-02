"""Hack UART bridge host helper: protocol encode/decode and the command line
over a fake transport. No test opens a serial port."""
import io
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))
from src.nand2tetris.tools import hack_uart  # noqa: E402


class FakeTransport:
    """Records writes; serves scripted response bytes in order."""

    def __init__(self, responses: bytes = b"") -> None:
        self.written = bytearray()
        self.responses = bytearray(responses)
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written += data

    def read(self, count: int) -> bytes:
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

    def test_encode_rejects_out_of_range(self):
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.encode_peek(0x8000)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.encode_peek(-1)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.encode_poke(0, 0x10000)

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

    def test_short_or_wrong_response_is_an_error(self):
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.Bridge(FakeTransport(b"\x12")).peek(5)
        with self.assertRaises(hack_uart.BridgeError):
            hack_uart.Bridge(FakeTransport(b"?")).poke(5, 1)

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
