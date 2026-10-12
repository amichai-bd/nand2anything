"""Bounded-credit host file state for the existing Pump; deliberately no transport.

The caller checks session authority around I/O and calls ack_sent only after a
complete, on-time write. Failure is latched; nothing here retries an operation.
Legacy READY grants one credit. `file-burst-v1/W` READY grants a bounded window
of streaming CHUNK/NEXT credits with one cumulative receipt; nothing is replayed.
"""
from collections import deque
import hashlib
import math
import re

from . import n2l_digest as digests
from . import n2l_live as live
from . import n2l_workbench_wire as wire

CAPABILITY = b'file-v1;idle-child-v1;no-replace-publish-v1'
READY = b'N2LW2\0' + CAPABILITY + b'\0IDLE'
# The codec and fake-clock model retain the three-credit burst bound. Physical
# executable-size upload stopped responding with three CHUNKs in flight, so
# deployed sessions stay on the proved one-credit request/event/receipt path
# until a separate physical qualification establishes a larger safe bound.
BURST_WINDOW = 3
DEPLOYED_WINDOW = 1
BURST_READY = re.compile(rb'N2LW2\0' + re.escape(CAPABILITY) + rb';file-burst-v1/([2-8])\0IDLE')
HASH_READY = b'N2LW2\0' + CAPABILITY + b';file-burst-v1/4;file-hash-v1/55/60\0IDLE'
# A relay whose worker implements BEGIN kind 5 (host-only delete) says so; the host never
# sends kind 5 otherwise, because an older relay faults the whole session on it.
DELETE_READY = b'N2LW2\0' + CAPABILITY + b';file-burst-v1/4;file-hash-v1/55/60;file-delete-v1\0IDLE'
STREAMING = (wire.Operation.CHUNK, wire.Operation.NEXT)
# Mailbox v3 chain successors (hostbridge/HAS.md "Request identity, credit and chains"); the guest enforces the same set.
SUCCESSORS = {wire.Operation.BEGIN: (wire.Operation.PATH,),
              wire.Operation.PATH: (wire.Operation.PATH, wire.Operation.COMMIT),
              wire.Operation.SEAL: (wire.Operation.MODE, wire.Operation.PUBLISH),
              wire.Operation.MODE: (wire.Operation.PUBLISH,),
              wire.Operation.RETARGET: (wire.Operation.RETARGET, wire.Operation.PUBLISH)}
CHAIN_SLOTS = 3
OP_SECONDS = 7  # includes bounded transport around the guest's <=5s worker step
HASH_SECONDS = 60  # immutable negotiated 55s worker + 5s receipt margin
HASH_OPERATIONS = (wire.Operation.SEAL, wire.Operation.MODE, wire.Operation.PUBLISH, wire.Operation.CANCEL)


def ready_window(frame, session):
    """Exact capability negotiation: legacy READY -> 1, file-burst-v1/W -> min(W, host bound).

    Anything else is a mismatch, never a downgrade or a mid-session reinterpretation.
    """
    data = frame.data if type(frame.data) is bytes else b''
    expected = live.Frame(live.READY, session, total=len(data), data=data, version=live.WORKBENCH_VERSION)
    if frame != expected:
        raise live.ProtocolError('workbench capability/initial state mismatch')
    if data == READY:
        return 1
    if data in (HASH_READY, DELETE_READY):
        return min(4, BURST_WINDOW, DEPLOYED_WINDOW)
    match = BURST_READY.fullmatch(data)
    if not match:
        raise live.ProtocolError('workbench capability/initial state mismatch')
    return min(int(match[1]), BURST_WINDOW, DEPLOYED_WINDOW)


