"""Revision-2 file scheduling on the existing single-owner terminal Pump.

No entry-point deployment or child launch is implied: matched READY is required,
and the child starts IDLE. UI threads only submit to the bounded mailbox.
"""
from . import n2l_live as wire
from .n2l_live_session import (Controls, Pump, HOST_LEASE_SECONDS,
                             IDENTITY_WRITE_SECONDS, IDENTITY_REPLY_SECONDS)
from .n2l_workbench_channel import Chain, FileChannel, Stream
from .n2l_workbench_wire import Request
from . import n2l_workbench_wire as file_wire
from . import n2l_workbench_child_wire as child_wire
from .n2l_workbench_child_channel import ChildChannel
import hashlib
import json

FILE_BYTES_PER_SECOND = 2048
FILE_RECORD_GAP = 0.020


def plan(core, data, digest, guest, *, console_input='legacy'):
    from .n2l_live_session import input_contract
    from .n2l_workbench_channel import READY, HASH_READY
    value = bootstrap_plan(core, 'run-program', data, digest, guest)
    value.pop('whole_seconds')
    value.pop('command_seconds')
    value.pop('confirmation')
    value.update(op='workbench', protocol_revision=wire.WORKBENCH_VERSION,
                 identity_write_seconds=IDENTITY_WRITE_SECONDS,
                 identity_reply_seconds=IDENTITY_REPLY_SECONDS,
                 host_area_write_seconds=IDENTITY_WRITE_SECONDS,
                 host_area_reply_seconds=IDENTITY_REPLY_SECONDS,
                 capability_hex=READY.hex(), console_input=input_contract(console_input),
                 hash_capability_hex=HASH_READY.hex(),
                 shell='initially IDLE; explicit reservation and Run required')
    value['confirmation'] = hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return value


def bootstrap_plan(core, operation, data, digest, guest):
    """Explicit musl workbench profile; never broaden the legacy helper profile."""
    from .n2l_workbench import validate_elf
    if operation not in ('upload-program', 'run-program'):
        raise ValueError('unknown workbench bootstrap operation')
    if type(data) is not bytes or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('workbench runtime SHA256 mismatch')
    provenance = validate_elf(data)
    core._program_path(guest)
    uploading = operation == 'upload-program'
    if uploading:
        from .n2l_bootstrap_receiver import setup, chunks, RAW_CHUNK, LINE_BYTES, FINAL_SECONDS
        commands,target,receiver=setup(core,data,digest,guest)
        commands=commands+[(f'sh {target} NONCE123',None)]
    else:
        from .n2l_file_service import host_area_commands
        commands=host_area_commands()+[(core._program_run_command(data,digest,guest,()),None)]
    max_line = max(len(command.encode('ascii'))+48 for command, _ in commands)
    if len(commands) > 1375 or max_line > 1024:
        raise ValueError('workbench bootstrap exceeds bounded shell transfer limits')
    value = dict(provenance, profile='rv32-musl-workbench-v2',
                 op='upload-workbench' if uploading else 'workbench', guest=guest,
                 argv=[], commands=len(commands), command_seconds=15,
                 whole_seconds=2700 if uploading else 30, max_line_bytes=max_line,
                 publication='atomic no-replace hard link', terminal='linux',
                 rows=30, cols=80, baud_policy='keep-explicit-owner', supported_bauds=[500000, 115200, 2000000], guest_lease_seconds=8,
                 host_write_lease_seconds=HOST_LEASE_SECONDS,
                 bootstrap_flow='exact-shell-echo-credit-v1', echo_credit_bytes=8)
    if uploading:
        value.update(bootstrap_flow='canonical-receiver-v1',receiver_sha256=hashlib.sha256(receiver).hexdigest(),
                     receiver_chunks=len(chunks(data)),receiver_raw_chunk_bytes=RAW_CHUNK,
                     receiver_line_bytes=LINE_BYTES,receiver_read_seconds=15,receiver_final_seconds=FINAL_SECONDS,
                     receiver_authority_seconds=7,
                     receiver_authority_anchor='before-final-newline-piece',
                     receiver_write_bytes=128,receiver_echo=False)
    value['confirmation'] = hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return value


