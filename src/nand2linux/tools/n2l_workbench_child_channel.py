"""Host child-credit state; no transport, implicit launch or process claims."""
import math

from . import n2l_live as live
from . import n2l_workbench_child_wire as wire
from .n2l_workbench_channel import OP_SECONDS

DESCRIPTOR_SECONDS = 30


class ChildChannel:
    def __init__(self, session):
        self.session = session
        self.reservation = 0
        self.request_id = 0
        self.generation = 0
        self.state = None  # IDLE is local, not a terminal wire event
        self.pending = None
        self.operation = None
        self.event = None
        self.failed = None
        self.deadline = None
        self.descriptor_deadline = None
        self.descriptor = bytearray()
        self.expected_size = 0
        self.fragment = 0
        self.cleanup_requested = False

    def fail(self, reason):
        self.failed = self.failed or reason
        raise live.ProtocolError(self.failed)

    def check(self, now):
        if self.failed:
            raise live.ProtocolError(self.failed)
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            self.fail('invalid child monotonic time')
        if any(bound is not None and now >= bound for bound in (self.deadline, self.descriptor_deadline)):
            self.fail('child control/descriptor deadline; no replay')

    def start(self, reservation, request, now):
        self.check(now)
        if self.pending is not None or self.event is not None:
            raise live.ProtocolError('child credit unavailable')
        if not isinstance(request, wire.Request):
            raise live.ProtocolError('typed child request required')
        if self.request_id == 2**32-1:
            self.fail('child request identity exhausted')
        frame = request.frame(self.session, reservation, self.request_id+1)
        op = wire.Operation(request.operation)
        if op == wire.Operation.BEGIN:
            if self.state is not None or reservation <= self.reservation:
                raise live.ProtocolError('child slot occupied or reservation reused')
        elif reservation != self.reservation or self.state is None:
            raise live.ProtocolError('child reservation mismatch')
        elif op == wire.Operation.DATA:
            if (self.state != wire.State.PREPARING or request.sequence != self.fragment+1
                    or request.offset != len(self.descriptor)
                    or len(self.descriptor)+len(request.data) > self.expected_size):
                raise live.ProtocolError('child descriptor order/bounds')
        elif op == wire.Operation.COMMIT:
            if self.state != wire.State.PREPARING or len(self.descriptor) != self.expected_size:
                raise live.ProtocolError('incomplete child descriptor')
            wire.Descriptor.parse(bytes(self.descriptor))
        elif op == wire.Operation.RUN and self.state != wire.State.RESERVED:
            raise live.ProtocolError('RUN requires committed reservation')
        elif op == wire.Operation.CANCEL and self.state not in (wire.State.PREPARING, wire.State.RESERVED):
            raise live.ProtocolError('CANCEL cannot terminate a launched child')
        elif op == wire.Operation.CLEANUP and self.state != wire.State.RUNNING:
            raise live.ProtocolError('CLEANUP requires running child')
        if op == wire.Operation.BEGIN:
            self.reservation = reservation
            self.state = wire.State.PREPARING
            self.expected_size = int.from_bytes(request.data, 'big')
            self.descriptor.clear(); self.fragment = 0
            self.cleanup_requested = False
            self.descriptor_deadline = now+DESCRIPTOR_SECONDS
        elif op == wire.Operation.DATA:
            self.descriptor.extend(request.data)
            self.fragment = request.sequence
        elif op == wire.Operation.CLEANUP:
            self.cleanup_requested = True
        self.request_id += 1
        self.operation = op
        self.pending = request
        self.deadline = now+OP_SECONDS
        return frame

    def receive(self, frame, now):
        self.check(now)
        if self.event is not None or not self.request_id or self.state is None:
            self.fail('unexpected child event')
        try:
            value = wire.Event.parse(frame, self.session, self.reservation, self.request_id)
        except live.ProtocolError as exc:
            self.fail(str(exc))
        if value.generation != self.generation+1 or value.operation != self.operation:
            self.fail('child event generation/operation mismatch')
        terminal = (wire.State.EXITED, wire.State.LAUNCH_ERROR, wire.State.UNKNOWN)
        if self.pending is None:
            if self.state != wire.State.RUNNING or value.state not in terminal:
                self.fail('unexpected asynchronous child transition')
        else:
            allowed = {
                wire.Operation.BEGIN: (wire.State.PREPARING,),
                wire.Operation.DATA: (wire.State.PREPARING,),
                wire.Operation.COMMIT: (wire.State.RESERVED, wire.State.LAUNCH_ERROR),
                wire.Operation.RUN: (wire.State.RUNNING, wire.State.EXITED, wire.State.LAUNCH_ERROR),
                wire.Operation.CANCEL: (wire.State.CANCELLED,),
                wire.Operation.CLEANUP: (wire.State.RUNNING, wire.State.EXITED, wire.State.LAUNCH_ERROR),
            }[self.operation]
            if value.state not in allowed and value.state != wire.State.UNKNOWN:
                self.fail('child operation/state mismatch')
        self.generation = value.generation
        self.event = value
        if self.deadline is None:
            self.deadline = now+OP_SECONDS
        return value

    def acknowledgement(self, now):
        self.check(now)
        if self.event is None:
            raise live.ProtocolError('no child event to acknowledge')
        return wire.acknowledge(self.session, self.reservation, self.request_id, self.generation)

    def ack_sent(self, frame, now):
        self.check(now)
        if self.event is None:
            self.fail('no pending child receipt')
        try:
            wire.check_ack(frame, self.session, self.reservation, self.request_id, self.generation)
        except live.ProtocolError as exc:
            self.fail(str(exc))
        value = self.event
        self.event = self.pending = None
        self.deadline = None
        self.state = wire.State(value.state)
        if self.state != wire.State.PREPARING:
            self.descriptor_deadline = None
            self.descriptor.clear()
        if self.state in (wire.State.EXITED, wire.State.LAUNCH_ERROR, wire.State.CANCELLED):
            self.state = None
        elif self.state == wire.State.UNKNOWN:
            self.fail('child lifetime UNKNOWN; no slot reuse')
        return value

    def stop(self):
        self.failed = self.failed or 'child session stopped; no replay'
