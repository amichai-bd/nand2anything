"""Host tests use a serial-like byte stream; no physical port is opened."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import struct
import tempfile
import unittest

from src.nand2playground.tools import c2c_frames as f
from src.nand2playground.tools.c2c_host import C2cHost, RECOVERY_SECONDS, main, read_words


class Port:
    def __init__(self, response=b"K", chunk=3):
        self.response, self.chunk = bytearray(response), chunk
        self.writes = []
        self.cleared = False
        self.out_waiting = 0

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def read(self, count):
        count = min(count, self.chunk)
        data = bytes(self.response[:count])
        del self.response[:count]
        return data

    def reset_input_buffer(self):
        self.response.clear()
        self.cleared = True


class SimClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class TimedPort:
    """A serial byte schedule with bounded blocking reads and queued output."""
    def __init__(self, clock, events, output_until=0.0):
        self.clock, self.events = clock, list(events)
        self.output_until = output_until
        self.writes = []

    @property
    def out_waiting(self):
        return int(self.clock.now < self.output_until)

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def read(self, count):
        # Deliver one byte at its actual wire time, or time out in 5 ms.
        until = self.clock.now + 0.005
        if self.events and self.events[0][0] <= until:
            when, data = self.events.pop(0)
            self.clock.now = max(self.clock.now, when)
            return data
        self.clock.now = until
        return b""


class HostTest(unittest.TestCase):
    def test_remote_id_fragmented(self):
        port = Port(b"K\x02\x00\xc0\xc2", 1)
        host = C2cHost(port)
        self.assertEqual([0xC2C00002], host.transact(f.OP_CR_READ, 0))
        self.assertEqual([b"A\x00\x00\x00"], port.writes)
        self.assertEqual((1, 4, 5), (host.transactions, host.tx_bytes, host.rx_bytes))

    def test_exact_256_word_write_and_verify(self):
        words = [(i * 0x1020304) & 0xFFFFFFFF for i in range(256)]
        port = Port(b"K" + b"K" + struct.pack("<256I", *words))
        host = C2cHost(port)
        self.assertEqual([], host.transact(f.OP_MEM_WRITE, 768, words=words))
        self.assertEqual(words, host.verify(768, words))
        self.assertEqual(b"B\xff\x00\x03", port.writes[0][:4])
        self.assertEqual(1028, len(port.writes[0]))
        self.assertEqual(b"C\xff\x00\x03", port.writes[1])
        self.assertEqual(2, host.transactions)

    def test_remote_errors_do_not_read_payload_or_retry(self):
        for status, name in ((b"N", "NO_ROUTE"), (b"R", "RANGE"), (b"C", "BAD_CMD")):
            port = Port(status)
            host = C2cHost(port)
            with self.assertRaisesRegex(f.C2cError, name):
                host.transact(f.OP_MEM_READ, 0, count=256)
            self.assertFalse(host.needs_recovery)
            self.assertEqual(1, len(port.writes))

    def test_partial_response_requires_explicit_recovery(self):
        clock = SimClock()
        port = TimedPort(clock, [(0, b"K"), (0.001, b"\x02")])
        host = C2cHost(port, timeout=0.01, clock=clock, sleep=clock.sleep)
        with self.assertRaisesRegex(f.C2cError, "timeout"):
            host.transact(f.OP_CR_READ, 0)
        with self.assertRaisesRegex(f.C2cError, "recover"):
            host.transact(f.OP_CR_READ, 0)
        self.assertEqual(1, len(port.writes))
        host.recover()
        self.assertFalse(host.needs_recovery)
        port.events.extend([(clock.now, bytes([b])) for b in b"K\x02\x00\xc0\xc2"])
        self.assertEqual([0xC2C00002], host.transact(f.OP_CR_READ, 0))

    def test_recovery_drains_long_response_and_queued_transmit(self):
        clock = SimClock()
        response = b"K" + struct.pack("<256I", *range(256))
        events = [(i * 10 / 115200, bytes([b])) for i, b in enumerate(response)]
        port = TimedPort(clock, events, output_until=0.030)
        host = C2cHost(port, timeout=0.01, clock=clock, sleep=clock.sleep)
        with self.assertRaisesRegex(f.C2cError, "timeout"):
            host.transact(f.OP_MEM_READ, 0, count=256)
        self.assertLess(clock.now, 0.02)
        host.recover()
        self.assertGreaterEqual(clock.now, 1024 * 10 / 115200 + RECOVERY_SECONDS)
        self.assertFalse(port.events)
        self.assertEqual(1, len(port.writes), "recovery must not replay the read")
        port.events.extend([(clock.now, bytes([b])) for b in b"K\x02\x00\xc0\xc2"])
        self.assertEqual([0xC2C00002], host.transact(f.OP_CR_READ, 0))

    def test_recovery_without_quiet_remains_blocked(self):
        clock = SimClock()
        port = TimedPort(clock, [], output_until=100.0)
        host = C2cHost(port, clock=clock, sleep=clock.sleep)
        with self.assertRaisesRegex(f.C2cError, "recovery timed out"):
            host.recover(timeout=0.1)
        self.assertTrue(host.needs_recovery)
        with self.assertRaisesRegex(f.C2cError, "recover"):
            host.transact(f.OP_CR_READ, 0)
        self.assertFalse(port.writes)

    def test_unknown_status_and_short_write(self):
        port = Port(b"?")
        host = C2cHost(port)
        with self.assertRaisesRegex(f.C2cError, "unknown status"):
            host.transact(f.OP_CR_READ, 0)
        self.assertTrue(host.needs_recovery)
        port = Port()
        port.write = lambda data: len(data) - 1
        host = C2cHost(port)
        with self.assertRaisesRegex(f.C2cError, "short write"):
            host.transact(f.OP_MEM_WRITE, 0, words=[7])
        self.assertTrue(host.needs_recovery)

    def test_verify_checks_every_word(self):
        host = C2cHost(Port(b"K" + struct.pack("<2I", 1, 3)))
        with self.assertRaisesRegex(f.C2cError, "word 11"):
            host.verify(10, [1, 2])

    def test_binary_limits_and_dry_run_no_output_side_effect(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "words.bin"
            for data in (b"", b"abc", b"0" * 1028):
                path.write_bytes(data)
                with self.assertRaises(f.C2cError):
                    read_words(path)
            path.write_bytes(b"\x04\x03\x02\x01")
            self.assertEqual([0x01020304], read_words(path))
            out = Path(temp) / "not-created.bin"
            with redirect_stdout(io.StringIO()) as capture:
                self.assertEqual(0, main(["burst-read", "0", "256", "--output", str(out)]))
            self.assertIn('"execute": false', capture.getvalue())
            self.assertIn('"request_hex": "43ff0000"', capture.getvalue())
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
