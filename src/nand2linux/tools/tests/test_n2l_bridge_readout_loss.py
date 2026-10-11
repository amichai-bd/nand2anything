"""Loss-tolerant FRAME readout against a lossy board->host link, no device.

The fake board emits each FRAME whole (it is idle again after DONE) and a per-frame fault rewrites
that frame's wire image before the host reads it, as the COM receive path did on 2026-09-30:
dropped runs, a bit flip, a duplicated byte, interleaved garbage, a lost header or DONE.
"""
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_bridge_session as bridge
from src.nand2linux.tools import n2l_bridge_stream as stream
from src.nand2linux.tools import n2l_hostbridge_client as hb
from tools.jtag import n2a_jtag_keyboard as jtag
from src.nand2linux.tools import n2l_live_session as live
from src.nand2linux.tools import n2l_console as core
from .test_n2l_bridge_session import FakeBridgeTransport, FakeSession
from .test_n2l_bridge_stream import WireClock
from .test_n2l_jtag_keyboard import Device, configure, wait_for

CHUNK = 274      # 16-byte header + 256 payload + CRC16 on the wire
PAYLOAD = 16     # payload offset inside a chunk


def at(chunk, byte=0):
    return CHUNK * chunk + byte


def drop(*runs):
    """Delete (start, length) runs; applied from the end so offsets refer to the clean image."""
    def fault(wire):
        wire = bytearray(wire)
        for start, length in sorted(runs, reverse=True):
            del wire[start:start + length]
        return bytes(wire)
    return fault


def insert(position, data):
    return lambda wire: wire[:position] + data + wire[position:]


def flip(position, mask=0x10):
    return lambda wire: wire[:position] + bytes([wire[position] ^ mask]) + wire[position + 1:]


def replace_terminal(after_chunks, status):
    """Keep the first chunks, then a CRC-valid terminal of `status` at the next chunk address."""
    def fault(wire):
        head = bytes([hb.RESP_SOF, 1, status, wire[3]]) + (hb.FRAME_BASE + 256 * after_chunks).to_bytes(4, 'little')
        head += wire[8:12] + bytes([15, 0])
        return wire[:at(after_chunks)] + head + hb.crc16(head).to_bytes(2, 'big')
    return fault


def then(*faults):
    """Apply faults in order (each on the result of the previous one)."""
    def fault(wire):
        for f in faults:
            wire = f(wire)
        return wire
    return fault


FAULTS = {
    'payload bit flip': flip(at(1, PAYLOAD + 100)),
    'dropped byte': drop((at(3, PAYLOAD + 53), 1)),
    'duplicated byte': lambda w: insert(at(5, PAYLOAD + 10), w[at(5, PAYLOAD + 10):at(5, PAYLOAD + 11)])(w),
    'interleaved garbage': insert(at(6, PAYLOAD + 40), b'\x5a\x01garbage\xa5\x5a\x00\x5a' + bytes(range(9))),
    # The two owner sessions: 357 bytes from chunk +512 byte 223; 118 and 258 bytes in chunks +1024/+1792.
    'session-2 drop run': drop((at(2, 223), 357)),
    'session-1 drop runs': drop((at(4, 53), 118), (at(7, 234), 258)),
    'header CRC flip': flip(at(4, 14), 1),
    'whole chunk lost': drop((at(8), CHUNK)),
    'lost header': drop((at(8), PAYLOAD)),
    'lost DONE': lambda w: w[:-16],
    'lost last chunk and DONE': lambda w: w[:at(9, 40)],
    'whole reply lost': lambda w: b'',
}


