"""Offline checks for the native bandwidth host; never opens a serial port."""
import time
import unittest

from src.nand2playground.tools import dma_bandwidth


class BoundedReceiveTest(unittest.TestCase):
    def test_large_reply_is_drained_in_small_reads(self):
        class LimitedLink:
            def __init__(self):
                self.remaining = 65528
                self.calls = 0

            def read(self, count):
                assert 0 < count <= 4096
                self.calls += 1
                result = b"x" * min(count, self.remaining)
                self.remaining -= len(result)
                return result

        link = LimitedLink()
        self.assertEqual(dma_bandwidth.bounded_read(link, 65528,
                                                    time.monotonic() + 1, 1), b"x" * 65528)
        self.assertEqual(link.remaining, 0)
        self.assertGreater(link.calls, 1)


if __name__ == "__main__":
    unittest.main()
