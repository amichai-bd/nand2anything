"""DMA console adapter checks with an owned in-memory transport only."""

import io
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from src.nand2linux.tools import n2l_console as c
from src.nand2linux.tools import n2l_console_dma as dma
from src.nand2linux.tools import n2l_dma_codec as wire
from src.nand2linux.tools.n2l_console_dma import DmaPort
from src.nand2linux.tools.tests import test_n2l_console as console_test
from src.nand2linux.tools.tests import test_n2l_dma_transfer as wire_test


class DmaPortTests(unittest.TestCase):
    @staticmethod
    def fixture_profile(images):
        return ({'id': 'fixture', 'hardware': {'sof_sha256': 'a' * 64},
                 'payloads': {role: {'bytes': len(data),
                                     'sha256': hashlib.sha256(data).hexdigest()}
                              for role, data in images.items()}}, 'b' * 64)

    def session(self, *, short=False):
        events = []
        class Native:
            wire_fault = False
            def write_dma(self, data, *, deadline):
                assert deadline == 2
                return len(data) - int(short)
            def read_binary(self, count, *, deadline):
                assert deadline == 2
                return b'ack'[:count]
            def set_baud(self, baud, *, deadline):
                assert (baud, deadline) == (2_000_000, 2)
            def drain_dma(self, *, deadline):
                assert deadline == 2
        session = SimpleNamespace(t=Native(), tx=io.BytesIO(), rx=io.BytesIO(),
                                  _pending=b'', status=SimpleNamespace(baud=2_000_000))
        session.clock = lambda: 1.0
        session._check_stop = lambda: None
        session._guest_write_guard = lambda: None
        session.event = lambda name, **fields: events.append((name, fields))
        session.fault = lambda message: (_ for _ in ()).throw(RuntimeError(message))
        session._retain = lambda data: session.rx.write(data)
        session.sleep = lambda seconds: None
        session._boot_observe = lambda: events.append(('boot-observe', {})) or False
        return session, events

    def test_selected_production_profile_and_tamper_refusal(self):
        profile, digest = dma.production_profile()
        self.assertEqual((profile['id'], profile['uart']),
                         (dma.PROFILE_ID, {'control_baud': 2_000_000, 'image_baud': 2_000_000,
                                           'console_baud': 2_000_000}))
        self.assertEqual(digest, hashlib.sha256(dma.PROFILE_PATH.read_bytes()).hexdigest())
        with tempfile.TemporaryDirectory() as directory:
            payloads = {'firmware': b'F', 'kernel': b'K', 'dtb': b'D'}
            args = []
            for role, data in payloads.items():
                path = Path(directory) / role
                path.write_bytes(data)
                args += [str(path), hashlib.sha256(data).hexdigest()]
            fixture = self.fixture_profile(payloads)
            with patch.object(dma, 'production_profile', return_value=fixture):
                prepared, plan = dma.read_plan(args + ['LOADER_READY'])
            self.assertEqual(plan['production_profile']['sha256'], 'b' * 64)
            with patch.object(dma, 'production_profile', return_value=(fixture[0], 'c' * 64)):
                with self.assertRaisesRegex(ValueError, 'profile changed'):
                    dma.execute(self.session()[0], prepared, plan,
                                confirmation=plan['confirmation'], loader_ready=True)
            changed = dict(fixture[0], payloads=dict(fixture[0]['payloads']))
            changed['payloads']['dtb'] = dict(changed['payloads']['dtb'], sha256='0' * 64)
            with patch.object(dma, 'production_profile', return_value=(changed, 'c' * 64)):
                with self.assertRaisesRegex(ValueError, 'dtb differs'):
                    dma.read_plan(args + ['LOADER_READY'])

    def test_profile_binds_the_accepted_2m_only_fit(self):
        profile, _ = dma.production_profile()
        origin = json.loads((dma.PROFILE_PATH.parent / 'cached/quartus_full_warnings_jtag.json').read_text())['origin']
        self.assertEqual((profile['hardware']['fitted_source_head'], profile['hardware']['snapshot_manifest_sha256'],
                          profile['hardware']['sof_sha256']),
                         (origin['head'], origin['snapshot_manifest_sha256'], origin['sof_sha256']))
        self.assertEqual(profile['uart']['control_baud'], 2_000_000)

    def test_2m_only_profile_plan_and_sof_binding_refusals(self):
        raw = dma.PROFILE_PATH.read_text()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'console_dma.json'
            for old, new in (('"control_baud": 2000000', '"control_baud": 500000'),
                             ('"id": "' + dma.PROFILE_ID, '"id": "n2l-dma-2m-20260927')):
                with self.subTest(changed=new):
                    self.assertEqual(raw.count(old), 1)
                    path.write_text(raw.replace(old, new))
                    with patch.object(dma, 'PROFILE_PATH', path), \
                            self.assertRaisesRegex(ValueError, 'invalid production DMA profile'):
                        dma.production_profile()
            payloads = {'firmware': b'F', 'kernel': b'K', 'dtb': b'D'}
            args = []
            for role, data in payloads.items():
                (Path(directory) / role).write_bytes(data)
                args += [str(Path(directory) / role), hashlib.sha256(data).hexdigest()]
            fixture = self.fixture_profile(payloads)
            with patch.object(dma, 'production_profile', return_value=fixture):
                prepared, plan = dma.read_plan(args + ['LOADER_READY'])
            self.assertEqual((plan['control_baud'], plan['image_baud']), (2_000_000, 2_000_000))
            self.assertIn('pipeline.program', plan['recovery'])
            self.assertIn('no KEY0 or power cycle', plan['recovery'])
            # A plan confirmed against one SOF cannot run once the profile names another.
            other_sof = (dict(fixture[0], hardware={'sof_sha256': 'e' * 64}), fixture[1])
            with patch.object(dma, 'production_profile', return_value=other_sof), \
                    self.assertRaisesRegex(ValueError, 'profile changed'):
                dma.execute(self.session()[0], prepared, plan,
                            confirmation=plan['confirmation'], loader_ready=True)
            # A self-consistent plan carrying an unsupported 500 kbaud control rate is refused.
            legacy = dict(plan, control_baud=500_000)
            legacy.pop('confirmation')
            legacy['confirmation'] = hashlib.sha256(json.dumps(
                legacy, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            with patch.object(dma, 'production_profile', return_value=fixture), \
                    self.assertRaisesRegex(ValueError, 'unsupported wire contract'):
                dma.execute(self.session()[0], prepared, legacy,
                            confirmation=legacy['confirmation'], loader_ready=True)

    def test_full_native_piece_and_drain(self):
        session, events = self.session()
        port = DmaPort(session)
        payload = bytes(range(256)) * 16
        self.assertEqual(port.max_write_bytes, 8192)
        self.assertEqual(port.write(payload, deadline=2), 4096)
        self.assertEqual(session.tx.getvalue(), payload)
        self.assertEqual(port.read(3, deadline=2), b'ack')
        port.set_baud(2_000_000, deadline=2)
        port.drain_tx(deadline=2)
        self.assertEqual(session.status.baud, 2_000_000)
        self.assertEqual([name for name, _ in events],
                         ['dma-write', 'loader-baud', 'dma-drain'])

    def test_short_piece_is_terminal(self):
        session, _ = self.session(short=True)
        with self.assertRaisesRegex(RuntimeError, 'short/late DMA native write'):
            DmaPort(session).write(b'abcd', deadline=2)
        self.assertEqual(session.tx.getvalue(), b'abc')

    def test_plan_and_same_owner_session_route(self):
        from src.nand2linux.tools import n2l_console_tui as ui
        with tempfile.TemporaryDirectory() as directory:
            args = []
            for role, payload in [('fw', b'\x13\x00\x00\x00'),
                                  ('kernel', b'K'), ('dtb', b'D')]:
                path = Path(directory) / role
                path.write_bytes(payload)
                args += [str(path), hashlib.sha256(payload).hexdigest()]
            fixture = self.fixture_profile({'firmware': b'\x13\x00\x00\x00',
                                            'kernel': b'K', 'dtb': b'D'})
            with patch.object(dma, 'production_profile', return_value=fixture):
                prepared, plan = dma.read_plan(args + ['LOADER_READY'])
            self.assertEqual([len(prepared.images[role]) for role in
                              ('firmware', 'kernel', 'dtb')], [4, 1, 1])
            controller = ui.Controller(port='COM7', output=directory + '/out')
            with patch.object(dma, 'production_profile', return_value=fixture):
                controller.command('/dma-load ' + ' '.join(args + ['LOADER_READY']))
            self.assertEqual(controller.pending_program[1]['confirmation'], plan['confirmation'])
            with patch.object(controller, 'submit') as submit:
                controller.command('/confirm ' + plan['confirmation'])
                submit.assert_called_once()
                self.assertEqual(submit.call_args.args[0], 'dma-load')

            session, _ = self.session()
            session.status.mode = 'unknown'
            session._operation = lambda body, **kwargs: body()
            with patch.object(dma, 'production_profile', return_value=fixture), \
                 patch.object(dma.n2l_dma_transfer, 'Transfer') as transfer:
                transfer.return_value.load.return_value = {'commit_transmitted': True}
                result = dma.execute(session, prepared, plan,
                                     confirmation=plan['confirmation'], loader_ready=True)
            self.assertEqual(result['mode'], 'boot-pending')
            self.assertEqual(session.status.identity['protocol'], 'N2DMA-v1')
            transfer.assert_called_once()

            damaged = dict(plan, whole_seconds=1)
            with self.assertRaisesRegex(ValueError, 'plan changed'):
                dma.execute(session, prepared, damaged,
                            confirmation=plan['confirmation'], loader_ready=True)
            other = dma.Prepared(dict(prepared.images, kernel=b'X'),
                                 dict(prepared.source_sha256,
                                      kernel=hashlib.sha256(b'X').hexdigest()))
            with self.assertRaisesRegex(ValueError, 'does not bind'):
                dma.execute(session, other, plan,
                            confirmation=plan['confirmation'], loader_ready=True)

    def test_actual_transfer_through_same_owner_session_adapter(self):
        with tempfile.TemporaryDirectory() as directory:
            args = []
            for role, payload in wire_test.IMAGES.items():
                path = Path(directory) / role
                path.write_bytes(payload)
                args += [str(path), hashlib.sha256(payload).hexdigest()]
            prepared, plan = dma.read_plan(args + ['LOADER_READY'], production=False)
            scripted = wire_test.script([
                wire_test.ack(0), wire_test.ack(1), wire_test.ack(2)])
            expected_tx = b''.join(request for request, _ in scripted)
            device = wire_test.ScriptPort(scripted)
            session, _ = self.session()
            session.clock = device.clock
            session.sleep = lambda seconds: setattr(device, 'now', device.now + seconds)
            session.status.mode = 'unknown'
            session._operation = lambda body, **kwargs: body()
            session.t.write_dma = device.write
            session.t.read_binary = device.read
            session.t.set_baud = device.set_baud
            session.t.drain_dma = device.drain_tx
            result = dma.execute(session, prepared, plan,
                                 confirmation=plan['confirmation'], loader_ready=True)
            self.assertEqual(result['payload_bytes'], 17)
            self.assertTrue(result['commit_transmitted'])
            self.assertEqual(device.bauds, [2_000_000])
            self.assertTrue(device.drained)
            self.assertFalse(device.script)
            self.assertEqual(session.tx.getvalue(), expected_tx)
            gaps = wire_test.handoff_gaps(device.timeline)
            self.assertEqual(set(gaps), {'B', 'M'})
            self.assertTrue(all(gap >= wire_test.HOST_HANDOFF_MIN_SECONDS
                                for gap in gaps.values()), gaps)

    def test_stray_byte_after_handoff_is_logged_and_stops_before_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            args = []
            for role, payload in wire_test.IMAGES.items():
                path = Path(directory) / role
                path.write_bytes(payload)
                args += [str(path), hashlib.sha256(payload).hexdigest()]
            prepared, plan = dma.read_plan(args + ['LOADER_READY'], production=False)
            device = wire_test.ScriptPort([(b'I', b'N2DMA\x01\x02\n'), (b'B', b'b\xff')])
            session, _ = self.session()
            session.clock = device.clock
            session.sleep = lambda seconds: setattr(device, 'now', device.now + seconds)
            session.status.mode = 'unknown'
            session._operation = lambda body, **kwargs: body()
            session.t.write_dma = device.write
            session.t.read_binary = device.read
            session.t.set_baud = device.set_baud
            with self.assertRaisesRegex(dma.n2l_dma_transfer.TransferError,
                                        'unexpected loader byte\\(s\\) before M'):
                dma.execute(session, prepared, plan,
                            confirmation=plan['confirmation'], loader_ready=True)
            self.assertEqual(session.tx.getvalue(), b'IB')
            self.assertEqual(session.rx.getvalue(), b'N2DMA\x01\x02\nb\xff')
            self.assertEqual(session.status.mode, 'unknown')
            self.assertIn('pipeline.program', session.status.identity['note'])

    def test_failed_identity_reports_sof_reprogram_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            args = []
            for role, payload in wire_test.IMAGES.items():
                path = Path(directory) / role
                path.write_bytes(payload)
                args += [str(path), hashlib.sha256(payload).hexdigest()]
            prepared, plan = dma.read_plan(args + ['LOADER_READY'], production=False)
            device = wire_test.ScriptPort([(b'I', b'N2DMA\x01\x01\n')])
            session, _ = self.session()
            session.clock = device.clock
            session.sleep = lambda seconds: setattr(device, 'now', device.now + seconds)
            session.status.mode = 'unknown'
            session._operation = lambda body, **kwargs: body()
            session.t.write_dma = device.write
            session.t.read_binary = device.read
            session.t.set_baud = device.set_baud
            with self.assertRaisesRegex(dma.n2l_dma_transfer.TransferError, 'identity mismatch'):
                dma.execute(session, prepared, plan,
                            confirmation=plan['confirmation'], loader_ready=True)
            self.assertEqual(device.bauds, [2_000_000])
            self.assertEqual(session.status.mode, 'unknown')
            self.assertIn('pipeline.program', session.status.identity['note'])

    def test_probe_plan_tui_route_and_expected_rejection(self):
        from src.nand2linux.tools import n2l_console_tui as ui
        with tempfile.TemporaryDirectory() as directory:
            args = []
            for role, payload in [('fw', b'F'), ('kernel', b'K'), ('dtb', b'D')]:
                path = Path(directory) / role
                path.write_bytes(payload)
                args += [str(path), hashlib.sha256(payload).hexdigest()]
            tokens = ['WRONG_DIGEST', *args, 'LOADER_READY']
            prepared, plan = dma.read_probe_plan(tokens)
            self.assertEqual((plan['op'], plan['probe']),
                             ('dma-probe', 'wrong_digest'))
            self.assertNotEqual(plan['confirmation'],
                                dma.read_plan(tokens[1:], production=False)[1]['confirmation'])
            with self.assertRaisesRegex(ValueError, 'cannot request readback'):
                dma.read_probe_plan(tokens + ['READBACK'])
            controller = ui.Controller(port='COM7', output=directory + '/out')
            controller.command('/dma-probe ' + ' '.join(tokens))
            with patch.object(controller, 'submit') as submit:
                controller.command('/confirm ' + plan['confirmation'])
                self.assertEqual(submit.call_args.args[0], 'dma-probe')

            session, events = self.session()
            session.status.mode = 'unknown'
            session._operation = lambda body, **kwargs: body()
            with patch.object(dma.n2l_dma_transfer, 'Transfer') as transfer:
                transfer.return_value.load.return_value = {
                    'expected_rejection': True, 'commit_transmitted': False}
                result = dma.execute(session, prepared, plan,
                                     confirmation=plan['confirmation'], loader_ready=True)
                self.assertEqual(transfer.return_value.load.call_args.kwargs['probe'],
                                 'wrong_digest')
            self.assertEqual(result['mode'], 'reset-required')
            self.assertFalse(result['entry_sent'])
            self.assertEqual(session.status.mode, 'unknown')
            self.assertEqual(events[-1][0], 'dma-probe-rejected')

    def test_wrong_digest_probe_uses_owned_native_adapter_without_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            args = []
            for role, payload in wire_test.IMAGES.items():
                path = Path(directory) / role
                path.write_bytes(payload)
                args += [str(path), hashlib.sha256(payload).hexdigest()]
            prepared, plan = dma.read_probe_plan(
                ['WRONG_DIGEST', *args, 'LOADER_READY'])
            script = wire_test.script([
                wire_test.ack(0), wire_test.ack(1), wire_test.ack(2)])
            wrong = bytearray(wire.encode_manifest(prepared.images))
            wrong[10] ^= 1
            wrong[-4:] = zlib.crc32(wrong[:-4]).to_bytes(4, 'little')
            script[2] = (bytes(wrong), script[2][1])
            script[6] = (wire.encode_verify_query(wire_test.GENERATION),
                         wire_test.verified(0))
            script[7] = (wire.encode_boot_request(wire_test.GENERATION), b'')
            script.pop()
            device = wire_test.ScriptPort(script)
            session, events = self.session()
            session.clock = device.clock
            session.sleep = lambda seconds: setattr(device, 'now', device.now + seconds)
            session.status.mode = 'unknown'
            session._operation = lambda body, **kwargs: body()
            session.t.write_dma = device.write
            session.t.read_binary = device.read
            session.t.set_baud = device.set_baud
            session.t.drain_dma = device.drain_tx
            result = dma.execute(session, prepared, plan,
                                 confirmation=plan['confirmation'], loader_ready=True)
            self.assertFalse(device.script)
            self.assertFalse(device.drained)
            self.assertFalse(result['commit_transmitted'])
            self.assertEqual((result['mode'], session.status.mode),
                             ('reset-required', 'unknown'))
            self.assertEqual(events[-1][0], 'dma-probe-rejected')


class DelayedDmaNative(wire_test.ScriptPort):
    """Controlled scheduler returns below the real DmaPort/Session boundary.

    The peer still checks every transmitted byte. Only an empty native read
    or the session sleeper is delayed, once in each selected handoff guard.
    """
    def __init__(self, *, phase, delay=0.0, before=None, at_deadline=None,
                 stray=False):
        super().__init__(wire_test.script([
            wire_test.ack(0), wire_test.ack(1), wire_test.ack(2)]))
        self.phase, self.delay, self.before = phase, delay, before
        self.at_deadline, self.stray = at_deadline, stray
        self.stalled = set()
        self.guard_deadlines = {}
        self.native_calls = 0

    def guard(self):
        if not self.received and self.script:
            opcode = self.script[0][0][:1]
            if opcode in (b'B', b'M'):
                return opcode
        return None

    def stall(self, phase, guard, deadline):
        if (phase != self.phase or guard is None or guard in self.stalled or
                self.before is not None and guard != self.before):
            return
        self.stalled.add(guard)
        self.now = (deadline + self.at_deadline if self.at_deadline is not None
                    else self.now + self.delay)

    def read_binary(self, count, *, deadline):
        self.native_calls += 1
        guard = self.guard()
        if guard:
            self.guard_deadlines.setdefault(guard, []).append(deadline)
        self.stall('read', guard, deadline)
        if guard in self.stalled and self.stray:
            self.received.extend(b'\xff')
        return super().read(count, deadline=deadline)

    def session_sleep(self, seconds):
        guard = self.guard()
        self.now += seconds
        if guard:
            self.stall('sleep', guard, self.guard_deadlines[guard][-1])

    def write_dma(self, data, *, deadline):
        self.native_calls += 1
        return super().write(data, deadline=deadline)

    def drain_dma(self, *, deadline):
        self.native_calls += 1
        return super().drain_tx(deadline=deadline)


class DmaSchedulingTests(unittest.TestCase):
    """Finite host qualification, not a reproduction of the physical incident."""
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        args = []
        for role, payload in wire_test.IMAGES.items():
            path = Path(directory.name) / role
            path.write_bytes(payload)
            args += [str(path), hashlib.sha256(payload).hexdigest()]
        self.prepared, self.plan = dma.read_plan(args + ['LOADER_READY'], production=False)

    def session(self, **delays):
        device = DelayedDmaNative(**delays)
        session = c.Session(device, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                            clock=device.clock, sleep=device.session_sleep)
        return session, device

    def load(self, session, plan=None):
        plan = self.plan if plan is None else plan
        return session.dma_load(self.prepared, plan, confirmation=plan['confirmation'],
                                loader_ready=True, observe_boot=False)

    def assert_sticky_stop(self, session, device, before):
        self.assertEqual((session.status.health, session.status.mode), ('faulted', 'unknown'))
        self.assertEqual(device.script[0][0][:1], before)
        self.assertEqual(session.tx.getvalue(), b'I' if before == b'B' else b'IB')
        self.assertFalse(device.drained)
        calls = device.native_calls
        with self.assertRaisesRegex(c.ConsoleError, 'session faulted'):
            self.load(session)
        self.assertEqual(device.native_calls, calls, 'faulted session performed more native I/O')

    def test_repeated_delayed_returns_keep_guards_and_complete_exact_transfer(self):
        # 80 complete transactions, each delaying both guards. The controlled
        # envelope is finite: no assertion about arbitrary OS/USB stalls.
        attempts = 0
        expected_tx = b''.join(request for request, _ in wire_test.script([
            wire_test.ack(0), wire_test.ack(1), wire_test.ack(2)]))
        for phase in ('read', 'sleep'):
            for delay in (0.0, 0.001, 0.016, 0.050, 0.099):
                for attempt in range(8):
                    with self.subTest(phase=phase, delay=delay, attempt=attempt):
                        session, device = self.session(phase=phase, delay=delay)
                        result = self.load(session)
                        attempts += 1
                        self.assertEqual(device.stalled, {b'B', b'M'})
                        self.assertEqual(session.tx.getvalue(), expected_tx)
                        self.assertEqual((result['retries'], result['status_queries']), (0, 0))
                        self.assertTrue(result['commit_transmitted'])
                        self.assertFalse(result['linux_boot_proven'])
                        self.assertTrue(device.drained)
                        self.assertFalse(device.script)
                        self.assertEqual(session.status.health, 'ok')
                        for guard, gap in wire_test.handoff_gaps(device.timeline).items():
                            self.assertGreaterEqual(gap, 0.020, guard)
                            self.assertLess(gap, 0.120, guard)
                            ends = device.guard_deadlines[guard.encode()]
                            self.assertEqual(len(set(ends)), 1, 'guard deadline slid')
        self.assertEqual(attempts, 80)

    def test_no_slack_mutant_reproduces_error_but_never_next_write(self):
        # A quiet minimum is not an I/O completion deadline. At 25 ms an
        # otherwise empty native return satisfies the minimum but misses a
        # mutant 20 ms hard deadline. The production 120 ms limit accepts it.
        original = dma.n2l_dma_transfer.Transfer._handoff_guard
        for before in (b'B', b'M'):
            def mutated_guard(transfer, next_opcode):
                if next_opcode.encode() == before:
                    with patch.object(dma.n2l_dma_transfer, 'HANDOFF_GUARD_SLACK_SECONDS', 0.0):
                        return original(transfer, next_opcode)
                return original(transfer, next_opcode)

            for phase in ('read', 'sleep'):
                with self.subTest(before=before, phase=phase):
                    healthy, _ = self.session(phase=phase, delay=0.025, before=before)
                    self.assertTrue(self.load(healthy)['commit_transmitted'])
                    session, device = self.session(phase=phase, delay=0.025, before=before)
                    with patch.object(dma.n2l_dma_transfer.Transfer, '_handoff_guard', mutated_guard):
                        with self.assertRaisesRegex(c.ConsoleError, 'DMA clock/deadline violation'):
                            self.load(session)
                    self.assert_sticky_stop(session, device, before)

    def test_exact_or_late_guard_deadline_is_terminal_on_both_return_paths(self):
        for before in (b'B', b'M'):
            for phase in ('read', 'sleep'):
                for lateness in (0.0, 0.001):
                    with self.subTest(before=before, phase=phase, lateness=lateness):
                        session, device = self.session(phase=phase, before=before,
                                                       at_deadline=lateness)
                        with self.assertRaisesRegex(c.ConsoleError, 'DMA clock/deadline violation'):
                            self.load(session)
                        self.assert_sticky_stop(session, device, before)

    def test_delayed_stray_byte_is_retained_and_stops_before_control_write(self):
        for before in (b'B', b'M'):
            for late in (False, True):
                with self.subTest(before=before, late=late):
                    session, device = self.session(phase='read', delay=0.050,
                                                   before=before, stray=True,
                                                   at_deadline=0.001 if late else None)
                    error = 'DMA clock/deadline violation' if late else 'unexpected loader byte'
                    with self.assertRaisesRegex(c.ConsoleError, error):
                        self.load(session)
                    self.assertTrue(session.rx.getvalue().endswith(b'\xff'))
                    self.assert_sticky_stop(session, device, before)

    def test_insufficient_whole_deadline_fails_before_guard_and_is_not_extended(self):
        plan = dict(self.plan, whole_seconds=0.05)
        plan.pop('confirmation')
        plan['confirmation'] = hashlib.sha256(json.dumps(
            plan, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        session, device = self.session(phase='read')
        with self.assertRaisesRegex(c.ConsoleError, 'insufficient deadline for handoff guard before B'):
            self.load(session, plan)
        self.assertLess(device.now, 0.05)
        self.assertEqual(device.stalled, set())
        self.assert_sticky_stop(session, device, b'B')

    def test_nonfinite_or_regressing_clock_fails_before_native_io(self):
        for now in (float('nan'), float('inf'), -0.001):
            with self.subTest(now=now):
                session, device = self.session(phase='read')
                port = DmaPort(session)
                device.now = now
                with self.assertRaisesRegex(c.ConsoleError, 'DMA clock/deadline violation'):
                    session._operation(lambda: port.write(b'I', deadline=1.0))
                self.assertEqual(device.native_calls, 0)
                self.assertEqual(session.tx.getvalue(), b'')
                self.assertEqual(session.status.health, 'faulted')


class LossyBootShell(console_test.Shell):
    """Fake shell whose driver keeps only `capacity` unread bytes: the smallest
    queue a driver may keep (pyserial's 4,096-byte default plus observed slack).
    COM requests 64 KiB and reports what it got; the drain must not rely on it."""
    capacity = 4410

    def __init__(self, clock, **kw):
        super().__init__(clock, **kw)
        self.dropped = 0

    def read(self, n):
        self.reads += 1; self.clock.now += 0.0002
        for arrival in [a for a in self.arrivals if a[0] <= self.clock.now]:
            self.arrivals.remove(arrival)
            room = max(0, self.capacity - len(self.queue))
            self.dropped += max(0, len(arrival[1]) - room)
            self.queue.extend(arrival[1][:room])
        out = bytes(self.queue[:n]); del self.queue[:n]; return out

    def write_dma(self, data, *, deadline):
        raise AssertionError('transfer is replaced in these tests')
    drain_dma = read_binary = set_baud = write_dma


BOOT_LINES = [b'OpenSBI v1.5\r\n'] + [
    f'[{i * 0.01:12.6f}] kernel boot line {i:03d} ................................\r\n'.encode()
    for i in range(90)] + [b'[    1.000000] clocksource: Switched to clocksource riscv_clocksource\r\n']


class PostReleaseBootDrainTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        args = []
        for role, payload in wire_test.IMAGES.items():
            path = Path(directory.name) / role
            path.write_bytes(payload)
            args += [str(path), hashlib.sha256(payload).hexdigest()]
        self.prepared, self.plan = dma.read_plan(args + ['LOADER_READY'], production=False)
        self.clock = console_test.Clock()
        self.sh = LossyBootShell(self.clock)
        self.s = c.Session(self.sh, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                           clock=self.clock, sleep=self.clock.sleep,
                           prompt=console_test.PROMPT, nonce='85ca002a')

    def load(self, schedule, **options):
        """DMA load whose CPU release starts `schedule` [(delay, bytes)]."""
        def release(*args, **kwargs):
            self.released = self.clock.now
            for delay, data in schedule:
                self.sh.emit(data, delay=delay)
            return {'commit_transmitted': True}
        with patch.object(dma.n2l_dma_transfer, 'Transfer') as transfer:
            transfer.return_value.load.side_effect = release
            return self.s.dma_load(self.prepared, self.plan,
                                   confirmation=self.plan['confirmation'], loader_ready=True, **options)

    def test_unobserved_release_returns_at_once_and_sync_still_proves_the_prompt(self):
        result = self.load([(0.5, BOOT_LINES[0] + b'\n' + console_test.PROMPT)], observe_boot=False)
        self.assertEqual((result['boot_bytes'], result['boot_prompt']), (0, None))
        self.assertLess(self.clock.now, self.released + 0.5)
        self.assertEqual((self.s.status.mode, len(self.s._boot_transcript)), ('boot-pending', 0))
        self.assertEqual([e for e in console_test.events(self.s) if e['kind'] == 'dma-boot-drain'], [])
        self.assertEqual(self.sh.writes, [])
        self.assertEqual(self.s.sync_linux()['mode'], 'linux')

    def test_late_sync_after_lossy_driver_keeps_boot_log_and_prompt(self):
        log = b''.join(BOOT_LINES)
        self.assertGreater(len(log), 6000)
        self.assertGreater(log.index(b'clocksource:'), LossyBootShell.capacity)
        tail = b'\r\nPlease press Enter\r\n' + console_test.PROMPT
        result = self.load([(0.05 * i, line) for i, line in enumerate(BOOT_LINES)] +
                           [(39.0, tail)])
        self.assertEqual(self.sh.writes, [], 'no byte before explicit Sync')
        self.assertEqual((result['mode'], self.s.status.mode), ('boot-pending', 'boot-pending'))
        # Operator waits more than 40 s after release before pressing Sync.
        self.clock.now = max(self.clock.now, self.released + 45.0)
        synced = self.s.sync_linux()
        self.assertEqual(synced['mode'], 'linux')
        self.assertEqual(self.sh.dropped, 0)
        self.assertEqual(synced['boot_bytes'], len(log + tail))
        self.assertTrue(b''.join(self.sh.writes).startswith(b':; printf'))
        raw = self.s.rx.getvalue()
        self.assertIn(b'clocksource: Switched to clocksource', raw)
        self.assertIn(b'\n' + console_test.PROMPT, raw)

    def test_prompt_absent_until_deadline_stays_boot_pending_without_writes(self):
        with patch.object(c, 'BOOT_PROMPT_SECONDS', 3.0):
            result = self.load([(0.1, BOOT_LINES[0]), (0.2, BOOT_LINES[1])])
        self.assertFalse(result['boot_prompt'])
        self.assertEqual(result['boot_bytes'], len(BOOT_LINES[0] + BOOT_LINES[1]))
        self.assertGreaterEqual(self.clock.now, self.released + 3.0)
        self.assertEqual(self.sh.writes, [])
        self.assertEqual((self.s.status.mode, self.s.status.health), ('boot-pending', 'ok'))
        self.assertEqual(bytes(self.s._boot_transcript), BOOT_LINES[0] + BOOT_LINES[1])
        drain = [e for e in console_test.events(self.s) if e['kind'] == 'dma-boot-drain']
        self.assertEqual([(e['bytes'], e['prompt']) for e in drain],
                         [(result['boot_bytes'], False)])
        # A later prompt is still acquired by Sync from the retained transcript.
        self.sh.emit(b'\r\n' + console_test.PROMPT, delay=1.0)
        self.assertEqual(self.s.sync_linux()['mode'], 'linux')
        self.assertEqual(len(self.s._boot_transcript), 0)

    def test_bytes_after_prompt_restart_quiet_window(self):
        late = b'\r\n[   38.9] random: crng init done\r\n'
        result = self.load([(0.1, BOOT_LINES[0] + b'\n' + console_test.PROMPT), (1.5, late)])
        self.assertTrue(result['boot_prompt'])
        self.assertGreaterEqual(self.clock.now, self.released + 1.5 + c.BOOT_QUIET_SECONDS)
        self.assertTrue(bytes(self.s._boot_transcript).endswith(late))
        self.assertEqual(self.sh.writes, [])

    def test_transcript_cap_faults_without_writes_and_raw_log_keeps_bytes(self):
        noise = b'x' * 300 + b'\r\n'
        with patch.object(c, 'BOOT_TRANSCRIPT_BYTES', 1000):
            with self.assertRaisesRegex(c.ConsoleError, 'transcript exceeds cap'):
                self.load([(0.01 * i, noise) for i in range(5)])
        self.assertEqual(self.sh.writes, [])
        self.assertEqual(self.s.status.health, 'faulted')
        raw = self.s.rx.getvalue()
        self.assertGreater(len(raw), 1000)
        self.assertTrue((noise * 5).startswith(raw))


if __name__ == '__main__':
    unittest.main()
