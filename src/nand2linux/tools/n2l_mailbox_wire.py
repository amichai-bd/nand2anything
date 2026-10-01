"""Mailbox Files v2/v3/v4 records and raw envelopes; legacy relay framing is separate."""
import re
import struct
from dataclasses import dataclass

from . import n2l_digest as digests
from . import n2l_live as live
from . import n2l_workbench_wire as files

HEADER = struct.Struct('<4sHHIIQQ')
LIMIT = 65536
HELLO, OPEN, EXCHANGE, CLOSE = range(1, 5)
OK, MALFORMED, UNSUPPORTED, STALE_EPOCH, BUSY, NO_SESSION, PROTOCOL, UNCERTAIN = range(8)
CAPABILITY = b'n2l-mailbox-files-v2;block=65400;credit=1;receipt=600s'
CAPABILITY_V3 = (b'n2l-mailbox-files-v3;block=65400;credit=2;frames=4;chain=3;'
                 b'limit=1048576;hold=1000ms;receipt=600s')
CAPABILITY_V4 = (b'n2l-mailbox-files-v4;block=65400;credit=2;frames=4;chain=3;'
                 b'limit=1048576;hold=1000ms;receipt=600s;digest=xxh32')
CAPABILITIES = {2: CAPABILITY, 3: CAPABILITY_V3, 4: CAPABILITY_V4}
VERSIONS = (2, 3, 4)


def session_digest(version):
    """File and record digest kind of a negotiated session version."""
    return digests.XXH32 if version == 4 else digests.SHA256


def record_digest(version, opcode):
    """v4 records other than HELLO use xxHash32. HELLO of every version stays
    SHA-256, so a v2/v3 daemon still refuses a v4 HELLO read-only."""
    return digests.XXH32 if version == 4 and opcode != HELLO else digests.SHA256


def descriptor_digest(data):
    """The mailbox descriptor digest of a complete request record."""
    version, opcode = struct.unpack_from('<HH', data, 4)
    return digests.field(record_digest(version, opcode), data)


def capability_limit(capability):
    """The per-file limit a v3 HELLO capability names (never assumed from the version)."""
    match = re.search(rb';limit=([1-9][0-9]{0,9});', capability)
    if match is None:
        raise live.ProtocolError('mailbox v3 capability has no file limit')
    return int(match[1])
FRAMES_V3, CREDIT_V3, CHAIN_V3, FILE_LIMIT_V3 = 4, 2, 3, 1 << 20
NO_WAIT, WAIT_FIRST, WAIT_ALL = range(3)
REQUEST_KINDS = (live.FILE_REQUEST, live.FILE_EVENT_ACK, live.CHILD_REQUEST, live.CHILD_EVENT_ACK)
RESPONSE_KINDS = (live.FILE_EVENT, live.CHILD_EVENT)
RECEIPT_KINDS = (live.FILE_EVENT_ACK, live.CHILD_EVENT_ACK)


@dataclass(frozen=True)
class Record:
    opcode: int
    transaction: int
    epoch: int
    nonce: int
    body: bytes = b''
    response: bool = False
    version: int = 2

    def encode(self):
        if (self.opcode not in (HELLO, OPEN, EXCHANGE, CLOSE) or self.version not in VERSIONS or
                not 0 < self.transaction < 2**32 or not 0 < self.nonce < 2**64 or
                not 0 <= self.epoch < 2**64 or
                (not self.epoch and (self.response or self.opcode != HELLO)) or
                type(self.body) is not bytes or len(self.body) > LIMIT - 64):
            raise live.ProtocolError('mailbox record bounds')
        header = HEADER.pack(b'N2MS' if self.response else b'N2MQ', self.version, self.opcode,
                             self.transaction, len(self.body), self.epoch, self.nonce)
        return header + digests.field(record_digest(self.version, self.opcode), header + self.body) + self.body

    @classmethod
    def decode(cls, data, *, response):
        if not 64 <= len(data) <= LIMIT:
            raise live.ProtocolError('mailbox record length')
        magic, version, op, transaction, count, epoch, nonce = HEADER.unpack(data[:32])
        if magic != (b'N2MS' if response else b'N2MQ') or version not in VERSIONS or count != len(data)-64:
            raise live.ProtocolError('mailbox capability/version/length mismatch; choose legacy relay explicitly for old images')
        value = cls(op, transaction, epoch, nonce, data[64:], response, version)
        if value.encode() != data:
            raise live.ProtocolError('mailbox record digest mismatch')
        return value


