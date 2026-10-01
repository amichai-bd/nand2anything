"""Exclusive live pump for the existing Session; no extra transport/serial owner."""
import hashlib
import json
import queue
import re
import secrets
import threading

from . import n2l_live as wire


CONSOLE_INPUTS = ('legacy', 'persistent-v1')
IDENTITY_WRITE_SECONDS = 30
IDENTITY_REPLY_SECONDS = 30  # 12.5 MHz guest ELF hash can outlast the old 15 s reply bound.
HOST_LEASE_SECONDS = 6  # strictly below the guest's fixed 8 s lease
FRAME_IO_SECONDS = 0.5
FRAME_REPLY_SECONDS = 2.0  # native Y receipt IPC, separate from its wire completion
READ_IO_SECONDS = 1.0  # direct-serial read bound
NATIVE_READ_IPC_SECONDS = 2.0  # R/D/reply share the existing non-Y adapter cap
CONSOLE_A5_GAP = 0.020  # allow a held mux candidate to expire before more console bytes
MAX_HOST_FRAME = 128
MAX_FRAME_SECONDS = FRAME_IO_SECONDS + MAX_HOST_FRAME * CONSOLE_A5_GAP
MAX_FRAME_WITH_REPLY_SECONDS = MAX_FRAME_SECONDS + FRAME_REPLY_SECONDS
NATIVE_ADMISSION_MARGIN_SECONDS = 0.05  # time between queue check and native request


def input_contract(value):
    if value not in CONSOLE_INPUTS:
        raise ValueError('explicit known console input contract required')
    return value


def input_probe(identity, guest, contract):
    """Shell-stage guard, before any framing. guest already passed path checks."""
    input_contract(contract)
    if contract == 'legacy':
        return (identity+' && test "${N2L_CONSOLE_INPUT+x}" != x && '
                'test "${N2L_CONSOLE_CONTRACT+x}" != x'), b''
    return (identity+' && test "$N2L_CONSOLE_CONTRACT" = persistent-v1 && '
            'test "$N2L_CONSOLE_INPUT" = /run/n2l-console/input.sock && '
            'test -S /run/n2l-console/input.sock && '+guest+' --console-input-contract'), b'N2L-CONSOLE-INPUT/1\n'


def plan(core, data, digest, guest, *, console_input='legacy'):
    value = core.program_plan('run-program', data, digest, guest)
    # Activation uses phase bounds and leases, not run-program's process timeout.
    value.pop('whole_seconds')
    value.pop('command_seconds')
    value.update(op='live', terminal='linux', rows=30, cols=80,
                 shell='new child shell; inherited cwd/environment, not existing jobs',
                 baud_policy='keep-explicit-owner', supported_bauds=[500000, 115200, 2000000], guest_lease_seconds=8, host_write_lease_seconds=HOST_LEASE_SECONDS,
                 identity_write_seconds=IDENTITY_WRITE_SECONDS,
                 identity_reply_seconds=IDENTITY_REPLY_SECONDS,
                 console_input=input_contract(console_input))
    value.pop('confirmation')
    value['confirmation'] = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return value


