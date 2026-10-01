"""Files pump over a claimed bridge. No keyboard/video or implicit application Run."""
import re

from . import n2l_live as wire
from . import n2l_mailbox_wire as mailbox_wire
from . import n2l_workbench_wire as files
from . import n2l_hostbridge_client as hb
from . import n2l_workbench_child_wire as child_wire
from .n2l_workbench_channel import FileChannel, Stream, Chain, DELETE_READY
from .n2l_workbench_child_channel import ChildChannel
from .n2l_workbench_session import WorkbenchControls
from .n2l_mailbox_transport import BridgeMemory, Mailbox, MAILBOX


# The final ':' makes missing/not-ready a successful *shell check*, whose empty
# body is an ordinary refusal. Bad echo/status/prompt still faults Session.exec.
READY_COMMAND = ('( for v in drwx------:/tmp/n2l-inbox -rw-------:/run/n2l-hostd.ready; do '
    'p=${v#*:}; test ! -L "$p" || exit; set -- $(ls -ldn "$p" 2>/dev/null); '
    'test "$1" = "${v%%:*}" && test "$3" = 0 || exit; done; '
    'read -r c p s e x < /run/n2l-hostd.ready; case "$p" in ""|*[!0-9]*) exit;; esac; '
    'cat /run/n2l-hostd.ready /proc/"$p"/stat 2>/dev/null && echo N2L_INBOX_READY ); :')
# Image-installed copy of READY_COMMAND (rootfs_overlay/usr/bin/n2l-files-preflight).
# The trailing ':' keeps a missing helper's status 127 from faulting the shell.
HELPER = 'n2l-files-preflight'
HELPER_COMMAND = HELPER + ';:'


class NotReady(ValueError):
    """Checked shell retained; no bridge claim or mailbox mutation attempted."""


def ready_epoch(body):
    """Validate daemon birth identity, not just a stale marker's existence."""
    reason = ('Mailbox Files daemon not ready; wait for strong-entropy startup and retry explicitly, '
              'or select the legacy relay backend for an older image')
    lines = body.splitlines()
    if len(lines) != 3 or len(body) > 4096 or lines[-1] != b'N2L_INBOX_READY':
        raise NotReady(reason)
    marker = re.fullmatch(rb'n2l-mailbox-files-v2 ([1-9][0-9]*) ([0-9]+) ([0-9a-f]{16})', lines[0])
    if marker is None:
        raise NotReady(reason)
    pid, start, epoch = int(marker[1]), int(marker[2]), int(marker[3], 16)
    prefix, delimiter, tail = lines[1].rpartition(b') ')
    fields = tail.split()
    if (not 0 < pid < 2**31 or not 0 <= start < 2**64 or not epoch or
            not delimiter or not prefix.startswith(str(pid).encode()+b' (') or
            len(fields) < 20 or fields[0] not in (b'R', b'S', b'D', b'I', b'T', b't', b'W', b'P') or
            not fields[19].isdigit() or int(fields[19]) != start):
        raise NotReady(reason)
    return epoch


def preflight(session):
    from .n2l_build_run import helper_absent
    body = session.exec(HELPER_COMMAND, budget=30, echo_credit=True)
    if helper_absent(body, HELPER):
        session.event('mailbox-preflight-inline', helper=HELPER)
        body = session.exec(READY_COMMAND, budget=30, echo_credit=True)
    return ready_epoch(body)


class MailboxControls(WorkbenchControls):
    interactive = False
    file_chain = False            # mailbox v3/v4: ordered chains in one record
    file_limit = files.LIMIT      # per-file bytes; v3/v4 negotiate FILE_LIMIT_V3
    file_digest = 'sha256'        # guest integrity digest; v4 negotiates xxh32

    def put(self, data):
        raise ValueError('mailbox Files has no interactive keyboard; close Files before confirmed Run')


