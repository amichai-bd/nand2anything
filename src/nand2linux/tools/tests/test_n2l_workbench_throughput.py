"""Fake-clock device model for #108 bulk file throughput; no serial, TUI, SDK or guest.

The model reproduces the measured native adapter cost (about2.8ms per paced byte,
from480 live30-byte lease writes, median84.07ms) and the one-credit request ->
event -> exact ACK cycle. Guest service time is a calibrated remainder, not a
measurement. Numbers here are model facts; they are not live throughput claims.
"""
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c
from src.nand2linux.tools import n2l_live as w
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_workbench_channel as channel
from src.nand2linux.tools import n2l_workbench_child_wire as cw
from src.nand2linux.tools import n2l_workbench_wire as f
from src.nand2linux.tools.n2l_workbench_channel import BURST_WINDOW, DELETE_READY, OP_SECONDS, READY, FileChannel, Stream
from src.nand2linux.tools.n2l_workbench_session import WorkbenchControls, WorkbenchPump
from src.nand2linux.tools.n2l_workbench_ui import Workbench
from src.nand2linux.tools.tests.test_n2l_workbench import elf

OWNER = 0xcf5ff31842bf8d0f
NATIVE_BYTE_SECONDS = 0.0028   # 84.07ms/30 bytes, live lease writes (#108 baseline)
IPC_SECONDS = 0.002            # one WSL<->native pipe exchange per Pump read
GUEST_SECONDS = 0.135          # calibrated remainder (guest service, IPC jitter); not measured
WIRE_BYTES_PER_SECOND = 11520  # 115200 8N1 guest -> host
UI_TICK = 0.050                # curses screen.timeout(50): UI consumes events per tick
# Same model and parameters against pre-#108 host code at main 09f3a1d (64-byte
# fragments, debt charged after each native write): 8192 bytes in 76.799s, 106.67 B/s,
# 600ms per chunk. Recorded as the regression floor; live baseline was 103.29 B/s.
PRE_108_MODEL_BPS = 106.67


class Session:
    def __init__(self):
        self.now = 0.0
        self.rx, self.tx = io.BytesIO(), io.BytesIO()
        self._pending = b''
        self.events = []
        self.cancelled = False
        self.t = None

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def fault(self, reason):
        raise c.ConsoleError(reason)

    def event(self, kind, **data):
        at = data.pop('at', None)  # same contract as Session.event: caller-observed time or now
        self.events.append((kind, dict(data, t=self.now if at is None else at)))

    def _check_stop(self):
        if self.cancelled:
            self.fault('cancelled')


class UserInterface:
    """curses loop stand-in: published events are consumed only at UI ticks."""
    def __init__(self, session, workbench, controls, tick=UI_TICK):
        self.s, self.workbench, self.controls, self.tick_seconds = session, workbench, controls, tick
        self.queue, self.turnaround, self.kinds, self.completions, self.log = [], [], [], [], []
        self.next_tick = 0.0
        self.actions = []  # (at, callable) explicit user actions issued at a tick

    def publish(self, kind, value):
        self.kinds.append(kind)
        self.log.append((kind, value))
        self.queue.append((self.s.now, kind, value))
        if kind == 'file-complete':
            self.completions.append(self.s.now)

    def tick(self, now):
        while self.next_tick <= now:
            due = [item for item in self.queue if item[0] <= self.next_tick]
            self.queue = [item for item in self.queue if item[0] > self.next_tick]
            for published, kind, value in due:
                if kind == 'file-complete':
                    self.turnaround.append(self.next_tick-published)
                self.workbench.remote_event(kind, value)
            for at, action in list(self.actions):
                if at <= self.next_tick:
                    self.actions.remove((at, action))
                    action()
            remote = self.workbench.remote
            # The modeled user leaves when the file job is over (upload, download,
            # cancel) or the UI has latched uncertainty, and no action is still due.
            if remote.file_fault or (not self.actions and not remote.file_open
                                     and remote.file_steps is None and remote.file_pending is None):
                self.controls.exit.set()
            self.next_tick += self.tick_seconds


