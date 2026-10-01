"""FRAME wire behavior against a bounded progressive-memory transport, no device."""
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_bridge_session as bridge
from src.nand2linux.tools import n2l_bridge_stream as stream
from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools import n2l_live_session as live
from src.nand2linux.tools import n2l_console as core
from .test_n2l_bridge_session import FakeBridgeTransport, FakeSession


class FrameTransport(FakeBridgeTransport):
    def __init__(self, image, *, fragment=512, defect=None):
        super().__init__(image, bulk=True)
        self.frame = None
        self.fragment, self.defect = fragment, defect
        self.on_chunk = lambda offset: None
        self.frame_requests = 0

    def _execute(self, packet):
        opcode, sequence = packet[2:4]
        identity = int.from_bytes(packet[8:12], 'little')
        if opcode == hb.CMD['FRAME']:
            self.requests.append(packet)
            self.frame_requests += 1
            self.frame = [sequence, identity, 0]
        elif opcode == hb.CMD['FRAME_CANCEL']:
            self.requests.append(packet)
            self._respond(0 if self.frame else 1, sequence, hb.FRAME_BASE, identity)   # idle: MALFORMED
            if self.frame:
                seq, frame_id, offset = self.frame
                self._respond(hb.FRAME_CANCELLED, seq, hb.FRAME_BASE + offset, frame_id, 15)
                self.frame = None
        else:
            before = len(self.rx)
            super()._execute(packet)
            if opcode == hb.CMD['PING'] and identity and self.token == identity:
                del self.rx[before:]
                self._respond(0, sequence, 0, hb.VERSION | 0x10000 | hb.BULK_CAPABILITY | hb.FRAME_CAPABILITY)
    def read_binary(self, count, *, deadline):
        if not self.rx and self.frame:
            seq, identity, offset = self.frame
            address = hb.FRAME_BASE + offset
            if offset == 2400:
                self._respond(hb.FRAME_DONE, seq, address, identity, 15)
                self.frame = None
            else:
                payload = self.image[offset:offset+256]
                words, status, be = len(payload)//4, 0, 15
                defect = self.defect if offset == 256 else None
                if defect == 'address': address += 4
                if defect == 'identity': identity ^= 1
                if defect == 'sequence': seq ^= 64
                if defect == 'count': payload = payload[:-4]; words -= 1
                if defect == 'byte_en': be = 0
                if defect == 'terminal': status = hb.FRAME_DONE; words = 0; payload = b''
                if defect == 'memory': status = 0x0b; words = 0; payload = b''
                if defect == 'lease': status = 9; words = 0; payload = b''
                self._respond(status, seq, address, identity, be, words, payload)
                if defect == 'header_crc': self.rx[14] ^= 1
                if defect == 'payload_crc': self.rx[-1] ^= 1
                if defect == 'oversize':
                    self.rx.clear()
                    self._respond(0, seq, address, identity, 15, 65)
                if defect == 'duplicate':
                    self._respond(0, seq, address, identity, 15, words, payload)
                self.frame[2] += len(payload)
                self.on_chunk(offset)
                if defect == 'truncated':
                    del self.rx[-10:]
                    self.frame = None
        return super().read_binary(min(count, self.fragment), deadline=deadline)


