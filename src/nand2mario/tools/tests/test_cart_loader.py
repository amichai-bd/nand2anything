"""The host cartridge loader: CRC check value, frame encoding and decoding,
chunking, the stop-and-wait session against a fake device, and the dump
transport."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

from src.nand2mario.tools import cart_loader as loader


class FakeDevice:
    """A loader-protocol device: holds state, stores bytes, and can be told
    to corrupt or drop the next response."""

    def __init__(self):
        self.held = False
        self.rom = bytearray(loader.ROM_BYTES)
        self.ram = bytearray(loader.RAM_BYTES)
        self.pending = b''
        self.drop_next = self.corrupt_next = False
        self.requests = []

    def write(self, frame):
        self.requests.append(bytes(frame))
        body, crc = frame[1:-2], frame[-1] << 8 | frame[-2]
        command, address, length = body[0], body[1] | body[2] << 8 | body[3] << 16, body[4] + 1
        ram, offset = address >> loader.ADDRESS_RAM_BIT & 1, address & (loader.ROM_BYTES - 1)
        store = self.ram if ram else self.rom
        if loader.crc16(body) != crc:
            code = loader.STATUS_BAD_CRC
        elif command in (loader.CMD_WRITE, loader.CMD_READ) and not self.held:
            code = loader.STATUS_NOT_HELD
        else:
            code = loader.STATUS_OK
        data = b''
        if code == loader.STATUS_OK:
            if command == loader.CMD_HOLD:
                self.held = True
            elif command == loader.CMD_RELEASE:
                self.held = False
            elif command == loader.CMD_WRITE:
                store[offset:offset + length] = body[5:]
            elif command == loader.CMD_READ:
                data = bytes(store[offset:offset + length])
        response = bytes([(self.held << 7) | 0x40 | code, command]) + bytes(body[1:5]) + data
        crc = loader.crc16(response)
        frame = bytes([loader.SYNC]) + response + bytes([crc & 0xFF, crc >> 8])
        if self.corrupt_next:
            frame = frame[:-1] + bytes([frame[-1] ^ 1])
            self.corrupt_next = False
        if self.drop_next:
            frame = b''
            self.drop_next = False
        self.pending = frame

    def read(self, count):
        data, self.pending = self.pending[:count], self.pending[count:]
        return data


class CartLoaderTests(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(loader.crc16(b'123456789'), 0x29B1)
        self.assertEqual(loader.crc16(b''), 0xFFFF)

    def test_encode_and_decode(self):
        frame = loader.encode_request(loader.CMD_WRITE, loader.address_field(0x1234), b'\x01\x02\x03')
        self.assertEqual(frame[:6], bytes([0xA5, 0x04, 0x34, 0x12, 0x00, 0x02]))
        self.assertEqual(frame[6:9], b'\x01\x02\x03')
        self.assertEqual(len(frame), 11)
        read = loader.encode_request(loader.CMD_READ, loader.address_field(0x7FFF, ram=True), length=256)
        self.assertEqual(read[1:6], bytes([0x05, 0xFF, 0x7F, 0x20, 0xFF]))
        with self.assertRaises(ValueError):
            loader.encode_request(loader.CMD_WRITE, 0, b'')
        with self.assertRaises(ValueError):
            loader.encode_request(loader.CMD_PING, 0, b'\x00')
        with self.assertRaises(ValueError):
            loader.address_field(loader.RAM_BYTES, ram=True)
        body = bytes([0x80 | 0x40, loader.CMD_READ, 0x00, 0x00, 0x20, 0x01, 0xAA, 0xBB])
        crc = loader.crc16(body)
        response = loader.decode_response(bytes([0xA5]) + body + bytes([crc & 0xFF, crc >> 8]))
        self.assertTrue(response.ok and response.held and response.initialized and response.ram)
        self.assertEqual((response.offset, response.length, response.payload), (0, 2, b'\xaa\xbb'))
        self.assertEqual(loader.response_total_length(bytes([0xA5]) + body[:6]), 11)
        bad = loader.decode_response(bytes([0xA5]) + body + bytes([(crc & 0xFF) ^ 1, crc >> 8]))
        self.assertFalse(bad.crc_ok)
        error_body = bytes([0x21 | 0x08, loader.CMD_WRITE, 1, 2, 3, 4])
        crc = loader.crc16(error_body)
        error = loader.decode_response(bytes([0xA5]) + error_body + bytes([crc & 0xFF, crc >> 8]))
        self.assertEqual((error.code, error.framing, error.overrun, error.payload), (loader.STATUS_BAD_CRC, True, True, b''))
        self.assertIn('bad-crc flags=--f-o', error.describe())

    def test_chunks(self):
        pieces = loader.chunks(bytes(range(256)) * 2 + b'\x7f')
        self.assertEqual([(offset, len(data)) for offset, data in pieces], [(0, 256), (256, 256), (512, 1)])

    def test_session_load_and_retry(self):
        device = FakeDevice()
        image = bytes((i * 7) & 0xFF for i in range(1000))
        session = loader.Session(device, retries=2)
        self.assertEqual(session.load_image(image), 1000)
        self.assertEqual(bytes(device.rom[:1000]), image)
        self.assertFalse(device.held)
        commands = [frame[1] for frame in device.requests]
        self.assertEqual(commands, [loader.CMD_HOLD] + [loader.CMD_WRITE] * 4 + [loader.CMD_READ] * 4 + [loader.CMD_RELEASE])
        # A dropped and a corrupted response are retried; a NOT_HELD is final.
        device.requests.clear()
        device.drop_next = True
        self.assertTrue(session.ping().ok)
        device.corrupt_next = True
        self.assertTrue(session.ping().ok)
        self.assertEqual(len(device.requests), 4)
        with self.assertRaises(loader.LoaderError):
            session.write(0, b'\x00')
        self.assertEqual(len(device.requests), 5)
        device.held = True
        session.write(5, b'\x11\x22', ram=True)
        self.assertEqual(session.read(5, 2, ram=True), b'\x11\x22')
        self.assertEqual(bytes(device.rom[5:7]), image[5:7])

    def test_dump_transport_and_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            image, dump = Path(directory, 'game.gb'), Path(directory, 'frames.bin')
            image.write_bytes(bytes(300))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(loader.main(['--image', str(image), '--dump', str(dump), '--no-verify']), 0)
            frames = dump.read_bytes()
            self.assertEqual(frames[:2], bytes([0xA5, loader.CMD_HOLD]))
            self.assertEqual(frames.count(bytes([0xA5, loader.CMD_WRITE])), 2)
            self.assertTrue(frames.endswith(loader.encode_request(loader.CMD_RELEASE)))
            self.assertIn('300 bytes loaded', out.getvalue())
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(loader.main(['--image', str(image), '--port', '/dev/null/none']), 2)
                with self.assertRaises(SystemExit):
                    loader.main(['--image', str(image)])


if __name__ == '__main__':
    unittest.main()
