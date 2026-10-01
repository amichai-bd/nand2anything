"""Pure N2LV framing contract. No ports, threads, processes, MMIO or shell commands.

Consumers: the console raw-session pump and matched guest PTY relay. This module
is the executable protocol oracle; it does not establish a live guest capability.
"""
from dataclasses import dataclass
import struct
import zlib

CELLS = 80 * 30
PAYLOAD = 192
MAX_UPDATE = CELLS + 4
MAX_WIRE = 222
SCAN_LIMIT = 4096
VIDEO_SEND_MS = 6000
VIDEO_ACK_MS = 2000
VIDEO_IMAGE_MS = VIDEO_SEND_MS + VIDEO_ACK_MS
HEADER = struct.Struct('>2sBBQIIHH')
VERSION = 1
WORKBENCH_VERSION = 2
VERSIONS = (VERSION, WORKBENCH_VERSION)
HELLO, READY, INPUT, INPUT_ACK, FULL, DELTA, VIDEO_ACK, RESYNC, STOP, END, LEASE, LEASE_ACK, CHILD_EXIT = range(1, 14)
KINDS = range(HELLO, CHILD_EXIT + 1)
FILE_REQUEST, FILE_EVENT, FILE_EVENT_ACK = range(14, 17)
CHILD_REQUEST, CHILD_EVENT, CHILD_EVENT_ACK = range(17, 20)
WORKBENCH_KINDS = range(HELLO, CHILD_EVENT_ACK + 1)


class ProtocolError(ValueError):
    pass


def checked_version(version):
    if type(version) is not int or version not in VERSIONS:
        raise ProtocolError('unsupported protocol version')
    return version


def crc(data):
    return zlib.crc32(data) & 0xffffffff


def cobs(data):
    out = bytearray([0])
    head, code = 0, 1
    for value in data:
        if value == 0:
            out[head] = code
            head = len(out)
            out.append(0)
            code = 1
        else:
            out.append(value)
            code += 1
            if code == 255:
                out[head] = code
                head = len(out)
                out.append(0)
                code = 1
    out[head] = code
    return bytes(out)


def uncobs(data):
    out, index = bytearray(), 0
    while index < len(data):
        code = data[index]
        index += 1
        if not code or index + code - 1 > len(data):
            raise ProtocolError('invalid COBS')
        out += data[index:index+code-1]
        index += code - 1
        if code < 255 and index < len(data):
            out.append(0)
    return bytes(out)


@dataclass(frozen=True)
class Frame:
    kind: int
    session: int
    seq: int = 0
    base: int = 0
    offset: int = 0
    total: int = 0
    data: bytes = b''
    version: int = VERSION

    def encode(self):
        checked_version(self.version)
        kinds = KINDS if self.version == VERSION else WORKBENCH_KINDS
        if (self.kind not in kinds or type(self.data) is not bytes
                or len(self.data) > PAYLOAD or not 0 < self.session < 2**64
                or not 0 <= self.seq < 2**32 or not 0 <= self.base < 2**32
                or not 0 <= self.offset <= self.total <= MAX_UPDATE
                or self.offset + len(self.data) > self.total):
            raise ProtocolError('frame bounds')
        raw = HEADER.pack(b'NV', self.version, self.kind, self.session, self.seq,
                          self.base, self.offset, self.total) + self.data
        return cobs(raw + struct.pack('>I', crc(raw))) + b'\0'

    @classmethod
    def decode(cls, wire, session, *, version=VERSION):
        expected_version = checked_version(version)
        if not wire or len(wire) > MAX_WIRE or wire[-1:] != b'\0':
            raise ProtocolError('frame length/delimiter')
        raw = uncobs(wire[:-1])
        if len(raw) < HEADER.size + 4 or crc(raw[:-4]) != int.from_bytes(raw[-4:], 'big'):
            raise ProtocolError('frame CRC')
        magic, version, kind, owner, seq, base, offset, total = HEADER.unpack(raw[:HEADER.size])
        if magic != b'NV' or version != expected_version or owner != session:
            raise ProtocolError('frame identity/version')
        frame = cls(kind, owner, seq, base, offset, total, raw[HEADER.size:-4], version)
        if frame.encode() != wire:
            raise ProtocolError('noncanonical frame')
        return frame


