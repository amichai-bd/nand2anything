"""Console bridge mode against a Python model of the hardware bridge (#163): claim, frames, keys,
release, text splitting, timeouts — offline, no device."""
import io
import threading
import time
import unittest
from types import SimpleNamespace

from src.nand2linux.tools import n2l_bridge_session as bridge
from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools import n2l_live_session as live
from src.nand2linux.tools import n2l_console as core


class FakeBridgeTransport:
    """The mux+bridge as the host sees them: write_bridge takes packets (and console bytes), read_binary
    returns the responses plus whatever console text the model emits, escaped while owned."""

    def __init__(self, image, *, present=True, bulk=False):
        self.image = bytes(image)
        self.present = present
        self.bulk = bulk
        self.baudrate = 115200
        self.token = 0
        self.rx = bytearray()
        self.injected = bytearray()
        self.requests = []
        self.drop_next = 0
        self.console_text = bytearray()

    def emit_text(self, data: bytes):
        if self.token:
            data = data.replace(b'\xa5', b'\xa5\xa5').replace(b'Z', b'\xa5Z')   # the board escapes 0xA5 and 0x5A
        self.rx += data

    def write_bridge(self, data, *, deadline):
        for i in range(0, len(data), 16):
            packet = data[i:i + 16]
            if len(packet) == 16 and packet[0] == hb.REQ_SOF and int.from_bytes(packet[14:16], 'big') == hb.crc16(packet[:14]):
                self._execute(packet)
        return len(data)

    def _respond(self, status, seq, address, data=0, byte_en=0, burst=0, payload=b''):
        head = bytes([hb.RESP_SOF, hb.VERSION, status, seq]) + address.to_bytes(4, 'little') + data.to_bytes(4, 'little') + bytes([byte_en, burst])
        self.rx += head + hb.crc16(head).to_bytes(2, 'big')
        if payload:
            self.rx += payload + hb.crc16(payload).to_bytes(2, 'big')

    def _execute(self, p):
        if not self.present:
            return
        self.requests.append(bytes(p))
        if self.drop_next:
            self.drop_next -= 1
            return
        opcode, seq = p[2], p[3]
        address, data, byte_en, burst = int.from_bytes(p[4:8], 'little'), int.from_bytes(p[8:12], 'little'), p[12], p[13]
        if opcode == hb.CMD['PING']:
            if data == 0:
                if self.token and address == self.token:
                    self.token = 0
                self._respond(0, seq, address, hb.VERSION | (0x20000 if self.token else 0))
            elif not self.token or self.token == data:
                self.token = data
                self._respond(0, seq, address, hb.VERSION | 0x10000 | (hb.BULK_CAPABILITY if self.bulk else 0))
            else:
                self._respond(9, seq, address, hb.VERSION | 0x20000)
            return
        if not self.token:
            self._respond(9, seq, address); return
        if opcode == hb.CMD['READ_BURST']:
            if address % 4:
                self._respond(4, seq, address); return
            if not 1 <= burst <= (64 if self.bulk and p[1] == 2 else 16):
                self._respond(1, seq, address); return
            off = address - bridge.WINDOW_BASE
            if off < 0 or off + 4 * burst > 4096:
                self._respond(5, seq, address); return
            payload = self.image.ljust(4096, b'\0')[off:off + 4 * burst]
            self._respond(0, seq, address, int.from_bytes(payload[:4], 'little'), byte_en, burst, payload)
        else:
            self._respond(5, seq, address)

    def read_binary(self, count, *, deadline):
        data = bytes(self.rx[:count]); del self.rx[:count]
        return data


class FakeSession:
    def __init__(self, transport, mode='linux'):
        self.t = transport
        self.status = SimpleNamespace(mode=mode, health='ok', fault=None, connection='connected', baud=transport.baudrate)
        self.events = []
        self.retained = bytearray()
        self.tx = io.BytesIO()
        self._bridge_presence = self._foreground_run = None
        self.passive_only = False
        self.prompt, self.nonce = b'# ', 'a5c0de00'
        self.status.port = None
        self.status.identity = {}

    _bridge_provenance = core.Session._bridge_provenance
    can_bridge = core.Session.can_bridge
    foreground_bridge_ready = core.Session.foreground_bridge_ready

    def _operation(self, fn, *, passive=False, admission=None, preserve_foreground=False):
        if admission is not None:
            admission()
        self.status.health = 'busy'
        try:
            return fn()
        finally:
            self.status.health = 'ok' if self.status.fault is None else 'faulted'

    def event(self, kind, **fields):
        self.events.append((kind, fields))

    def _retain(self, data):
        self.retained += data

    def sleep(self, seconds):
        time.sleep(min(seconds, 0.001))

    def fault(self, reason):
        self.status.fault = reason
        raise core.ConsoleError(reason)


