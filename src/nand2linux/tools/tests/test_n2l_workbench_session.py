"""Single fake UART owner: file credit, pacing, video, STOP and deadline races."""
import unittest
import hashlib
import io
from unittest.mock import patch

from src.nand2linux.tools import n2l_live as w
from src.nand2linux.tools import n2l_workbench_wire as f
from src.nand2linux.tools.n2l_workbench_channel import READY
from src.nand2linux.tools.n2l_workbench_session import WorkbenchControls, WorkbenchPump
from src.nand2linux.tools.tests.test_n2l_live_session import FakeSession
from src.nand2linux.tools.tests import test_n2l_live_session as launch_tests
from src.nand2linux.tools import n2l_workbench_session as workbench


class SlowHostAreaShell(launch_tests.SlowIdentityShell):
    area_failure = None

    def write(self, data):
        if data == b'\n' and b'_hostarea1:' in self.line:
            self.area_started = self.line_started
            self.clock.now = self.line_started + (30.1 if self.area_failure == 'late' else 20)
            self.area_newline = self.clock.now
            if self.area_failure == 'short':
                self.writes.append(data)
                return 0
        return super().write(data)

    def run(self, line):
        if b'_hostarea1:' not in line:
            return super().run(line)
        if self.area_failure == 'absent':
            self.lines.append(line)
            return
        before = len(self.arrivals)
        super().run(line)
        for index in range(before, len(self.arrivals)):
            at, data = self.arrivals[index]
            self.arrivals[index] = (at + 6, data)