class Pump:
    """The same file and child credits/receipts, without relay leases or VGA."""
    def __init__(self, mailbox, controls, publish, *, clock):
        self.mailbox, self.controls, self.publish, self.clock = mailbox, controls, publish, clock
        self.files = FileChannel(mailbox.nonce, block=True)
        self.child = ChildChannel(mailbox.nonce)
        self.stream = None
        self.chain = None
        self.staged = 0

    def open(self, expected_epoch=None):
        raw = self.mailbox.open(expected_epoch=expected_epoch)
        # OPEN retains the existing small READY frame and file/child capabilities.
        frame = wire.Frame.decode(raw, self.mailbox.nonce, version=2)
        if frame.data != DELETE_READY:
            raise wire.ProtocolError('mailbox requires current file/delete/child capability')
        self.files.accept_ready(frame)
        v3 = self.mailbox.version >= 3
        if v3:
            self.files.window, self.files.chain = mailbox_wire.CREDIT_V3, True
        with self.controls.lock:
            self.controls.file_ready = self.controls.child_ready = True
            self.controls.file_window = self.files.window
            self.controls.file_block = 65400
            self.controls.file_delete = self.files.delete
            self.controls.file_chain = v3
            self.controls.file_limit = mailbox_wire.capability_limit(self.mailbox.capability) if v3 else files.LIMIT
            self.controls.file_digest = self.digest
        self.publish('ready', f'Mailbox Files v{self.mailbox.version} ready; VGA paused')

    @property
    def digest(self):
        return mailbox_wire.session_digest(self.mailbox.version)

    def _take_stream(self, stream):
        self.stream, self.staged = stream, 0
        self.stream.fragment = self.stream.read_fragment = 65400
        self.stream.digest = self.digest
        self.publish('file-progress', self.progress())

    def progress(self):
        value = dict(self.stream.progress(), observed_at=self.clock())
        if self.stream.operation == files.Operation.CHUNK:
            value['staged'] = self.staged
        return value

    def receive(self, frames):
        for frame in frames:
            if frame.kind == wire.FILE_EVENT:
                value = self.files.receive(frame, self.clock())
                if self.stream:
                    self.stream.accept(value)
                elif self.chain:
                    self.chain.accept(value)
                self.publish('file-event', value)
                if self.stream:
                    self.publish('file-progress', self.progress())
            elif frame.kind == wire.CHILD_EVENT:
                value = self.child.receive(frame, self.clock())
                self.publish('child-event', value)
            else:
                raise wire.ProtocolError('unexpected mailbox event')

    def step(self):
        if self.mailbox.version >= 3:
            return self._step3()
        self.files.check(self.clock())
        self.child.check(self.clock())
        frame = None
        completion = None
        request = None
        if self.child.event is not None:
            frame = self.child.acknowledgement(self.clock())
            completion = 'child'
        elif self.files.ack_due:
            frame = self.files.acknowledgement(self.clock())
            completion = 'file'
        else:
            pending = self.controls.take_child()
            if pending is not None:
                frame = self.child.start(*pending, self.clock())
            elif self.stream is None:
                pending = self.controls.take_file()
                if pending is not None:
                    job, request = pending
                    if isinstance(request, Stream):
                        self._take_stream(request)
                    else:
                        frame = self.files.start(job, request, self.clock())
            if self.stream and self.stream.cancelled and self.stream.issued == 0:
                cancelled, self.stream = self.stream, None
                with self.controls.lock:
                    self.controls.file_busy = False
                self.publish('file-complete', cancelled)
                return
            if frame is None and self.stream and self.files.credit(self.stream.operation):
                request = self.stream.next_request()
                if request is not None:
                    frame = self.files.start(self.files.job, request, self.clock())
        if self.stream and frame is not None and isinstance(request, files.Request) and request.operation == files.Operation.CHUNK:
            prior = self.stream.sent
            def accepted(count):
                self.staged = prior + count
                self.publish('file-progress', self.progress())
            frames = self.mailbox.exchange([frame], accepted=accepted)
        else:
            frames = self.mailbox.exchange([frame] if frame else [])
        # Transport acceptance must precede local receipt completion. A subsequent
        # event in the same batch can depend on the acknowledged child state.
        if completion == 'child':
            value = self.child.ack_sent(frame, self.clock())
            with self.controls.lock:
                self.controls.child_busy = False
            self.publish('child-complete', value)
        elif completion == 'file':
            values = self.files.ack_sent(frame, self.clock())
            if self.stream is None or self.stream.complete:
                value = self.stream or values[-1]
                self.stream = None
                with self.controls.lock:
                    self.controls.file_busy = False
                self.publish('file-complete', value)
        elif self.stream and frame and frame.kind == wire.FILE_REQUEST:
            self.stream.written(request)
        self.receive(frames)

    def _complete_file(self, value):
        self.stream = self.chain = None
        with self.controls.lock:
            self.controls.file_busy = False
        self.publish('file-complete', value)

    def _step3(self):
        """v3 and v4: receipts ride with the next stream fragments, chains go in one record,
        and the wait mode asks the guest to hold its reply only when the host has
        nothing more to send. A step's completion still follows its receipt."""
        now = self.clock()
        self.files.check(now)
        self.child.check(now)
        frames, requests = [], []
        child_ack = file_ack = None
        if self.child.event is not None:
            child_ack = self.child.acknowledgement(now); frames.append(child_ack)
        if self.files.unacked:
            file_ack = self.files.acknowledgement(now); frames.append(file_ack)
        if child_ack is None and file_ack is None:
            pending = self.controls.take_child()
            if pending is not None:
                frames.append(self.child.start(*pending, now))
        if self.stream is None and self.chain is None and file_ack is None and not self.files.outstanding:
            pending = self.controls.take_file()
            if pending is not None:
                job, request = pending
                if isinstance(request, Stream):
                    self._take_stream(request)
                elif isinstance(request, Chain):
                    self.chain = request
                    requests = [(r, self.files.start(job, r, now)) for r in request.requests]
                    request.issued = True
                else:
                    requests = [(request, self.files.start(job, request, now))]
        if self.stream and self.stream.cancelled and self.stream.issued == 0:
            self._complete_file(self.stream)
            return
        size = 2 + sum(2 + 24 + len(f.data) for f in frames)
        while self.stream and self.files.credit(self.stream.operation, receipted=file_ack is not None):
            if size + 2 + 24 + 13 + min(self.stream.fragment, self.stream.total) > mailbox_wire.LIMIT - 64:
                break
            request = self.stream.next_request()
            if request is None:
                break
            frame = self.files.start(self.files.job, request, now, receipted=file_ack is not None)
            requests.append((request, frame)); size += 2 + len(frame.data) + 24
        frames += [frame for _, frame in requests]
        if self.chain is not None or (self.files.outstanding and self.stream is None):
            wait = mailbox_wire.WAIT_ALL
        elif self.stream and self.files.outstanding:
            more = self.stream.issued < self.stream.fragments and not (self.stream.cancelled or self.stream.halted)
            credit = len(self.files.outstanding) < self.files.window
            wait = mailbox_wire.NO_WAIT if more and credit else mailbox_wire.WAIT_FIRST if more else mailbox_wire.WAIT_ALL
        else:
            wait = mailbox_wire.NO_WAIT
        last = requests[-1][0] if requests else None
        if self.stream and isinstance(last, files.Request) and last.operation == files.Operation.CHUNK:
            prior = self.stream.sent
            def accepted(count):
                self.staged = prior + count
                self.publish('file-progress', self.progress())
            events = self.mailbox.exchange(frames, accepted=accepted, wait=wait)
        else:
            events = self.mailbox.exchange(frames, wait=wait)
        # Transport acceptance precedes local receipt completion, as in v2.
        if child_ack is not None:
            value = self.child.ack_sent(child_ack, self.clock())
            with self.controls.lock:
                self.controls.child_busy = False
            self.publish('child-complete', value)
        if file_ack is not None:
            values = self.files.ack_sent(file_ack, self.clock())
            if self.chain is not None:
                if self.chain.complete:
                    self._complete_file(self.chain)
            elif self.stream is not None:
                if self.stream.complete:
                    self._complete_file(self.stream)
            elif not self.files.outstanding:
                self._complete_file(values[-1])
        if self.stream:
            for request, _ in requests:
                self.stream.written(request)
        self.receive(events)

    def stop(self):
        self.files.stop()
        self.child.stop()
        self.controls.close_files()


