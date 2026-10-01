"""Bounded file envelopes over N2LV/2; no I/O, credit, retry or capability grants.

This is a wire representation, not a serialization of the guest's native structs.
Guardian adapters must translate fields explicitly and enforce service state.
"""
from dataclasses import dataclass, field
from enum import IntEnum
import struct

from . import n2l_live as live

CHUNK = 128
BLOCK_CHUNK = 65400
RAW_HEADER = struct.Struct('>2sBBQIIHH')


class BlockFrame(live.Frame):
    """Mailbox-only raw envelope; its record provides the integrity digest."""
    def encode(self):
        if (self.version != 2 or self.offset or self.total != len(self.data) or
                len(self.data) > BLOCK_CHUNK+EVENT.size):
            raise live.ProtocolError("mailbox frame bounds")
        return RAW_HEADER.pack(b"NV", 2, self.kind, self.session, self.seq, self.base, 0, len(self.data))+self.data



class Operation(IntEnum):
    BEGIN = 1
    PATH = 2
    COMMIT = 3
    CHUNK = 4
    SEAL = 5
    MODE = 6
    PUBLISH = 7
    RETARGET = 8
    NEXT = 9
    CLOSE = 10
    CANCEL = 11


# Big-endian, fixed-width. Length is inferred from the enclosing frame.
REQUEST = struct.Struct('>BIQ')  # operation, fragment sequence, file offset
EVENT = struct.Struct('>IBBBBBiiIQ')  # generation, operation, outcome, state, cleanup, phase,
# errno, count, fragment sequence, file offset; followed by <=128 data bytes.
BEGIN = struct.Struct('>IIIIQ32s')
STAT = struct.Struct('>QQQII')
LIMIT = 256 * 1024


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise live.ProtocolError('file integer bounds')
    return value


def operation(value):
    if isinstance(value, Operation):
        return value
    integer(value, 1, 11)
    return Operation(value)


def payload(value, *, block=False):
    if type(value) is not bytes or len(value) > (BLOCK_CHUNK if block else CHUNK):
        raise live.ProtocolError('file payload bounds')
    return value


def envelope(kind, session, job, request, data, *, block=False):
    integer(session, 1, 2**64-1)
    integer(job, 1, 2**32-1)
    integer(request, 1, 2**32-1)
    frame = (BlockFrame if block else live.Frame)(kind, session, seq=request, base=job, total=len(data),
                       data=data, version=live.WORKBENCH_VERSION)
    frame.encode()
    return frame


def check(frame, kind, session, job, request):
    # Re-encode validates bounds even when callers construct Frame directly.
    frame.encode()
    integer(session, 1, 2**64-1)
    integer(job, 1, 2**32-1)
    integer(request, 1, 2**32-1)
    if (frame.version != live.WORKBENCH_VERSION or frame.kind != kind
            or (frame.session, frame.base, frame.seq) != (session, job, request)
            or frame.offset != 0 or frame.total != len(frame.data)):
        raise live.ProtocolError('file envelope identity/shape')
    return frame.data


@dataclass(frozen=True)
class Request:
    operation: Operation
    sequence: int = 0
    offset: int = 0
    data: bytes = b''

    def frame(self, session, job, request, *, block=False):
        head = REQUEST.pack(operation(self.operation), integer(self.sequence, 0, 2**32-1),
                            integer(self.offset, 0, 2**64-1))
        return envelope(live.FILE_REQUEST, session, job, request, head + payload(self.data, block=block), block=block)

    @classmethod
    def parse(cls, frame, session, job, request):
        data = check(frame, live.FILE_REQUEST, session, job, request)
        if not REQUEST.size <= len(data) <= REQUEST.size + (BLOCK_CHUNK if isinstance(frame, BlockFrame) else CHUNK):
            raise live.ProtocolError('file request length')
        op, sequence, offset = REQUEST.unpack(data[:REQUEST.size])
        return cls(operation(op), sequence, offset, data[REQUEST.size:])