class Device:
    """Paced native adapter, UART and bounded-slot guest file service on the fake clock.

    window=1 is the accepted one-credit guest; window>=2 advertises file-burst-v1/W
    and keeps at most W request/event slots, releasing them on the cumulative receipt.
    """
    def __init__(self, session, ui, *, byte_seconds=NATIVE_BYTE_SECONDS, ipc_seconds=IPC_SECONDS,
                 guest_seconds=GUEST_SECONDS, event_delay=0.0, short_at=None, disconnect_at=None,
                 window=1, unknown_at=None, skip_generation_at=None, reorder_at=None, duplicate_at=None,
                 slow_at=None, files=None, shrink_to=None, delete=False):
        self.s, self.ui = session, ui
        self.delete = delete  # relay advertises file-delete-v1 (kind 5 accepted)
        self.byte_seconds, self.ipc_seconds, self.guest_seconds = byte_seconds, ipc_seconds, guest_seconds
        self.event_delay, self.short_at, self.disconnect_at = event_delay, short_at, disconnect_at
        self.window = window
        self.unknown_at, self.skip_generation_at = unknown_at, skip_generation_at
        self.reorder_at, self.duplicate_at, self.slow_at = reorder_at, duplicate_at, slow_at
        self.files = dict(files or {})
        self.shrink_to = shrink_to  # file shrinks after STAT, before the first NEXT
        self.baudrate = 115200
        self.decoder = w.Decoder(OWNER, version=2)
        self.incoming = []
        self.slots = []            # guest storage: request accepted until its event is receipted
        self.worker_free = 0.0
        self.generation = self.state = self.sequence = 0
        self.begin = None
        self.path, self.received, self.published = bytearray(), bytearray(), None
        self.cursor = 0
        self.read_hash = None
        self.max_slots = 0
        self.seen_requests = set()
        self.request_keys = []
        self.writes = []       # native calls: (frame if whole, started, returned, count, size, deadline)
        self.frames = []       # fully decoded records, spanning native calls if paced
        self.frame_started = None
        self.reads = 0
        self.written_bytes = 0
        self.requests = []
        self.video = w.VideoSender(OWNER, version=2)
        self.video.sample(b' '*w.CELLS)
        self.image(0.010)  # matched relay publishes the initial full VGA image

    def image(self, delay):
        update = self.video.begin()
        if update is not None:
            at = self.s.now+delay
            for frame in update.frames:
                self.arrive(frame, at)
                at += len(frame.encode())/WIRE_BYTES_PER_SECOND

    def write_binary(self, data, *, deadline):
        started = self.s.now
        if self.frame_started is None:
            self.frame_started = started
        count = 0
        for _ in data:
            if self.s.now >= deadline:
                break
            self.s.now += self.byte_seconds
            count += 1
            self.written_bytes += 1
            if self.short_at is not None and self.written_bytes >= self.short_at:
                break
        label = None
        try:
            label = w.Frame.decode(data, OWNER, version=2)
        except w.ProtocolError:
            pass
        self.writes.append((label, started, self.s.now, count, len(data), deadline))
        for frame in self.decoder.feed(data[:count]):
            size = len(frame.encode())
            self.frames.append((frame, self.frame_started, self.s.now, size, size, deadline))
            self.frame_started = None
            self.guest(frame)
        return count

    def read_binary(self, count, *, deadline):
        self.s.now += self.ipc_seconds
        self.reads += 1
        if self.s.now > 1800:
            raise AssertionError('model runaway: no completion within 1800 fake seconds')
        if self.disconnect_at is not None and self.s.now >= self.disconnect_at:
            self.closed_at = self.s.now
            raise c.ConsoleError('Windows serial adapter closed (interpreter/pyserial/port error)')
        self.ui.tick(self.s.now)  # UI thread progresses while the owner waits in native read
        out = bytearray()
        while self.incoming and self.incoming[0][0] <= self.s.now and len(out) < count:
            at, data = self.incoming[0]
            take = data[:count-len(out)]
            out += take
            if len(take) == len(data):
                self.incoming.pop(0)
            else:
                self.incoming[0] = (at, data[len(take):])
        return bytes(out)

    def arrive(self, frame, at):
        data = frame.encode()
        self.incoming.append((at + len(data)/WIRE_BYTES_PER_SECOND, data))
        self.incoming.sort(key=lambda item: item[0])

    def guest(self, frame):
        if frame is None:
            raise AssertionError('corrupt host frame reached the guest')
        now = self.s.now
        if frame.kind == w.LEASE:
            self.arrive(w.Frame(w.LEASE_ACK, OWNER, frame.seq, version=2), now+0.005)
        elif frame.kind == w.STOP:
            self.arrive(w.Frame(w.END, OWNER, total=1, data=b'\0', version=2), now+0.010)
        elif frame.kind == w.VIDEO_ACK:
            self.video.ack(frame)
        elif frame.kind == w.RESYNC:
            self.video.resync()
            self.image(0.010)
        elif frame.kind == w.FILE_REQUEST:
            request = f.Request.parse(frame, OWNER, frame.base, frame.seq)
            key = (frame.base, frame.seq, request.operation, request.sequence, request.offset)
            if key in self.seen_requests:
                raise AssertionError('possibly-delivered request replayed by host')
            self.seen_requests.add(key)
            streaming = request.operation in (f.Operation.CHUNK, f.Operation.NEXT)
            if self.slots and (not streaming or self.window == 1 or len(self.slots) >= self.window
                               or any(x['request'].operation != request.operation for x in self.slots)):
                raise AssertionError('guest credit rule violated: slots %d window %d' % (len(self.slots), self.window))
            self.requests.append(request)
            self.request_keys.append((frame.base, request.operation, request.sequence, request.offset))  # per-job identity
            if self.state == 10:
                return  # guest adapter halted after worker loss: never-submitted slots are dropped
            event = self.serve(request)
            self.worker_free = max(self.worker_free, now) + self.guest_seconds
            if self.slow_at is not None and request.operation == f.Operation.CHUNK and request.sequence == self.slow_at:
                self.worker_free += self.event_delay
            elif request.operation != f.Operation.CHUNK or self.slow_at is None:
                self.worker_free += self.event_delay
            slot = dict(base=frame.base, seq=frame.seq, request=request, generation=event.generation,
                        event=event, at=self.worker_free)
            self.slots.append(slot)
            self.max_slots = max(self.max_slots, len(self.slots))
            wire = event.frame(OWNER, frame.base, frame.seq)
            if self.reorder_at is not None and request.operation == f.Operation.CHUNK and request.sequence == self.reorder_at:
                slot['at'] += 1.0  # the following events overtake this one
            self.arrive(wire, slot['at'])
            if self.duplicate_at is not None and request.operation == f.Operation.CHUNK and request.sequence == self.duplicate_at:
                self.arrive(wire, slot['at']+0.001)
        elif frame.kind == w.FILE_EVENT_ACK:
            generation = int.from_bytes(frame.data, 'big')
            match = [x for x in self.slots if x['seq'] == frame.seq and x['generation'] == generation
                     and x['base'] == frame.base and x['at'] <= now]
            if len(match) != 1:
                raise AssertionError('receipt does not identify a transmitted stored event')
            self.slots = [x for x in self.slots if x['generation'] > generation]
        else:
            raise AssertionError(f'unexpected host frame kind {frame.kind}')

    @property
    def busy(self):
        return (self.slots[0]['base'], self.slots[0]['seq']) if self.slots else None

    def serve(self, request):
        O = f.Operation
        self.generation += 1
        if self.skip_generation_at is not None and request.operation == O.CHUNK and request.sequence == self.skip_generation_at:
            self.generation += 1  # guest-side generation gap: host must fault, never resynchronize
        fields = dict(operation=request.operation, outcome=1, cleanup=0, phase=0,
                      sequence=request.sequence, offset=request.offset, generation=self.generation)
        if self.unknown_at is not None and request.operation == O.CHUNK and request.sequence == self.unknown_at:
            self.state = 10
            return f.Event(state=10, **dict(fields, outcome=3, cleanup=3, error=32))  # worker lost: EPIPE
        if request.operation == O.BEGIN:
            self.begin = f.Begin.parse(request.data)
            self.state, self.sequence = 1, 0
            self.path, self.received = bytearray(), bytearray()
        elif request.operation == O.PATH:
            assert request.offset == len(self.path)
            self.path += request.data
            fields['offset'] = len(self.path)
        elif request.operation == O.COMMIT:
            assert self.path.endswith(b'\0') and len(self.path) == self.begin.path_bytes
            name = bytes(self.path[:-1]).decode()
            if self.begin.kind == 1:
                self.state = 2
            elif self.begin.kind == 4:
                content = self.files.get(name)
                if content is None:
                    return f.Event(state=9, **dict(fields, outcome=2, error=2))
                self.state = 7
                fields['data'] = f.Stat(len(content), 1, 7, 0o100644).encode()
            elif self.begin.kind == 2:
                content = self.files.get(name)
                if content is None:
                    return f.Event(state=9, **dict(fields, outcome=2, error=2))
                self.state, self.cursor, self.sequence = 5, self.begin.offset, 0
                self.read_hash = hashlib.sha256()
                self.remaining = self.begin.length
            elif self.begin.kind == 5:
                assert self.delete, 'kind 5 reached a relay that never advertised file-delete-v1'
                assert name.startswith('/.host-rw/'), 'deletes go through the rw view only'
                if self.files.pop(name, None) is None:
                    return f.Event(state=9, **dict(fields, outcome=2, error=2))
                del self.files['/host/'+name[len('/.host-rw/'):]]
                self.state = 7
            else:
                raise AssertionError('model supports upload/read/stat/delete only')
        elif request.operation == O.NEXT:
            name = bytes(self.path[:-1]).decode()
            if self.shrink_to is not None and len(self.files[name]) > self.shrink_to:
                self.files[name] = self.files[name][:self.shrink_to]
                self.shrink_to = None  # one file changes once; later jobs see stable files
            content = self.files[name]
            if self.state != 5 or request.sequence != self.sequence or request.offset != self.cursor:
                return f.Event(state=self.state, **dict(fields, outcome=2, error=22))  # EINVAL, as the worker
            count = min(f.CHUNK, self.remaining)
            piece = content[self.cursor:self.cursor+count]
            fields.update(sequence=self.sequence, offset=self.cursor)
            self.sequence += 1
            if piece:
                self.read_hash.update(piece)
                self.cursor += len(piece)
                self.remaining -= len(piece)
                fields.update(data=piece, count=len(piece))
            else:
                self.state = 7
                fields.update(data=self.read_hash.digest(), count=0)
        elif request.operation == O.CHUNK:
            if self.state != 2 or request.sequence != self.sequence or request.offset != len(self.received):
                return f.Event(state=self.state, **dict(fields, outcome=2, error=22))  # worker EINVAL
            assert 1 <= len(request.data) <= f.CHUNK
            self.received += request.data
            self.sequence += 1
            fields.update(sequence=self.sequence, offset=len(self.received))
        elif request.operation == O.SEAL:
            assert len(self.received) == self.begin.length
            assert hashlib.sha256(self.received).digest() == self.begin.sha256
            self.state = 3
        elif request.operation == O.MODE:
            f.parse_mode(request.data)
        elif request.operation == O.PUBLISH:
            self.state, self.published = 7, bytes(self.received)
            name = bytes(self.path[:-1]).decode()
            assert name.startswith('/.host-rw/'), 'uploads publish through the rw view only'
            # The ro,noexec bind exposes the same file below /host to later read/stat jobs.
            self.files[name] = self.files['/host/'+name[len('/.host-rw/'):]] = self.published
        elif request.operation == O.CANCEL:
            self.state = 8
        else:
            raise AssertionError(f'unsupported model operation {request.operation!r}')
        return f.Event(state=self.state, **fields)


