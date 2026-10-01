"""Offline Copy setup admission, exact echo, and acknowledged optional STAT."""
import errno
import io
import unittest
from dataclasses import replace

from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_workbench_wire as wire
from src.nand2linux.tools import n2l_workbench_child_wire as child
from src.nand2linux.tools.n2l_workbench_channel import FileChannel, READY
from src.nand2linux.tools.n2l_workbench_remote import RemoteOperations, StatAbsent
from src.nand2linux.tools.tests.test_n2l_console import Clock, Shell, PROMPT


class SetupEchoTests(unittest.TestCase):
    def session(self, mode):
        clock = Clock()

        class Peer(Shell):
            def exchange_echo_credit(peer, data, expected, *, deadline):
                peer.write(data)
                # Model native F's bounded, exact response, including wraps.
                clock.sleep(.01)
                received = peer.read(32)
                if mode == 'cancel': session.cancel()
                if mode == 'late': clock.now = deadline
                return (len(data)-1 if mode == 'short' else len(data),
                        b'' if mode == 'missing' else received+b'!' if mode == 'extra' else
                        b'?' if mode == 'wrong' else received)

        peer = Peer(clock)
        session = core.Session(peer, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                               prompt=PROMPT, nonce='85ca002a', clock=clock, sleep=clock.sleep)
        return session, peer

    def test_guarded_sync_and_opt_in_exec_stop_before_enter_on_bad_credit(self):
        for operation in ('sync', 'exec'):
            for mode in ('short', 'late', 'missing', 'extra', 'wrong', 'cancel'):
                with self.subTest(operation=operation, mode=mode):
                    session, peer = self.session(mode)
                    session.status.mode = 'linux'
                    with self.assertRaises(core.ConsoleError):
                        if operation == 'sync': session.sync_linux()
                        else: session.exec('echo '+ 'x'*160, echo_credit=True)
                    self.assertNotIn(b'\n', b''.join(peer.writes))
                    self.assertEqual(session.status.health, 'faulted')
                    self.assertTrue(session.tx.getvalue())

    def test_wrapped_opt_in_and_ordinary_exec_pacing(self):
        session, peer = self.session('ok')
        session.sync_linux()
        peer.writes.clear()
        self.assertEqual(session.exec('echo '+ 'x'*160, echo_credit=True), b'x'*160+b'\n')
        self.assertTrue(any(len(data) == 8 for data in peer.writes))
        peer.writes.clear()
        self.assertEqual(session.exec('pwd'), b'/\n')
        self.assertTrue(all(len(data) == 1 for data in peer.writes))

    def test_opt_in_keeps_mode_owner_residual_and_guest_guards(self):
        for reason in ('mode', 'busy', 'pending', 'guest'):
            with self.subTest(reason=reason):
                session, peer = self.session('ok')
                session.status.mode = 'linux' if reason != 'mode' else 'monitor'
                if reason == 'busy': session._busy = True
                if reason == 'pending': session._pending = b'residual'
                if reason == 'guest':
                    def refuse(): raise core.ConsoleError('guest quarantine')
                    session._guest_write_guard = refuse
                with self.assertRaises(core.ConsoleError): session.exec(':', echo_credit=True)
                self.assertFalse(peer.writes)