class WorkbenchEntryTests(unittest.TestCase):
    def test_slow_host_area_failure_stops_before_next_command_or_launch(self):
        for failure, reason in (('absent', 'deadline waiting'), ('short', 'short serial write'),
                                ('late', 'write returned after deadline')):
            with self.subTest(failure=failure):
                class Peer(SlowHostAreaShell):
                    def execute(self, cmd):
                        return b'', b'0'
                clock = launch_tests.Clock(); peer = Peer(clock); peer.area_failure = failure
                s = launch_tests.c.Session(peer, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                    clock=clock, sleep=clock.sleep, prompt=launch_tests.PROMPT, nonce='85ca002a')
                s.status.mode = 'linux'
                data = launch_tests.elf(); digest = hashlib.sha256(data).hexdigest(); guest = '/tmp/live87/relay'
                plan = workbench.plan(launch_tests.c, data, digest, guest)
                with self.assertRaisesRegex(launch_tests.c.ConsoleError, reason):
                    workbench.run(s, data, digest, guest, plan['confirmation'], WorkbenchControls(), lambda *a: None)
                self.assertEqual(s.status.health, 'faulted')
                self.assertNotIn(b'_hostarea2:', s.tx.getvalue())
                self.assertNotIn(b'n2l_saved=', s.tx.getvalue())
                if failure == 'absent':
                    self.assertGreaterEqual(clock.now - peer.area_newline, 30)
                    self.assertLess(clock.now - peer.area_newline, 30.1)

    def test_receiver_continuation_retains_original_status_prompt_oracle(self):
        for bad_status in (False,True):
            clock=launch_tests.Clock();peer=launch_tests.Shell(clock,status_fail=bad_status)
            s=launch_tests.c.Session(peer,rx=io.BytesIO(),tx=io.BytesIO(),events=io.BytesIO(),
                clock=clock,sleep=clock.sleep,prompt=launch_tests.PROMPT,nonce='85ca002a')
            def continuation(echo,deadline):
                self.assertEqual(s._read_until(echo,deadline),echo)
                return b'',deadline
            if bad_status:
                with self.assertRaisesRegex(launch_tests.c.ConsoleError,'status/prompt'):
                    s._command(':','receiver',15,echo_credit=True,continuation=continuation)
            else:self.assertEqual(s._command(':','receiver',15,echo_credit=True,continuation=continuation),b'')

    def test_combined_echo_logs_once_and_never_enters_on_failure(self):
        for mode in ('ok','wrong','extra','short','late'):
            clock=launch_tests.Clock()
            class Peer(launch_tests.Shell):
                calls=0
                def write_echo_credit(self,*args,**kwargs):raise AssertionError('old E used')
                def exchange_echo_credit(self,data,expected,*,deadline):
                    self.calls+=1
                    count=3 if mode=='short' else len(data)
                    self.write(data[:count]);clock.sleep(.01)
                    received=self.read(256)
                    if mode=='wrong':received=b'bad'
                    if mode=='extra':received+=b'!'
                    if mode=='late':clock.sleep(.5)
                    return count,received
            peer=Peer(clock);tx=io.BytesIO();rx=io.BytesIO()
            session=launch_tests.c.Session(peer,rx=rx,tx=tx,events=io.BytesIO(),
                clock=clock,sleep=clock.sleep,prompt=launch_tests.PROMPT,nonce='85ca002a')
            if mode=='ok':
                self.assertEqual(session._command(':','probe',15,echo_credit=True),b'')
                self.assertEqual(tx.getvalue(),b''.join(peer.writes))
                self.assertEqual(len(peer.lines),1)
                self.assertGreater(peer.calls,1)
            else:
                with self.assertRaises(launch_tests.c.ConsoleError):session._command(':','probe',15,echo_credit=True)
                self.assertEqual(peer.calls,1)
                self.assertNotIn(b'\n',tx.getvalue());self.assertFalse(peer.lines)
                self.assertEqual(len(tx.getvalue()),3 if mode=='short' else 8)
                self.assertEqual(rx.getvalue(),session._pending)

    def test_echo_prefers_dedicated_writer_and_records_only_partial_prefix(self):
        for partial in (False,True):
            clock=launch_tests.Clock()
            class Peer(launch_tests.Shell):
                calls=0
                def write_binary(self,data,*,deadline):
                    raise AssertionError('paced frame writer used for shell echo')
                def write_echo_credit(self,data,*,deadline):
                    self.calls+=1
                    self.asserted_deadline=deadline
                    count=3 if partial else len(data)
                    self.write(data[:count])
                    return count
            peer=Peer(clock);tx=io.BytesIO()
            session=launch_tests.c.Session(peer,rx=io.BytesIO(),tx=tx,
                events=io.BytesIO(),clock=clock,sleep=clock.sleep,
                prompt=launch_tests.PROMPT,nonce='85ca002a')
            if partial:
                with self.assertRaises(launch_tests.c.ConsoleError):
                    session._command(':','probe',15,echo_credit=True)
                self.assertEqual(peer.calls,1)
                self.assertEqual(len(tx.getvalue()),3)
                self.assertNotIn(b'\n',tx.getvalue())
            else:
                self.assertEqual(session._command(':','probe',15,echo_credit=True),b'')
                self.assertGreater(peer.calls,1)

    def test_binary_echo_window_is_bounded_and_short_late_writes_fault(self):
        for mode in ('ok', 'short', 'late', 'bool'):
            clock = launch_tests.Clock()
            class Peer(launch_tests.Shell):
                batches = None
                def write_binary(self, data, *, deadline):
                    if self.batches is None:
                        self.batches = []
                    self.batches.append(bytes(data))
                    count = self.write(data)
                    if mode == 'late':
                        clock.now = deadline
                    return True if mode == 'bool' else count-1 if mode == 'short' else count
            peer = Peer(clock)
            session = launch_tests.c.Session(peer, rx=io.BytesIO(), tx=io.BytesIO(),
                events=io.BytesIO(), clock=clock, sleep=clock.sleep,
                prompt=launch_tests.PROMPT, nonce='85ca002a')
            if mode == 'ok':
                self.assertEqual(session._command(':', 'probe', 15, echo_credit=True), b'')
                self.assertGreater(len(peer.batches), 1)
            else:
                with self.assertRaises(launch_tests.c.ConsoleError):
                    session._command(':', 'probe', 15, echo_credit=True)
                self.assertEqual(len(peer.batches), 1)
                self.assertNotIn(b'\n', b''.join(peer.writes))
                self.assertEqual(session.status.health, 'faulted')
            self.assertTrue(all(0 < len(data) <= 8 for data in peer.batches))

    def test_full_runtime_upload_selects_receiver_not_legacy_shell_chunks(self):
        from . import test_n2l_console_program as program
        data = program.elf(117164)
        digest = hashlib.sha256(data).hexdigest()
        value = workbench.bootstrap_plan(program.c, 'upload-program', data, digest, program.GUEST)
        session, peer = program.session()
        with patch('src.nand2linux.tools.n2l_bootstrap_receiver.run',return_value=value) as receiver:
            result = session.upload_workbench(data, digest, program.GUEST,
                                             confirmation=value['confirmation'])
        self.assertEqual(receiver.call_args.args[2:5],(data,digest,program.GUEST))
        self.assertEqual(peer.commands,[])
        self.assertEqual(peer.executed, [])
        self.assertEqual(result['receiver_chunks'],306)
        self.assertEqual(result['bootstrap_flow'],'canonical-receiver-v1')
        self.assertEqual(result['whole_seconds'],2700)

    def test_echo_credit_missing_or_wrong_echo_never_sends_enter(self):
        for wrong in (False, True):
            clock = launch_tests.Clock()
            class Peer(launch_tests.Shell):
                def emit(self, data, delay=None):
                    if wrong:
                        super().emit(b'X'*len(data), delay)
            peer = Peer(clock)
            session = launch_tests.c.Session(peer, rx=io.BytesIO(), tx=io.BytesIO(),
                events=io.BytesIO(), clock=clock, sleep=clock.sleep,
                prompt=launch_tests.PROMPT, nonce='85ca002a')
            with self.assertRaises(launch_tests.c.ConsoleError):
                session._command('printf safe', 'probe', .05, echo_credit=True)
            self.assertLessEqual(sum(map(len, peer.writes)), 8)
            self.assertNotIn(b'\n', b''.join(peer.writes))
            self.assertEqual(session.status.health, 'faulted')

    def test_runtime_profile_does_not_broaden_legacy(self):
        data = launch_tests.elf() + bytes(40000)
        digest = hashlib.sha256(data).hexdigest()
        guest = '/tmp/workbench87/relay'
        value = workbench.bootstrap_plan(launch_tests.c, 'upload-program', data, digest, guest)
        self.assertEqual(value['op'], 'upload-workbench')
        self.assertEqual(value['receiver_chunks'], (len(data)+383)//384)
        self.assertEqual(value['receiver_raw_chunk_bytes'],384)
        self.assertEqual(value['receiver_line_bytes'],1088)
        self.assertEqual(value['receiver_final_seconds'],300)
        self.assertEqual(value['receiver_authority_anchor'],'before-final-newline-piece')
        self.assertLessEqual(value['commands'], 1375)
        with self.assertRaises(ValueError):
            launch_tests.c.program_plan('upload-program', data, digest, guest)
        with self.assertRaisesRegex(ValueError, 'SHA256'):
            workbench.plan(launch_tests.c, data, '0'*64, guest)
        oversized = launch_tests.elf() + bytes(262145)
        with self.assertRaises(ValueError):
            workbench.plan(launch_tests.c, oversized, hashlib.sha256(oversized).hexdigest(), guest)

    def test_workbench_launch_plan_establishes_host_owned_area_first(self):
        from src.nand2linux.tools.n2l_file_service import host_area_commands
        data = launch_tests.elf() + bytes(40000)
        digest = hashlib.sha256(data).hexdigest()
        guest = '/tmp/workbench87/relay'
        launch = workbench.bootstrap_plan(launch_tests.c, 'run-program', data, digest, guest)
        self.assertEqual(launch['op'], 'workbench')
        self.assertEqual(launch['host_write_lease_seconds'], workbench.HOST_LEASE_SECONDS)
        self.assertEqual(launch['commands'], len(host_area_commands())+1)
        value = workbench.plan(launch_tests.c, data, digest, guest)
        self.assertEqual(value['host_write_lease_seconds'], workbench.HOST_LEASE_SECONDS)
        runtime = WorkbenchPump(FakeSession(), 1, WorkbenchControls(), lambda *a: None)
        self.assertEqual(runtime.until, value['host_write_lease_seconds'])
        self.assertEqual(value['commands'], launch['commands'])
        upload = workbench.bootstrap_plan(launch_tests.c, 'upload-program', data, digest, guest)
        self.assertNotIn('host-rw', ' '.join(c for c, _ in launch_tests.c._program_upload_commands(data, digest, guest)))
        self.assertGreater(upload['commands'], launch['commands'])

    def test_explicit_idle_entry_same_owner_stop_and_shell_sync(self):
        class Peer(SlowHostAreaShell):
            def run(self, line):
                if line.startswith(b'n2l_saved='):
                    self.launch_at = self.clock.now
                    self.emit(w.Frame(w.READY, 1, total=len(READY), data=READY, version=2).encode())
                    return
                return super().run(line)
            executed = []
            def execute(self, cmd):
                self.executed.append(cmd)
                # Fake guest already holds the exact mounts: both /proc/mounts counts are 1.
                return (b'1\n' if cmd.startswith('grep -c ') else b''), b'0'
            def write_echo_credit(self, data, *, deadline):
                return self.write(data)
            def write_binary(self, data, *, deadline):
                frame = w.Frame.decode(data, 1, version=2)
                self.writes.append(data)
                if frame.kind == w.LEASE:
                    self.emit(w.Frame(w.LEASE_ACK, 1, frame.seq, version=2).encode())
                elif frame.kind == w.STOP:
                    self.emit(w.Frame(w.END, 1, total=1, data=b'\0', version=2).encode()
                              + b'\r\nR85ca002a_live:0\r\n' + launch_tests.PROMPT)
                    self.col = len(launch_tests.PROMPT)
                else:
                    raise AssertionError(frame)
                return len(data)
        clock = launch_tests.Clock(); peer = Peer(clock); event_log = io.BytesIO()
        session = launch_tests.c.Session(peer, rx=io.BytesIO(), tx=io.BytesIO(),
            events=event_log, clock=clock, sleep=clock.sleep,
            prompt=launch_tests.PROMPT, nonce='85ca002a')
        session.sync_linux()
        data = launch_tests.elf(); digest = hashlib.sha256(data).hexdigest()
        guest = '/tmp/live87/workbench'
        plan = workbench.plan(launch_tests.c, data, digest, guest)
        old = launch_tests.live.plan(launch_tests.c, data, digest, guest)
        self.assertNotEqual(plan['confirmation'], old['confirmation'])
        controls = WorkbenchControls(); controls.exit.set()
        events = []
        with patch.object(launch_tests.live.secrets, 'randbits', return_value=1):
            session.workbench(data, digest, guest, confirmation=plan['confirmation'],
                              controls=controls, publish=lambda *event: events.append(event))
        self.assertEqual(session.status.mode, 'linux')
        self.assertFalse(controls.active)
        self.assertTrue(session.live_state['end'])
        self.assertAlmostEqual(peer.identity_newline-peer.identity_started, 25)
        self.assertGreater(peer.launch_at-peer.identity_newline, 6)
        self.assertAlmostEqual(peer.area_newline-peer.area_started, 20)
        self.assertGreater(peer.launch_at-peer.area_newline, 6)
        self.assertEqual(plan['host_area_write_seconds'], 30)
        self.assertEqual(plan['host_area_reply_seconds'], 30)
        self.assertEqual(events[0][0], 'ready')
        self.assertEqual(events[0][1]['protocol_revision'], 2)
        # The host-owned area is established on the real launch path: after the relay
        # identity probe and before the foreground launch line, in plan order.
        from src.nand2linux.tools.n2l_file_service import host_area_commands
        area = [command for command, _ in host_area_commands()]
        executed = peer.executed
        probe = next(i for i, c in enumerate(executed) if guest in c and 'sha256sum' in c)
        self.assertEqual(executed[probe+1:probe+1+len(area)], area)
        self.assertIn('mount -o remount,bind,ro,noexec /host', executed[probe+1])
        self.assertIn(b'"host-area-ready"', event_log.getvalue())

    def test_host_area_step_failure_faults_before_any_launch_line(self):
        for bad in ('grep -c ', 'if grep'):  # a wrong count, then a nonzero establish step
            class Peer(launch_tests.Shell):
                executed = []; launched = []
                def run(self, line):
                    if line.startswith(b'n2l_saved='):
                        self.launched.append(line); return
                    return super().run(line)
                def execute(self, cmd):
                    self.executed.append(cmd)
                    if cmd.startswith(bad):
                        return (b'0\n' if bad == 'grep -c ' else b''), (b'0' if bad == 'grep -c ' else b'1')
                    return (b'1\n' if cmd.startswith('grep -c ') else b''), b'0'
            clock = launch_tests.Clock(); peer = Peer(clock)
            session = launch_tests.c.Session(peer, rx=io.BytesIO(), tx=io.BytesIO(),
                events=io.BytesIO(), clock=clock, sleep=clock.sleep,
                prompt=launch_tests.PROMPT, nonce='85ca002a')
            session.sync_linux()
            data = launch_tests.elf(); digest = hashlib.sha256(data).hexdigest()
            guest = '/tmp/live87/workbench'
            plan = workbench.plan(launch_tests.c, data, digest, guest)
            with patch.object(launch_tests.live.secrets, 'randbits', return_value=1):
                with self.assertRaises(launch_tests.c.ConsoleError):
                    session.workbench(data, digest, guest, confirmation=plan['confirmation'],
                                      controls=WorkbenchControls(), publish=lambda *event: None)
            self.assertEqual(peer.launched, [])  # fail closed: the relay was never launched
            self.assertEqual(session.status.health, 'faulted')
            self.assertTrue(any(c.startswith('if grep') for c in peer.executed))

    def test_revision_one_confirmation_cannot_launch_workbench(self):
        data = launch_tests.elf(); digest = hashlib.sha256(data).hexdigest()
        old = launch_tests.live.plan(launch_tests.c, data, digest, '/tmp/live87/relay')
        with self.assertRaisesRegex(ValueError, 'confirmation'):
            workbench.run(None, data, digest, '/tmp/live87/relay', old['confirmation'],
                          WorkbenchControls(), lambda *event: None)


class WorkbenchPumpTests(unittest.TestCase):
    def make(self):
        s = FakeSession()
        controls = WorkbenchControls()
        events = []
        pump = WorkbenchPump(s, 1, controls, lambda *a: events.append(a))
        pump.accept_ready(w.Frame(w.READY, 1, total=len(READY), data=READY, version=2))
        pump.renew_at = 1  # direct-step tests begin inside the current lease period
        return s, controls, pump, events

    def begin(self, controls):
        controls.submit_file(1, f.Request(f.Operation.BEGIN))

    def event(self, pump, *, generation=1, outcome=1, state=1, cleanup=0):
        return f.Event(pump.files.operation, outcome, state, cleanup, 0,
                       generation=generation).frame(1, pump.files.job, pump.files.request_id)

    def test_initial_idle_and_one_mailbox_credit(self):
        s, c, p, e = self.make()
        with self.assertRaises(ValueError): c.put(b'pwd\n')
        self.begin(c)
        with self.assertRaises(ValueError): self.begin(c)
        p.after_read()
        self.assertEqual([x.kind for x in w.Decoder(1, version=2).feed(s.tx.getvalue())], [w.FILE_REQUEST])
        self.assertTrue(c.file_busy)
        p.receive(self.event(p))
        self.assertEqual(e[0][0], 'file-event')
        p.after_read()  # pacing cannot be bypassed by an immediate response
        self.assertTrue(c.file_busy)
        s.now = p.next_file_at
        p.after_read()
        self.assertFalse(c.file_busy)
        self.assertEqual(e[-1][0], 'file-complete')
        self.assertEqual([x.kind for x in w.Decoder(1, version=2).feed(s.tx.getvalue())],
                         [w.FILE_REQUEST, w.FILE_EVENT_ACK])

    def test_pacing_headroom_defers_without_consuming_request_or_credit(self):
        s, c, p, e = self.make(); self.begin(c)
        pending = c.file_request
        s.now = 3.1; p.renew_at = 5
        p.after_read()
        self.assertIs(c.file_request, pending)
        self.assertEqual(p.files.request_id, 0)
        self.assertFalse(p.files.outstanding)
        self.assertEqual(s.tx.getvalue(), b'')
        self.assertEqual(p.renew_at, s.now)
        p.lease_seq = 1; p.lease_sent = s.now; p.renew_at = s.now+1
        s.now += .1; p.receive(w.Frame(w.LEASE_ACK, 1, 1, version=2))
        p.after_read()
        self.assertIsNone(c.file_request)
        self.assertEqual(p.files.request_id, 1)
        self.assertEqual(len(w.Decoder(1, version=2).feed(s.tx.getvalue())), 1)

    def test_low_headroom_still_receipts_existing_file_event(self):
        s, c, p, e = self.make(); self.begin(c); p.after_read()
        s.now = 3.1; p.renew_at = 5
        p.receive(self.event(p))
        s.now = p.next_file_at
        self.assertLess(p.until-s.now, launch_tests.live.MAX_FRAME_SECONDS)
        p.after_read()
        self.assertFalse(c.file_busy)
        self.assertEqual(e[-1][0], 'file-complete')
        self.assertEqual([x.kind for x in w.Decoder(1, version=2).feed(s.tx.getvalue())],
                         [w.FILE_REQUEST, w.FILE_EVENT_ACK])

    def test_short_or_late_ack_never_restores_credit(self):
        for late in (False, True):
            s, c, p, e = self.make(); self.begin(c); p.after_read(); p.receive(self.event(p))
            s.now = p.next_file_at
            def write(data):
                if late: s.now += .5
                return len(data) if late else len(data)-1
            s.write = write
            with self.assertRaises(RuntimeError): p.after_read()
            self.assertTrue(c.file_busy)
            self.assertFalse(c.file_ready)
            self.assertNotIn('file-complete', [x[0] for x in e])
            with self.assertRaises(RuntimeError): p.after_read()

    def test_unknown_after_consumed_ok_preserved_then_faults(self):
        s, c, p, e = self.make(); self.begin(c); p.after_read(); p.receive(self.event(p, state=2))
        s.now = p.next_file_at; p.after_read()
        self.assertFalse(c.file_busy)
        p.receive(self.event(p, generation=2, outcome=3, state=10, cleanup=3))
        self.assertTrue(c.file_busy)
        s.now = p.next_file_at
        with self.assertRaisesRegex(RuntimeError, 'UNKNOWN'): p.after_read()
        self.assertFalse(c.file_ready)
        self.assertEqual(e[-1][0], 'file-event')
        self.assertEqual(e[-1][1].generation, 2)
        acks = [x for x in w.Decoder(1, version=2).feed(s.tx.getvalue()) if x.kind == w.FILE_EVENT_ACK]
        self.assertEqual([x.data for x in acks], [b'\0\0\0\1', b'\0\0\0\2'])

    def test_expiry_while_paced_and_stop_final(self):
        s, c, p, e = self.make(); self.begin(c); p.after_read()
        p.until = 100; p.next_file_at = 100; s.now = p.files.deadline
        before = s.tx.getvalue()
        with self.assertRaisesRegex(RuntimeError, 'deadline'): p.after_read()
        self.assertEqual(s.tx.getvalue(), before)
        s, c, p, e = self.make(); self.begin(c); c.exit.set()
        p.renew_at = 0
        s.responses = [p.frame(w.LEASE_ACK, 1).encode() + p.frame(w.END, total=1, data=b'\0').encode()]
        p.run()
        self.assertEqual([x.kind for x in w.Decoder(1, version=2).feed(s.tx.getvalue())], [w.LEASE, w.STOP])
        self.assertFalse(c.file_ready or c.active)
        self.assertIn('file-discarded', [x[0] for x in e])

    def test_video_and_key_priority_over_file(self):
        s, c, p, e = self.make(); self.begin(c)
        # Reservation activation will be supplied by the child contract; exercise
        # the scheduler with already-authorized input, never an automatic shell.
        p.keys.enqueue(b'x')
        p.after_read()
        self.assertEqual(s.tx.getvalue(), b'')
        key = p.keys.next(); p.send(key)
        p.after_read()
        self.assertEqual(p.files.request_id, 0)
        p.key_times[key.seq] = s.now
        p.receive(p.frame(w.INPUT_ACK, key.seq, total=2, data=b'\0\1'))
        video = w.VideoSender(1, version=2); video.sample(b'V'*2400)
        for frame in video.begin().frames: p.receive(frame)
        p.after_read()
        self.assertEqual([x.kind for x in w.Decoder(1, version=2).feed(s.tx.getvalue())],
                         [w.INPUT, w.VIDEO_ACK, w.FILE_REQUEST])
        self.assertEqual(e[0], ('grid', b'V'*2400))

    def test_run_lease_before_file_and_explicit_capability(self):
        s = FakeSession(); c = WorkbenchControls(); p = WorkbenchPump(s, 1, c, lambda *a: None)
        with self.assertRaises(RuntimeError): p.run()
        self.assertFalse(s.tx.getvalue())
        s, c, p, e = self.make(); self.begin(c)
        p.renew_at = 0
        def write(data):
            frame = w.Frame.decode(data, 1, version=2)
            if frame.kind == w.LEASE:
                s.responses.append(p.frame(w.LEASE_ACK, frame.seq).encode())
            elif frame.kind == w.FILE_REQUEST:
                c.exit.set()
                s.responses.append(p.frame(w.END, total=1, data=b'\0').encode())
            return len(data)
        s.write = write
        p.run()
        self.assertEqual([x.kind for x in w.Decoder(1, version=2).feed(s.tx.getvalue())],
                         [w.LEASE, w.FILE_REQUEST, w.STOP])
        self.assertEqual(e[-1][0], 'file-uncertain')
        self.assertEqual(e[-1][1]['request'], 1)

    def test_read_crossing_renewal_does_not_send_file_first(self):
        s, c, p, e = self.make(); self.begin(c)
        s.now = p.renew_at
        p.after_read()
        self.assertEqual(s.tx.getvalue(), b'')
        self.assertEqual(p.files.request_id, 0)

    def test_ack_crossing_operation_deadline_is_not_completion(self):
        s, c, p, e = self.make(); self.begin(c); p.after_read()
        p.until = 100; p.renew_at = 100
        s.now = p.files.deadline-.2
        p.receive(self.event(p))
        s.now = p.files.deadline-.01
        p.next_file_at = s.now
        def write(data):
            s.now += .02  # within transport bound, beyond operation bound
            return len(data)
        s.write = write
        with self.assertRaisesRegex(RuntimeError, 'deadline'): p.after_read()
        self.assertTrue(c.file_busy)
        self.assertFalse(c.file_ready)
        self.assertNotIn('file-complete', [x[0] for x in e])

    def test_file_after_stop_is_retained_without_ack(self):
        s, c, p, e = self.make(); self.begin(c); p.after_read()
        frame = self.event(p)
        p.stopping = True; p.stop_deadline = 6
        before = s.tx.getvalue()
        p.receive(frame)
        self.assertEqual(e[-1], ('file-unconsumed', frame))
        self.assertEqual(s.tx.getvalue(), before)

    def test_actual_file_bytes_charge_both_directions_without_idle_credit(self):
        s, c, p, e = self.make(); self.begin(c); p.after_read()
        request_wire = s.tx.getvalue()
        request_debt = max(.020, len(request_wire)/2048)
        self.assertEqual(p.next_file_at, request_debt)
        frame = self.event(p)
        p.receive(frame)
        self.assertEqual(p.next_file_at, request_debt+max(.020, len(frame.encode())/2048))
        s.now = 1; p.renew_at = 2
        p.after_read()
        ack = w.Decoder(1, version=2).feed(s.tx.getvalue())[-1]
        self.assertEqual(p.next_file_at, 1+max(.020, len(ack.encode())/2048))

    def test_outgoing_debt_runs_from_write_start_without_idle_credit(self):
        s, c, p, e = self.make(); self.begin(c)
        p.until = 100; p.renew_at = 100  # lease is not the subject; keep it current
        def paced(data):
            s.now += len(data)*.0028  # measured native cost exceeds the 2048 B/s debt
            return len(data)
        s.write = paced
        p.after_read()
        started = s.now-len(s.tx.getvalue())*.0028
        self.assertEqual(p.next_file_at, started+max(.020, len(s.tx.getvalue())/2048))
        self.assertLess(p.next_file_at, s.now)  # no additional hold after a slower paced write
        frame = self.event(p); p.receive(frame)
        self.assertEqual(p.next_file_at, s.now+max(.020, len(frame.encode())/2048))  # receipt-charged
        s.now = p.next_file_at
        before = s.now; p.after_read()
        ack = w.Decoder(1, version=2).feed(s.tx.getvalue())[-1]
        self.assertEqual(p.next_file_at, before+max(.020, len(ack.encode())/2048))
        self.assertEqual(e[-1][0], 'file-complete')
        # Idle time is never banked: a later record starts its debt at its own write.
        s.now += 5
        c.submit_file(p.files.job, f.Request(f.Operation.PATH, offset=0, data=b'/host/x\0'))
        p.after_read()
        self.assertGreater(p.next_file_at, before+5)


if __name__ == '__main__':
    unittest.main()