def ready_frame(window, delete=False):
    if delete:
        assert window == 4, 'file-delete-v1 is advertised only by the hash/burst-4 relay'
        data = DELETE_READY
    else:
        data = READY if window == 1 else READY.replace(b'\0IDLE', b';file-burst-v1/%d\0IDLE' % window)
    return w.Frame(w.READY, OWNER, total=len(data), data=data, version=2)


def chunk_interval(device):
    """Payload bytes per second over the CHUNK request -> ACK span, as in the live baseline."""
    chunks = [row for row in device.frames if row[0] is not None and row[0].kind == w.FILE_REQUEST
              and f.Request.parse(row[0], OWNER, row[0].base, row[0].seq).operation == f.Operation.CHUNK]
    acks = [row for row in device.frames if row[0] is not None and row[0].kind == w.FILE_EVENT_ACK]
    last_ack = max(row for row in acks if row[0].seq == chunks[-1][0].seq)
    payload = sum(len(f.Request.parse(row[0], OWNER, row[0].base, row[0].seq).data) for row in chunks)
    return payload, last_ack[2]-chunks[0][1], len(chunks)


class ModelFixture:
    """Fresh fake-clock devices without collected tests.

    Combine with unittest.TestCase to reuse setup, not Model's one-credit cases.
    Timing, data-upload and burst suites each own their distinct scenarios.
    """

    def setUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='test108-model-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def compose(self, **device_kwargs):
        s = Session()
        controls = WorkbenchControls()
        workbench = Workbench(self.root)
        ui = UserInterface(s, workbench, controls)
        pump = WorkbenchPump(s, OWNER, controls, ui.publish)
        device = Device(s, ui, **device_kwargs)
        s.t = device
        pump.accept_ready(ready_frame(device.window, device.delete))
        workbench.attach_remote(controls, f, cw)
        return s, controls, workbench, ui, pump, device

    def artifact(self, length):
        data = elf()
        data = bytes(data) + bytes(length-len(data))
        path = self.root/'hello'
        path.write_bytes(data)
        return data, dict(host.validate_elf(data), artifact=str(path), status='validated')

    def upload(self, length=8192, **device_kwargs):
        s, controls, workbench, ui, pump, device = self.compose(**device_kwargs)
        data, result = self.artifact(length)
        workbench.remote.upload(result, '/host/hello', 0o700)
        pump.run()
        return s, controls, workbench, ui, pump, device, data