class Timing:
    """Per-phase and per-request-label timing events for one mailbox Files interval."""
    def __init__(self, session):
        self.session, self.phases, self.requests = session, {}, {}
        self.started = self.mark = session.clock()
        self.native = self._native()

    def _native(self):
        return getattr(self.session.t, 'exchanges', None)

    def phase(self, name):
        now, native = self.session.clock(), self._native()
        value = dict(seconds=round(now-self.mark, 6), native_exchanges=(
            native-self.native if native is not None and self.native is not None else None))
        self.phases[name] = value
        self.session.event('mailbox-files-phase', phase=name, **value)
        self.mark, self.native = now, native

    def event(self, kind, **data):
        self.session.event(kind, **data)
        if kind == 'mailbox-request':
            total = self.requests.setdefault(data['label'], dict(requests=0, seconds=0.0, polls=0))
            total['requests'] += 1
            total['seconds'] = round(total['seconds'] + data['total_ms']/1000, 6)
            total['polls'] += data['polls']
            for name in ('packets', 'native_exchanges', 'sequences'):
                if data.get(name) is not None:
                    total[name] = total.get(name, 0) + data[name]

    def summary(self, outcome):
        self.session.event('mailbox-files-timing', outcome=outcome,
                           seconds=round(self.session.clock()-self.started, 6),
                           phases=self.phases, requests=self.requests)


