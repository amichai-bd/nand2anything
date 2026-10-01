"""Fake duplex timing/ownership regressions, including independent review probes."""
import io
import unittest
import hashlib
from unittest.mock import patch
from src.nand2linux.tools import n2l_live as w, n2l_live_session as live
from src.nand2linux.tools import n2l_console as c
from src.nand2linux.tools.tests.test_n2l_console import Shell, Clock, PROMPT
from src.nand2linux.tools.tests.test_n2l_console_upload import elf


class SlowIdentityShell(Shell):
    """Real Session framing with 25s typing and a separately delayed shell reply."""
    identity_failure = None

    def write(self, data):
        if not self.line:
            self.line_started = self.clock.now
        if data == b'\n' and b'_liveid:' in self.line:
            self.identity_started = self.line_started
            duration = {'late': 30.1, 'pacing-late': 29.99}.get(self.identity_failure, 25)
            self.clock.now = self.line_started + duration
            self.identity_newline = self.clock.now
            if self.identity_failure == 'short':
                self.writes.append(data)
                return 0
        return super().write(data)

    def run(self, line):
        if b'_liveid:' not in line:
            return super().run(line)
        if self.identity_failure == 'absent':
            self.lines.append(line)
            return
        before = len(self.arrivals)
        super().run(line)
        # Delay only the body/status/prompt, leaving already typed echo intact.
        for index in range(before, len(self.arrivals)):
            at, data = self.arrivals[index]
            if self.identity_failure == 'identity':
                data = data.replace(b'_liveid:0', b'_liveid:1')
            elif self.identity_failure == 'capability':
                data = b'wrong capability\r\n' + data
            self.arrivals[index] = (at + 6, data)


class FakeSession:
    def __init__(self):
        self.now=0.0; self.rx=io.BytesIO(); self.tx=io.BytesIO(); self._pending=b''
        self.t=self; self.events=[]; self.responses=[]; self.read_delay=0
        self.cancelled=False
    def clock(self): return self.now
    def sleep(self,n): self.now+=n
    def fault(self,msg): raise RuntimeError(msg)
    def event(self,*args,**kw): self.events.append((args,kw))
    def _check_stop(self):
        if self.cancelled: self.fault('cancelled')
    def write(self,data): return len(data)
    def read(self,n):
        self.now+=self.read_delay
        return self.responses.pop(0) if self.responses else b''