class OptionalStatTests(unittest.TestCase):
    """Real FileChannel validates each frame and ACK before Remote can advance."""
    def setUp(self):
        self.channel = FileChannel(42)
        self.channel.accept_ready(live.Frame(live.READY, 42, total=len(READY), data=READY, version=2))
        self.remote = RemoteOperations(self, wire, child)
        self.sent = []
        self.path = '/tmp/n2l-inbox/one.txt'

    def submit_file(self, job, request):
        self.channel.start(job, request, 0)
        self.sent.append(request)

    def receive(self, **fields):
        request = self.sent[-1]
        values = dict(operation=request.operation, outcome=1, state=1, cleanup=0, phase=0,
                      generation=self.channel.generation+1)
        values.update(fields)
        event = wire.Event(**values)
        frame = event.frame(42, self.remote.job, self.channel.request_id)
        self.channel.receive(frame, 0)
        return event

    def ack(self):
        events = self.channel.ack_sent(self.channel.acknowledgement(0), 0)
        for event in events: self.remote.complete('file', event)

    def commit(self, *, missing_ok=True):
        self.remote.inspect(self.path, missing_ok=missing_ok)
        self.receive(); self.ack()
        self.receive(offset=len(self.path.encode())+1); self.ack()
        self.assertEqual(self.sent[-1].operation, wire.Operation.COMMIT)

    def missing(self, **overrides):
        fields = dict(outcome=2, state=9, cleanup=0, phase=1, error=errno.ENOENT)
        fields.update(overrides)
        self.receive(**fields)

    def test_absence_requires_both_acks_and_terminal_cleanup_before_new_job(self):
        self.commit(); self.missing()
        self.assertIsNone(self.remote.stat_result)
        self.assertEqual(self.sent[-1].operation, wire.Operation.COMMIT)
        self.ack()
        self.assertFalse(self.channel.terminal)
        self.assertTrue(self.remote.file_open)
        self.assertEqual(self.sent[-1].operation, wire.Operation.CANCEL)
        self.assertIsNone(self.remote.stat_result)
        self.receive(state=8, cleanup=2, phase=11)
        self.assertIsNone(self.remote.stat_result)
        self.ack()
        self.assertEqual(self.remote.stat_result, StatAbsent(self.path))
        self.assertTrue(self.channel.terminal)
        self.assertFalse(self.remote.file_open)
        self.remote.inspect(self.path)
        self.assertEqual(self.remote.job, 2)
        self.assertIsNone(self.remote.stat_result)
        self.assertEqual([r.operation.name for r in self.sent], ['BEGIN', 'PATH', 'COMMIT', 'CANCEL', 'BEGIN'])

    def test_other_errors_shapes_and_normal_inspect_do_not_recover(self):
        for changes in ({'error': errno.EACCES}, {'error': errno.ELOOP}, {'error': errno.ENOTDIR},
                        {'phase': 2}, {'cleanup': 3}, {'state': 7}, {'data': b'x'},
                        {'offset': 1}, {'sequence': 1}, {'count': 1}, {}):
            with self.subTest(changes=changes):
                self.setUp(); self.commit(missing_ok=bool(changes)); self.missing(**changes); self.ack()
                self.assertEqual(self.sent[-1].operation, wire.Operation.COMMIT)
                self.assertIsNone(self.remote.stat_result)
                self.assertTrue(self.remote.file_open)

    def test_begin_path_enoent_and_stale_completion_never_become_absence(self):
        for operation in ('BEGIN', 'PATH', 'COMMIT'):
            with self.subTest(operation=operation):
                self.setUp(); self.remote.inspect(self.path, missing_ok=True)
                if operation != 'BEGIN': self.receive(); self.ack()
                if operation == 'COMMIT':
                    self.receive(offset=len(self.path.encode())+1); self.ack()
                    event = self.receive(outcome=2, state=9, phase=1, error=errno.ENOENT)
                    self.remote.complete('file', replace(event, generation=event.generation-1))
                    self.assertTrue(self.remote.file_fault)
                else:
                    self.missing(); self.ack()
                self.assertIsNone(self.remote.stat_result)
                self.assertEqual(self.sent[-1].operation.name, operation)

    def test_failed_or_incomplete_cancel_cannot_publish_absence(self):
        for changes in ({'cleanup': 0}, {'cleanup': 1}, {'cleanup': 3}, {'state': 7},
                        {'error': errno.EIO}, {'outcome': 2, 'state': 9}):
            with self.subTest(changes=changes):
                self.setUp(); self.commit(); self.missing(); self.ack()
                fields = dict(state=8, cleanup=2); fields.update(changes)
                self.receive(**fields); self.ack()
                self.assertIsNone(self.remote.stat_result)
                self.assertTrue(self.remote.file_open)
                self.assertEqual(self.sent[-1].operation, wire.Operation.CANCEL)

    def test_owner_cancel_before_enoent_takes_priority(self):
        self.commit(); self.remote.cancel_file(); self.missing(); self.ack()
        self.receive(state=8, cleanup=2); self.ack()
        self.assertFalse(self.remote.file_open)
        self.assertIsNone(self.remote.stat_result)
        self.assertIn('CANCELLED', self.remote.file_status)

    def test_owner_cancel_during_automatic_cleanup_suppresses_absent_result(self):
        self.commit(); self.missing(); self.ack()
        self.remote.cancel_file()
        self.receive(state=8, cleanup=2); self.ack()
        self.assertFalse(self.remote.file_open)
        self.assertIsNone(self.remote.stat_result)
        self.assertIn('CANCELLED', self.remote.file_status)

    def test_bad_frame_identity_unknown_and_late_ack_never_admit_absence(self):
        for case in ('session', 'job', 'request', 'generation', 'unknown', 'enoent-ack', 'cancel-ack'):
            with self.subTest(case=case):
                self.setUp(); self.commit()
                if case in ('enoent-ack', 'cancel-ack'):
                    self.missing()
                    if case == 'cancel-ack':
                        self.ack(); self.receive(state=8, cleanup=2)
                    ack = self.channel.acknowledgement(0)
                    with self.assertRaises(live.ProtocolError): self.channel.ack_sent(ack, 7)
                elif case == 'unknown':
                    self.receive(outcome=3, state=10, cleanup=3, error=errno.EIO)
                    with self.assertRaises(live.ProtocolError): self.ack()
                else:
                    generation = self.channel.generation+1
                    event = wire.Event(wire.Operation.COMMIT, 2, 9, 0, 1,
                                       error=errno.ENOENT,
                                       generation=generation-1 if case == 'generation' else generation)
                    frame = event.frame(43 if case == 'session' else 42,
                                        self.remote.job+int(case == 'job'),
                                        self.channel.request_id+int(case == 'request'))
                    with self.assertRaises(live.ProtocolError): self.channel.receive(frame, 0)
                self.assertIsNone(self.remote.stat_result)
                self.assertTrue(self.remote.file_open)
                self.assertEqual(sum(r.operation == wire.Operation.BEGIN for r in self.sent), 1)