def image_text(text):
    return text.encode('cp437').ljust(2400, b' ')[:2400]


class BridgeSessionTests(unittest.TestCase):
    def test_two_meg_frame_uses_same_owned_transport_and_releases(self):
        image = bytes(range(256)) * 9 + bytes(range(96))
        transport = FakeBridgeTransport(image, bulk=True)
        transport.baudrate = 2000000
        session, controls = FakeSession(transport), live.Controls()
        grids = []
        def publish(kind, value):
            if kind == 'grid':
                grids.append(value)
                controls.exit.set()
        result = bridge.run(session, controls, publish)
        self.assertEqual(grids, [image])
        self.assertEqual(result['frames'], 1)
        self.assertTrue(result['released'])
        self.assertEqual(transport.token, 0)
        self.assertEqual(session.status.baud, 2000000)

    def test_negotiated_frame_exact_bytes_request_count_and_timing(self):
        for bulk, counts, version in ((False, [16] * 37 + [8], 1),
                                      (True, [64] * 9 + [24], 2)):
            with self.subTest(bulk=bulk):
                image = bytes(range(256)) * 9 + bytes(range(96))
                transport = FakeBridgeTransport(image, bulk=bulk)
                session, controls = FakeSession(transport), live.Controls()
                grids = []
                def publish(kind, value):
                    if kind == 'grid':
                        grids.append(value)
                        controls.exit.set()
                result = bridge.run(session, controls, publish)
                requests = [p for p in transport.requests if p[2] == hb.CMD['READ_BURST']]
                self.assertEqual([p[13] for p in requests], counts)
                self.assertEqual([p[1] for p in requests], [version] * len(counts))
                self.assertEqual([int.from_bytes(p[4:8], 'little') for p in requests],
                                 [bridge.WINDOW_BASE + 4 * sum(counts[:i]) for i in range(len(counts))])
                self.assertEqual(grids, [image])
                self.assertEqual(result['frames'], 1)
                timing = next(v for k, v in session.events if k == 'bridge-frame')
                self.assertEqual(timing['requests'], len(counts))
                self.assertLessEqual(timing['request_started_at'], timing['received_at'])
                self.assertLessEqual(timing['received_at'], timing['published_at'])
                self.assertTrue(result['released'])

    def test_invalid_frame_response_never_publishes_and_release_is_attempted(self):
        from unittest.mock import patch
        for defect in ('sequence', 'address', 'count', 'byte_en', 'status', 'header_crc', 'payload_crc'):
            with self.subTest(defect=defect):
                transport = FakeBridgeTransport(image_text('safe'), bulk=True)
                session, controls = FakeSession(transport), live.Controls()
                original = transport._execute
                def execute(packet):
                    if packet[2] != hb.CMD['READ_BURST']:
                        original(packet)
                        return
                    seq = packet[3] ^ (1 if defect == 'sequence' else 0)
                    address = int.from_bytes(packet[4:8], 'little') + (4 if defect == 'address' else 0)
                    count = packet[13] - (1 if defect == 'count' else 0)
                    transport._respond(5 if defect == 'status' else 0, seq, address,
                                       byte_en=0 if defect == 'byte_en' else 15,
                                       burst=count, payload=b'x' * (4 * count))
                    if defect == 'header_crc':
                        transport.rx[14] ^= 1
                    if defect == 'payload_crc':
                        transport.rx[-1] ^= 1
                    controls.exit.set()
                transport._execute = execute
                published = []
                with patch.object(bridge, 'RESPONSE_DEADLINE_S', 0.01):
                    if defect in ('sequence', 'header_crc', 'payload_crc'):
                        with self.assertRaises(core.ConsoleError):
                            bridge.run(session, controls, lambda k, v: published.append((k, v)))
                    else:
                        bridge.run(session, controls, lambda k, v: published.append((k, v)))
                self.assertNotIn('grid', [k for k, _ in published])
                self.assertEqual(transport.token, 0)

    def test_invalid_bulk_arguments_do_not_admit_or_write(self):
        from unittest.mock import Mock
        session = Mock()
        exchange = bridge.Exchange(session, hb.Splitter(), lambda *args: None)
        for address, data in ((0x30010000, b'12345'), (0x30010000, b''),
                              (0x30010000, b'x'*260), (0x30010000, '1234'),
                              (0x30010000, bytearray(b'1234')),
                              (0x30010000, None), (0x30010001, b'1234')):
            with self.subTest(address=address, data_type=type(data)):
                with self.assertRaises(ValueError):
                    exchange.write_burst(address, data)
                self.assertEqual(session.mock_calls, [])

    def test_supported_rates_admit_only_matching_owner_rate(self):
        for baud in (500000, 115200, 2000000):
            transport = FakeBridgeTransport(image_text('x'))
            transport.baudrate = baud
            session = FakeSession(transport)
            self.assertTrue(session.can_bridge())
            session.status.baud = 115200 if baud == 500000 else 500000
            self.assertFalse(session.can_bridge())
        transport.baudrate = session.status.baud = 9600
        self.assertFalse(session.can_bridge())

    def test_keys_translate_to_set2_make_break_sequences(self):
        codes, rest = hb.keys_to_scancodes(b'ls\r')
        self.assertEqual(codes.hex(), '4bf04b1bf01b5af05a')
        self.assertEqual(rest, b'')
        codes, rest = hb.keys_to_scancodes(b'A!\x03\x1b[A\xff')
        self.assertEqual(codes.hex(), '121cf01cf0121216f016f0121421f021f014e075e0f075')
        self.assertEqual(rest, b'\xff')

    def test_probe_reports_presence_and_absence(self):
        present = FakeSession(FakeBridgeTransport(image_text('x')))
        response = bridge.probe(present, deadline_s=0.3)
        self.assertTrue(response.ok and response.data & 0xFF == hb.VERSION and present.t.token == 0)
        absent = FakeSession(FakeBridgeTransport(image_text('x'), present=False))
        self.assertIsNone(bridge.probe(absent, deadline_s=0.2))


    def test_refused_claim_and_wrong_mode_fault_without_a_loop(self):
        transport = FakeBridgeTransport(image_text('x')); transport.token = 0xDEADBEEF
        session = FakeSession(transport)
        with self.assertRaisesRegex(core.ConsoleError, 'claim refused: BUSY'):
            bridge.run(session, live.Controls(), lambda k, v: None)
        with self.assertRaises(core.WrongMode):
            bridge.run(FakeSession(FakeBridgeTransport(image_text('x')), mode='unknown'), live.Controls(), lambda k, v: None)



    def test_release_missing_or_still_owned_quarantines_and_discards_pending_keys(self):
        from unittest.mock import patch
        for failure in ('lost', 'owned', 'disconnect', 'wrong-token'):
            with self.subTest(failure=failure):
                transport = FakeBridgeTransport(image_text('x'))
                session, controls = FakeSession(transport), live.Controls()
                controls.data.extend(b'old-key\x1b[')
                controls.exit.set()
                original = transport._execute
                def execute(packet):
                    releasing = (packet[2] == hb.CMD['PING'] and int.from_bytes(packet[8:12], 'little') == 0)
                    if releasing and failure == 'disconnect':
                        raise OSError('device disconnected')
                    if releasing and failure == 'wrong-token':
                        transport._respond(0, packet[3], int.from_bytes(packet[4:8], 'little') ^ 1, 0)
                    elif releasing and failure == 'owned':
                        transport._respond(0, packet[3], int.from_bytes(packet[4:8], 'little'), 0x20000)
                    else:
                        original(packet)
                    if releasing and failure == 'lost':
                        transport.rx.clear()
                transport._execute = execute
                events = []
                with patch.object(bridge, 'RESPONSE_DEADLINE_S', 0.01):
                    with self.assertRaisesRegex(core.ConsoleError, 'release unproven'):
                        bridge.run(session, controls, lambda k, v: events.append((k, v)))
                self.assertEqual(session.status.mode, 'unknown')
                self.assertEqual(controls.pending(), 0)
                self.assertFalse(controls.active)
                self.assertEqual(transport.injected, b'')
                self.assertIn('quarantine', [k for k, _ in events])
                self.assertNotIn('exited', [k for k, _ in events])

    def test_native_deadline_survives_failed_cleanup_and_no_release_is_sent_on_closed_adapter(self):
        transport = FakeBridgeTransport(image_text('x'))
        session, controls = FakeSession(transport), live.Controls()
        original_execute, original_read = transport._execute, transport.read_binary
        def execute(packet):
            original_execute(packet)
            if packet[2] == hb.CMD['READ_BURST']:
                transport.closed = True
        def read(count, *, deadline):
            if getattr(transport, 'closed', False):
                raise core.ConsoleError('primary native RPC deadline')
            return original_read(count, deadline=deadline)
        transport._execute, transport.read_binary = execute, read
        with self.assertRaisesRegex(core.ConsoleError, '^primary native RPC deadline$'):
            bridge.run(session, controls, lambda k, v: None)
        failures = dict((kind, value) for kind, value in session.events)
        self.assertEqual(failures['bridge-primary-failure']['error'], 'primary native RPC deadline')
        self.assertIn('release not attempted', failures['bridge-release-failure']['error'])
        self.assertEqual(session.status.mode, 'unknown')
        self.assertEqual(sum(p[2] == hb.CMD['PING'] for p in transport.requests), 1, 'claim only, no cleanup packet on closed owner')
        self.assertEqual(failures['bridge-exit']['primary_error'], 'primary native RPC deadline')

    def test_bridge_native_read_budget_tolerates_jitter_but_late_protocol_reply_is_not_success(self):
        from unittest.mock import patch
        for delay, accepted in ((0.08, True), (0.2, False)):
            with self.subTest(delay=delay):
                now = [0.0]
                transport = FakeBridgeTransport(image_text('x'))
                session = FakeSession(transport)
                transport._respond(0, 1, 0, 1)
                original = transport.read_binary
                budgets = []
                def read(count, *, deadline):
                    budgets.append(deadline-now[0])
                    now[0] += delay
                    return original(count, deadline=deadline)
                transport.read_binary = read
                exchange = bridge.Exchange(session, hb.Splitter(), lambda k, v: None)
                with patch.object(bridge.time, 'monotonic', side_effect=lambda: now[0]):
                    response = exchange.wait(1, 0.1)
                self.assertGreaterEqual(budgets[0], 0.5)
                self.assertEqual(response is not None, accepted)
                self.assertTrue(session.retained, 'late bytes remain evidence')

    def test_splitter_resynchronises_after_a_bad_frame_and_escapes_split_across_chunks(self):
        s = hb.Splitter(escaped=False)
        head = bytes([hb.RESP_SOF, hb.VERSION, 0, 9]) + (0).to_bytes(4, 'little') + (7).to_bytes(4, 'little') + bytes([0, 0])
        good = head + hb.crc16(head).to_bytes(2, 'big')
        s.feed(b'Zap ' + good + b'!')                  # unowned 'Z' opens a bogus frame; the real response follows
        self.assertEqual(bytes(s.text), b'Zap !')
        self.assertEqual([r.seq for r in s.responses], [9])
        self.assertEqual(hb.split_trailing_escape(b'ls\x1b['), (b'ls', b'\x1b['))
        self.assertEqual(hb.split_trailing_escape(b'\x1b[5'), (b'', b'\x1b[5'))
        self.assertEqual(hb.split_trailing_escape(b'\x1b[A'), (b'\x1b[A', b''))
        self.assertEqual(hb.split_trailing_escape(b'x\x1b'), (b'x', b'\x1b'))

    def test_missing_response_is_retried_once_then_faults(self):
        transport = FakeBridgeTransport(image_text('x'))
        session = FakeSession(transport)
        published = []
        exchange = bridge.Exchange(session, hb.Splitter(escaped=False), lambda k, v: published.append((k, v)))
        transport.drop_next = 1
        bridge.RESPONSE_DEADLINE_S, saved = 0.05, bridge.RESPONSE_DEADLINE_S
        try:
            response = exchange.transact(hb.ping(exchange.next_seq(), 0x42))
            self.assertTrue(response.ok and exchange.timeouts == 1 and published[0][0] == 'stale')
            transport.drop_next = 10
            with self.assertRaisesRegex(core.ConsoleError, 'bridge'):
                exchange.transact(hb.ping(exchange.next_seq(), 0x42))
        finally:
            bridge.RESPONSE_DEADLINE_S = saved


if __name__ == '__main__':
    unittest.main()
