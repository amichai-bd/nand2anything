"""Explicit child reservation/Run records, over the existing N2LV/2 codec.

Representation only: the guardian must enforce descriptor credit, child lifetime,
actual transmission and reaping. No shell parsing, PATH lookup or implicit Run.
"""
from dataclasses import dataclass
from enum import IntEnum
import struct

from . import n2l_live as live
from . import n2l_workbench_wire as common

CHUNK = common.CHUNK
ARGV_BYTES = 4096
CWD_BYTES = 4095
ARGC = 32
DESCRIPTOR_LIMIT = 4 + CWD_BYTES + ARGV_BYTES + ARGC
REQUEST = struct.Struct('>BII')
EVENT = struct.Struct('>IBBiii')


class Operation(IntEnum):
    BEGIN = 1
    DATA = 2
    COMMIT = 3
    RUN = 4
    CANCEL = 5  # descriptor/reservation only, before Run
    CLEANUP = 6  # explicit request to terminate the owned running reservation


class State(IntEnum):
    PREPARING = 1
    RESERVED = 2
    RUNNING = 3
    EXITED = 4
    LAUNCH_ERROR = 5
    CANCELLED = 6
    UNKNOWN = 7


def enum(value, kind):
    if type(value) is kind:
        return value
    common.integer(value, 1, max(kind))
    return kind(value)


@dataclass(frozen=True)
class Descriptor:
    argv: tuple
    cwd: bytes

    def encode(self):
        if type(self.argv) is not tuple or not 1 <= len(self.argv) <= ARGC:
            raise live.ProtocolError('child argv count')
        if (type(self.cwd) is not bytes or not self.cwd.startswith(b'/')
                or b'\0' in self.cwd or len(self.cwd) > CWD_BYTES):
            raise live.ProtocolError('child absolute cwd required')
        if any(type(a) is not bytes or b'\0' in a or len(a) >= ARGV_BYTES for a in self.argv):
            raise live.ProtocolError('child argument bytes')
        if not self.argv[0].startswith(b'/') or sum(len(a)+1 for a in self.argv) > ARGV_BYTES:
            raise live.ProtocolError('child absolute executable/argv bound')
        return (struct.pack('>HH', len(self.argv), len(self.cwd)) + self.cwd
                + b''.join(struct.pack('>H', len(a))+a for a in self.argv))

    @classmethod
    def parse(cls, data):
        if type(data) is not bytes or not 8 <= len(data) <= DESCRIPTOR_LIMIT:
            raise live.ProtocolError('child descriptor length')
        argc, cwd_size = struct.unpack('>HH', data[:4])
        if not 1 <= argc <= ARGC or not 1 <= cwd_size <= CWD_BYTES:
            raise live.ProtocolError('child descriptor counts')
        end = 4+cwd_size
        if end > len(data):
            raise live.ProtocolError('child cwd truncated')
        cwd, args = data[4:end], []
        for _ in range(argc):
            if end+2 > len(data):
                raise live.ProtocolError('child argument length truncated')
            size, = struct.unpack('>H', data[end:end+2]); end += 2
            if end+size > len(data):
                raise live.ProtocolError('child argument truncated')
            args.append(data[end:end+size]); end += size
        if end != len(data):
            raise live.ProtocolError('child descriptor trailing bytes')
        value = cls(tuple(args), cwd)
        if value.encode() != data:
            raise live.ProtocolError('noncanonical child descriptor')
        return value


@dataclass(frozen=True)
class Request:
    operation: Operation
    sequence: int = 0
    offset: int = 0
    data: bytes = b''

    def frame(self, session, reservation, request):
        op = enum(self.operation, Operation)
        common.integer(self.sequence, 0, 2**32-1)
        common.integer(self.offset, 0, DESCRIPTOR_LIMIT)
        common.payload(self.data)
        if op == Operation.DATA:
            if not self.sequence or not self.data or self.offset+len(self.data) > DESCRIPTOR_LIMIT:
                raise live.ProtocolError('child descriptor fragment bounds')
        elif self.sequence or self.offset:
            raise live.ProtocolError('child control fragment fields must be zero')
        if op == Operation.BEGIN:
            if len(self.data) != 4 or not 8 <= int.from_bytes(self.data, 'big') <= DESCRIPTOR_LIMIT:
                raise live.ProtocolError('child BEGIN size')
        elif op != Operation.DATA and self.data:
            raise live.ProtocolError('child control payload must be empty')
        return common.envelope(live.CHILD_REQUEST, session, reservation, request,
            REQUEST.pack(op, self.sequence, self.offset)+self.data)

    @classmethod
    def parse(cls, frame, session, reservation, request):
        data = common.check(frame, live.CHILD_REQUEST, session, reservation, request)
        if not REQUEST.size <= len(data) <= REQUEST.size+CHUNK:
            raise live.ProtocolError('child request length')
        value = cls(*REQUEST.unpack(data[:REQUEST.size]), data[REQUEST.size:])
        value.frame(session, reservation, request)
        return value


@dataclass(frozen=True)
class Event:
    generation: int
    operation: Operation
    state: State
    error: int = 0
    code: int = -1
    signal: int = 0

    def frame(self, session, reservation, request):
        common.integer(self.generation, 1, 2**32-1)
        op, state = enum(self.operation, Operation), enum(self.state, State)
        common.integer(self.error, 0, 4095)
        common.integer(self.code, -1, 255)
        common.integer(self.signal, 0, 64)
        if state == State.EXITED:
            if self.error or not ((self.code >= 0 and not self.signal) or (self.code == -1 and self.signal)):
                raise live.ProtocolError('child exit must distinguish code from signal')
        elif self.code != -1 or self.signal:
            raise live.ProtocolError('child non-exit cannot claim a status')
        if state == State.LAUNCH_ERROR and not self.error:
            raise live.ProtocolError('child launch error requires errno')
        if state not in (State.LAUNCH_ERROR, State.UNKNOWN) and self.error:
            raise live.ProtocolError('unexpected child errno')
        return common.envelope(live.CHILD_EVENT, session, reservation, request,
            EVENT.pack(self.generation, op, state, self.error, self.code, self.signal))

    @classmethod
    def parse(cls, frame, session, reservation, request):
        data = common.check(frame, live.CHILD_EVENT, session, reservation, request)
        if len(data) != EVENT.size:
            raise live.ProtocolError('child event length')
        value = cls(*EVENT.unpack(data))
        value.frame(session, reservation, request)
        return value


def acknowledge(session, reservation, request, generation):
    return common.envelope(live.CHILD_EVENT_ACK, session, reservation, request,
        struct.pack('>I', common.integer(generation, 1, 2**32-1)))


def check_ack(frame, session, reservation, request, generation):
    if frame != acknowledge(session, reservation, request, generation):
        raise live.ProtocolError('child event acknowledgement mismatch')


def c_definitions():
    values = dict(REQUEST_KIND=live.CHILD_REQUEST, EVENT_KIND=live.CHILD_EVENT,
        ACK_KIND=live.CHILD_EVENT_ACK, REQUEST_BYTES=REQUEST.size, EVENT_BYTES=EVENT.size,
        DESCRIPTOR_LIMIT=DESCRIPTOR_LIMIT, ARGV_BYTES=ARGV_BYTES, CWD_BYTES=CWD_BYTES, ARGC=ARGC)
    values.update({f'OP_{op.name}': int(op) for op in Operation})
    values.update({f'STATE_{state.name}': int(state) for state in State})
    return ''.join(f'#define C_{name} {value}\n' for name, value in values.items())