class Decoder:
    """Bounded delimiter resync; caller logs errors and enforces wall deadline.

    Errors invalidate video assembly. They never authorize retransmitting input.
    A valid frame resets the consecutive scan budget, not the operation deadline.
    """
    def __init__(self, session, *, version=VERSION):
        self.session = session
        self.version = checked_version(version)
        self.buffer = bytearray()
        self.dropping = False
        self.scanned = 0
        self.errors = 0

    def feed(self, data):
        if len(data) > SCAN_LIMIT:
            raise ProtocolError('feed bound')
        result = []
        for value in data:
            self.scanned += 1
            if self.scanned > SCAN_LIMIT:
                raise ProtocolError('resync scan exhausted')
            if value:
                if not self.dropping:
                    self.buffer.append(value)
                    if len(self.buffer) >= MAX_WIRE:
                        self.buffer.clear()
                        self.dropping = True
                continue
            try:
                if self.dropping:
                    raise ProtocolError('oversized frame')
                result.append(Frame.decode(bytes(self.buffer)+b'\0', self.session,
                                           version=self.version))
                self.scanned = 0
            except ProtocolError:
                self.errors += 1
                result.append(None)  # explicit corruption event in stream order
            finally:
                self.buffer.clear()
                self.dropping = False
        return result


def grid(value):
    if type(value) is not bytes or len(value) != CELLS:
        raise ProtocolError('grid must be exactly 2400 immutable bytes')
    return value


def glyphs(value):
    """Safe 1-cell VGA display: printable CP437, control bytes become middle dots.

    0xDB is U+2588 full block, sampled truth (possibly the software cursor), not
    inferred cursor position. This mapping does not claim exact font/pixel identity.
    """
    return ''.join(chr(x) if 32 <= x < 127 else bytes([x]).decode('cp437')
                   if x >= 128 else '·' for x in value)


def c_definitions():
    """Build input for the matched C peer; protocol numbers live here only."""
    names = ('CELLS', 'PAYLOAD', 'MAX_UPDATE', 'MAX_WIRE', 'SCAN_LIMIT', 'HELLO',
             'READY', 'INPUT', 'INPUT_ACK', 'FULL', 'DELTA', 'VIDEO_ACK', 'RESYNC',
             'STOP', 'END', 'LEASE', 'LEASE_ACK', 'CHILD_EXIT', 'INPUT_CHUNK', 'INPUT_WINDOW',
             'VIDEO_SEND_MS', 'VIDEO_ACK_MS', 'VIDEO_IMAGE_MS')
    return '\n'.join(f'#define V_{name} {globals()[name]}' for name in names)+'\n'


def delta(base, current):
    grid(base); grid(current)
    out, pos = bytearray(), 0
    while pos < CELLS:
        if base[pos] == current[pos]:
            pos += 1
            continue
        start = pos
        while pos < CELLS and base[pos] != current[pos]:
            pos += 1
        out += struct.pack('>HH', start, pos-start) + current[start:pos]
    return bytes(out)


def reconstruct(base, payload):
    out, pos, end = bytearray(grid(base)), 0, 0
    while pos < len(payload):
        if pos + 4 > len(payload):
            raise ProtocolError('truncated run')
        offset, size = struct.unpack('>HH', payload[pos:pos+4])
        pos += 4
        if not size or offset < end or offset + size > CELLS or pos + size > len(payload):
            raise ProtocolError('unordered/overlapping/out-of-range run')
        out[offset:offset+size] = payload[pos:pos+size]
        pos += size
        end = offset + size
    return bytes(out)


@dataclass(frozen=True)
class Update:
    seq: int
    base: int
    target: bytes
    frames: tuple


