"""Fake-time host pump envelope; not a physical UART or C-peer soak claim."""
import io
import unittest
from unittest.mock import patch
from src.nand2linux.tools import n2l_live as wire, n2l_live_session as live


class SlowBridge:
    def __init__(self, controls, duration, *, stalled=False):
        self.controls, self.duration, self.stalled = controls, duration, stalled
        self.now = 0.0
        self.t = self
        self.rx, self.tx = io.BytesIO(), io.BytesIO()
        self._pending = b''
        self.pending = bytearray()
        self.peer = wire.VideoSender(1)
        self.decoder = wire.Decoder(1)
        self.frames = []
        self.next_fragment = 0
        self.count = self.resyncs = self.input_records = 0
        self.stopping = False
        self.first_lease = True

    def clock(self): return self.now
    def sleep(self, amount): self.now += amount
    def _check_stop(self): pass
    def event(self, *args, **kwargs): pass
    def fault(self, message): raise RuntimeError(message)

    def start_image(self):
        self.peer.sample(bytes([33+self.count%90])*wire.CELLS)
        self.frames = list(self.peer.begin().frames)
        if self.stalled:
            self.frames = self.frames[:1]
        self.next_fragment = self.now+.32

    def write_binary(self, data, *, deadline):
        # Exact adapter's conservative two-ms-per-byte downlink pacing.
        self.now += .002*len(data)
        for frame in self.decoder.feed(data):
            if frame is None:
                raise AssertionError("corrupt console frame")
            self.receive_frame(frame)
        return len(data)

    def receive_frame(self, frame):
        if frame.kind == wire.LEASE:
            self.pending.extend(wire.Frame(wire.LEASE_ACK, 1, frame.seq).encode())
            if self.first_lease:
                self.first_lease = False
                self.start_image()
        elif frame.kind == wire.VIDEO_ACK:
            self.peer.ack(frame)
            self.count += 1
            if self.now >= self.duration:
                self.controls.exit.set()
            else:
                self.controls.put(b'x')
                self.start_image()
        elif frame.kind == wire.INPUT:
            self.input_records += 1
            self.pending.extend(wire.Frame(wire.INPUT_ACK, 1, frame.seq,
                                total=2, data=len(frame.data).to_bytes(2, 'big')).encode())
        elif frame.kind == wire.RESYNC:
            self.resyncs += 1
            self.peer.resync()
            self.start_image()
        elif frame.kind == wire.STOP:
            self.stopping = True
            self.pending.extend(wire.Frame(wire.END, 1, total=1, data=b'\0').encode())
        else:
            raise AssertionError(frame)

    def read_binary(self, size, *, deadline):
        self.now += .18  # bounded RPC; every fragment is spaced at least320ms
        if not self.stopping and self.frames and self.now >= self.next_fragment:
            self.pending.extend(self.frames.pop(0).encode())
            self.next_fragment = self.now+.32
        result = bytes(self.pending[:size])
        del self.pending[:size]
        return result


class SlowBridgeTests(unittest.TestCase):
    def test_old_two_second_budget_cannot_finish_this_envelope(self):
        controls=live.Controls();bridge=SlowBridge(controls,1800)
        with patch.object(wire,'VIDEO_IMAGE_MS',2000):
            pump=live.Pump(bridge,1,controls,lambda *args: None)
            with self.assertRaisesRegex(RuntimeError,'video resync budget exhausted'):
                pump.run()
        self.assertEqual(bridge.resyncs,3)
        self.assertEqual(bridge.count,0)

    def test_1800_fake_seconds_dense_updates_input_and_lease(self):
        controls = live.Controls()
        bridge = SlowBridge(controls, 1800)
        grids = []
        pump = live.Pump(bridge, 1, controls,
                         lambda kind, value: grids.append(value) if kind == 'grid' else None)
        pump.run()
        self.assertGreaterEqual(bridge.now, 1800)
        self.assertLess(bridge.now, 1810)
        self.assertGreater(bridge.count, 300)
        self.assertEqual(len(grids), bridge.count)
        self.assertEqual(bridge.resyncs, 0)
        self.assertGreater(bridge.input_records, 299)
        for index, cells in enumerate(grids):
            self.assertEqual(cells, bytes([33+index%90])*wire.CELLS)
        self.assertFalse(controls.active)

    def test_incomplete_images_never_extend_absolute_deadline(self):
        controls = live.Controls()
        bridge = SlowBridge(controls, 1800, stalled=True)
        pump = live.Pump(bridge, 1, controls, lambda *args: None)
        with self.assertRaisesRegex(RuntimeError, 'video resync budget exhausted'):
            pump.run()
        self.assertEqual(bridge.resyncs, 3)
        self.assertEqual(bridge.count, 0)
        self.assertGreaterEqual(bridge.now, 4*wire.VIDEO_IMAGE_MS/1000)
        self.assertLess(bridge.now, 4*wire.VIDEO_IMAGE_MS/1000+2)
        self.assertFalse(controls.active)


if __name__ == '__main__': unittest.main()