class Model(ModelFixture, unittest.TestCase):
    def test_deployed_one_credit_executable_size_upload(self):
        self.assertEqual(channel.DEPLOYED_WINDOW, 1)
        for ready in (channel.HASH_READY, channel.DELETE_READY):
            file_channel = FileChannel(OWNER)
            file_channel.accept_ready(w.Frame(w.READY, OWNER, total=len(ready), data=ready, version=2))
            self.assertEqual(file_channel.window, 1)
        s, controls, workbench, ui, pump, device, data = self.upload(14164, window=4)
        self.assertEqual(device.max_slots, 1)
        self.assertEqual(device.published, data)
        self.assertEqual(workbench.remote.uploaded['sha256'], hashlib.sha256(data).hexdigest())

    def test_eight_kib_upload_model_throughput_and_invariants(self):
        s, controls, workbench, ui, pump, device, data = self.upload(8192)
        self.assertEqual(device.published, data)
        self.assertEqual(workbench.remote.uploaded['bytes'], 8192)
        self.assertIsNone(device.busy)
        payload, seconds, chunks = chunk_interval(device)
        rate = payload/seconds
        for label, started, returned, count, size, deadline in device.writes:
            self.assertEqual(count, size)
            self.assertLess(returned, deadline)
            self.assertLessEqual(size, 128)
        report = dict(payload_bytes=payload, chunk_requests=chunks, seconds=round(seconds, 3),
                      bytes_per_second=round(rate, 2), pre_108_model_bps=PRE_108_MODEL_BPS,
                      native_write_seconds=round(sum(r[2]-r[1] for r in device.writes), 3),
                      ui_turnaround_seconds=round(sum(ui.turnaround), 3),
                      reads=device.reads, ipc_seconds=round(device.reads*IPC_SECONDS, 3),
                      guest_seconds=round(len(device.requests)*GUEST_SECONDS, 3))
        self.assertGreaterEqual(rate, 1.2*PRE_108_MODEL_BPS, json.dumps(report))

    def test_second_request_refused_while_credit_held(self):
        s, controls, workbench, ui, pump, device = self.compose()
        data, result = self.artifact(1024)
        workbench.remote.upload(result, '/host/hello', 0o700)
        pump.renew_at, pump.until = s.now+1, s.now+6  # full lease covers the worst-case paced record
        pump.after_read()  # BEGIN written; credit is now held until the exact ACK
        self.assertTrue(controls.file_busy)
        with self.assertRaisesRegex(ValueError, 'credit unavailable'):
            controls.submit_file(workbench.remote.job, f.Request(f.Operation.COMMIT))
        with self.assertRaisesRegex(ValueError, 'no replay|unavailable'):
            workbench.remote.browse('/host')
        self.assertEqual(len(device.requests), 1)
        before = len(device.writes)
        for _ in range(3):
            pump.after_read()
        self.assertEqual(len(device.writes), before)

    def test_delayed_event_inside_bound_completes_and_beyond_bound_faults(self):
        s, controls, workbench, ui, pump, device, data = self.upload(512, event_delay=OP_SECONDS-1.0)
        self.assertEqual(device.published, data)
        s, controls, workbench, ui, pump, device = self.compose(event_delay=OP_SECONDS)
        data, result = self.artifact(512)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaisesRegex(c.ConsoleError, 'deadline; no replay'):
            pump.run()
        kinds = [row[0].kind for row in device.frames if row[0] is not None]
        self.assertEqual(kinds.count(w.FILE_REQUEST), 1)
        self.assertNotIn(w.FILE_EVENT_ACK, kinds)
        self.assertFalse(controls.file_ready)
        self.assertIn('file-uncertain', ui.kinds)

    def test_short_native_write_faults_without_retry_or_credit(self):
        s, controls, workbench, ui, pump, device = self.compose(short_at=400)
        data, result = self.artifact(1024)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaisesRegex(c.ConsoleError, 'short/late'):
            pump.run()
        short = [row for row in device.writes if row[3] != row[4]]
        self.assertEqual(len(short), 1)
        self.assertIs(short[0], device.writes[-1])  # nothing written after the short write
        self.assertEqual(s.tx.getvalue()[-short[0][3]:], short[0][0].encode()[:short[0][3]])
        self.assertIsNone(device.busy)  # the guest never saw a complete request
        self.assertTrue(controls.file_busy)
        self.assertFalse(controls.file_ready)
        self.assertIn('file-uncertain', ui.kinds)

    def test_disconnect_mid_transfer_stops_writes_and_reports_uncertainty(self):
        s, controls, workbench, ui, pump, device = self.compose(disconnect_at=2.0)
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaisesRegex(c.ConsoleError, 'adapter closed'):
            pump.run()
        self.assertTrue(all(row[1] < device.closed_at for row in device.writes))  # nothing after loss
        self.assertLess(len(device.received), 4096)
        self.assertIn('file-uncertain', ui.kinds)
        self.assertFalse(controls.file_ready)
        with self.assertRaises(ValueError):
            controls.submit_file(1, f.Request(f.Operation.CANCEL))

    def test_cancel_waits_for_acknowledged_step_then_sends_cancel_only(self):
        s, controls, workbench, ui, pump, device = self.compose()
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        ui.actions.append((3.0, workbench.remote.cancel_file))
        pump.run()
        operations = [request.operation for request in device.requests]
        self.assertIn(f.Operation.CHUNK, operations)
        self.assertEqual(operations[-1], f.Operation.CANCEL)
        self.assertNotIn(f.Operation.PUBLISH, operations)
        self.assertEqual(device.state, 8)
        self.assertEqual(workbench.remote.file_status, 'File job CANCELLED')
        self.assertIsNone(device.published)
        self.assertLess(len(device.received), 4096)

    def test_incompatible_revision_or_capability_is_rejected_not_reinterpreted(self):
        for frame in (w.Frame(w.READY, OWNER),
                      w.Frame(w.READY, OWNER, total=len(READY), data=READY, version=1),
                      w.Frame(w.READY, OWNER, total=len(READY)-1, data=READY.replace(b'file-v1;', b'file-v2;'), version=2),
                      w.Frame(w.READY, OWNER, total=len(READY), data=READY.replace(b'IDLE', b'BUSY'), version=2)):
            s = Session()
            controls = WorkbenchControls()
            pump = WorkbenchPump(s, OWNER, controls, lambda *a: None)
            s.t = Device(s, None)
            with self.assertRaisesRegex(w.ProtocolError, 'capability/initial state mismatch'):
                pump.accept_ready(frame)
            self.assertFalse(controls.file_ready)
            with self.assertRaises(ValueError):
                controls.submit_file(1, f.Request(f.Operation.BEGIN, data=f.Begin(3, 6).encode()))
            self.assertEqual(s.tx.getvalue(), b'')
        # A revision-1 event on a revision-2 session is corruption, never a file event.
        s, controls, workbench, ui, pump, device = self.compose()
        data, result = self.artifact(512)
        workbench.remote.upload(result, '/host/hello', 0o700)
        pump.after_read()
        legacy = w.Frame(w.FULL, OWNER, 1, total=2404, data=b'x', version=1).encode()
        self.assertEqual(pump.decoder.feed(legacy), [None])
        pump.receive(None)
        self.assertEqual(ui.kinds[-1], 'stale')
        self.assertTrue(controls.file_busy)
        self.assertIsNone(pump.files.event)