class FrameTests(unittest.TestCase):
    image = bytes(range(256)) * 9 + bytes(range(96))


    def test_fragmented_complete_frames_with_keyboard_and_escaped_console(self):
        for fragment in (1, 17, 512):
            with self.subTest(fragment=fragment):
                transport = FrameTransport(self.image, fragment=fragment)
                session, controls = FakeSession(transport), live.Controls()
                grids, text = [], []
                def on_chunk(offset):
                    if offset == 0:
                        transport.emit_text(b'Z\xa5\n')
                transport.on_chunk = on_chunk
                def publish(kind, value):
                    if kind == 'grid':
                        grids.append(value)
                        controls.exit.set()
                    if kind == 'text': text.append(value)
                result = bridge.run(session, controls, publish)
                self.assertEqual(grids, [self.image])
                self.assertEqual(transport.frame_requests, 1)
                self.assertEqual(transport.injected, b'')
                self.assertEqual(text, ['Z\ufffd'])
                self.assertTrue(result['released'])
                self.assertEqual(sum(p[2] == 0x20 for p in transport.requests), 0)
                timings = [v for k, v in session.events if k == 'bridge-frame']
                self.assertEqual(len(timings), 1)
                self.assertEqual(timings[0]['requests'], 1)  # FRAME only

    def test_stop_at_chunk_boundary_cancels_without_publishing_partial(self):
        transport = FrameTransport(self.image, fragment=31)
        session, controls = FakeSession(transport), live.Controls()
        transport.on_chunk = lambda offset: controls.exit.set() if offset == 256 else None
        published = []
        result = bridge.run(session, controls, lambda k, v: published.append((k, v)))
        self.assertNotIn('grid', [k for k, _ in published])
        self.assertEqual(sum(p[2] == hb.CMD['FRAME_CANCEL'] for p in transport.requests), 1)
        self.assertTrue(result['released'])
        self.assertEqual(transport.token, 0)

    def test_readout_link_loss_drops_one_frame_and_continues(self):
        # Owner decision (local-N2L-VGA-TOLERANT-01): CRC or framing loss in the readout is not a fault.
        for defect in ('header_crc', 'payload_crc', 'truncated'):
            with self.subTest(defect=defect):
                transport = FrameTransport(self.image, defect=defect)
                session, controls = FakeSession(transport), live.Controls()
                published = []
                def publish(kind, value):
                    published.append((kind, value))
                    if kind == 'frame-dropped':
                        transport.defect = None
                    if kind == 'grid':
                        controls.exit.set()
                with patch.object(stream, 'RESYNC_QUIET_S', 0.01), patch.object(stream, 'RESYNC_PROBE_S', 0.01):
                    result = bridge.run(session, controls, publish)
                self.assertEqual([v for k, v in published if k == 'grid'], [self.image])
                self.assertEqual([v for k, v in published if k == 'frame-dropped'], [1])
                self.assertEqual(transport.frame_requests, 2)
                self.assertTrue(result['released'])
                self.assertIsNone(session.status.fault)

    def test_corrupt_stale_partial_or_error_frames_never_publish(self):
        # CRC-valid protocol violations are not link loss and still fault.
        for defect in ('address', 'identity', 'sequence', 'count', 'byte_en', 'terminal',
                       'memory', 'lease', 'oversize', 'duplicate'):
            with self.subTest(defect=defect):
                transport = FrameTransport(self.image, defect=defect)
                session, controls = FakeSession(transport), live.Controls()
                published = []
                # Shorten only this wire deadline; transport remains an offline model.
                original = stream.receive
                def receive(*args):
                    return original(*args, deadline_s=0.015)
                with patch.object(stream, 'receive', side_effect=receive), patch.object(bridge, 'RESPONSE_DEADLINE_S', 0.015):
                    with self.assertRaises(core.ConsoleError):
                        bridge.run(session, controls, lambda k, v: published.append((k, v)))
                self.assertNotIn('grid', [k for k, _ in published])
                self.assertFalse(controls.active)
                self.assertTrue(any(p[2] == hb.CMD['PING'] and int.from_bytes(p[8:12], 'little') == 0
                                    for p in transport.requests), 'release attempted')
                if defect in ('memory', 'lease'):
                    self.assertTrue(session.events[-1][1]['frame_terminal_proven'])
                    self.assertTrue(session.events[-1][1]['released'])
                    self.assertEqual(session.status.mode, 'linux')
                    self.assertNotIn('quarantine', [k for k, _ in published])



    def test_cancel_racing_done_requires_complete_identity_and_auxiliary_reply(self):
        for mode in ('done-first', 'ack-first', 'no-done', 'wrong-done', 'corrupt-done', 'busy', 'no-ack'):
            with self.subTest(mode=mode):
                transport = FrameTransport(self.image)
                session, controls = FakeSession(transport), live.Controls()
                original_execute, original_read = transport._execute, transport.read_binary
                pending = []
                def read(count, *, deadline):
                    data = original_read(count, deadline=deadline)
                    if transport.frame and transport.frame[2] == 2400:
                        seq, identity, _ = transport.frame
                        pending[:] = [seq, identity]
                        transport.frame = None  # device has completed; DONE races the cancel
                        controls.exit.set()
                    return data
                def execute(packet):
                    if packet[2] != hb.CMD['FRAME_CANCEL']:
                        original_execute(packet)
                        return
                    transport.requests.append(packet)
                    seq, identity = pending
                    def done():
                        if mode != 'no-done':
                            transport._respond(hb.FRAME_DONE, seq, hb.FRAME_BASE+2400,
                                               identity ^ (mode == 'wrong-done'), 15)
                            if mode == 'corrupt-done': transport.rx[-1] ^= 1
                    def ack():
                        if mode != 'no-ack':
                            transport._respond(9 if mode == 'busy' else 1, packet[3], hb.FRAME_BASE, identity)
                    if mode == 'ack-first': ack(); done()
                    else: done(); ack()
                transport.read_binary, transport._execute = read, execute
                published = []
                original_receive = stream.receive
                def receive(*args): return original_receive(*args, deadline_s=0.05)
                # A corrupt or missing DONE with a rejected (MALFORMED, owned) cancel is readout loss:
                # the cancel or a resync probe proves the bridge idle. CRC-valid violations still fault.
                tolerated = ('done-first', 'ack-first', 'corrupt-done', 'no-done')
                with patch.object(stream, 'receive', side_effect=receive), \
                        patch.object(stream, 'RESYNC_QUIET_S', 0.005), patch.object(stream, 'RESYNC_PROBE_S', 0.005):
                    if mode in tolerated:
                        result = bridge.run(session, controls, lambda k, v: published.append((k, v)))
                        self.assertTrue(result['released'])
                    else:
                        with self.assertRaises(core.ConsoleError):
                            bridge.run(session, controls, lambda k, v: published.append((k, v)))
                self.assertNotIn('grid', [k for k, _ in published])
                if mode not in tolerated:
                    self.assertIn('quarantine', [k for k, _ in published])
                    self.assertFalse(session.events[-1][1]['released'])
                    self.assertFalse(session.events[-1][1]['frame_terminal_proven'])
                    self.assertEqual(session.status.mode, 'unknown')

    def test_coalesced_chunks_aux_ack_done_and_sequence_wrap(self):
        transport = FrameTransport(self.image)
        session, controls = FakeSession(transport), live.Controls()
        controls.active, transport.token = True, 1
        exchange = bridge.Exchange(session, hb.Splitter(strict=True), lambda *args: None)
        exchange.seq = 255
        def on_chunk(offset):
            if offset == 0:
                exchange.seq = 255  # next auxiliary would collide with FRAME seq0 after wrap
        transport.on_chunk = on_chunk
        original = transport.read_binary
        def read(count, *, deadline):
            data = bytearray(original(count, deadline=deadline))
            while len(data) < count and (transport.rx or transport.frame):
                data += original(count-len(data), deadline=deadline)
            return bytes(data)
        transport.read_binary = read
        grid, _ = stream.receive(exchange, controls, 123)
        self.assertEqual(grid, self.image)
        self.assertTrue(exchange.frame_terminal_proven)
        self.assertEqual(transport.injected, b'')
        requests = transport.requests
        self.assertEqual([p[3] for p in requests], [0])

    def test_accepted_cancel_ack_without_terminal_cannot_prove_release(self):
        transport = FrameTransport(self.image)
        session, controls = FakeSession(transport), live.Controls()
        transport.on_chunk = lambda offset: controls.exit.set()
        original = transport._execute
        def execute(packet):
            if packet[2] == hb.CMD['FRAME_CANCEL']:
                transport.requests.append(packet)
                transport._respond(0, packet[3], hb.FRAME_BASE, int.from_bytes(packet[8:12], 'little'))
                transport.frame = None
            else:
                original(packet)
        transport._execute = execute
        original_receive = stream.receive
        def receive(*args): return original_receive(*args, deadline_s=0.015)
        published = []
        with patch.object(stream, 'receive', side_effect=receive):
            with self.assertRaises(core.ConsoleError):
                bridge.run(session, controls, lambda k, v: published.append((k, v)))
        self.assertNotIn('grid', [k for k, _ in published])
        self.assertIn('quarantine', [k for k, _ in published])
        self.assertFalse(session.events[-1][1]['released'])

    def test_previous_done_cannot_prove_release_after_next_frame_corruption(self):
        transport = FrameTransport(self.image)
        session, controls = FakeSession(transport), live.Controls()
        published = []
        def publish(kind, value):
            published.append((kind, value))
            if kind == 'grid':
                transport.defect = 'identity'
        with self.assertRaises(core.ConsoleError):
            bridge.run(session, controls, publish)
        self.assertEqual([v for k, v in published if k == 'grid'], [self.image])
        self.assertEqual(transport.frame_requests, 2)
        self.assertIn('quarantine', [k for k, _ in published])
        self.assertFalse(session.events[-1][1]['released'])
        self.assertFalse(session.events[-1][1]['frame_terminal_proven'])


    def test_proven_done_release_accepts_coalesced_unowned_console_text(self):
        transport = FrameTransport(self.image)
        session, controls = FakeSession(transport), live.Controls()
        original = transport._execute
        def execute(packet):
            original(packet)
            if packet[2] == hb.CMD['PING'] and not int.from_bytes(packet[8:12], 'little'):
                transport.emit_text(b'Zero console after release\n')
        transport._execute = execute
        published = []
        def publish(kind, value):
            published.append((kind, value))
            if kind == 'grid': controls.exit.set()
        result = bridge.run(session, controls, publish)
        self.assertTrue(result['released'])
        self.assertIn(('text', 'Zero console after release'), published)


if __name__ == '__main__':
    unittest.main()