class VideoSender:
    def __init__(self, session, *, version=VERSION):
        self.session = session
        self.version = checked_version(version)
        self.base = None
        self.base_seq = 0
        self.seq = 0
        self.inflight = None
        self.pending = None
        self.full_required = True
        self.retired_ack = None

    def sample(self, actual):
        self.pending = grid(actual)  # replace only latest sample, never inflight

    def begin(self):
        if self.inflight is not None or self.pending is None:
            return None
        target, self.pending = self.pending, None
        if target == self.base and not self.full_required:
            return None
        kind, base, body = FULL, 0, target
        if self.base is not None and not self.full_required:
            changed = delta(self.base, target)
            if len(changed) < CELLS:
                kind, base, body = DELTA, self.base_seq, changed
        self.seq += 1
        if self.seq >= 2**32:
            raise ProtocolError('video sequence exhausted')
        body += struct.pack('>I', crc(target))
        frames = tuple(Frame(kind, self.session, self.seq, base, offset, len(body),
                             body[offset:offset+PAYLOAD], self.version) for offset in range(0, len(body), PAYLOAD))
        self.inflight = Update(self.seq, base, target, frames)
        return self.inflight

    def ack(self, frame):
        if self.retired_ack is not None and frame == self.retired_ack:
            return  # exact abandoned image only; never advance the acknowledged base
        item = self.inflight
        if (item is None or frame != Frame(VIDEO_ACK, self.session, item.seq,
                                          total=4, data=struct.pack('>I', crc(item.target)), version=self.version)):
            raise ProtocolError('unexpected video ACK')
        self.base, self.base_seq = item.target, item.seq
        self.inflight = None
        self.full_required = False

    def resync(self):
        """Caller aborts unsent fragments before this; never replays input."""
        if self.inflight is not None:
            self.retired_ack = Frame(VIDEO_ACK, self.session, self.inflight.seq,
                                     total=4, data=struct.pack('>I', crc(self.inflight.target)), version=self.version)
        if self.pending is None and self.inflight:
            self.pending = self.inflight.target
        if self.pending is None:
            self.pending = self.base
        self.inflight = None
        self.full_required = True


class VideoReceiver:
    def __init__(self, session, *, version=VERSION):
        self.session = session
        self.version = checked_version(version)
        self.base = None
        self.seq = 0
        self.stale = True
        self.assembly = None
        self.body = bytearray()

    def invalidate(self):
        self.stale = True
        self.assembly = None
        self.body.clear()

    def accept(self, frame):
        try:
            if (frame.version != self.version or frame.session != self.session or frame.kind not in (FULL, DELTA)
                    or frame.seq <= self.seq or not 4 <= frame.total <= MAX_UPDATE
                    or not frame.data or len(frame.data) > PAYLOAD):
                raise ProtocolError('video identity/sequence/length')
            identity = (frame.kind, frame.seq, frame.base, frame.total)
            if self.assembly is None:
                if frame.offset or (frame.kind == FULL and frame.base != 0):
                    raise ProtocolError('video start/base')
                if frame.kind == DELTA and (self.stale or self.base is None or frame.base != self.seq):
                    raise ProtocolError('delta base not acknowledged')
                self.assembly = identity
            if identity != self.assembly or frame.offset != len(self.body):
                raise ProtocolError('fragment reordered/mixed')
            self.body += frame.data
            if len(self.body) > frame.total:
                raise ProtocolError('fragment overrun')
            if len(self.body) != frame.total:
                return None
            data, digest = bytes(self.body[:-4]), bytes(self.body[-4:])
            target = grid(data) if frame.kind == FULL else reconstruct(self.base, data)
            if struct.pack('>I', crc(target)) != digest:
                raise ProtocolError('reconstructed grid CRC')
            self.base, self.seq, self.stale = target, frame.seq, False
            self.assembly = None
            self.body.clear()
            return Frame(VIDEO_ACK, self.session, self.seq, total=4, data=digest, version=self.version)
        except ProtocolError:
            self.invalidate()
            raise


