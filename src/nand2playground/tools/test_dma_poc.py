"""Offline host POC checks; no serial device is opened."""
import struct
import unittest
import zlib

from src.nand2playground.tools import dma_poc


class FakeLink:
    def __init__(self, data, *, corrupt_verify=False):
        self.data = data
        self.pending = bytearray(b"C\x02")
        self.writes = []
        self.corrupt_verify = corrupt_verify

    def read(self, count):
        part = bytes(self.pending[:count])
        del self.pending[:count]
        return part

    def write(self, payload):
        self.writes.append(payload)
        if payload.startswith(b"W"):
            self.assert_write(payload)
            self.pending.extend(b"A\x00\x01A\x01\x01")
        elif payload.startswith(b"V"):
            assert zlib.crc32(payload[1:-4]) == struct.unpack("<I", payload[-4:])[0]
            body = (bytes((40, 1)) + struct.pack("<I", 2) +
                    dma_poc.crc128(self.data).to_bytes(16, "little"))
            crc = zlib.crc32(body) ^ int(self.corrupt_verify)
            self.pending.extend(b"v" + body + struct.pack("<I", crc))
        elif payload.startswith(b"R"):
            seq = payload[1]
            index = (seq - 64) * 256
            body = bytes((seq,)) + struct.pack("<H", 256) + self.data[index:index + 256]
            self.pending.extend(b"D" + body + struct.pack("<I", zlib.crc32(body)))
        else:
            raise AssertionError("unexpected command")
        return len(payload)

    def assert_write(self, payload):
        assert len(payload) == 2 * 266
        for index in (0, 1):
            frame = payload[index * 266:(index + 1) * 266]
            assert frame[0:1] == b"W" and frame[1] == index
            assert frame[6:262] == self.data[index * 256:(index + 1) * 256]
            assert zlib.crc32(frame[1:262]) == struct.unpack("<I", frame[262:266])[0]

    def flush(self):
        pass


class HostPocTest(unittest.TestCase):
    def setUp(self):
        self.data = bytes((index * 29 + 7) & 255 for index in range(512))

    def test_digest_and_exact_read(self):
        link = FakeLink(self.data)
        duration, epoch = dma_poc.run(link, 0x1000, self.data, 0.1)
        self.assertGreaterEqual(duration, 0)
        self.assertEqual(epoch, 2)
        self.assertEqual(len(link.writes), 4)

    def test_bad_verification_reply_aborts_without_replay(self):
        link = FakeLink(self.data, corrupt_verify=True)
        with self.assertRaisesRegex(RuntimeError, "response CRC"):
            dma_poc.run(link, 0x1000, self.data, 0.1)
        self.assertEqual(len(link.writes), 2)

    def test_crc128_matches_polynomial_division(self):
        polynomial = (1 << 128) | 0x87
        for data in (b"123456789", self.data):
            dividend = int.from_bytes(data, "big") << 128
            while dividend.bit_length() > 128:
                dividend ^= polynomial << (dividend.bit_length() - 129)
            self.assertEqual(dma_poc.crc128(data), dividend)


if __name__ == "__main__":
    unittest.main()