class LossyLink(FakeBridgeTransport):
    def __init__(self, faults=None, *, fragment=512, lose_probe_replies=0, delay_probe_replies=0,
                 cancel_status=1, held_identity_xor=0):
        super().__init__(b'', bulk=True)
        self.cancel_status, self.held_identity_xor = cancel_status, held_identity_xor
        self.faults = dict(faults or {})
        self.fragment = fragment
        self.lose_probe_replies, self.delay_probe_replies = lose_probe_replies, delay_probe_replies
        self.held = bytearray()
        self.images = []
        self.cancels = 0
        self.after_release = None

    @staticmethod
    def frame_image(n):
        # Every byte value occurs, including raw 0x5A and 0xA5 inside payloads.
        return bytes((n * 31 + i * 7) & 0xff for i in range(hb.FRAME_BYTES))

    def _execute(self, packet):
        opcode, seq = packet[2], packet[3]
        identity = int.from_bytes(packet[8:12], 'little')
        if opcode == hb.CMD['FRAME']:
            self.requests.append(packet)
            n = len(self.images)
            if n >= 200:
                raise AssertionError('unbounded readout run')
            image = self.frame_image(n)
            self.images.append(image)
            self.rx += self.held; self.held.clear()
            start = len(self.rx)
            for offset in range(0, hb.FRAME_BYTES, 256):
                chunk = image[offset:offset + 256]
                self._respond(0, seq, hb.FRAME_BASE + offset, identity, 15, len(chunk) // 4, chunk)
            self._respond(hb.FRAME_DONE, seq, hb.FRAME_BASE + hb.FRAME_BYTES, identity, 15)
            fault = self.faults.get(n)
            if fault is not None:
                self.rx[start:] = fault(bytes(self.rx[start:]))
        elif opcode == hb.CMD['FRAME_CANCEL']:
            self.requests.append(packet)
            self.cancels += 1
            if self.lose_probe_replies:
                self.lose_probe_replies -= 1
                return
            before = len(self.rx)
            if self.delay_probe_replies:
                self.delay_probe_replies -= 1
                self._respond(self.cancel_status, seq, hb.FRAME_BASE, identity ^ self.held_identity_xor)
                self.held += self.rx[before:]; del self.rx[before:]
            else:
                # Idle while owned: MALFORMED echo (BUSY when unowned).
                self._respond(self.cancel_status, seq, hb.FRAME_BASE, identity)
        else:
            before = len(self.rx)
            super()._execute(packet)
            if opcode == hb.CMD['PING'] and identity and self.token == identity:
                del self.rx[before:]
                self._respond(0, seq, 0, hb.VERSION | 0x10000 | hb.BULK_CAPABILITY | hb.FRAME_CAPABILITY)
            elif opcode == hb.CMD['PING'] and self.after_release:
                self.rx[before:] = self.after_release(bytes(self.rx[before:]))

    def read_binary(self, count, *, deadline):
        return super().read_binary(min(count, self.fragment), deadline=deadline)


def bounded(controls, limit=60):
    """A publish callback that ends a run expected to fault, so a surviving mutant fails, not hangs."""
    seen = []
    def publish(kind, value):
        seen.append(kind)
        if len(seen) > limit:
            controls.exit.set()
    return publish


def fast(test):
    """Keep the real-clock Controller/TUI consumer's existing timing helper."""
    for name, value in (('RESYNC_QUIET_S', 0.02), ('RESYNC_PROBE_S', 0.02)):
        patcher = patch.object(stream, name, value)
        patcher.start()
        test.addCleanup(patcher.stop)


def stop_reply_deadline(link):
    # One 2400-byte frame: ten payload CRCs/headers, DONE, then the Stop ACK.
    # Include five 2 ms idle polls, independent of host execution speed. At 115200
    # baud this is ~237 ms; the old 50 ms wall-clock shortcut cannot fit the wire.
    chunks = (hb.FRAME_BYTES + 255) // 256
    return (hb.FRAME_BYTES + 18 * chunks + 16 + 16) * 10 / link.baudrate + 0.010


class ClockedReadoutCase(unittest.TestCase):
    def setUp(self):
        self.clock = WireClock()
        self.enterContext(patch.object(stream, 'time', self.clock))
        self.enterContext(patch.object(bridge, 'time', self.clock))

    def session(self, link):
        session = FakeSession(link)
        session.sleep = self.clock.advance
        original_read = link.read_binary
        def read(count, *, deadline):
            data = original_read(count, deadline=deadline)
            self.clock.advance(10 * len(data) / link.baudrate)  # 8N1 RX; model writes are immediate
            return data
        link.read_binary = read
        return session


class ReadoutLossTests(ClockedReadoutCase):
    def test_clock_advances_by_wire_bytes_and_idle_only(self):
        link = LossyLink()
        link.baudrate = 2000000
        session = self.session(link)
        link.rx += bytes(range(20))
        self.assertEqual(link.read_binary(20, deadline=1.0), bytes(range(20)))
        self.assertAlmostEqual(self.clock.monotonic(), 0.0001)
        self.assertEqual(link.read_binary(20, deadline=1.0), b'')
        self.assertAlmostEqual(self.clock.monotonic(), 0.0001)
        session.sleep(0.002)
        self.assertAlmostEqual(self.clock.monotonic(), 0.0021)
        link.baudrate = 115200
        self.assertAlmostEqual(stop_reply_deadline(link), 2612 * 10 / 115200 + 0.010)

    def run_frames(self, link, published_frames, *, on_publish=None):
        session, controls = self.session(link), live.Controls()
        published = []
        def publish(kind, value):
            published.append((kind, value))
            if on_publish is not None:
                on_publish(kind, value, controls)
            if sum(k == 'grid' for k, _ in published) >= published_frames:
                controls.exit.set()
        result = bridge.run(session, controls, publish)
        return session, published, result

    def test_host_parser_pause_does_not_drop_a_healthy_replacement(self):
        # A separate clock injects host descheduling without a real sleep. The
        # negative control charges that pause to UART time and must lose frame 2.
        class HostClock:
            offset = 0.0
            def monotonic(host):
                return self.clock.monotonic() + host.offset
        for charge_host_pause in (False, True):
            with self.subTest(charge_host_pause=charge_host_pause):
                link = LossyLink({1: FAULTS['lost last chunk and DONE']}, fragment=512)
                host = HostClock()
                original_feed = hb.Splitter.feed
                injected = False
                def feed(splitter, data):
                    nonlocal injected
                    original_feed(splitter, data)
                    if not injected and len(link.images) == 3 and splitter.readout is not None:
                        # 512 bytes leave chunk 1 partial; read_at was already captured.
                        self.assertEqual(len(data), 512)
                        host.offset += 0.150
                        injected = True
                receiver_clock = host if charge_host_pause else self.clock
                with patch.object(hb.Splitter, 'feed', feed), \
                        patch.object(stream, 'time', receiver_clock), patch.object(bridge, 'time', receiver_clock):
                    session, published, result = self.run_frames(link, 3)
                indices = (0, 3, 4) if charge_host_pause else (0, 2, 3)
                self.assertEqual([v for k, v in published if k == 'grid'], [link.images[i] for i in indices])
                drops = [v for k, v in session.events if k == 'bridge-frame-dropped']
                self.assertEqual([d['dropped'] for d in drops], [1, 2] if charge_host_pause else [1])
                self.assertTrue(all(d['reason'] == 'partial block abandoned' for d in drops))
                self.assertTrue(injected)
                self.assertTrue(result['released'])

    def test_delayed_wire_reply_still_obeys_the_frame_deadline(self):
        for delay, accepted in ((0.5, True), (1.0, False)):
            with self.subTest(delay=delay):
                link = LossyLink()
                session, controls = self.session(link), live.Controls()
                original_read = link.read_binary
                delayed = False
                def read(count, *, deadline):
                    nonlocal delayed
                    data = original_read(count, deadline=deadline)
                    if not delayed and link.images:
                        self.clock.advance(delay)
                        delayed = True
                    return data
                link.read_binary = read
                published = []
                def publish(kind, value):
                    published.append((kind, value))
                    if kind == 'grid':
                        controls.exit.set()
                if accepted:
                    result = bridge.run(session, controls, publish)
                    self.assertEqual([v for k, v in published if k == 'grid'], [link.images[0]])
                    self.assertTrue(result['released'])
                else:
                    with self.assertRaisesRegex(core.ConsoleError, 'frame reply arrived after deadline'):
                        bridge.run(session, controls, publish)
                    self.assertNotIn('grid', [k for k, _ in published])
                    self.assertIn('quarantine', [k for k, _ in published])
                    self.assertFalse(session.events[-1][1]['frame_terminal_proven'])
                    self.assertFalse(session.events[-1][1]['released'])
                self.assertTrue(delayed)

    def test_each_link_fault_drops_one_frame_and_continues(self):
        for name, fault in FAULTS.items():
            for fragment in (512, 37):
                with self.subTest(fault=name, fragment=fragment):
                    link = LossyLink({1: fault}, fragment=fragment)
                    session, published, result = self.run_frames(link, 3)
                    grids = [v for k, v in published if k == 'grid']
                    self.assertEqual(grids, [link.images[0], link.images[2], link.images[3]])
                    self.assertEqual([v for k, v in published if k == 'frame-dropped'], [1])
                    drops = [v for k, v in session.events if k == 'bridge-frame-dropped']
                    self.assertEqual(len(drops), 1)
                    self.assertTrue(drops[0]['reason'])
                    self.assertIsNone(session.status.fault)
                    self.assertTrue(result['released'])
                    self.assertEqual((result['frames'], result['frames_dropped']), (3, 1))
                    self.assertEqual(session.events[-1][1]['frames_dropped'], 1)
                    self.assertNotIn('quarantine', [k for k, _ in published])
                    # Once a resync starts, payload bytes are discarded, never shown as console text.
                    # A cleanly lost header leaves raw payload indistinguishable from console text.
                    if name != 'lost header':
                        self.assertEqual([v for k, v in published if k == 'text'], [])

    def test_lost_terminal_is_proven_by_probe_and_counts_probes(self):
        for name in ('lost DONE', 'whole reply lost', 'lost last chunk and DONE'):
            with self.subTest(fault=name):
                link = LossyLink({0: FAULTS[name]})
                session, published, result = self.run_frames(link, 1)
                drop_event = next(v for k, v in session.events if k == 'bridge-frame-dropped')
                self.assertEqual(drop_event['probes'], 1)
                self.assertEqual(link.cancels, 1)
                self.assertTrue(result['released'])

    def test_lost_probe_reply_is_reprobed_and_a_late_reply_is_ignored(self):
        for mode in ('lost', 'late'):
            with self.subTest(mode=mode):
                link = LossyLink({0: FAULTS['lost DONE']},
                                 **{'lose_probe_replies' if mode == 'lost' else 'delay_probe_replies': 1})
                session, published, result = self.run_frames(link, 2)
                self.assertEqual(link.cancels, 2)
                self.assertEqual([v for k, v in published if k == 'grid'], link.images[1:3])
                self.assertTrue(result['released'])
                self.assertIsNone(session.status.fault)

    def test_probe_bound_faults_with_terminal_unproven(self):
        link = LossyLink({0: FAULTS['lost DONE']}, lose_probe_replies=99)
        session, controls = self.session(link), live.Controls()
        published = []
        guard = bounded(controls)
        def publish(kind, value):
            published.append((kind, value))
            guard(kind, value)
        with self.assertRaisesRegex(core.ConsoleError, 'resync failed'):
            bridge.run(session, controls, publish)
        self.assertEqual(link.cancels, stream.RESYNC_PROBES)
        self.assertNotIn('grid', [k for k, _ in published])
        self.assertIn('quarantine', [k for k, _ in published])
        self.assertFalse(session.events[-1][1]['frame_terminal_proven'])

    def test_consecutive_drop_bound_faults_but_interleaved_drops_do_not(self):
        link = LossyLink({n: FAULTS['payload bit flip'] for n in range(100)})
        session, controls = self.session(link), live.Controls()
        with self.assertRaisesRegex(core.ConsoleError, 'consecutive'):
            bridge.run(session, controls, bounded(controls))
        self.assertEqual(len(link.images), bridge.MAX_CONSECUTIVE_DROPS)
        self.assertTrue(session.events[-1][1]['released'])   # every terminal was proven
        link = LossyLink({n: FAULTS['session-2 drop run'] for n in range(0, 60, 2)})
        session, published, result = self.run_frames(link, 30)
        self.assertEqual(result['frames_dropped'], 30)
        self.assertIsNone(session.status.fault)

    def test_resync_discard_is_bounded(self):
        garbage = bytes(b for b in range(256) if b != hb.RESP_SOF) * 2
        link = LossyLink({0: insert(at(2, PAYLOAD + 5), garbage)})
        session, controls = self.session(link), live.Controls()
        with patch.object(hb, 'HUNT_LIMIT', 200):
            with self.assertRaisesRegex(core.ConsoleError, 'resync failed'):
                bridge.run(session, controls, bounded(controls))

    def test_keys_are_delivered_exactly_once_in_order_while_frames_drop(self):
        text = b'uname -a; echo ok\r'
        expected, rest = hb.keys_to_scancodes(text)
        self.assertEqual(rest, b'')
        device = Device()
        link = LossyLink({n: fault for n, fault in enumerate(list(FAULTS.values()) * 3) if n % 3})
        typed, at_drop = [], []
        def on_publish(kind, value, controls):
            if kind == 'grid' and not typed:
                # UART time is modeled, but this worker really is asynchronous.
                wait_for(lambda: controls.active)
            if kind == 'frame-dropped' and typed:
                # The TUI gates keyboard mode on a running mirror with active JTAG input.
                at_drop.append((session.status.mode, controls.active, controls.exit.is_set()))
            if kind in ('grid', 'frame-dropped') and controls.active and len(typed) < len(text):
                typed.append(text[len(typed):len(typed) + 1])
                controls.put(typed[-1])
            if len(typed) == len(text):
                wait_for(lambda: len(device.injected) >= len(expected))
                controls.exit.set()
        session, controls = self.session(link), live.Controls()
        configure(controls)
        published = []
        def publish(kind, value):
            published.append((kind, value))
            on_publish(kind, value, controls)
        with patch.object(jtag, 'open_transport', return_value=device):
            result = bridge.run(session, controls, publish)
        self.assertEqual(bytes(device.injected), expected)
        self.assertGreater(result['frames_dropped'], 5)
        self.assertGreater(len(at_drop), 5)
        self.assertEqual(set(at_drop), {('bridge', True, False)}, 'a drop never ends the mirror or input')
        self.assertTrue(result['released'])
        self.assertIsNone(session.status.fault)
        grids = [v for k, v in published if k == 'grid']
        self.assertTrue(set(grids) <= set(link.images))


class FailClosedTests(ClockedReadoutCase):

    def test_corrupt_exit_cancel_reply_still_faults(self):
        link = LossyLink()
        original = link._execute
        def execute(packet):
            original(packet)
            if packet[2] == hb.CMD['FRAME_CANCEL']:
                link.rx[-1] ^= 1
        link._execute = execute
        session, controls = self.session(link), live.Controls()
        original_receive = stream.receive
        def receive(exchange, controls_, identity, **kwargs):
            link.faults[len(link.images)] = FAULTS['lost DONE']
            controls_.exit.set()
            return original_receive(exchange, controls_, identity, deadline_s=stop_reply_deadline(link))
        with patch.object(stream, 'receive', side_effect=receive):
            with self.assertRaisesRegex(core.ConsoleError, 'frame auxiliary response missing'):
                bridge.run(session, controls, bounded(controls))
        self.assertGreaterEqual(self.clock.monotonic(), stop_reply_deadline(link))
        self.assertEqual(link.cancels, 1)
        self.assertFalse(session.events[-1][1]['frame_terminal_proven'])
        self.assertFalse(session.events[-1][1]['released'])

    def test_corrupt_release_reply_is_never_accepted(self):
        link = LossyLink()
        link.after_release = lambda reply: reply[:-1] + bytes([reply[-1] ^ 1])
        session, controls = self.session(link), live.Controls()
        published = []
        def publish(kind, value):
            published.append((kind, value))
            if kind == 'grid':
                controls.exit.set()
        with self.assertRaisesRegex(core.ConsoleError, 'release unproven'):
            bridge.run(session, controls, publish)
        self.assertIn('quarantine', [k for k, _ in published])

    def test_non_readout_crc_errors_raise_after_and_outside_readout(self):
        link = LossyLink({0: FAULTS['payload bit flip']})
        session, controls = self.session(link), live.Controls()
        controls.active, link.token = True, 1
        exchange = bridge.Exchange(session, hb.Splitter(strict=True), lambda *args: None)
        grid, timing = stream.receive(exchange, controls, 7)
        self.assertIsNone(grid)
        self.assertEqual(timing['dropped'], 'payload CRC mismatch')
        self.assertIsNone(exchange.splitter.readout)
        for corrupt in ('payload', 'header'):
            with self.subTest(corrupt=corrupt):
                original = link._execute
                def execute(packet, corrupt=corrupt):
                    original(packet)
                    link.rx[-1 if corrupt == 'payload' else 14] ^= 1
                link._execute = execute
                with self.assertRaises(ValueError):
                    exchange.transact(hb.read_burst(exchange.next_seq(), bridge.WINDOW_BASE, 64,
                                                    version=hb.BULK_VERSION), retries=0)
                link._execute = original
                link.rx.clear()

    def test_splitter_tolerates_only_named_readout_chunks(self):
        payload = bytes(range(8))
        def wire(seq, data):
            head = bytes([hb.RESP_SOF, 1, 0, seq]) + hb.FRAME_BASE.to_bytes(4, 'little') + \
                data.to_bytes(4, 'little') + bytes([15, 2])
            return head + hb.crc16(head).to_bytes(2, 'big') + payload + (hb.crc16(payload) ^ 1).to_bytes(2, 'big')
        splitter = hb.Splitter(strict=True)
        splitter.readout = lambda header: header.seq == 3 and header.data == 9
        splitter.feed(wire(3, 9))
        self.assertIsInstance(splitter.responses[0], hb.Resync)
        self.assertTrue(splitter.hunting)
        for seq, data in ((4, 9), (3, 8)):
            with self.subTest(seq=seq, data=data):
                splitter = hb.Splitter(strict=True)
                splitter.readout = lambda header: header.seq == 3 and header.data == 9
                with self.assertRaisesRegex(ValueError, 'payload CRC mismatch'):
                    splitter.feed(wire(seq, data))
        splitter = hb.Splitter(strict=True)
        with self.assertRaisesRegex(ValueError, 'payload CRC mismatch'):
            splitter.feed(wire(3, 9))
        # A CRC-valid header of the wrong version is a protocol violation, not framing loss.
        head = bytes([hb.RESP_SOF, 2, 0, 3]) + bytes(10)
        splitter = hb.Splitter(strict=True)
        splitter.readout = lambda header: True
        with self.assertRaisesRegex(ValueError, 'version'):
            splitter.feed(head + hb.crc16(head).to_bytes(2, 'big'))



class StrictAfterLossTests(ClockedReadoutCase):
    """Review V08/V10/V12/V13/V15/V16: CRC-valid violations and Stop replies stay fail-closed after a loss."""
    def fails(self, link, pattern, *, exit_first=False, deadline_s=1.0, drops=0):
        session, controls = self.session(link), live.Controls()
        original_receive = stream.receive
        def receive(exchange, controls_, identity, **kwargs):
            if exit_first:
                controls_.exit.set()
            return original_receive(exchange, controls_, identity, deadline_s=deadline_s)
        published = []
        guard = bounded(controls)
        def publish(kind, value):
            published.append((kind, value))
            guard(kind, value)
        with patch.object(stream, 'receive', side_effect=receive):
            with self.assertRaisesRegex(core.ConsoleError, pattern):
                bridge.run(session, controls, publish)
        self.assertNotIn('grid', [k for k, _ in published])
        self.assertEqual([k for k, _ in published].count('frame-dropped'), drops)
        return session

    def test_missing_stop_cancel_reply_faults_as_missing_even_after_the_terminal(self):
        # The frame and its DONE arrive; only the Stop cancel reply is lost.
        link = LossyLink(lose_probe_replies=99)
        session = self.fails(link, 'frame auxiliary response missing', exit_first=True,
                             deadline_s=stop_reply_deadline(link))
        self.assertGreaterEqual(self.clock.monotonic(), stop_reply_deadline(link))
        self.assertEqual(link.cancels, 1)
        self.assertFalse(session.events[-1][1]['frame_terminal_proven'])
        self.assertFalse(session.events[-1][1]['released'])

    def test_busy_or_memory_terminal_after_loss_faults_not_drops(self):
        for status, name in ((9, 'BUSY'), (0x0b, 'MEMORY_ERROR')):
            with self.subTest(status=name):
                link = LossyLink({0: then(replace_terminal(6, status), FAULTS['payload bit flip'])})
                self.fails(link, f'frame terminated: {name}')

    def test_busy_probe_reply_is_unproven_at_once(self):
        link = LossyLink({0: FAULTS['lost DONE']}, cancel_status=9)
        self.fails(link, 'frame cancellation unproven')
        self.assertEqual(link.cancels, 1)

    def test_duplicate_or_backward_crc_valid_chunk_faults_with_or_without_loss(self):
        duplicate = lambda w: w[:at(4)] + w[at(3):at(4)] + w[at(4):]
        backward = lambda w: w[:at(5)] + w[at(1):at(2)] + w[at(5):]
        for name, fault in (('duplicate', duplicate), ('backward', backward),
                            ('duplicate after loss', then(duplicate, FAULTS['payload bit flip']))):
            with self.subTest(case=name):
                self.fails(LossyLink({0: fault}), 'identity/address/order mismatch')

    def test_unsolicited_cancelled_terminal_faults(self):
        self.fails(LossyLink({0: replace_terminal(4, hb.FRAME_CANCELLED)}), 'frame terminated: FRAME_CANCELLED')

    def test_late_probe_reply_with_another_identity_is_not_ignored(self):
        link = LossyLink({0: FAULTS['lost DONE']}, delay_probe_replies=1, held_identity_xor=0x40)
        self.fails(link, 'unexpected frame response sequence', drops=1)   # frame 0 drops; frame 1 faults


if __name__ == '__main__':
    unittest.main()
