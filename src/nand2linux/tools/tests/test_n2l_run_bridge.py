"""Real Session/Controller foreground bridge boundaries, entirely offline."""
import io
import tempfile
import threading
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_bridge_session as bridge
from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools.n2l_console_tui import Controller
from src.nand2linux.tools.n2l_live_session import Controls
from src.nand2linux.tools.tests.test_n2l_bridge_session import FakeBridgeTransport, image_text
from src.nand2linux.tools.tests.test_n2l_console import Clock


class RunBridgeTests(unittest.TestCase):
    def session(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        transport = FakeBridgeTransport(image_text('frame one'))
        transport.writes = []
        transport.write = lambda data: transport.writes.append(bytes(data)) or len(data)
        clock = Clock()
        session = core.Session(transport, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                               clock=clock, sleep=clock.sleep, guest_directory=directory.name)
        session.status.mode = 'linux'
        return session, transport

    def delivered(self):
        session, transport = self.session()
        self.assertTrue(session.bridge_probe().ok)
        payload = b'/tmp/n2l-inbox/snake 20\n'
        self.assertEqual(session.input(payload, approved_run=core.ApprovedRunInput(payload, '/tmp/n2l-inbox/snake', 'a' * 64)), len(payload))
        self.assertEqual(session.status.mode, 'unknown')
        return session, transport, payload

    def test_exact_delivery_two_changing_frames_key_and_release_preserve_unknown(self):
        session, transport, payload = self.delivered()
        controls = Controls()
        frames = []
        def publish(kind, value):
            if kind == 'grid':
                frames.append(value)
                if len(frames) == 1:
                    transport.image = image_text('frame two')
                    with self.assertRaises(ValueError): controls.put(b'q')
                else:
                    controls.exit.set()
        result = session.bridge(controls=controls, publish=publish)
        self.assertEqual(len(frames), 2)
        self.assertNotEqual(*frames)
        self.assertEqual(transport.injected, b'')
        self.assertNotIn(0x20, [p[2] for p in transport.requests])
        self.assertEqual(b''.join(transport.writes), payload, 'one command, no sync/replay')
        self.assertTrue(result['released'])
        self.assertEqual((session.status.mode, session.status.health), ('unknown', 'ok'))
        self.assertTrue(session.can_bridge(), 'explicit repeat observation stays possible without unrelated work')
        with self.assertRaises(core.WrongMode):
            session.exec('pwd')

    def test_unknown_and_wrong_baud_refuse_before_entry_without_fault_or_quarantine(self):
        for mode, baud in (('unknown', 115200), ('linux', 9600), ('monitor', 115200)):
            session, transport = self.session()
            session.status.mode, transport.baudrate = mode, baud
            with self.assertRaises(core.WrongMode):
                session.bridge(controls=Controls(), publish=lambda *args: None)
            self.assertEqual(session.tx.getvalue(), b'')
            self.assertEqual(transport.requests, [])
            self.assertEqual(session.status.health, 'ok')
            self.assertIsNone(session.status.fault)
            self.assertFalse(session.guest_guard.exists())
            self.assertNotIn(b'bridge-entry', session.ev.getvalue())

    def test_admission_rechecks_mode_under_lock(self):
        session, transport = self.session()
        self.assertTrue(session.can_bridge())
        session.status.mode = 'unknown'
        with self.assertRaises(core.WrongMode):
            session.bridge(controls=Controls(), publish=lambda *args: None)
        entered, release = threading.Event(), threading.Event()
        def owner():
            with session._lock:
                entered.set()
                release.wait(2)
        worker = threading.Thread(target=owner)
        worker.start()
        self.assertTrue(entered.wait(1))
        try:
            with self.assertRaises(core.Busy):
                session.bridge(controls=Controls(), publish=lambda *args: None)
        finally:
            release.set(); worker.join(2)
        self.assertFalse(transport.requests)
        self.assertEqual(session.status.health, 'ok')

    def test_raw_input_missing_or_invalid_probe_never_grants_foreground_entry(self):
        for kind in ('raw', 'no-probe', 'refused-probe', 'foreign-version', 'foreign-address'):
            with self.subTest(kind=kind):
                session, transport = self.session()
                if kind in ('refused-probe', 'foreign-version', 'foreign-address'):
                    transport._execute = lambda p: transport._respond(9 if kind == 'refused-probe' else 0,
                                                                                    p[3], 42 if kind == 'foreign-address' else 0,
                                                                                    hb.VERSION if kind == 'foreign-address' else 99)
                if kind != 'no-probe':
                    session.bridge_probe()
                session.input(b'x\n', approved_run=None if kind == 'raw' else core.ApprovedRunInput(b'x\n', '/tmp/n2l-inbox/x', 'a' * 64))
                before = session.tx.getvalue()
                with self.assertRaises(core.WrongMode):
                    session.bridge(controls=Controls(), publish=lambda *args: None)
                self.assertEqual(session.tx.getvalue(), before)
                self.assertEqual(session.status.health, 'ok')

    def test_stale_owner_session_provenance_and_unrelated_operation_invalidate(self):
        for change in ('transport', 'native-owner', 'nonce', 'protocol-identity', 'session', 'operation'):
            with self.subTest(change=change):
                session, transport, _ = self.delivered()
                if change == 'transport': session.t = FakeBridgeTransport(image_text('new'))
                elif change == 'native-owner': transport.native_identity = {'pid': 123}
                elif change == 'nonce': session.nonce = '12345678'
                elif change == 'protocol-identity': session.status.identity = {'kind': 'protocol', 'protocol': 'new-image'}
                elif change == 'session':
                    other, _ = self.session()
                    other.status.mode = 'unknown'
                    # Even accidental receipt/presence copying cannot transplant identity.
                    other._foreground_run, other._bridge_presence = session._foreground_run, session._bridge_presence
                    session = other
                else: session._operation(lambda: None)
                self.assertFalse(session.can_bridge())
                self.assertFalse(session.can_bridge(), 'a stale receipt never revives')

    def test_mismatched_approved_payload_refuses_without_delivery(self):
        session, transport = self.session()
        with self.assertRaisesRegex(ValueError, 'exact input payload'):
            session.input(b'other\n', approved_run=core.ApprovedRunInput(b'run\n', '/tmp/n2l-inbox/run', 'a' * 64))
        self.assertFalse(transport.writes)
        self.assertIsNone(session._foreground_run)
        self.assertEqual(session.status.health, 'ok')

    def test_short_input_never_creates_delivery_receipt(self):
        session, transport = self.session()
        session.bridge_probe()
        transport.write = lambda _: 0
        with self.assertRaisesRegex(core.ConsoleError, 'short serial write'):
            session.input(b'run\n', approved_run=core.ApprovedRunInput(b'run\n', '/tmp/n2l-inbox/run', 'a' * 64))
        self.assertIsNone(session._foreground_run)
        self.assertEqual(session.status.health, 'faulted')

    def controller(self, session):
        controller = Controller()
        controller.session = session
        controller.rx = session.rx
        controller.model.status = core.Status(**session.status.as_dict())
        return controller

    def finish(self, controller):
        controller.thread.join(2)
        self.assertFalse(controller.thread.is_alive(), 'bounded fake bridge operation')
        controller.poll()

    def test_controller_prewire_refusal_does_not_block_but_ambiguous_write_does(self):
        session, transport = self.session()
        controller = self.controller(session)
        session.status.mode = 'unknown'
        controller.command('/bridge')
        self.finish(controller)
        self.assertTrue(controller.results['bridge']['error'])
        self.assertFalse(controller.live_blocked)
        self.assertEqual(session.status.health, 'ok')
        self.assertFalse(transport.requests)
        session.status.mode = 'linux'
        def ambiguous(packet, *, deadline):
            transport.requests.append(packet)
            raise OSError('write submitted; acknowledgement lost')
        transport.write_bridge = ambiguous
        controller.command('/bridge')
        self.finish(controller)
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(session.status.health, 'faulted')
        self.assertTrue(controller.live_blocked)

    def test_claim_or_release_reply_uncertainty_keeps_guards(self):
        for failure in ('claim', 'release'):
            with self.subTest(failure=failure):
                session, transport, _ = self.delivered()
                controller = self.controller(session)
                original = transport._execute
                def execute(packet):
                    original(packet)
                    if packet[2] == hb.CMD['PING'] and ((int.from_bytes(packet[8:12], 'little') != 0) == (failure == 'claim')):
                        transport.rx.clear()
                transport._execute = execute
                controller.live_controls = Controls()
                controller.live_controls.exit.set()
                with patch.object(bridge, 'RESPONSE_DEADLINE_S', .01):
                    controller.submit('bridge')
                    self.finish(controller)
                self.assertEqual(session.status.health, 'faulted')
                self.assertTrue(controller.live_blocked)
                self.assertFalse(session.can_bridge())