class Controls:
    """UI input mailbox only. Worker owns all framing and transport operations."""
    def __init__(self):
        self.lock = threading.Lock()
        self.data = bytearray()
        self.exit = threading.Event()
        self.active = False
        self.input_reason = 'live input is not ready'
        self.jtag_settings = {}
        self.input_generation = 0
        # Timing records: the Pump binds its clock and event sink; enqueue offsets are
        # cumulative queue bytes so records tile exactly against INPUT records.
        self.clock = None
        self.recorder = None
        self.enqueue_id = 0
        self.enqueued_total = 0

    def bind_recorder(self, clock, recorder):
        with self.lock:
            self.clock, self.recorder = clock, recorder

    def put(self, data):
        with self.lock:
            if not self.active or self.exit.is_set():
                raise ValueError(self.input_reason or 'live input is not ready')
            if type(data) is not bytes or len(data) > 4096-len(self.data):
                raise ValueError('input queue full; submission not accepted')
            self.data += data
            self.enqueue_id += 1
            offset, self.enqueued_total = self.enqueued_total, self.enqueued_total+len(data)
            record = (self.recorder, dict(enqueue=self.enqueue_id, queue_offset=offset, bytes=len(data),
                                          queue_after=len(self.data), at=self.clock() if self.clock else None))
        if record[0] is not None:
            record[0]('input-enqueued', **record[1])

    def take(self, capacity):
        with self.lock:
            data = bytes(self.data[:capacity])
            del self.data[:len(data)]
            return data

    def take_input(self, capacity):
        """Atomically bind a JTAG batch to its source offset and owner generation."""
        with self.lock:
            offset = self.enqueued_total - len(self.data)
            data = bytes(self.data[:capacity])
            del self.data[:len(data)]
            return data, offset, self.input_generation

    def cancel_input(self):
        """Invalidate queued and worker-held JTAG input on an ownership boundary."""
        with self.lock:
            self.input_generation += 1
            count = len(self.data)
            record = (self.recorder, self.enqueued_total-count, self.enqueued_total, self.input_generation)
            self.data.clear()
        if record[0] is not None:
            record[0]('bridge-input-queue-cancelled', queue_offset=record[1], queue_end=record[2], generation=record[3])
        return count

    def pending(self):
        with self.lock:
            return len(self.data)