def batch(frames, nonce, *, response=False, version=2, wait=NO_WAIT):
    """v2: u16 count 0..1. v3 and v4: u8 count 0..4, u8 wait; receipts precede requests."""
    frames = list(frames)
    if version == 2:
        if len(frames) > 1 or wait:
            raise live.ProtocolError('mailbox frame count')
        out = bytearray(struct.pack('<H', len(frames)))
    else:
        if len(frames) > FRAMES_V3 or wait not in (NO_WAIT, WAIT_FIRST, WAIT_ALL):
            raise live.ProtocolError('mailbox frame count')
        out = bytearray((len(frames), wait))
    seen_request = False
    for frame in frames:
        if not response and version >= 3:
            if frame.kind in RECEIPT_KINDS and seen_request:
                raise live.ProtocolError('mailbox receipts must precede requests')
            seen_request = seen_request or frame.kind not in RECEIPT_KINDS
        data = files.BlockFrame(frame.kind, frame.session, seq=frame.seq, base=frame.base,
            offset=frame.offset, total=frame.total, data=frame.data, version=frame.version).encode()
        checked_frame(data, nonce, response=response)
        out += struct.pack('<H', len(data)) + data
    if 64 + len(out) > LIMIT:
        raise live.ProtocolError('mailbox record bounds')
    return bytes(out)


def checked_frame(data, nonce, *, response=False):
    if len(data) < files.RAW_HEADER.size:
        raise live.ProtocolError('short mailbox envelope')
    magic, version, kind, session, req, job, offset, count = files.RAW_HEADER.unpack(data[:24])
    if magic != b'NV' or version != 2 or session != nonce or offset or count != len(data)-24 or not req or not job:
        raise live.ProtocolError('mailbox envelope identity/shape')
    frame = files.BlockFrame(kind, session, seq=req, base=job, total=count, data=data[24:], version=version)
    frame.encode()
    if frame.kind not in (RESPONSE_KINDS if response else REQUEST_KINDS):
        raise live.ProtocolError('mailbox frame kind not allowed')
    return frame


class Events(list):
    """Response frames; ``more`` is the v3 flag for events that did not fit."""
    more = False


def parse_batch(data, nonce, *, response=True, version=2):
    if len(data) < 2:
        raise live.ProtocolError('short mailbox frame batch')
    if version == 2:
        count, more = int.from_bytes(data[:2], 'little'), 0
        if count > 1:
            raise live.ProtocolError('mailbox frame count')
    else:
        count, more = data[0], data[1]
        if count > FRAMES_V3 or more not in (0, 1):
            raise live.ProtocolError('mailbox frame count')
    offset, frames = 2, Events()
    frames.more = bool(more)
    for _ in range(count):
        if offset+2 > len(data):
            raise live.ProtocolError('short mailbox frame length')
        length = int.from_bytes(data[offset:offset+2], 'little')
        offset += 2
        if not 1 <= length <= 24+files.BLOCK_CHUNK+files.EVENT.size or offset+length > len(data):
            raise live.ProtocolError('mailbox frame length')
        frames.append(checked_frame(data[offset:offset+length], nonce, response=response))
        offset += length
    if offset != len(data):
        raise live.ProtocolError('mailbox batch trailing bytes')
    return frames


def older_answer(request, data):
    """The one fallback signal: a v3 or v4 HELLO answered by a bare version-2 MALFORMED."""
    if request.opcode != HELLO or request.version not in (3, 4):
        return False
    try:
        value = Record.decode(data, response=True)
    except live.ProtocolError:
        return False
    return ((value.version, value.opcode, value.transaction, value.nonce, value.body) ==
            (2, HELLO, request.transaction, request.nonce, MALFORMED.to_bytes(4, 'little')))


def reply(request, data):
    value = Record.decode(data, response=True)
    if (value.opcode, value.transaction, value.nonce, value.version) != (
            request.opcode, request.transaction, request.nonce, request.version):
        raise live.ProtocolError('mailbox response identity mismatch')
    if len(value.body) < 4:
        raise live.ProtocolError('short mailbox status')
    status = int.from_bytes(value.body[:4], 'little')
    # v3/v4 EXCHANGE refusals add u32 applied: the dispatched prefix of the batch.
    error_body = 8 if request.version >= 3 and request.opcode == EXCHANGE else 4
    if status not in range(8) or (status != OK and len(value.body) != error_body):
        raise live.ProtocolError('mailbox status/body mismatch')
    if request.opcode != HELLO and value.epoch != request.epoch and status != STALE_EPOCH:
        raise live.ProtocolError('mailbox daemon epoch changed; outcome unresolved')
    return value, status, value.body[4:]