def run(session, controls, publish):
    from .n2l_console import WrongMode

    def admission():
        if session.status.mode != 'linux' or session.status.baud not in (115200, 500000, 2000000) or session.status.baud != session.t.baudrate:
            raise WrongMode('mailbox Files requires checked idle Linux at the explicit supported owner baud')
        if not isinstance(controls, MailboxControls):
            raise ValueError('mailbox Files controls required')

    def operation():
        memory = BridgeMemory(session, publish)
        mailbox = Mailbox(memory, session.guest_guard, clock=session.clock, sleep=session.sleep, event=timing.event,
                          offer_v3=True, offer_v4=True)
        pump = Pump(mailbox, controls, publish, clock=session.clock)
        session._mailbox_proof = None  # only a checked close proves the version again
        session._guest_begin('mailbox-files', mailbox_nonce=mailbox.nonce, mailbox_epoch=0,
                             mailbox_transaction=0, mailbox_request_sha256=None, phase='claiming')
        outcome = 'failed'
        try:
            memory.claim()
            timing.phase('claim')
            pump.open(expected_epoch)
            timing.phase('hello-open')
            session.status.mode = 'files'
            session.event('mailbox-files-open', nonce=mailbox.nonce, epoch=mailbox.epoch, version=mailbox.version)
            while not controls.exit.is_set():
                session._check_stop()
                pump.step()
                session.sleep(.02)
            timing.phase('service')
            controls.close_files()
            mailbox.close()
            timing.phase('close')
            memory.release()
            timing.phase('release')
            session._guest_complete('mailbox CLOSE OK and bridge release verified')
            outcome = 'closed'
            session.status.mode = 'linux'
            # Both supported-version claim and unowned release were checked.
            # Publish only after CLOSE and guard completion; Files itself does
            # not create a foreground Run receipt.
            session._bridge_presence = session._bridge_provenance()
            session.record_mailbox_version(mailbox.version)
            session.event('bridge-presence-verified', source='mailbox-claim-and-release', version=hb.VERSION)
            session.event('mailbox-version-proven', files_version=mailbox.version)
            publish('exited', 'Mailbox Files closed; bridge released; checked Linux retained')
            return dict(closed=True, released=True, nonce=mailbox.nonce, epoch=mailbox.epoch, bridge_version=hb.VERSION)
        except BaseException as exc:
            session.status.mode = 'unknown'
            publish('file-uncertain', str(exc))
            publish('child-uncertain', str(exc))
            publish('quarantine', 'Mailbox outcome unresolved; guard retained; no fallback or replay')
            raise
        finally:
            pump.stop()
            timing.summary(outcome)

    admission()
    timing = Timing(session)
    expected_epoch = preflight(session)  # outside mailbox operation: clean refusal stays healthy
    timing.phase('preflight')
    return session._operation(operation, admission=admission)