def read_plan(core, operation, arguments, *, console_input='legacy'):
    """Bounded runtime read, distinct from legacy 32 KiB program loading."""
    from pathlib import Path
    if len(arguments) != 3:
        raise ValueError('workbench requires ELF SHA256 /tmp/NAME/FILE')
    source, digest, guest = arguments
    with Path(source).open('rb') as stream:
        data = stream.read(262145)
    value = (plan(core, data, digest, guest, console_input=console_input) if operation == 'workbench' else
             bootstrap_plan(core, operation, data, digest, guest))
    return data, dict(value, source=str(Path(source).absolute()))


def run(session, data, digest, guest, confirmation, controls, publish, *, console_input='legacy'):
    from .n2l_live_session import _run
    return _run(session, data, digest, guest, confirmation, controls, publish,
                workbench=True, console_input=console_input)


class WorkbenchControls(Controls):
    def __init__(self):
        super().__init__()
        self.file_ready = False
        self.file_busy = False
        self.file_block = 0  # nonzero only after mailbox block capability
        self.file_window = 1  # negotiated streaming credits; 1 is the accepted one-credit path
        self.file_delete = False  # relay advertised file-delete-v1 (BEGIN kind 5)
        self.file_request = None
        self.child_ready = False
        self.child_busy = False
        self.child_request = None

    def submit_child(self, reservation, request):
        if not isinstance(request, child_wire.Request):
            raise ValueError('typed child request required')
        request.frame(1, reservation, 1)
        with self.lock:
            if not self.child_ready or self.child_busy or self.exit.is_set():
                raise ValueError('child service not ready or credit unavailable')
            self.child_request = (reservation, request)
            self.child_busy = True
            if request.operation == child_wire.Operation.CLEANUP:
                self.active = False

    def take_child(self):
        with self.lock:
            value, self.child_request = self.child_request, None
            return value

    def submit_file(self, job, request):
        if type(job) is not int or not 0 < job < 2**32 or not isinstance(request, (Request, Stream, Chain)):
            raise ValueError('typed file request and positive job identity required')
        # Validate without allocating a request ID or touching the serial owner.
        if isinstance(request, Request):
            request.frame(1, job, 1)
        for member in request.requests if isinstance(request, Chain) else ():
            member.frame(1, job, 1, block=True)
        with self.lock:
            if not self.file_ready or self.file_busy or self.exit.is_set():
                raise ValueError('file service not ready or credit unavailable')
            if isinstance(request, Stream) and self.file_window < 2 and not self.file_block:
                raise ValueError('streaming requires the negotiated file-burst capability')
            if isinstance(request, Chain) and not getattr(self, 'file_chain', False):
                raise ValueError('chains require negotiated mailbox v3')
            self.file_request = (job, request)
            self.file_busy = True

    def take_file(self):
        with self.lock:
            value, self.file_request = self.file_request, None
            return value

    def close_files(self):
        with self.lock:
            self.file_ready = False
            self.file_block = 0
            self.child_ready = False
            self.active = False
            value, self.file_request = self.file_request, None
            return value