class Pump:
    def __init__(self, session, owner, controls, publish, *, version=wire.VERSION, initial_epoch=None):
        self.s, self.owner, self.controls, self.publish = session, owner, controls, publish
        self.version = wire.checked_version(version)
        self.decoder = wire.Decoder(owner, version=self.version)
        self.video = wire.VideoReceiver(owner, version=self.version)
        self.keys = wire.InputSender(owner, version=self.version)
        self.input_enabled = True
        self.until = (session.clock() if initial_epoch is None else initial_epoch)+HOST_LEASE_SECONDS
        self.lease_seq = 0
        self.lease_sent = None
        self.renew_at = session.clock()
        self.key_times = {}
        self.stopping = False
        self.stop_deadline = None
        self.video_deadline = session.clock()+wire.VIDEO_IMAGE_MS/1000
        self.resyncs = 0
        self.next_input_at = session.clock()
        self.last_read = None
        self.last_write = None
        self.input_sent_total = 0  # cumulative INPUT record bytes; pairs with Controls enqueue offsets

    def timing(self, kind, **fields):
        """One validated occurrence -> one ordered record in the existing event sink."""
        self.s.event(kind, owner=f'{self.owner:016x}', **fields)

    def frame(self, kind, *args, **kwargs):
        return wire.Frame(kind, self.owner, *args, version=self.version, **kwargs)

    def after_read(self):
        """Optional lower-priority work after control/input and received video."""

    def write_headroom(self):
        """Leave queued application requests untouched until a lease can cover any frame."""
        now = self.s.clock()
        required = (MAX_FRAME_WITH_REPLY_SECONDS + NATIVE_ADMISSION_MARGIN_SECONDS
                    if hasattr(self.s.t, 'write_console')
                    else MAX_FRAME_SECONDS)
        if self.until - now >= required:
            return True
        if self.lease_sent is None:
            self.renew_at = min(self.renew_at, now)
        return False

    def check(self):
        self.s._check_stop()
        if self.s.clock() >= self.until:
            self.s.event('live-lease-expired', owner=f'{self.owner:016x}',
                         sequence=self.lease_seq, sent_at=self.lease_sent,
                         authority_until=self.until, last_read=self.last_read,
                         last_write=self.last_write)
            self.s.fault('live lease uncertain: writes stopped; do not inject shell recovery')

    def send(self, frame):
        self.check()
        if hasattr(self.s,'_guest_write_guard'):self.s._guest_write_guard()
        if frame.version != self.version or frame.session != self.owner:
            self.s.fault('outgoing live frame identity/version mismatch')
        data = frame.encode()
        if len(data)>MAX_HOST_FRAME:
            raise wire.ProtocolError('host encoded frame exceeds native paced-write cap128')
        transport = self.s.t
        wire_seconds = FRAME_IO_SECONDS+data.count(b'\xa5')*CONSOLE_A5_GAP
        native = hasattr(transport, 'write_console')
        started = self.s.clock()
        if native and self.until-started < (wire_seconds+FRAME_REPLY_SECONDS+
                                            NATIVE_ADMISSION_MARGIN_SECONDS):
            self.s.fault('live frame lacks lease headroom for native write and receipt')
        deadline = min(self.until, started+wire_seconds+(FRAME_REPLY_SECONDS if native else 0))
        state=getattr(self.s,'live_state',None)
        if state is not None:
            state['write_uncertain']=True
            if frame.kind==wire.STOP: state['stop_sent']=True
        count = 0
        # This is console framing, not a hardware-bridge request. Releasing
        # each A5 alone avoids accumulating a 16-byte mux candidate/replay.
        ends = [index+1 for index, byte in enumerate(data) if byte == 0xa5]
        if not ends or ends[-1] != len(data):
            ends.append(len(data))
        at = 0
        try:
            if native:
                # One native RPC owns pacing for the complete encoded frame;
                # a host RPC per A5 consumes the frame budget on IPC overhead.
                written = transport.write_console(data, deadline=deadline)
                if type(written) is int and 0 < written <= len(data):
                    self.s.tx.write(data[:written]); self.s.tx.flush()
                    count = written
                if (type(written) is not int or written != len(data) or
                        getattr(transport, 'wire_fault', False)):
                    self.s.fault('live frame write short/late; never retry possibly delivered input')
            else:
                for end in ends:
                    self.check()
                    if hasattr(self.s, '_guest_write_guard'):
                        self.s._guest_write_guard()
                    piece = data[at:end]
                    piece_deadline = min(deadline, self.s.clock()+FRAME_IO_SECONDS)
                    if self.s.clock() >= piece_deadline:
                        self.s.fault('live frame write short/late; never retry possibly delivered input')
                    written = (transport.write_binary(piece, deadline=piece_deadline)
                               if hasattr(transport, 'write_binary') else transport.write(piece))
                    if type(written) is int and 0 < written <= len(piece):
                        self.s.tx.write(piece[:written]); self.s.tx.flush()
                        count += written
                    if type(written) is not int or written != len(piece) or self.s.clock() >= piece_deadline:
                        self.s.fault('live frame write short/late; never retry possibly delivered input')
                    if piece[-1] == 0xa5:
                        if self.s.clock()+CONSOLE_A5_GAP >= deadline:
                            self.s.fault('live frame gap deadline; never replay a partial frame')
                        self.s.sleep(CONSOLE_A5_GAP)
                        self.check()
                    at = end
            if self.s.clock() >= deadline:
                self.s.fault('live frame write short/late; never retry possibly delivered input')
        finally:
            # Retain accepted prefixes even if a later native exchange throws.
            self.last_write = dict(started=started, returned=self.s.clock(),
                                   kind=frame.kind, sequence=frame.seq, count=count)
        if state is not None:state['write_uncertain']=False
        if frame.kind == wire.LEASE:
            self.s.event('live-lease-sent', owner=f'{self.owner:016x}',
                         sequence=frame.seq, sent_at=self.lease_sent,
                         authority_until=self.until, io=self.last_write)

    def read(self):
        self.authority()
        started = self.s.clock()
        authority_until = self.stop_deadline if self.stopping else self.until
        native = hasattr(self.s.t, 'read_binary')
        deadline = min(started + (NATIVE_READ_IPC_SECONDS if native else READ_IO_SECONDS), authority_until)
        previous = self.last_read
        try:
            data = (self.s.t.read_binary(256, deadline=deadline)
                    if native else self.s.t.read(256))
        except Exception as exc:
            timing = getattr(self.s.t, 'last_read_trace', None) if native else None
            self.s.event('live-read-fault', owner=f'{self.owner:016x}', request='R/256' if native else 'read/256',
                         started=started, deadline=deadline, returned=self.s.clock(),
                         authority_until=authority_until, previous_last_read=previous,
                         error=type(exc).__name__, reason=str(exc)[:160],
                         **({'native_timing': timing} if isinstance(timing, dict) and timing.get('request') == 'R/256' else {}))
            raise
        if type(data) is not bytes or len(data) > 256:
            self.s.fault('invalid live read')
        self.last_read = dict(started=started, returned=self.s.clock(), bytes=len(data))
        self.s.rx.write(data); self.s.rx.flush()
        if self.s.clock() >= deadline:
            timing = getattr(self.s.t, 'last_read_trace', None) if native else None
            self.s.event('live-read-fault', owner=f'{self.owner:016x}', request='R/256' if native else 'read/256',
                         started=started, deadline=deadline, returned=self.s.clock(),
                         authority_until=authority_until, previous_last_read=previous,
                         error='late', bytes=len(data),
                         **({'native_timing': timing} if isinstance(timing, dict) and timing.get('request') == 'R/256' else {}))
            self.authority()
            self.s.fault('late live read; retained; no more writes')
        self.authority()
        return data

    def authority(self):
        if self.stopping:
            if self.s.clock() >= self.stop_deadline:
                self.s.fault('live END deadline; guest cleanup unknown')
        else:
            self.check()

    def receive(self, frame):
        self.authority()
        if frame is None:
            self.video.invalidate()
            self.publish('stale', 'corrupt frame; input is never replayed')
            if self.video_deadline is None: self.video_deadline = self.s.clock()+wire.VIDEO_IMAGE_MS/1000
            return
        if frame.version != self.version or frame.session != self.owner:
            self.s.fault('incoming live frame identity/version mismatch')
        if frame.kind == wire.LEASE_ACK:
            if frame != self.frame(wire.LEASE_ACK, self.lease_seq) or self.lease_sent is None:
                self.s.fault('unexpected lease ACK')
            renewed = self.lease_sent+HOST_LEASE_SECONDS
            if self.s.clock() >= renewed:
                self.s.fault('expired lease acknowledgment; no revival')
            self.until = renewed
            self.s.event('live-lease-ack', owner=f'{self.owner:016x}',
                         sequence=frame.seq, sent_at=self.lease_sent,
                         authority_until=self.until)
            self.lease_sent = None
        elif frame.kind == wire.INPUT_ACK:
            self.keys.ack(frame)
            self.key_times.pop(frame.seq)
            self.timing('input-acked', reservation=frame.base, seq=frame.seq)
        elif frame.kind in (wire.FULL, wire.DELTA):
            if self.stopping:
                return False
            if self.video_deadline is not None and self.s.clock() >= self.video_deadline:
                # read/decoding may cross the image bound. The next loop owns
                # RESYNC accounting; a late final fragment cannot revive it.
                self.video.invalidate()
                self.publish('stale', 'video assembly deadline exceeded')
                return False
            if self.video_deadline is None: self.video_deadline = self.s.clock()+wire.VIDEO_IMAGE_MS/1000
            try:
                ack = self.video.accept(frame)
            except wire.ProtocolError as exc:
                self.publish('stale', str(exc))
                return
            if ack:
                self.publish('grid', self.video.base)
                try:
                    self.send(ack)
                except BaseException:
                    self.video.invalidate()  # retain validated cells, never claim an acknowledged base
                    self.publish('stale', 'video ACK failed; retained grid, session state uncertain')
                    raise
                self.video_deadline = None  # unchanged valid grid needs no refresh traffic
                self.resyncs = 0
        elif frame.kind == wire.END:
            if not self.stopping or frame != self.frame(wire.END, total=1, data=b'\0'):
                self.s.fault('guest END lacks requested successful cleanup')
            return True
        elif frame.kind == wire.CHILD_EXIT and frame == self.frame(wire.CHILD_EXIT):
            self.controls.exit.set()
            self.publish('child-exit', 'child shell ended; requesting clean return')
        else:
            self.s.fault('unexpected live frame')
        return False

    def run(self):
        self.controls.active = self.input_enabled
        if hasattr(self.controls, 'bind_recorder'):
            self.controls.bind_recorder(self.s.clock, self.timing)
        try:
            while True:
                now = self.s.clock()
                if not self.stopping:
                    self.check()
                    if self.lease_sent is None and now >= self.renew_at:
                        self.lease_seq += 1
                        self.lease_sent = now
                        self.send(self.frame(wire.LEASE, self.lease_seq))
                        self.renew_at = now+1
                    if self.controls.exit.is_set():
                        # STOP is the final downlink record. No END ACK or retry.
                        if self.keys.inflight:
                            pass  # finish accounting already-sent input first
                        else:
                            discarded = self.controls.take(4096)+bytes(self.keys.pending)
                            self.keys.pending.clear()
                            self.s.event('live-exit-unsent', bytes=len(discarded), data_hex=discarded.hex(),
                                         disposition='discarded on explicit exit; never sent or replayed')
                            self.publish('discarded', len(discarded))
                            self.send(self.frame(wire.STOP))
                            self.stopping = True
                            self.controls.active = False
                            self.stop_deadline = now+6
                            continue  # STOP is final; no same-iteration RESYNC or key record
                    else:
                        capacity = 4096-len(self.keys.pending)-sum(map(len,self.keys.inflight.values()))
                        data = self.controls.take(capacity)
                        if data: self.keys.enqueue(data)
                        # Read the prior key's ACK before another potentially
                        # long paced frame can occupy its two-second window.
                        key = (self.keys.next() if now >= self.next_input_at and
                               not self.key_times and self.write_headroom() else None)
                        if key:
                            self.send(key)
                            self.key_times[key.seq] = self.last_write['returned']
                            start, self.input_sent_total = self.input_sent_total, self.input_sent_total+len(key.data)
                            self.timing('input-sent', reservation=key.base, seq=key.seq, bytes=len(key.data),
                                        queue_offset_start=start, queue_offset_end=self.input_sent_total,
                                        started=self.last_write['started'], returned=self.last_write['returned'])
                            # Initial conservative record pacing, not a proven FIFO rate.
                            # Live measurement may tune this; no per-byte shell delay.
                            self.next_input_at = self.s.clock()+len(key.encode())/1000
                    if self.video_deadline is not None and now >= self.video_deadline:
                        self.resyncs += 1
                        if self.resyncs > 3: self.s.fault('video resync budget exhausted')
                        self.send(self.frame(wire.RESYNC))
                        self.video.invalidate()
                        self.video_deadline = now+wire.VIDEO_IMAGE_MS/1000
                    if any(self.s.clock()-start >= 2 for start in self.key_times.values()):
                        self.s.fault('key delivery ACK missing; input state uncertain, no replay')
                elif now >= self.stop_deadline:
                    self.s.fault('live END deadline; guest cleanup unknown')
                data = self.read()
                # Decode bytewise so bytes following END remain for strict shell parsing.
                for index, byte in enumerate(data):
                    for frame in self.decoder.feed(bytes([byte])):
                        if self.stopping and frame is not None and frame.kind in (wire.FULL, wire.DELTA):
                            continue  # in-flight video can finish; never ACK after STOP
                        if self.receive(frame):
                            self.s._pending = data[index+1:]
                            return
                if not self.stopping:
                    self.after_read()
                if not data: self.s.sleep(0.001)
        finally:
            self.controls.active = False