def hello_diagnostic(session, publish):
    """One guarded HELLO/SEQ commit and checked bridge release; no Files OPEN."""
    from .n2l_console import WrongMode

    def admission():
        if (session.status.mode != 'linux' or
                session.status.baud not in (115200, 500000, 2000000) or
                session.status.baud != session.t.baudrate):
            raise WrongMode('mailbox HELLO requires checked idle Linux at the owner baud')

    admission()
    expected_epoch = preflight(session)

    def operation():
        started = session.clock()
        memory = BridgeMemory(session, publish)
        mailbox = Mailbox(memory, session.guest_guard, clock=session.clock, sleep=session.sleep)
        session._guest_begin('mailbox-hello', mailbox_nonce=mailbox.nonce, mailbox_epoch=0,
                             mailbox_transaction=0, mailbox_request_sha256=None, phase='claiming')
        try:
            memory.claim()
            before_seq = memory.read32(MAILBOX + 8)
            before_status = memory.read32(MAILBOX + 4)
            if before_status & 1:
                raise wire.ProtocolError('mailbox pending before HELLO; no window reuse')
            status, payload = mailbox.request(mailbox_wire.HELLO)
            after_seq = memory.read32(MAILBOX + 8)
            after_status = memory.read32(MAILBOX + 4)
            response, checked_status, response_sha256 = mailbox.last_reply
            if (status != mailbox_wire.OK or checked_status != mailbox_wire.OK or payload != mailbox_wire.CAPABILITY or
                    response.opcode != mailbox_wire.HELLO or response.transaction != mailbox.transaction or
                    response.nonce != mailbox.nonce or response.epoch != expected_epoch or
                    after_seq != mailbox.transaction or after_status != 0):
                raise wire.ProtocolError('mailbox HELLO sequence/status/epoch mismatch; outcome unresolved')
            memory.release()
            session._guest_complete('HELLO reply/status checked and bridge release verified')
            session._bridge_presence = session._bridge_provenance()
            session.event('bridge-presence-verified', source='mailbox-hello-and-release', version=hb.VERSION)
            result = dict(before_seq=before_seq, before_status=before_status,
                          committed_seq=mailbox.transaction, after_seq=after_seq,
                          after_status=after_status, response_opcode=response.opcode,
                          response_transaction=response.transaction, response_nonce=f'{response.nonce:016x}',
                          response_epoch=response.epoch, response_sha256=response_sha256,
                          response_status=status, expected_epoch=expected_epoch,
                          elapsed_seconds=session.clock()-started, released=True, bridge_version=hb.VERSION)
            session.event('mailbox-hello-verified', **result)
            return result
        except BaseException:
            session.status.mode = 'unknown'
            session._bridge_presence = None
            publish('quarantine', 'Mailbox HELLO outcome unresolved; guard retained; no replay')
            raise

    return session._operation(operation, admission=admission)