class PumpTests(unittest.TestCase):
    def make(self):
        s=FakeSession(); controls=live.Controls(); events=[]
        p=live.Pump(s,1,controls,lambda *a:events.append(a))
        return s,controls,p,events

    def test_native_read_ipc_headroom_retains_lease_and_uses_one_request(self):
        s, _, pump, _ = self.make()
        calls = []
        def delayed(count, *, deadline):
            calls.append((count, deadline))
            s.now += 1.5
            return b'ack'
        s.read_binary = delayed
        self.assertEqual(pump.read(), b'ack')
        self.assertEqual(calls, [(256, live.NATIVE_READ_IPC_SECONDS)])
        self.assertEqual(pump.until, live.HOST_LEASE_SECONDS)
        self.assertEqual(s.rx.getvalue(), b'ack')
        self.assertEqual(s.events, [])  # healthy polling is not journaled

    def test_direct_read_keeps_its_one_second_bound(self):
        s, _, pump, _ = self.make()
        s.read_delay = 1.01
        with self.assertRaisesRegex(RuntimeError, 'late live read'):
            pump.read()
        self.assertEqual(pump.until, live.HOST_LEASE_SECONDS)
        self.assertEqual(len([event for event, _ in s.events if event == ('live-read-fault',)]), 1)

    def test_native_read_late_and_authority_boundaries_are_never_renewed(self):
        for mode, now, boundary, delay, failure in (
                ('ipc', 0, 6, 2.01, 'late live read'),
                ('lease', 5.9, 6, .11, 'lease uncertain'),
                ('stop', 5.9, 6, .11, 'END deadline')):
            with self.subTest(mode=mode):
                s, _, pump, _ = self.make()
                s.now = now
                if mode == 'stop':
                    pump.stopping, pump.stop_deadline = True, boundary
                calls = []
                def delayed(count, *, deadline):
                    calls.append((count, deadline))
                    s.now += delay
                    return b'late'
                s.read_binary = delayed
                with self.assertRaisesRegex(RuntimeError, failure):
                    pump.read()
                self.assertEqual(calls, [(256, min(now + live.NATIVE_READ_IPC_SECONDS, boundary))])
                self.assertEqual(s.rx.getvalue(), b'late')
                self.assertEqual(pump.until, live.HOST_LEASE_SECONDS)
                faults = [value for name, value in s.events if name == ('live-read-fault',)]
                self.assertEqual(len(faults), 1)
                self.assertEqual(faults[0]['deadline'], calls[0][1])

    def test_late_native_payload_is_retained_with_last_request_timing(self):
        s, _, pump, _ = self.make()
        trace = {'request': 'R/256', 'thread_id': 7, 'phases': {'read-reply-body': {'bytes': 3}}}
        s.last_read_trace = trace
        def delayed(count, *, deadline):
            s.now = deadline + .01
            return b'abc'
        s.read_binary = delayed
        with self.assertRaisesRegex(RuntimeError, 'late live read'):
            pump.read()
        self.assertEqual(s.rx.getvalue(), b'abc')
        faults = [value for name, value in s.events if name == ('live-read-fault',)]
        self.assertEqual(len(faults), 1)
        self.assertEqual(faults[0]['native_timing'], trace)

    def test_native_read_exception_records_failed_rpc_once_without_retry(self):
        s, _, pump, _ = self.make()
        pump.last_read = {'started': -1, 'returned': -.5, 'bytes': 2}
        trace = {'request': 'R/256', 'thread_id': 7, 'phases': {'native-read': {'reads': 1}}}
        s.last_read_trace = trace
        calls = []
        def fails(count, *, deadline):
            calls.append((count, deadline))
            s.now += .4
            raise c.ConsoleError('Windows serial adapter deadline; target state unknown')
        s.read_binary = fails
        with self.assertRaisesRegex(c.ConsoleError, 'adapter deadline'):
            pump.read()
        self.assertEqual(len(calls), 1)
        self.assertEqual(s.events[-1][0], ('live-read-fault',))
        record = s.events[-1][1]
        self.assertEqual((record['request'], record['started'], record['deadline'], record['returned']),
                         ('R/256', 0, 2, .4))
        self.assertEqual(record['previous_last_read'], pump.last_read)
        self.assertEqual(record['native_timing'], trace)
        self.assertEqual(s.rx.getvalue(), b'')

    def test_complete_console_writer_uses_one_lease_bounded_call(self):
        from src.nand2linux.tools import n2l_workbench_wire as f
        s = FakeSession(); s.live_state = {'write_uncertain': False}
        pump = live.Pump(s, 0xa5a5a5a5a5a5a5a5, live.Controls(), lambda *a: None, version=2)
        frame = f.Request(f.Operation.CHUNK, 1, 0, b'\xa5'*85).frame(pump.owner, 1, 2)
        encoded = frame.encode(); calls = []
        pump.until = 5.5
        def native(data, *, deadline):
            calls.append((data, deadline))
            s.now += len(data)*.0028 + data.count(b'\xa5')*.02
            return len(data)
        def forbidden(*a, **kw): raise AssertionError('split binary writer used')
        s.write_console = native; s.write_binary = forbidden
        pump.send(frame)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], encoded)
        self.assertEqual(calls[0][1], min(5.5, .5+encoded.count(b'\xa5')*.02+2))
        self.assertEqual(s.tx.getvalue(), encoded)
        self.assertEqual(pump.last_write['count'], 128)
        self.assertFalse(s.live_state['write_uncertain'])

    def test_native_receipt_has_separate_headroom_but_remains_lease_bounded(self):
        frame = w.Frame(w.INPUT, 1, 1, total=1, data=b'x')
        s, _, pump, _ = self.make()
        s.live_state = {'write_uncertain': False}
        calls = []
        def native(data, *, deadline):
            calls.append((data, deadline))
            s.now += .8  # native write can finish in .5s; WSL reply arrives later
            return len(data)
        s.write_console = native
        pump.send(frame)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], .5+frame.encode().count(b'\xa5')*.02+2)
        self.assertEqual(s.tx.getvalue(), frame.encode())
        self.assertFalse(s.live_state['write_uncertain'])
        self.assertEqual(pump.until, 6)

        # At a lease edge the host must not admit a native write merely because
        # its wire budget fits; the receipt also needs bounded authority.
        s, _, pump, _ = self.make()
        s.live_state = {'write_uncertain': False}
        s.now = 3.51
        s.write_console = lambda *a, **kw: self.fail('no native write admitted')
        with self.assertRaisesRegex(RuntimeError, 'lease headroom'):
            pump.send(frame)
        self.assertFalse(s.live_state['write_uncertain'])
        self.assertEqual(s.tx.getvalue(), b'')

    def test_native_queued_frame_waits_for_full_wire_plus_receipt_headroom(self):
        s, _, pump, _ = self.make()
        s.write_console = lambda *a, **kw: self.fail('not sent by headroom check')
        pump.until = live.MAX_FRAME_WITH_REPLY_SECONDS
        self.assertFalse(pump.write_headroom())
        pump.until = live.MAX_FRAME_WITH_REPLY_SECONDS+live.NATIVE_ADMISSION_MARGIN_SECONDS
        self.assertTrue(pump.write_headroom())

    def test_complete_console_writer_retains_count_on_short_or_native_late(self):
        for mode in ('short', 'native-late', 'host-late', 'exception', 'bool'):
            with self.subTest(mode=mode):
                s, _, pump, _ = self.make(); s.live_state = {'write_uncertain': False}
                frame = w.Frame(w.INPUT, 1, 1, total=3, data=b'a\xa5z')
                encoded = frame.encode(); calls = []
                def native(data, *, deadline):
                    calls.append(data)
                    if mode == 'exception': raise OSError('native receipt unknown')
                    if mode == 'host-late': s.now = deadline
                    s.wire_fault = mode == 'native-late'
                    return True if mode == 'bool' else len(data)-(mode == 'short')
                s.write_console = native
                with self.assertRaises((RuntimeError, OSError)): pump.send(frame)
                count = 0 if mode in ('exception', 'bool') else len(encoded)-(mode == 'short')
                self.assertEqual(s.tx.getvalue(), encoded[:count])
                self.assertEqual(pump.last_write['count'], count)
                self.assertTrue(s.live_state['write_uncertain'])
                self.assertEqual(len(calls), 1)

    def test_console_a5_gaps_preserve_complete_binary_frames_on_both_transports(self):
        from src.nand2linux.tools import n2l_workbench_wire as f
        for native in (False, True):
            for payload in (b'x'*85, b'x'*42+b'\xa5'+b'x'*42, b'\xa5'*85):
                with self.subTest(native=native, payload=payload[:4]):
                    s = FakeSession(); s.live_state = {'write_uncertain': False}
                    owner = 0xa5a5a5a5a5a5a5a5
                    pump = live.Pump(s, owner, live.Controls(), lambda *a: None, version=2)
                    frame = f.Request(f.Operation.CHUNK, 1, 0, payload).frame(owner, 1, 2)
                    encoded = frame.encode(); self.assertEqual(len(encoded), 128)
                    calls = []
                    def write(data, **kwargs):
                        calls.append((s.now, data, kwargs.get('deadline')))
                        s.now += len(data)*.0005
                        return len(data)
                    if native: s.write_binary = write
                    else: s.write = write
                    pump.send(frame)
                    self.assertEqual(s.tx.getvalue(), encoded)
                    self.assertEqual(w.Frame.decode(s.tx.getvalue(), owner, version=2), frame)
                    self.assertFalse(s.live_state['write_uncertain'])
                    self.assertEqual(pump.last_write['count'], 128)
                    self.assertEqual(b''.join(x[1] for x in calls), encoded)
                    for first, second in zip(calls, calls[1:]):
                        self.assertEqual(first[1][-1], 0xa5)
                        self.assertGreaterEqual(second[0]-first[0]-len(first[1])*.0005,
                                                live.CONSOLE_A5_GAP-1e-12)
                    if native:
                        self.assertTrue(all(0 < end-at <= .5+1e-12 for at, _, end in calls))
                    self.assertLess(s.now, live.MAX_FRAME_SECONDS)

    def test_no_a5_is_one_write_and_final_crc_a5_keeps_gap_before_delimiter(self):
        for trailing in (False, True):
            s, _, pump, _ = self.make()
            frame = next(w.Frame(w.LEASE, 1, seq) for seq in range(1, 65536)
                         if (w.Frame(w.LEASE, 1, seq).encode()[-2] == 0xa5
                             if trailing else b'\xa5' not in w.Frame(w.LEASE, 1, seq).encode()))
            calls = []
            def write(data, *, deadline):
                calls.append((s.now, data, deadline))
                s.now += len(data)*.0005
                return len(data)
            s.write_binary = write
            pump.send(frame)
            encoded = frame.encode()
            self.assertEqual(s.tx.getvalue(), encoded)
            self.assertEqual(pump.last_write['count'], len(encoded))
            self.assertAlmostEqual(s.now, len(encoded)*.0005 +
                                   encoded.count(b'\xa5')*live.CONSOLE_A5_GAP)
            if not trailing: self.assertEqual(len(calls), 1)

    def test_a5_split_retains_prefix_and_uncertainty_on_failure(self):
        for failure in ('short', 'late', 'exception'):
            with self.subTest(failure=failure):
                s, controls, pump, events = self.make()
                s.live_state = {'write_uncertain': False}
                frame = w.Frame(w.INPUT, 1, 1, total=3, data=b'a\xa5z')
                encoded = frame.encode(); first = encoded.index(0xa5)+1
                calls = []
                def write(data, *, deadline):
                    calls.append(data)
                    if len(calls) == 1: return len(data)
                    if failure == 'exception': raise OSError('native write uncertain')
                    if failure == 'late': s.now = deadline; return len(data)
                    return len(data)-1
                s.write_binary = write
                with self.assertRaises((RuntimeError, OSError)): pump.send(frame)
                expected = first if failure == 'exception' else len(encoded)-(failure == 'short')
                self.assertEqual(s.tx.getvalue(), encoded[:expected])
                self.assertEqual(pump.last_write['count'], expected)
                self.assertTrue(s.live_state['write_uncertain'])
                self.assertEqual(len(calls), 2)

    def test_a5_gap_cannot_extend_existing_lease(self):
        s, controls, pump, events = self.make()
        frame = w.Frame(w.INPUT, 1, 1, total=2, data=b'\xa5z')
        pump.until = .01
        with self.assertRaisesRegex(RuntimeError, 'gap deadline'): pump.send(frame)
        self.assertEqual(pump.until, .01)
        self.assertEqual(s.tx.getvalue(), frame.encode()[:frame.encode().index(0xa5)+1])

    def test_late_lease_ack_does_not_revive(self):
        s,c,p,e=self.make();p.until=6;p.lease_seq=1;p.lease_sent=1;s.now=5.95
        s.read_delay=.1;s.responses=[w.Frame(w.LEASE_ACK,1,1).encode()]
        with self.assertRaisesRegex(RuntimeError,'lease uncertain'): p.read()
        self.assertEqual(p.until,6)
        self.assertTrue(s.rx.getvalue())
        with self.assertRaisesRegex(RuntimeError,'lease uncertain'): p.receive(w.Frame(w.LEASE_ACK,1,1))

    def test_delayed_lease_ack_within_guest_budget(self):
        s,c,p,e=self.make()
        p.lease_seq=1;p.lease_sent=1
        s.now=4.5  # beyond the old three-second host authority
        p.receive(w.Frame(w.LEASE_ACK,1,1))
        self.assertEqual(p.until,1+live.HOST_LEASE_SECONDS)
        self.assertLess(p.until,1+8)
        s.now=p.until
        with self.assertRaisesRegex(RuntimeError,'lease uncertain'):p.receive(w.Frame(w.LEASE_ACK,1,1))

    def test_initial_authority_starts_before_guest_launch(self):
        s,c,p,e=self.make();s.now=2
        p=live.Pump(s,1,c,lambda *a:None,initial_epoch=0)
        self.assertEqual(p.until,live.HOST_LEASE_SECONDS)
        s.now=p.until
        with self.assertRaisesRegex(RuntimeError,'lease uncertain'):p.check()

    def test_late_end_does_not_pass(self):
        s,c,p,e=self.make();p.stopping=True;p.stop_deadline=6;s.now=5.95
        s.read_delay=.1;s.responses=[w.Frame(w.END,1,total=1,data=b'\0').encode()]
        with self.assertRaisesRegex(RuntimeError,'END deadline'): p.run()

    def test_stop_final_despite_due_video_and_queued_lease_video(self):
        s,c,p,e=self.make();c.active=True;c.put(b'paste');p.keys.enqueue(b'pending')
        c.exit.set();p.video_deadline=0
        s.responses=[w.Frame(w.LEASE_ACK,1,1).encode()+
                     w.Frame(w.FULL,1,1,total=2404,data=b'x').encode()+
                     w.Frame(w.END,1,total=1,data=b'\0').encode()+b'\r\nSHELL']
        p.run()
        sent=w.Decoder(1).feed(s.tx.getvalue())
        self.assertEqual([f.kind for f in sent],[w.LEASE,w.STOP])
        self.assertEqual(s._pending,b'\r\nSHELL')
        self.assertIn(('discarded',12),e)
        discarded = next(value for name,value in s.events if name == ('live-exit-unsent',))
        self.assertEqual(discarded['data_hex'],b'pastepending'.hex())
        self.assertFalse(c.data or p.keys.pending or c.active)

    def test_lease_diagnostics_preserve_authority_and_bound_io_history(self):
        s,c,p,e=self.make();p.lease_seq=1;p.lease_sent=0
        p.send(w.Frame(w.LEASE,1,1))
        self.assertEqual(p.until,live.HOST_LEASE_SECONDS)
        self.assertEqual(s.events[-1][0],('live-lease-sent',))
        self.assertEqual(s.events[-1][1]['sequence'],1)
        s.now=.2;p.receive(w.Frame(w.LEASE_ACK,1,1))
        self.assertEqual(p.until,live.HOST_LEASE_SECONDS)
        self.assertEqual(s.events[-1][0],('live-lease-ack',))
        self.assertEqual(s.events[-1][1]['sent_at'],0)
        for _ in range(20):p.read()
        self.assertEqual(len(s.events),2)
        s.now=live.HOST_LEASE_SECONDS
        with self.assertRaisesRegex(RuntimeError,'lease uncertain'):p.check()
        name,value=s.events[-1]
        self.assertEqual(name,('live-lease-expired',))
        self.assertEqual(value['last_read']['bytes'],0)
        self.assertEqual(value['last_write']['sequence'],1)
        self.assertEqual(value['authority_until'],live.HOST_LEASE_SECONDS)
        self.assertEqual(len(w.Decoder(1).feed(s.tx.getvalue())),1)

    def test_failed_lease_write_never_records_successful_send(self):
        s,c,p,e=self.make();p.lease_seq=1;p.lease_sent=0
        s.write=lambda data:len(data)-1
        with self.assertRaisesRegex(RuntimeError,'short/late'):p.send(w.Frame(w.LEASE,1,1))
        self.assertEqual(s.events,[])
        self.assertEqual(p.until,live.HOST_LEASE_SECONDS)

    def test_valid_unchanged_grid_does_not_require_full_resync(self):
        s,c,p,e=self.make();sender=w.VideoSender(1);sender.sample(b' '*2400)
        for frame in sender.begin().frames:p.receive(frame)
        self.assertIsNone(p.video_deadline)
        p.until=10;s.now=2.1;p.lease_seq=1;p.lease_sent=2
        p.receive(w.Frame(w.LEASE_ACK,1,1))
        self.assertIsNone(p.video_deadline)
        p.receive(None)
        self.assertEqual(p.video_deadline,2.1+w.VIDEO_IMAGE_MS/1000)

    def test_crc_valid_grid_published_before_unchanged_ack(self):
        s,c,p,e=self.make();sender=w.VideoSender(1);target=b'G'*2400
        sender.sample(target);update=sender.begin()
        for frame in update.frames[:-1]:p.receive(frame)
        self.assertEqual(e,[])
        def write(data):
            self.assertEqual(e,[('grid',target)])
            self.assertIsNone(sender.base)  # publication does not ACK the sender
            e.append(('write',data))
            return len(data)
        s.write=write
        p.receive(update.frames[-1])
        ack=w.Frame.decode(s.tx.getvalue(),1)
        self.assertEqual(ack,w.Frame(w.VIDEO_ACK,1,update.seq,total=4,data=w.crc(target).to_bytes(4,'big')))
        self.assertEqual([item[0] for item in e],['grid','write'])
        self.assertFalse(p.video.stale)
        sender.ack(ack)
        self.assertEqual(sender.base,target)

    def test_late_final_fragment_cannot_clear_absolute_deadline(self):
        s,c,p,e=self.make();sender=w.VideoSender(1);sender.sample(b'V'*2400)
        update=sender.begin()
        for frame in update.frames[:-1]:p.receive(frame)
        deadline=p.video_deadline
        p.until=deadline+3;s.now=deadline
        p.receive(update.frames[-1])
        self.assertEqual(p.video_deadline,deadline)
        self.assertIsNone(p.video.base)
        self.assertEqual(s.tx.getvalue(),b'')
        self.assertTrue(p.video.stale)
        self.assertEqual(e,[('stale','video assembly deadline exceeded')])

    def test_short_or_late_video_ack_immediately_stales_retained_grid(self):
        for failure in ('short','late','exception'):
            with self.subTest(failure=failure):
                s,c,p,e=self.make();sender=w.VideoSender(1);target=b'V'*2400
                sender.sample(target);update=sender.begin()
                calls=[]
                def write(data):
                    self.assertEqual(e,[('grid',target)])
                    calls.append(data)
                    if failure=='exception':raise OSError('fake ACK transport failure')
                    if failure=='late':s.now+=.5;return len(data)
                    return len(data)-1
                s.write=write
                for frame in update.frames[:-1]:p.receive(frame)
                with self.assertRaises((RuntimeError,OSError)):p.receive(update.frames[-1])
                self.assertEqual([item[0] for item in e],['grid','stale'])
                self.assertIn('ACK failed',e[-1][1])
                self.assertEqual(p.video.base,target)
                self.assertTrue(p.video.stale)
                self.assertIsNone(sender.base)
                self.assertEqual(len(calls),1)  # never retry failed ACK

    def test_short_write_faults_no_second_send(self):
        s,c,p,e=self.make();s.write=lambda data:len(data)-1
        with self.assertRaisesRegex(RuntimeError,'short/late'):p.send(w.Frame(w.STOP,1))
        self.assertEqual(len(s.tx.getvalue()),len(w.Frame(w.STOP,1).encode())-1)

    def test_historical_171_byte_file_frame_rejected_before_write_uncertainty(self):
        from src.nand2linux.tools import n2l_workbench_wire as files
        s,c,p,e=self.make();p.version=2;s.live_state={'write_uncertain':False}
        frame=files.Request(files.Operation.CHUNK,1,128,bytes(range(128))).frame(1,1,5)
        self.assertEqual(len(frame.encode()),171)
        with self.assertRaisesRegex(w.ProtocolError,'cap128'):p.send(frame)
        self.assertEqual(s.tx.getvalue(),b'');self.assertFalse(s.live_state['write_uncertain'])

    def test_bounded_file_frame_short_or_late_remains_uncertain(self):
        from src.nand2linux.tools import n2l_workbench_wire as files
        for late in (False,True):
            s,c,p,e=self.make();p.version=2;s.live_state={'write_uncertain':False}
            frame=files.Request(files.Operation.CHUNK,1,64,bytes(64)).frame(1,1,5)
            self.assertEqual(len(frame.encode()),107)
            def write(data):
                if late:s.now+=.51
                return len(data) if late else len(data)-1
            s.write=write
            with self.assertRaisesRegex(RuntimeError,'short/late'):p.send(frame)
            self.assertTrue(s.live_state['write_uncertain'])
            self.assertEqual(len(s.tx.getvalue()),107 if late else 106)

    def test_cancel_stops_before_write(self):
        s,c,p,e=self.make();s.cancelled=True
        with self.assertRaisesRegex(RuntimeError,'cancelled'):p.send(w.Frame(w.STOP,1))
        self.assertEqual(s.tx.getvalue(),b'')

    def test_controls_limit_and_inactive_input(self):
        c=live.Controls()
        with self.assertRaises(ValueError):c.put(b'x')
        c.active=True;c.put(b'x'*4096)
        with self.assertRaises(ValueError):c.put(b'y')
        self.assertEqual(c.take(32),b'x'*32)