def run(session, data, digest, guest, confirmation, controls, publish, *, console_input='legacy'):
    return _run(session, data, digest, guest, confirmation, controls, publish, console_input=console_input)


def _run(session, data, digest, guest, confirmation, controls, publish, *, workbench=False, console_input='legacy'):
    """One foreground-entry implementation; revision selection is explicit."""
    from . import n2l_console as core
    if workbench:
        from . import n2l_workbench_session as wb
        expected = wb.plan(core, data, digest, guest, console_input=console_input)
        if not isinstance(controls, wb.WorkbenchControls):
            raise ValueError('workbench controls required')
    else:
        expected = plan(core, data, digest, guest, console_input=console_input)
    if confirmation != expected['confirmation']:
        raise ValueError('exact live plan confirmation required')
    owner = secrets.randbits(64) or 1
    def operation():
        if session.status.mode != 'linux' or session.t.baudrate not in (115200, 500000, 2000000) or session.status.baud != session.t.baudrate:
            raise core.WrongMode('live mode requires checked Linux at the explicit supported owner baud')
        session.live_state={'owner':f'{owner:016x}','ready':False,'stop_sent':False,
                            'write_uncertain':False,'end':False,'guest':guest,'sha256':digest,
                            'console_input':console_input}
        session._guest_begin('workbench-v2' if workbench else 'live-v1',
                             owner=f'{owner:016x}',guest=guest,sha256=digest,console_input=console_input)
        session.event('live-entry',**session.live_state)
        identity = core._program_run_command(data, digest, guest, ())
        identity = identity.rsplit(' && ', 1)[0]
        probe, expected_probe = input_probe(identity, guest, console_input)
        def prelaunch_reply(echo, write_deadline):
            # _command calls this only after the complete newline write returns.
            # Final-byte pacing must not revive an expired typing budget.
            now = session.clock()
            if now >= write_deadline:
                session.fault('relay prelaunch write deadline; no reply continuation')
            return echo, now + IDENTITY_REPLY_SECONDS
        if session._command(probe, 'liveid', IDENTITY_WRITE_SECONDS,
                            continuation=prelaunch_reply) != expected_probe:
            session.fault('relay identity/console input capability mismatch')
        if workbench:
            # Host-owned /host area must exist before the relay owns the console; any
            # step failing faults the activation (no relay, no uploads): fail closed.
            from .n2l_file_service import host_area_commands
            for index, (command, expected_body) in enumerate(host_area_commands(), 1):
                body = session._command(command, f'hostarea{index}', IDENTITY_WRITE_SECONDS,
                                        continuation=prelaunch_reply)
                if isinstance(expected_body, int):
                    if not re.fullmatch(rb'\s*[0-9]+\s*', body) or int(body) != expected_body:
                        session.fault(f'host-owned area step {index}: count mismatch')
                elif body != expected_body:
                    session.fault(f'host-owned area step {index}: unexpected output')
            session.event('host-area-ready', view='/host', write='/.host-rw')
        # Foreground with explicit continuation: original login shell stays alive.
        line = (f"n2l_saved=$(stty -g) && {guest} {owner:016x}; n2l_rc=$?; "
                "stty \"$n2l_saved\" || n2l_rc=125; "
                f"printf '\\nR{session.nonce}_live:%s\\n' \"$n2l_rc\"")
        session._write(line.encode()+b'\n', session.clock()+30)
        # The guest cannot start before the terminating newline is accepted.
        # Per-byte shell typing can take several seconds on the physical UART;
        # it must not consume the six-second lease before the relay can run.
        launch_epoch = session.clock()
        echo = core.expected_echo(session.prompt, line)
        if session._read_until(echo, session.clock()+3, cap=4096) != echo:
            session.fault('live launch echo mismatch')
        session.status.mode = 'unknown'
        pump = (wb.WorkbenchPump(session, owner, controls, publish, initial_epoch=launch_epoch)
                if workbench else Pump(session, owner, controls, publish, initial_epoch=launch_epoch))
        ready = bytearray(session._pending); session._pending = b''
        while b'\0' not in ready:
            pump.check()
            ready += pump.read()
            if len(ready) > wire.MAX_WIRE: session.fault('oversized READY')
        end = ready.index(0)+1
        try:
            frame = wire.Frame.decode(bytes(ready[:end]), owner,
                                      version=wire.WORKBENCH_VERSION if workbench else wire.VERSION)
            if workbench:
                pump.accept_ready(frame)
            elif frame != wire.Frame(wire.READY, owner):
                session.fault('invalid live READY')
        except wire.ProtocolError as exc:
            session.fault(str(exc))
        if len(ready) != end: session.fault('unexpected bytes before initial lease')
        session.status.mode = 'live'
        session.live_state['ready']=True
        session.event('live-ready', owner=f'{owner:016x}', terminal='linux', rows=30, cols=80)
        publish('ready', expected)
        try:
            pump.run()
            session.live_state['end']=True
        finally:
            if not session.live_state['end']:
                session.status.mode='unknown'
                publish('quarantine', 'Guest may remain quarantined; no safe automatic reconnect/sync; owner '+f'{owner:016x}')
            session.event('live-owner-retained',**session.live_state)
        session.status.mode = 'unknown'
        returned = session._read_until(b'\n'+session.prompt, session.clock()+3)
        if core.normalize(returned) != f'\nR{session.nonce}_live:0\n'.encode()+session.prompt:
            session.fault('live return shell status/prompt mismatch')
        if session._command(':', 'livesync', 15):
            session.fault('live return sync body not empty')
        session._guest_complete('matched END; original status/prompt; livesync')
        session.status.mode = 'linux'
        publish('exited', 'child ended; original shell synchronized')
        return expected
    return session._operation(operation)
