"""Unit tests of the c2c host frame helpers."""
import unittest

from src.nand2playground.tools import c2c_frames as f


class FrameTest(unittest.TestCase):
    def test_remote_burst_write_layout(self):
        frame = f.request(f.OP_MEM_WRITE, 0x0123, hops=1, words=[0x11223344, 5])
        self.assertEqual(frame, bytes((0x42, 0x01, 0x23, 0x01,
                                       0x44, 0x33, 0x22, 0x11, 5, 0, 0, 0)))

    def test_read_has_no_data(self):
        self.assertEqual(f.request(f.OP_CR_READ, 0, count=256),
                         bytes((0x01, 0xFF, 0, 0)))
        with self.assertRaises(f.C2cError):
            f.request(f.OP_CR_READ, 0, words=[1])

    def test_limits(self):
        for kwargs in ({"hops": 4}, {"count": 0}, {"count": 257}):
            with self.assertRaises(f.C2cError):
                f.request(f.OP_MEM_READ, 0, **kwargs)
        with self.assertRaises(f.C2cError):
            f.request(f.OP_MEM_WRITE, 0x10000, words=[1])
        with self.assertRaises(f.C2cError):
            f.request(f.OP_MEM_WRITE, 0, words=[])

    def test_decode(self):
        self.assertEqual(f.decode_response(f.OP_MEM_READ, 2,
                                           bytes((0x4B, 1, 0, 0, 0, 2, 0, 0, 0))),
                         (f.STATUS_OK, [1, 2]))
        self.assertEqual(f.decode_response(f.OP_MEM_READ, 2, b"N"),
                         (f.STATUS_NO_ROUTE, []))
        self.assertEqual(f.decode_response(f.OP_CR_WRITE, 1, b"K"), (f.STATUS_OK, []))
        with self.assertRaises(f.C2cError):
            f.decode_response(f.OP_MEM_READ, 2, b"K\x00")

    def test_node_id(self):
        self.assertEqual(f.node_id(0xC2C00002), 2)
        with self.assertRaises(f.C2cError):
            f.node_id(0x12340002)


if __name__ == "__main__":
    unittest.main()