INPUT_CHUNK, INPUT_WINDOW, INPUT_LIMIT = 32, 4, 4096


class InputSender:
    """Four pipelined records; no per-key roundtrip, no retry after uncertainty."""
    def __init__(self, session, *, version=VERSION):
        self.session, self.seq = session, 0
        self.version = checked_version(version)
        self.reservation = 0
        self.pending = bytearray()
        self.inflight = {}
        self.fault = None

    def bind(self, reservation):
        self.check()
        if (type(reservation) is not int or not 0 <= reservation < 2**32
                or (self.version == VERSION and reservation) or self.pending or self.inflight):
            raise ProtocolError('input reservation cannot change with pending delivery')
        self.reservation = reservation  # sequence stays session-global

    def check(self):
        if self.fault:
            raise ProtocolError(self.fault)

    def enqueue(self, data):
        self.check()
        if type(data) is not bytes or not data:
            raise ProtocolError('input bytes required')
        if len(data) + len(self.pending) + sum(map(len, self.inflight.values())) > INPUT_LIMIT:
            raise ProtocolError('input queue full; entire new submission rejected')
        self.pending += data

    def next(self):
        self.check()
        if len(self.inflight) == INPUT_WINDOW or not self.pending:
            return None
        self.seq += 1
        if self.seq >= 2**32:
            self.fail('input sequence exhausted')
        data = bytes(self.pending[:INPUT_CHUNK])
        del self.pending[:len(data)]
        self.inflight[self.seq] = data
        return Frame(INPUT, self.session, self.seq, base=self.reservation, total=len(data), data=data, version=self.version)

    def ack(self, frame):
        self.check()
        first = next(iter(self.inflight), None)
        if first is None or frame != Frame(INPUT_ACK, self.session, first,
                                           base=self.reservation, total=2, data=len(self.inflight[first]).to_bytes(2, 'big'), version=self.version):
            self.fail('input delivery ACK uncertain')
        del self.inflight[first]

    def fail(self, reason):
        self.fault = reason
        raise ProtocolError(reason)  # retain exact queued/inflight bytes as evidence


class InputReceiver:
    def __init__(self, session, *, version=VERSION):
        self.session, self.seq = session, 0
        self.version = checked_version(version)
        self.reservation = 0
        self.pending = []
        self.fault = None

    def bind(self, reservation):
        if self.fault:
            raise ProtocolError(self.fault)
        if (type(reservation) is not int or not 0 <= reservation < 2**32
                or (self.version == VERSION and reservation) or self.pending):
            raise ProtocolError('input reservation cannot change with pending delivery')
        self.reservation = reservation

    def accept(self, frame):
        if self.fault:
            raise ProtocolError(self.fault)
        if (frame.version != self.version or frame.kind != INPUT or frame.session != self.session or frame.base != self.reservation or frame.offset
                or frame.seq != self.seq + 1 or not 1 <= len(frame.data) <= INPUT_CHUNK
                or frame.total != len(frame.data) or len(self.pending) >= INPUT_WINDOW):
            self.fault = 'input frame duplicate/gap/bounds'
            raise ProtocolError(self.fault)
        self.seq = frame.seq
        self.pending.append([frame, 0])

    def delivered(self, count):
        """Account one actual PTY write. No ACK until the full record is written."""
        if self.fault or not self.pending:
            raise ProtocolError(self.fault or 'no pending input')
        frame, done = self.pending[0]
        if type(count) is not int or not 0 < count <= len(frame.data)-done:
            self.fault = 'PTY write failed; delivery uncertain'
            raise ProtocolError(self.fault)
        done += count
        self.pending[0][1] = done
        if done != len(frame.data):
            return None
        self.pending.pop(0)
        return Frame(INPUT_ACK, self.session, frame.seq, total=2,
                     base=self.reservation, data=len(frame.data).to_bytes(2, 'big'), version=self.version)