class CheckedToLiveTests(unittest.TestCase):
    def test_same_session_checked_launch_live_stop_and_strict_sync(self):
        class Peer(SlowIdentityShell):
            launch_accepted_at = None
            launch_first_byte_at = None
            def write(self,data):
                # A slow physical shell launch may spend >6s sending bytes
                # before the newline starts the relay. Lease authority begins
                # after that accepted newline, not before typing the command.
                if self.line.startswith(b'n2l_saved='):
                    if self.launch_first_byte_at is None:
                        self.launch_first_byte_at = self.clock.now
                    self.clock.sleep(.035)
                return super().write(data)
            def run(self,line):
                if line.startswith(b'n2l_saved='):
                    self.launch_accepted_at = self.clock.now
                    self.emit(w.Frame(w.READY,1).encode());return
                return super().run(line)
            def execute(self,cmd):return b'',b'0'
            def write_echo_credit(self,data,*,deadline):
                return self.write(data)
            def write_binary(self,data,*,deadline):
                frame=w.Frame.decode(data,1)
                self.writes.append(data)
                if frame.kind==w.LEASE:self.emit(w.Frame(w.LEASE_ACK,1,frame.seq).encode())
                elif frame.kind==w.STOP:
                    self.emit(w.Frame(w.END,1,total=1,data=b'\0').encode()+b'\r\nR85ca002a_live:0\r\n'+PROMPT)
                    self.col=len(PROMPT)
                else:raise AssertionError(frame)
                return len(data)
        clock=Clock();peer=Peer(clock)
        session=c.Session(peer,rx=io.BytesIO(),tx=io.BytesIO(),events=io.BytesIO(),clock=clock,
                          sleep=clock.sleep,prompt=PROMPT,nonce='85ca002a')
        session.sync_linux()
        data=elf();digest=hashlib.sha256(data).hexdigest();guest='/tmp/live87/relay'
        p=live.plan(c,data,digest,guest);controls=live.Controls();controls.exit.set()
        with patch.object(live.secrets,'randbits',return_value=1):
            session.live(data,digest,guest,confirmation=p['confirmation'],controls=controls,publish=lambda *x:None)
        self.assertEqual(session.status.mode,'linux')
        self.assertEqual(session.status.health,'ok')
        self.assertTrue(session.live_state['ready'] and session.live_state['stop_sent'] and session.live_state['end'])
        self.assertIn(b'livesync',session.tx.getvalue())
        self.assertAlmostEqual(peer.identity_newline-peer.identity_started, 25)
        self.assertGreater(peer.launch_first_byte_at-peer.identity_newline, 6)
        records = [__import__('json').loads(line) for line in session.ev.getvalue().splitlines()]
        first_lease = next(row for row in records if row['kind'] == 'live-lease-sent')
        self.assertGreater(peer.launch_accepted_at-peer.launch_first_byte_at, live.HOST_LEASE_SECONDS)
        self.assertGreater(first_lease['sent_at'], peer.launch_accepted_at)
        self.assertLess(first_lease['sent_at']-peer.launch_accepted_at, .1)
        self.assertGreaterEqual(first_lease['authority_until'], peer.launch_accepted_at+live.HOST_LEASE_SECONDS)
        self.assertLess(first_lease['authority_until'], peer.launch_accepted_at+live.HOST_LEASE_SECONDS+.1)

    def test_identity_failures_never_launch_or_retry(self):
        from src.nand2linux.tools import n2l_workbench_session as workbench
        for module in (live, workbench):
            for failure, reason in (('absent', 'deadline waiting'),
                                    ('short', 'short serial write'),
                                    ('late', 'write returned after deadline'),
                                    ('pacing-late', 'prelaunch write deadline'),
                                    ('identity', 'status/prompt mismatch'),
                                    ('capability', 'capability mismatch')):
                with self.subTest(consumer=module.__name__, failure=failure):
                    class Peer(SlowIdentityShell):
                        def execute(self, cmd):
                            return b'', b'0'
                    clock = Clock(); peer = Peer(clock); peer.identity_failure = failure
                    s = c.Session(peer, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                                  clock=clock, sleep=clock.sleep, prompt=PROMPT, nonce='85ca002a')
                    s.status.mode = 'linux'
                    data = elf(); digest = hashlib.sha256(data).hexdigest(); guest = '/tmp/live87/relay'
                    plan = module.plan(c, data, digest, guest)
                    controls = live.Controls() if module is live else workbench.WorkbenchControls()
                    with self.assertRaisesRegex(c.ConsoleError, reason):
                        module.run(s, data, digest, guest, plan['confirmation'], controls, lambda *a: None)
                    self.assertEqual(s.status.health, 'faulted')
                    self.assertEqual(b''.join(peer.writes).count(b'\n'), 1)
                    self.assertNotIn(b'n2l_saved=', s.tx.getvalue())
                    elapsed = clock.now - peer.identity_started
                    if failure == 'absent':
                        self.assertGreaterEqual(elapsed, 55)
                        self.assertLess(elapsed, 55.1)
                    elif failure in ('short', 'late', 'pacing-late'):
                        self.assertLess(elapsed, 30.2)
                        self.assertEqual(peer.reads, 1)  # only the pre-command drain

    def test_identity_budgets_are_confirmed_for_both_consumers(self):
        from src.nand2linux.tools import n2l_workbench_session as workbench
        data = elf(); digest = hashlib.sha256(data).hexdigest(); guest = '/tmp/live87/relay'
        for module in (live, workbench):
            plan = module.plan(c, data, digest, guest)
            self.assertEqual(plan['identity_write_seconds'], 30)
            self.assertEqual(plan['identity_reply_seconds'], 30)
            self.assertNotIn('whole_seconds', plan)
            self.assertNotIn('command_seconds', plan)
            for constant in ('IDENTITY_WRITE_SECONDS', 'IDENTITY_REPLY_SECONDS'):
                with self.subTest(consumer=module.__name__, budget=constant):
                    with patch.object(module, constant, 99):
                        self.assertNotEqual(module.plan(c, data, digest, guest)['confirmation'],
                                            plan['confirmation'])
                        controls = live.Controls() if module is live else workbench.WorkbenchControls()
                        with self.assertRaisesRegex(ValueError, 'confirmation'):
                            module.run(None, data, digest, guest, plan['confirmation'], controls, lambda *a: None)

    def test_confirmation_and_under_lock_mode_prevent_io(self):
        clock=Clock();peer=Shell(clock)
        s=c.Session(peer,rx=io.BytesIO(),tx=io.BytesIO(),events=io.BytesIO(),clock=clock,sleep=clock.sleep)
        data=elf();digest=hashlib.sha256(data).hexdigest();p=live.plan(c,data,digest,'/tmp/live87/relay')
        for confirmation,error in [('wrong',ValueError),(p['confirmation'],c.WrongMode)]:
            with self.assertRaises(error):
                s.live(data,digest,p['guest'],confirmation=confirmation,controls=live.Controls(),publish=lambda *x:None)
        self.assertEqual(peer.writes,[])


if __name__=='__main__':unittest.main()