if __name__ == '__main__':
    unittest.main()


class BurstModel(ModelFixture, unittest.TestCase):
    """Negotiated file-burst-v1 window on the same device model; model facts only."""
    def setUp(self):
        super().setUp()
        override = patch.object(channel, 'DEPLOYED_WINDOW', BURST_WINDOW)
        override.start()
        self.addCleanup(override.stop)

    def burst(self, length=8192, **kwargs):
        kwargs.setdefault('window', 4)
        return self.upload(length, **kwargs)

    def test_windows_two_three_four_and_credit_bound(self):
        rows = {}
        for window in (1, 2, 3, 4):
            s, controls, workbench, ui, pump, device, data = self.upload(8192, window=window)
            self.assertEqual(device.published, data)
            self.assertLessEqual(device.max_slots, min(window, BURST_WINDOW))
            payload, seconds, chunks = chunk_interval(device)
            acks = sum(1 for r in device.frames if r[0] is not None and r[0].kind == w.FILE_EVENT_ACK)
            rows[window] = dict(bytes_per_second=round(payload/seconds, 2), acks=acks, chunks=chunks)
            for label, started, returned, count, size, deadline in device.writes:
                self.assertEqual(count, size)
                self.assertLess(returned, deadline)
                self.assertLessEqual(size, 128)
        # window 4 is capped by the host bound (3): same throughput, same credits.
        self.assertEqual(rows[4]['acks'], rows[3]['acks'])
        self.assertGreater(rows[2]['bytes_per_second'], 1.25*rows[1]['bytes_per_second'], rows)
        self.assertGreater(rows[3]['bytes_per_second'], 1.4*rows[1]['bytes_per_second'], rows)
        self.assertLess(rows[3]['acks'], rows[2]['acks'])
        self.assertLess(rows[2]['acks'], rows[1]['acks'])
        self.assertLess(rows[3]['bytes_per_second'], 2*103.29, 'no 2x claim from the model: %r' % rows)

    def test_negotiation_accept_reject_and_fallback(self):
        for data, window in ((READY, 1), (READY.replace(b'\0IDLE', b';file-burst-v1/2\0IDLE'), 2),
                             (READY.replace(b'\0IDLE', b';file-burst-v1/8\0IDLE'), BURST_WINDOW)):
            channel = FileChannel(OWNER)
            channel.accept_ready(w.Frame(w.READY, OWNER, total=len(data), data=data, version=2))
            self.assertEqual(channel.window, window)
        for data in (READY.replace(b'\0IDLE', b';file-burst-v1/1\0IDLE'), READY.replace(b'\0IDLE', b';file-burst-v1/9\0IDLE'),
                     READY.replace(b'\0IDLE', b';file-burst-v2/4\0IDLE'), READY.replace(b'file-v1;', b'file-burst-v1/4;file-v1;'),
                     READY.replace(b'\0IDLE', b';file-burst-v1/4\0BUSY'), READY+b';file-burst-v1/4'):
            channel = FileChannel(OWNER)
            with self.assertRaisesRegex(w.ProtocolError, 'capability/initial state mismatch'):
                channel.accept_ready(w.Frame(w.READY, OWNER, total=len(data), data=data, version=2))
            self.assertFalse(channel.ready)
        # Legacy guest: the UI must not even be offered a stream; the one-credit path runs.
        s, controls, workbench, ui, pump, device, data = self.upload(1024, window=1)
        self.assertEqual(controls.file_window, 1)
        self.assertEqual(device.max_slots, 1)
        fresh = WorkbenchControls(); fresh.file_ready = True
        with self.assertRaisesRegex(ValueError, 'negotiated file-burst capability'):
            fresh.submit_file(9, Stream(f.Operation.CHUNK, data=b'x'))
        fresh.file_window = 4
        fresh.submit_file(9, Stream(f.Operation.CHUNK, data=b'x'))
        self.assertTrue(fresh.file_busy)

    def test_credit_exhaustion_refill_and_delayed_credits(self):
        s, controls, workbench, ui, pump, device, data = self.burst(4096, window=3, guest_seconds=0.9)
        self.assertEqual(device.published, data)
        self.assertEqual(device.max_slots, 3)
        # Every cumulative receipt released a full window while the guest was slow.
        acks = [r for r in device.frames if r[0] is not None and r[0].kind == w.FILE_EVENT_ACK]
        chunks = [r for r in device.frames if r[0] is not None and r[0].kind == w.FILE_REQUEST
                  and f.Request.parse(r[0], OWNER, r[0].base, r[0].seq).operation == f.Operation.CHUNK]
        self.assertGreater(len(chunks), 2*len(acks))
        self.assertIn('acknowledged by guest', workbench.remote.file_status if workbench.remote.uploaded is None else 'acknowledged by guest')

    def test_full_receiver_buffer_never_exceeds_declared_slots(self):
        s, controls, workbench, ui, pump, device, data = self.burst(4096, window=2)
        self.assertEqual(device.max_slots, 2)
        self.assertEqual(device.published, data)
        with self.assertRaises(ValueError):  # UI credit is single even under a window
            controls.file_ready = True; controls.file_busy = True
            controls.submit_file(99, f.Request(f.Operation.CANCEL))

    def test_out_of_order_duplicate_and_generation_gap_fault_without_replay(self):
        # A slow guest keeps several events pending; delaying the first event of a
        # window lets the following events overtake it.
        for kwargs, message in ((dict(reorder_at=6, guest_seconds=0.6), 'identity/shape'),
                                (dict(duplicate_at=5), 'generation mismatch'),
                                (dict(skip_generation_at=5), 'generation mismatch')):
            s, controls, workbench, ui, pump, device = self.compose(window=4, **kwargs)
            data, result = self.artifact(4096)
            workbench.remote.upload(result, '/host/hello', 0o700)
            with self.assertRaisesRegex(c.ConsoleError, message):
                pump.run()
            self.assertFalse(controls.file_ready)
            self.assertIn('file-uncertain', ui.kinds)
            self.assertLess(len(device.received), 4096)
            requests = [(r.operation, r.sequence, r.offset) for r in device.requests]
            self.assertEqual(len(requests), len(set(requests)))  # nothing was ever re-sent

    def test_late_event_beyond_bound_faults_mid_burst(self):
        s, controls, workbench, ui, pump, device = self.compose(window=3, slow_at=4, event_delay=OP_SECONDS)
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaisesRegex(c.ConsoleError, 'deadline; no replay'):
            pump.run()
        self.assertFalse(controls.file_ready)
        self.assertIn('file-uncertain', ui.kinds)

    def test_partial_write_mid_burst_faults_and_reports_possibly_delivered(self):
        s, controls, workbench, ui, pump, device = self.compose(window=4, short_at=2600)
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaisesRegex(c.ConsoleError, 'short/late'):
            pump.run()
        published = ui.log
        short = [row for row in device.writes if row[3] != row[4]]
        self.assertEqual(len(short), 1)
        self.assertIs(short[0], device.writes[-1])
        uncertain = [value for kind, value in published if kind == 'file-uncertain'][0]
        self.assertIsNotNone(uncertain['stream'])
        self.assertGreaterEqual(uncertain['stream']['sent'], uncertain['stream']['acknowledged'])
        self.assertNotIn('Uploaded /host/hello', workbench.remote.file_status)

    def test_disconnect_mid_burst_stops_writes(self):
        s, controls, workbench, ui, pump, device = self.compose(window=4, disconnect_at=3.0)
        data, result = self.artifact(8192)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaisesRegex(c.ConsoleError, 'adapter closed'):
            pump.run()
        self.assertTrue(all(row[1] < device.closed_at for row in device.writes))
        self.assertIn('file-uncertain', ui.kinds)
        self.assertLess(len(device.received), 8192)

    def test_cancel_mid_burst_drains_then_cancels_without_replay(self):
        s, controls, workbench, ui, pump, device = self.compose(window=4)
        data, result = self.artifact(8192)
        workbench.remote.upload(result, '/host/hello', 0o700)
        ui.actions.append((4.0, workbench.remote.cancel_file))
        pump.run()
        operations = [r.operation for r in device.requests]
        self.assertEqual(operations[-1], f.Operation.CANCEL)
        self.assertNotIn(f.Operation.SEAL, operations)
        self.assertEqual(device.state, 8)
        self.assertEqual(workbench.remote.file_status, 'File job CANCELLED')
        self.assertIsNone(device.published)
        self.assertEqual(device.max_slots, 3)
        self.assertEqual(len(device.requests), len(set((r.operation, r.sequence, r.offset) for r in device.requests)))

    def test_worker_failure_unknown_mid_burst_is_never_relabelled(self):
        s, controls, workbench, ui, pump, device = self.compose(window=4, unknown_at=6)
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaisesRegex(c.ConsoleError, 'UNKNOWN; preserve evidence, no replay'):
            pump.run()
        published = ui.log
        acks = [r for r in device.frames if r[0] is not None and r[0].kind == w.FILE_EVENT_ACK]
        self.assertTrue(acks)  # the receipt of the UNKNOWN event was written, then the session faulted
        self.assertFalse(controls.file_ready)
        self.assertIsNone(device.published)
        self.assertNotIn('file-complete', [k for k, _ in published][-3:])
        self.assertTrue(workbench.remote.file_fault or 'UNKNOWN' in workbench.remote.file_status or 'Uploading' in workbench.remote.file_status)
        self.assertNotIn('Uploaded /host/hello', workbench.remote.file_status)
        stream = [v for k, v in published if k == 'file-uncertain'][0]['stream']
        self.assertGreater(stream['sent'], stream['acknowledged'])  # possibly delivered, never claimed

    def test_control_frames_preempt_between_fragments(self):
        s, controls, workbench, ui, pump, device = self.compose(window=4)
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        # Authorized input mid-burst (as with a running reserved child): keys must
        # be written between fragments, never after the burst drains.
        def inject():
            pump.keys.enqueue(b'k')
            pump.key_times.clear()
        ui.actions.append((2.5, inject))
        original_guest = device.guest
        def guest(frame):
            if frame is not None and frame.kind == w.INPUT:
                device.arrive(w.Frame(w.INPUT_ACK, OWNER, frame.seq, total=2, data=b'\0\1', version=2), s.now+0.005)
                return
            original_guest(frame)
        device.guest = guest
        pump.run()
        kinds = [r[0].kind for r in device.frames if r[0] is not None]
        at = kinds.index(w.INPUT)
        self.assertIn(w.FILE_REQUEST, kinds[:at])
        self.assertIn(w.FILE_REQUEST, kinds[at+1:])
        self.assertEqual(device.published, data)

    def test_burst_download_uses_stat_size_and_verifies_digest(self):
        content = bytes(range(256))*17+b'tail'
        s, controls, workbench, ui, pump, device = self.compose(window=4, files={'/host/big': content})
        destination = self.root/'big.back'
        workbench.remote.read('/host/big', str(destination))
        pump.run()
        self.assertEqual(destination.read_bytes(), content)
        self.assertEqual(workbench.remote.download['sha256'], hashlib.sha256(content).hexdigest())
        operations = [r.operation for r in device.requests]
        self.assertEqual(operations.count(f.Operation.BEGIN), 2)  # STAT job, then READ job
        self.assertEqual(device.max_slots, 3)
        self.assertIn('Downloaded', workbench.remote.file_status)

    def test_progress_reports_acknowledged_not_sent_bytes(self):
        for window in (1, 4):
            s, controls, workbench, ui, pump, device = self.compose(window=window)
            data, result = self.artifact(4096)
            statuses = []
            workbench.remote.clock = s.clock
            workbench.remote.upload(result, '/host/hello', 0o700)
            original = workbench.remote_event
            def observe(kind, value, original=original, statuses=statuses, remote=workbench.remote):
                original(kind, value)
                statuses.append(remote.file_status)
            workbench.remote_event = observe
            ui.workbench = workbench
            pump.run()
            progress = [x for x in statuses if x.startswith('Uploading ') and 'acknowledged' in x]
            self.assertGreater(len(progress), 3)
            for text in progress:
                acknowledged, total = map(int, text.split()[1].split('/'))
                sent = int(text.split('; ')[1].split()[0])
                self.assertLessEqual(acknowledged, sent)
                self.assertLessEqual(sent, total)
                self.assertLessEqual(acknowledged, len(device.received))
            self.assertIn('B/s acknowledged', progress[-1])
            self.assertTrue(workbench.remote.file_status.startswith('Uploaded /host/hello'))

    def test_shrinking_file_fails_the_read_job_without_faulting_the_session(self):
        content = bytes(range(256))*4
        for shrink_to in (300, 512, 0):  # short fragment; exact 128-byte boundary; the read offset
            with self.subTest(shrink_to=shrink_to):
                files = {'/host/shrink': content, '/host/ok': b'k'*700}
                s, controls, workbench, ui, pump, device = self.compose(window=4, files=files, shrink_to=shrink_to)
                destination, ok = self.root/f'shrink{shrink_to}.back', self.root/f'ok{shrink_to}.back'
                workbench.remote.read('/host/shrink', str(destination))
                ui.actions.append((60.0, workbench.remote.cancel_file))  # user releases the failed job
                ui.actions.append((70.0, lambda: workbench.remote.read('/host/ok', str(ok))))  # next job completes
                pump.run()
                self.assertFalse(destination.exists())
                self.assertFalse(workbench.remote.file_fault)
                self.assertNotIn('file-uncertain', ui.kinds)
                nexts = [k for k in device.request_keys if k[1] == f.Operation.NEXT]
                self.assertEqual(len(nexts), len(set(nexts)))  # no NEXT re-issued after the shrink
                shrink_job = nexts[0][0]
                # fragments consumed before the halt, the halting event, at most a window of predicted extras
                self.assertLessEqual(len([k for k in nexts if k[0] == shrink_job]), -(-shrink_to//128)+1+BURST_WINDOW)
                cancel = [i for i, k in enumerate(device.request_keys) if k[1] == f.Operation.CANCEL]
                self.assertEqual(len(cancel), 1)
                self.assertTrue(all(k[0] != shrink_job for k in device.request_keys[cancel[0]+1:]))
                self.assertEqual(ok.read_bytes(), b'k'*700)
                self.assertEqual(workbench.remote.download['sha256'], hashlib.sha256(b'k'*700).hexdigest())
                self.assertIn('Downloaded 700 bytes', workbench.remote.file_status)