class WorkbenchPump(Pump):
    def __init__(self, session, owner, controls, publish, *, initial_epoch=None):
        if not isinstance(controls, WorkbenchControls):
            raise ValueError('workbench mailbox required')
        super().__init__(session, owner, controls, publish, version=wire.WORKBENCH_VERSION,
                         initial_epoch=initial_epoch)
        self.input_enabled = False  # explicit child reservation/Run is separate
        self.files = FileChannel(owner)
        self.child = ChildChannel(owner)
        self.stream = None  # Pump-driven bounded stream under one UI credit
        self.file_failure = None
        self.next_file_at = session.clock()

    def accept_ready(self, frame):
        self.files.accept_ready(frame)
        with self.controls.lock:
            self.controls.file_ready = True
            self.controls.child_ready = True
            self.controls.file_window = self.files.window
            self.controls.file_delete = self.files.delete

    def check(self):
        if self.file_failure is not None:
            self.s.fault(self.file_failure)
        super().check()
        if self.files.ready and not self.stopping:
            try:
                self.files.check(self.s.clock())
                self.child.check(self.s.clock())
            except wire.ProtocolError as exc:
                self.file_fault(str(exc))

    def file_fault(self, reason):
        self.file_failure = self.file_failure or reason
        self.files.stop()
        self.child.stop()
        self.controls.close_files()
        self.s.fault(reason)

    def file_request_sent(self, frame, request):
        """Parsed payload bytes of one accepted, completely written request."""
        self.timing('file-request-sent', job=frame.base, request=frame.seq, op=file_wire.operation(request.operation).name,
                    sequence=request.sequence, offset=request.offset, bytes=len(request.data),
                    started=self.last_write['started'], returned=self.last_write['returned'])

    def charge_file(self, count, started=None):
        # No accumulated idle credit: one record burst, then actual wire cost. Debt
        # for a host record runs from the start of its native write, so a paced
        # write that already took longer than the debt adds no second hold (#108).
        # Incoming records are charged from receipt; their start is not observable.
        origin = self.s.clock() if started is None else started
        self.next_file_at = max(self.next_file_at, origin) + max(
            FILE_RECORD_GAP, count / FILE_BYTES_PER_SECOND)

    def receive(self, frame):
        if frame is not None and frame.kind == wire.CHILD_EVENT:
            self.authority()
            if self.stopping:
                self.publish('child-unconsumed', frame)
                return False
            try:
                value = self.child.receive(frame, self.s.clock())
            except wire.ProtocolError as exc:
                self.file_fault(str(exc))
            self.timing('child-event-received', reservation=frame.base, request=frame.seq,
                        generation=value.generation, op=child_wire.Operation(value.operation).name,
                        state=value.state, error=value.error, code=value.code, signal=value.signal)
            with self.controls.lock:
                self.controls.child_busy = True
                if value.state != child_wire.State.RUNNING:
                    self.controls.active = False
            self.publish('child-event', value)
            if value.state in (child_wire.State.EXITED, child_wire.State.LAUNCH_ERROR, child_wire.State.UNKNOWN):
                discarded = self.controls.take(4096)+bytes(self.keys.pending)
                self.keys.pending.clear()
                if discarded:
                    self.s.event('child-exit-unsent', reservation=self.child.reservation,
                                 data_hex=discarded.hex(), disposition='discarded; never migrated to next child')
                    self.publish('discarded', len(discarded))
                if self.keys.inflight:
                    self.file_fault('child ended with unacknowledged input; no replay')
            return False
        if frame is not None and frame.kind == wire.FILE_EVENT:
            self.authority()
            if self.stopping:
                self.publish('file-unconsumed', frame)
                return False  # STOP remains the final downlink record
            try:
                value = self.files.receive(frame, self.s.clock())
                self.timing('file-event-received', job=frame.base, request=frame.seq, generation=value.generation,
                            op=file_wire.operation(value.operation).name, outcome=value.outcome, state=value.state,
                            bytes=len(value.data), count=value.count, offset=value.offset)
                if self.stream is not None:
                    self.stream.accept(value)
            except wire.ProtocolError as exc:
                self.file_fault(str(exc))
            with self.controls.lock:
                self.controls.file_busy = True
            if self.files.window == 1:
                self.charge_file(len(frame.encode()))  # accepted one-credit pacing policy
            # Under file-burst the host paces only its own downlink records; guest
            # uplink events are bounded by the negotiated window, not by host debt.
            self.publish('file-event', value)  # retain UNKNOWN before any ACK/fault
            if self.stream is not None:
                self.publish('file-progress', self.stream.progress())
            return False
        if frame is not None and frame.kind == wire.CHILD_EXIT:
            self.file_fault('unreserved workbench child exit')
        return super().receive(frame)

    def after_read(self):
        self.check()
        if self.controls.exit.is_set() or not self.files.ready:
            return
        if self.lease_sent is None and self.s.clock() >= self.renew_at:
            return  # read may have crossed the lease-send boundary; next loop renews first
        # A pending key record has priority; file traffic cannot bypass it.
        if self.keys.pending or self.keys.inflight or self.controls.data:
            return
        try:
            if self.child.event is not None:
                value = self.child.event
                frame = self.child.acknowledgement(self.s.clock())
                self.send(frame)
                self.child.ack_sent(frame, self.s.clock())
                self.keys.bind(self.child.reservation if self.child.state == child_wire.State.RUNNING else 0)
                with self.controls.lock:
                    self.controls.child_busy = False
                    self.controls.active = (self.child.state == child_wire.State.RUNNING
                                            and not self.child.cleanup_requested)
                    input_active = self.controls.active
                self.timing('child-receipt-sent', reservation=frame.base, request=frame.seq,
                            generation=value.generation, op=child_wire.Operation(value.operation).name,
                            state=value.state, error=value.error, code=value.code, signal=value.signal,
                            input_active=input_active, started=self.last_write['started'],
                            returned=self.last_write['returned'])
                self.publish('child-complete', value)
                return
            pending_child = self.controls.take_child() if self.write_headroom() else None
            if pending_child is not None:
                frame = self.child.start(*pending_child, self.s.clock())
                self.send(frame)
                self.child.check(self.s.clock())
                self.timing('child-request-sent', reservation=frame.base, request=frame.seq,
                            op=self.child.operation.name, started=self.last_write['started'],
                            returned=self.last_write['returned'])
                return
            if self.s.clock() < self.next_file_at:
                return
            if self.files.ack_due:
                # One cumulative receipt per full window or drained burst; legacy: per event.
                frame = self.files.acknowledgement(self.s.clock())
                self.send(frame)
                self.charge_file(len(frame.encode()), self.last_write['started'])
                acked = self.files.ack_sent(frame, self.s.clock())
                self.timing('file-receipt-sent', job=frame.base, request=frame.seq,
                            generation=int.from_bytes(frame.data, 'big'),
                            acked_generations=[x.generation for x in acked],
                            started=self.last_write['started'], returned=self.last_write['returned'])
                if self.stream is None:
                    with self.controls.lock:
                        self.controls.file_busy = False
                    self.publish('file-complete', acked[-1])
                elif self.stream.complete:
                    stream, self.stream = self.stream, None
                    with self.controls.lock:
                        self.controls.file_busy = False
                    self.publish('file-complete', stream)
                return
            if not self.write_headroom():
                return  # queued work stays untouched; existing receipts above are not deferred
            if self.stream is None:
                pending = self.controls.take_file()
                if pending is None:
                    return
                job, item = pending
                if not isinstance(item, Stream):
                    frame = self.files.start(job, item, self.s.clock())
                    self.send(frame)
                    self.charge_file(len(frame.encode()), self.last_write['started'])
                    self.file_request_sent(frame, item)
                    self.files.check(self.s.clock())
                    return
                self.stream = item
            # One fragment per loop iteration: due control/input always runs first.
            if not self.files.credit(self.stream.operation):
                return
            request = self.stream.next_request()
            if request is None:
                return
            frame = self.files.start(self.files.job, request, self.s.clock())
            self.send(frame)
            self.stream.written(request)
            self.charge_file(len(frame.encode()), self.last_write['started'])
            self.file_request_sent(frame, request)
            self.files.check(self.s.clock())
        except wire.ProtocolError as exc:
            self.file_fault(str(exc))
        except BaseException:
            self.file_failure = self.file_failure or 'file I/O uncertain; no replay'
            self.files.stop()
            self.child.stop()
            self.controls.close_files()
            raise

    def run(self):
        if not self.files.ready:
            self.file_fault('matched workbench READY required')
        try:
            super().run()
        finally:
            self.file_failure = self.file_failure or 'workbench session ended'
            self.files.stop()
            self.child.stop()
            unsent = self.controls.close_files()
            unsent_child = self.controls.take_child()
            if self.child.state is not None:
                self.publish('child-uncertain', dict(reservation=self.child.reservation,
                    request=self.child.request_id, reason='session ended before terminal child receipt'))
            if unsent_child is not None:
                self.publish('child-discarded', unsent_child)
            if not self.files.terminal:
                self.publish('file-uncertain', dict(job=self.files.job,
                    request=self.files.request_id, generation=self.files.generation,
                    stream=self.stream.progress() if self.stream is not None else None,
                    reason='session ended with an unclosed file job; no replay'))
            if unsent is not None:
                self.publish('file-discarded', unsent)