class Stream:
    """Pump-driven bounded stream: CHUNK upload bytes or NEXT read range under one UI credit.

    The Pump issues fragments as window credits allow, validates every event in
    order, and reports sent versus guest-acknowledged bytes honestly. Cancel only
    stops new fragments; already-sent fragments are never replayed or retracted.
    """
    def __init__(self, operation, *, data=b'', offset=0, length=0, fragment=wire.CHUNK, limit=wire.LIMIT):
        self.operation = wire.operation(operation)
        if self.operation not in STREAMING:
            raise live.ProtocolError('stream requires CHUNK or NEXT')
        wire.integer(fragment, 1, wire.CHUNK)
        wire.integer(offset, 0, 2**64-1)
        if self.operation == wire.Operation.CHUNK:
            if type(data) is not bytes or not data or len(data) > limit:
                raise live.ProtocolError('stream upload bytes bounds')
            self.total = len(data)
        else:
            self.total = wire.integer(length, 1, limit)
        self.read_fragment = wire.CHUNK
        self.data, self.offset, self.fragment = data, offset, fragment
        self.issued = 0          # fragments handed to the Pump for writing
        self.sent = 0            # payload bytes in completely written requests
        self.acknowledged = 0    # payload bytes the guest reported (events received)
        self.collected = bytearray()
        self.events = 0
        self.generation = 0
        self.last = None
        self.cancelled = False
        self.halted = False      # a FAILED/UNKNOWN event stops issuing; nothing is replayed
        self.failure = None      # job-level failure text (e.g. file changed during read)
        self.finished = False
        self.sha256 = None       # host SHA-256 of the collected bytes once proved
        self.digest = digests.SHA256  # session digest of the guest's terminal event; the Pump sets v4's

    @property
    def fragments(self):
        count = -(-self.total // self.fragment)
        return count if self.operation == wire.Operation.CHUNK else -(-self.total // self.read_fragment) + 1

    def cancel(self):
        self.cancelled = True

    def next_request(self):
        """Next fragment request or None when exhausted/cancelled; the Pump owns credit."""
        if self.cancelled or self.halted or self.finished or self.issued >= self.fragments:
            return None
        index = self.issued
        if self.operation == wire.Operation.CHUNK:
            at = index*self.fragment
            request = wire.Request(self.operation, index, self.offset+at, self.data[at:at+self.fragment])
        else:
            request = wire.Request(self.operation, index, self.offset+min(index*self.read_fragment, self.total))
        self.issued += 1
        return request

    def written(self, request):
        self.sent += len(request.data)

    def accept(self, event):
        """Validate one in-order streaming event; ProtocolError means no replay."""
        if event.operation != self.operation:
            raise live.ProtocolError('stream event operation mismatch')
        if event.outcome != 1:
            self.last, self.halted = event, True
            self.events += 1
            self.generation = event.generation
            return False  # caller latches FAILED/UNKNOWN; nothing further is issued
        if event.sequence != self.events + (1 if self.operation == wire.Operation.CHUNK else 0):
            raise live.ProtocolError('stream event sequence mismatch')
        if self.operation == wire.Operation.CHUNK:
            expected = self.offset + min((self.events+1)*self.fragment, self.total)
            if event.offset != expected or event.state != 2:
                raise live.ProtocolError('upload acknowledgment offset/state mismatch')
            self.acknowledged = expected - self.offset
        else:
            if event.offset != self.offset + len(self.collected):
                raise live.ProtocolError('read fragment offset mismatch')
            if event.state == 7:
                if event.count or len(event.data) != 32:
                    raise live.ProtocolError('read terminal digest shape')
                if digests.field(self.digest, self.collected) != event.data:
                    raise live.ProtocolError('download terminal digest mismatch')
                if self.events != self.fragments-1:
                    # Consistent early terminal: the file shrank to a fragment boundary
                    # (or to the read offset) after STAT. Same job failure as a short
                    # fragment; the digest above proves the kept bytes are consistent.
                    return self._shrunk(event)
                self.sha256 = hashlib.sha256(self.collected).hexdigest()
            else:
                full = min(self.read_fragment, self.total-len(self.collected))
                if event.state != 5 or event.count != len(event.data) or len(event.data) > full or not event.data:
                    raise live.ProtocolError('read fragment bounds')
                self.collected += event.data
                if len(event.data) < full:
                    # Consistent but short: the file shrank after STAT. The job fails
                    # explicitly (already-issued predicted fragments come back FAILED
                    # from the guest); the session and channel stay healthy.
                    return self._shrunk(event)
            self.acknowledged = len(self.collected)
        self.events += 1
        self.generation = event.generation
        self.last = event
        self.finished = self.events == self.fragments
        return self.finished

    def _shrunk(self, event):
        self.halted = True  # nothing further is issued; nothing issued is re-sent
        self.failure = 'guest file changed during burst read; explicit Cancel required'
        self.events += 1
        self.generation = event.generation
        self.last = event
        return False

    @property
    def drained(self):
        return self.events == self.issued

    @property
    def complete(self):
        """All issued fragments answered and nothing more to issue."""
        return self.drained and (self.finished or self.cancelled or self.halted)

    def progress(self):
        return dict(operation=self.operation.name, total=self.total, sent=self.sent,
                    acknowledged=self.acknowledged, issued=self.issued, cancelled=self.cancelled)


class Chain:
    """Mailbox v3: ordered non-streaming requests of one job sent in one record.

    Every member gets its own in-order event; the Pump completes the chain after
    their receipt. A member after a failed one fails in the guest without side
    effects, so the chain's outcome is its first non-OK event, else the last.
    """
    def __init__(self, requests):
        self.requests = tuple(requests)
        if not 1 <= len(self.requests) <= CHAIN_SLOTS or not all(isinstance(r, wire.Request) for r in self.requests):
            raise live.ProtocolError('chain requires 1..3 typed file requests')
        for before, after in zip(self.requests, self.requests[1:]):
            if after.operation not in SUCCESSORS.get(before.operation, ()):
                raise live.ProtocolError('chain order not admitted')
        self.events = []
        self.issued = False
        self.cancelled = False   # a chain is never partially cancelled
        self.failure = None

    def accept(self, event):
        if len(self.events) >= len(self.requests) or event.operation != self.requests[len(self.events)].operation:
            raise live.ProtocolError('chain event operation mismatch')
        self.events.append(event)

    @property
    def complete(self):
        return len(self.events) == len(self.requests)

    @property
    def result(self):
        return next((e for e in self.events if e.outcome != 1), self.events[-1] if self.events else None)

    @property
    def operation(self):
        return self.result.operation if self.complete else self.requests[-1].operation

    @property
    def generation(self):
        return self.events[-1].generation if self.events else 0

    def __getattr__(self, name):
        # A completed chain reads like its outcome event (outcome, state, error, ...).
        if name.startswith('_') or name in ('events', 'requests'):
            raise AttributeError(name)
        if not self.complete:
            raise AttributeError(name)
        return getattr(self.result, name)


class FileChannel:
    def __init__(self, session, *, block=False):
        wire.integer(session, 1, 2**64-1)
        self.block = block
        self.session = session
        self.ready = False
        self.window = 1
        self.chain = False       # mailbox v3 negotiated ordered chains
        self.hash_seconds = OP_SECONDS
        self.delete = False
        self.failed = None
        self.request_id = 0
        self.job = 0
        self.generation = 0
        self.operation = None
        self.outstanding = deque()  # [request_id, Request, deadline] awaiting an event
        self.unacked = []           # [Event, deadline] awaiting the cumulative receipt
        self.terminal = True

    @property
    def pending(self):
        return self.outstanding[0][1] if self.outstanding else None

    @property
    def event(self):
        return self.unacked[-1][0] if self.unacked else None

    @property
    def deadline(self):
        bounds = [x[2] for x in self.outstanding] + [x[1] for x in self.unacked]
        return min(bounds) if bounds else None

    @property
    def ack_due(self):
        """Receipt when drained, when W events wait, or at once for an UNKNOWN (then fault)."""
        return bool(self.unacked) and (not self.outstanding or len(self.unacked) >= self.window
                                       or any(x[0].outcome == 3 for x in self.unacked))

    def fail(self, reason):
        if self.failed is None:
            self.failed = reason
        raise live.ProtocolError(self.failed)

    def check(self, now):
        if self.failed is not None:
            raise live.ProtocolError(self.failed)
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            self.fail('invalid monotonic time')
        deadline = self.deadline
        if deadline is not None and now >= deadline:
            self.fail('file outcome/ACK deadline; no replay')

    def accept_ready(self, frame):
        if self.failed is not None:
            raise live.ProtocolError(self.failed)
        if self.ready:
            self.fail('workbench capability/initial state mismatch')
        try:
            self.window = ready_window(frame, self.session)
            self.hash_seconds = HASH_SECONDS if frame.data in (HASH_READY, DELETE_READY) else OP_SECONDS
            self.delete = frame.data == DELETE_READY
        except live.ProtocolError as exc:
            self.fail(str(exc))
        self.ready = True

    def credit(self, operation, *, receipted=False):
        """True when a request of this operation may be issued now under the negotiated window.

        ``receipted``: a v3 record carrying the receipt of every unacknowledged event
        precedes this request, so the guest releases those slots first."""
        if not self.ready or self.failed is not None:
            return False
        unacked = [] if receipted else self.unacked
        streaming = (self.window > 1 and operation in STREAMING and self.job
                     and not self.terminal
                     and all(x[1].operation == operation for x in self.outstanding)
                     and all(x[0].operation == operation for x in unacked))
        if streaming:
            return len(self.outstanding) + len(unacked) < self.window
        if self.chain and self.outstanding and not unacked:
            return (len(self.outstanding) < CHAIN_SLOTS and
                    operation in SUCCESSORS.get(self.outstanding[-1][1].operation, ()))
        return not self.outstanding and not unacked

    def start(self, job, request, now, *, receipted=False):
        self.check(now)
        if not isinstance(request, wire.Request):
            raise live.ProtocolError('typed file request required')
        if not self.credit(request.operation, receipted=receipted):
            raise live.ProtocolError('file service not ready or credit unavailable')
        if request.operation == wire.Operation.BEGIN:
            if not self.terminal or job <= self.job:
                raise live.ProtocolError('new file job requires terminal predecessor and new ID')
        elif not self.job or job != self.job or self.terminal:
            raise live.ProtocolError('no matching active file job')
        if self.request_id == 2**32-1:
            self.fail('file request IDs exhausted')
        frame = request.frame(self.session, job, self.request_id+1, block=self.block)
        self.request_id += 1
        self.job = job
        self.operation = request.operation
        self.terminal = False
        seconds = 600 if self.block else (self.hash_seconds if request.operation in HASH_OPERATIONS else OP_SECONDS)
        self.outstanding.append([self.request_id, request, now + seconds])
        return frame

    def receive(self, frame, now):
        self.check(now)
        if not self.ready or not self.request_id:
            self.fail('unexpected file event')
        if self.outstanding:
            request_id, request, deadline = self.outstanding[0]
        else:
            request_id, request, deadline = self.request_id, None, now + OP_SECONDS  # asynchronous loss bound
        try:
            value = wire.Event.parse(frame, self.session, self.job, request_id)
        except live.ProtocolError as exc:
            self.fail(str(exc))
        if value.generation != self.generation+1:
            self.fail('file event generation mismatch')
        expected = request.operation if request is not None else self.operation
        if value.operation != expected:
            self.fail('file event operation mismatch')
        if request is None and (self.terminal or value.outcome != 3 or value.state != 10 or value.cleanup != 3):
            self.fail('only active-job loss may follow an acknowledged event')
        if request is not None:
            self.outstanding.popleft()
        self.generation = value.generation
        # Outstanding request's absolute deadline is never extended by a reply.
        self.unacked.append([value, deadline])
        return value

    def acknowledgement(self, now):
        """Cumulative receipt for every unacknowledged event, identified by the newest."""
        self.check(now)
        if not self.unacked:
            raise live.ProtocolError('no event to acknowledge')
        return wire.acknowledge(self.session, self.job, self.request_id-len(self.outstanding), self.generation)

    def ack_sent(self, frame, now):
        self.check(now)
        if not self.unacked:
            self.fail('no outstanding event ACK')
        try:
            wire.check_ack(frame, self.session, self.job, self.request_id-len(self.outstanding), self.generation)
        except live.ProtocolError as exc:
            self.fail(str(exc))
        acked = [x[0] for x in self.unacked]
        self.unacked.clear()
        last = acked[-1]
        self.terminal = last.outcome == 1 and last.state in (7, 8)
        if any(value.outcome == 3 for value in acked):
            self.fail('guest file outcome UNKNOWN; preserve evidence, no replay')
        return acked

    def stop(self):
        self.failed = self.failed or 'session stopped; no later file writes'
        self.ready = False