@dataclass(frozen=True)
class Event:
    operation: Operation
    outcome: int
    state: int
    cleanup: int
    phase: int
    error: int = 0
    count: int = 0
    sequence: int = 0
    offset: int = 0
    data: bytes = b''
    generation: int = field(kw_only=True)

    def frame(self, session, job, request, *, block=False):
        head = EVENT.pack(integer(self.generation, 1, 2**32-1), operation(self.operation), integer(self.outcome, 1, 3),
                          integer(self.state, 0, 10), integer(self.cleanup, 0, 3),
                          integer(self.phase, 0, 14), integer(self.error, 0, 4095),
                          integer(self.count, -2**31, 2**31-1),
                          integer(self.sequence, 0, 2**32-1),
                          integer(self.offset, 0, 2**64-1))
        return envelope(live.FILE_EVENT, session, job, request, head + payload(self.data, block=block), block=block)

    @classmethod
    def parse(cls, frame, session, job, request):
        data = check(frame, live.FILE_EVENT, session, job, request)
        if not EVENT.size <= len(data) <= EVENT.size + (BLOCK_CHUNK if isinstance(frame, BlockFrame) else CHUNK):
            raise live.ProtocolError('file event length')
        generation, *fields = EVENT.unpack(data[:EVENT.size])
        result = cls(*fields, data[EVENT.size:], generation=generation)
        result.frame(session, job, request, block=isinstance(frame, BlockFrame))  # validates enum/range fields
        return result


def acknowledge(session, job, request, generation):
    """Construct an identity-only event receipt, not an operation retry."""
    return envelope(live.FILE_EVENT_ACK, session, job, request,
                    struct.pack('>I', integer(generation, 1, 2**32-1)))


def check_ack(frame, session, job, request, generation):
    expected = struct.pack('>I', integer(generation, 1, 2**32-1))
    if check(frame, live.FILE_EVENT_ACK, session, job, request) != expected:
        raise live.ProtocolError('file acknowledgement generation mismatch')


@dataclass(frozen=True)
class Begin:
    kind: int  # 1 upload, 2 read, 3 list, 4 stat, 5 delete, 6 mkdir, 7 rmdir
    path_bytes: int  # includes the terminal NUL
    length: int = 0
    offset: int = 0
    sha256: bytes = bytes(32)

    def encode(self, limit=LIMIT):
        """``limit``: the negotiated per-file bound (mailbox v3 raises it)."""
        integer(self.kind, 1, 7)
        if self.kind >= 5 and (self.length or self.offset):
            raise live.ProtocolError('filesystem mutation takes no length or offset')
        integer(self.path_bytes, 2, 4096)
        integer(self.length, 0, limit)
        integer(self.offset, 0, 2**64-1)
        if type(self.sha256) is not bytes or len(self.sha256) != 32:
            raise live.ProtocolError('SHA256 must be 32 bytes')
        if self.kind == 2 and (not self.length or self.offset > 2**63-1-self.length):
            raise live.ProtocolError('read range bounds')
        return BEGIN.pack(self.kind, self.path_bytes, self.length, 0, self.offset, self.sha256)

    @classmethod
    def parse(cls, data):
        if type(data) is not bytes or len(data) != BEGIN.size:
            raise live.ProtocolError('BEGIN length')
        kind, path_bytes, length, reserved, offset, digest = BEGIN.unpack(data)
        if reserved:
            raise live.ProtocolError('BEGIN reserved field')
        value = cls(kind, path_bytes, length, offset, digest)
        value.encode()
        return value


def encode_mode(mode):
    integer(mode, 0, 0o777)
    if mode not in (0o600, 0o700):
        raise live.ProtocolError('explicit mode must be 0600 or 0700')
    return struct.pack('>I', mode)


def parse_mode(data):
    if type(data) is not bytes or len(data) != 4:
        raise live.ProtocolError('MODE length')
    mode, = struct.unpack('>I', data)
    encode_mode(mode)
    return mode


@dataclass(frozen=True)
class Stat:
    size: int
    device: int
    inode: int
    mode: int

    def encode(self):
        return STAT.pack(integer(self.size, 0, 2**64-1), integer(self.device, 0, 2**64-1),
                         integer(self.inode, 0, 2**64-1), integer(self.mode, 0, 2**32-1), 0)

    @classmethod
    def parse(cls, data):
        if type(data) is not bytes or len(data) != STAT.size:
            raise live.ProtocolError('STAT length')
        size, device, inode, mode, reserved = STAT.unpack(data)
        if reserved:
            raise live.ProtocolError('STAT reserved field')
        return cls(size, device, inode, mode)


def c_definitions():
    """Constants only; C adapters explicitly translate native service fields."""
    values = {'VERSION': live.WORKBENCH_VERSION, 'FILE_REQUEST': live.FILE_REQUEST,
              'FILE_EVENT': live.FILE_EVENT, 'FILE_EVENT_ACK': live.FILE_EVENT_ACK,
              'CHUNK': CHUNK, 'REQUEST_BYTES': REQUEST.size, 'EVENT_BYTES': EVENT.size,
              'BEGIN_BYTES': BEGIN.size, 'STAT_BYTES': STAT.size, 'LIMIT': LIMIT}
    values.update({f'OP_{op.name}': int(op) for op in Operation})
    return ''.join(f'#define W_{name} {value}\n' for name, value in values.items())
