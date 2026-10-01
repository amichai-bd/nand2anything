"""Single-owner bridge mailbox transport. Writes and requests are never retried."""
import hashlib
import secrets
import time
from typing import Callable, NamedTuple, Optional

from . import n2l_hostbridge_client as hb
from . import n2l_mailbox_wire as wire
from . import n2l_live as live
from . import n2l_workbench_wire as files
from .n2l_bridge_session import Exchange, admitted, burst_completed
from .n2l_live import ProtocolError

MAILBOX = 0x20000200
WINDOW = 0x20010000
MARKER = b'.n2l-rpc-v2'.ljust(32, b'\0')
REPLY_SECONDS = 5  # fixed guest overhead, including the v3 hold of at most 1000 ms
# 12.5 MHz guest per record byte, request and response: window copy, two
# SHA-256 passes and the response cache. Board: about 80 us; 2.5x margin.
# v4's xxHash32 passes only widen that margin; the bound is shared.
GUEST_BYTE_SECONDS = 200e-6
SEQUENCE_PLAN_RX = 8192  # expected replies per native sequence; leaves console-text room below its bound


class Read(NamedTuple):
    """READ; the run stops after it when ``value & mask != expect``."""
    address: int
    mask: int = 0
    expect: int = 0


class Write(NamedTuple):
    address: int
    value: int


class Store(NamedTuple):
    address: int
    data: bytes
    accepted: Optional[Callable[[int], None]] = None


class Load(NamedTuple):
    address: int
    count: int


class Mark(NamedTuple):
    """Called no later than transmission of the next packet."""
    call: Callable[[], None]


class Operations:
    """Reference semantics of an ordered operation run: one call per operation.

    Returns one result per operation executed (Read value, Load bytes, else
    None). A Read whose condition fails ends the run with its value last.
    """
    def run(self, ops):
        results = []
        for op in ops:
            if isinstance(op, Mark):
                op.call(); results.append(None)
            elif isinstance(op, Read):
                results.append(self.read32(op.address))
                if results[-1] & op.mask != op.expect:
                    break
            elif isinstance(op, Write):
                self.write32(op.address, op.value); results.append(None)
            elif isinstance(op, Store):
                if op.accepted is None:
                    self.write(op.address, op.data)
                else:
                    self.write(op.address, op.data, accepted=op.accepted)
                results.append(None)
            else:
                results.append(self.read(op.address, op.count))
        return results


class BridgeMemory(Operations):
    def __init__(self, session, publish):
        self.session = session
        self.exchange = Exchange(session, hb.Splitter(escaped=True), publish)
        self.token = secrets.randbits(32) or 1
        self.sequences = 0

    def counters(self):
        """Bridge packets and native adapter exchanges so far (None: not a counted adapter)."""
        return dict(packets=self.exchange.packets_sent, native_exchanges=getattr(self.session.t, 'exchanges', None),
                    sequences=self.sequences)

    @staticmethod
    def _check(opcode, address, data, words, response):
        if not response.ok or response.address != address or response.burst != words:
            raise ProtocolError('mailbox bridge response mismatch or refusal')
        if opcode == hb.CMD['WRITE'] and response.data != data:
            raise ProtocolError('mailbox bridge WRITE echo mismatch; no replay')
        if opcode == hb.CMD['READ_BURST'] and len(response.payload) != words:
            raise ProtocolError('mailbox bridge short read')

    def packet(self, opcode, address=0, data=0, words=0):
        self.session._check_stop()
        self.session._guest_write_guard()
        response = self.exchange.transact(hb.request(opcode, self.exchange.next_seq(),
            address=address, data=data, byte_en=15 if opcode != hb.CMD['PING'] else 0,
            burst=words, version=hb.BULK_VERSION if opcode == hb.CMD['READ_BURST'] else hb.VERSION), retries=0)
        self._check(opcode, address, data, words, response)
        return response

    def run(self, ops):
        """The same packets as Operations.run, grouped into bounded native sequences."""
        if getattr(getattr(self.session, 't', None), 'bridge_sequence', None) is None:
            return Operations.run(self, ops)
        from . import n2l_console as core
        results, entries = [], []
        for index, op in enumerate(ops):
            results.append(b'' if isinstance(op, Load) else None)
            if isinstance(op, Mark):
                entries.append((index, op, None, 0, 0))
            elif isinstance(op, Read):
                entries.append((index, op, (hb.CMD['READ'], op.address, 0, 0, None, op.mask, op.expect), 24, 16))
            elif isinstance(op, Write):
                entries.append((index, op, (hb.CMD['WRITE'], op.address, op.value, 0, None, 0, 0), 24, 16))
            elif isinstance(op, Store) and WINDOW <= op.address and op.address + ((len(op.data)+3)//4)*4 <= WINDOW+wire.LIMIT:
                for offset in range(0, len(op.data), 256):
                    part = op.data[offset:offset+256]
                    padded = part.ljust((len(part)+3)//4*4, b'\0')
                    entries.append((index, (op, offset + len(part)), (hb.CMD['WRITE_BURST'], op.address+offset, 0, 0,
                                    padded, 0, 0), 24+len(padded)+2, 32))
            elif isinstance(op, Store):
                for offset in range(0, len(op.data), 4):
                    value = int.from_bytes(op.data[offset:offset+4].ljust(4, b'\0'), 'little')
                    entries.append((index, None, (hb.CMD['WRITE'], op.address+offset, value, 0, None, 0, 0), 24, 16))
            else:
                for offset in range(0, op.count, 256):
                    words = (min(256, op.count-offset)+3)//4
                    entries.append((index, op, (hb.CMD['READ_BURST'], op.address+offset, 0, words, None, 0, 0),
                                    24, 18+4*words))
        group, marks, count, size, expected = [], [], 0, 0, 0
        for entry in entries + [None]:
            if entry is not None and entry[2] is None:
                marks.append(entry); continue
            if group and (entry is None or count == core.BRIDGE_SEQUENCE_ITEMS or
                          size+entry[3] > core.BRIDGE_SEQUENCE_BYTES or expected+entry[4] > SEQUENCE_PLAN_RX):
                stop = self._send(group, results)
                if stop is not None:
                    return results[:stop+1]
                group, count, size, expected = [], 0, 0, 0
            if entry is not None:
                group += marks; marks = []
                group.append(entry); count += 1; size += entry[3]; expected += entry[4]
        for _, op, _, _, _ in marks:
            op.call()
        return results

    def _send(self, group, results):
        """One native sequence; fills results, returns the stopping op index, if any."""
        from . import n2l_console as core
        self.session._check_stop()
        self.session._guest_write_guard()
        for _, op, item, _, _ in group:
            if item is None:
                op.call()
        packets = [(index, op, item) for index, op, item, _, _ in group if item is not None]
        if not packets:
            return None
        self.sequences += 1
        replies, code = self.exchange.sequence([item for _, _, item in packets])
        for (index, op, item), reply in zip(packets, replies):
            opcode, address, data, words = item[:4]
            if opcode == hb.CMD['WRITE_BURST']:
                ready, reply = reply
                if ready is None:
                    self.session.fault('bridge response missing; state uncertain')
                if not admitted(ready, address):
                    self.session.fault('bulk header not admitted; no payload sent')
                if not burst_completed(reply, address):
                    self.session.fault('bulk completion unproven; no replay')
                store, accepted_to = op
                if store.accepted is not None:
                    store.accepted(accepted_to)  # checked burst reply; exclude alignment padding
                continue
            if reply is None:
                self.session.fault('bridge response missing; state uncertain')
            self._check(opcode, address, data, words, reply)
            if opcode == hb.CMD['READ']:
                results[index] = reply.data
                if reply.data & op.mask != op.expect:
                    if code != core.SEQUENCE_STOP or reply is not replies[-1]:
                        self.session.fault('native bridge sequence disagreement; state uncertain')
                    return index
            elif opcode == hb.CMD['READ_BURST']:
                chunk = b''.join(x.to_bytes(4, 'little') for x in reply.payload)
                results[index] = (results[index] + chunk)[:op.count]
        if code != core.SEQUENCE_OK or len(replies) != len(packets):
            self.session.fault('native bridge sequence disagreement; state uncertain')
        return None

    def claim(self):
        response = self.packet(hb.CMD['PING'], data=self.token)
        if response.data & 0x30000 != 0x10000 or response.data & 0xff != hb.VERSION or not response.data & hb.BULK_CAPABILITY:
            raise ProtocolError('mailbox bridge bulk capability unavailable')

    def release(self):
        response = self.packet(hb.CMD['PING'], address=self.token)
        if response.data & 0x30000 or response.data & 0xff != hb.VERSION:
            raise ProtocolError('mailbox bridge release unproven')

    def read32(self, address):
        return self.packet(hb.CMD['READ'], address).data

    def write32(self, address, value):
        self.packet(hb.CMD['WRITE'], address, value)

    def read(self, address, count):
        out = bytearray()
        for offset in range(0, count, 256):
            words = (min(256, count-offset)+3)//4
            response = self.packet(hb.CMD['READ_BURST'], address+offset, words=words)
            if len(response.payload) != words:
                raise ProtocolError('mailbox bridge short read')
            out.extend(b''.join(x.to_bytes(4, 'little') for x in response.payload))
        return bytes(out[:count])

    def write(self, address, data, *, accepted=None):
        if WINDOW <= address and address + ((len(data)+3)//4)*4 <= WINDOW+wire.LIMIT:
            for offset in range(0, len(data), 256):
                self.session._check_stop()
                self.session._guest_write_guard()
                part = data[offset:offset+256]
                self.exchange.write_burst(address+offset, part.ljust((len(part)+3)//4*4, b'\0'))
                if accepted is not None:
                    accepted(offset + len(part))  # checked burst reply; exclude alignment padding
        else:
            for offset in range(0, len(data), 4):
                self.write32(address+offset, int.from_bytes(data[offset:offset+4].ljust(4, b'\0'), 'little'))


def reply_seconds(opcode, request_bytes):
    """Response wait from SEQ: the fixed overhead plus guest time for this request
    and the largest response it can receive (an EXCHANGE may carry a full event)."""
    response = wire.LIMIT if opcode == wire.EXCHANGE else 0
    return REPLY_SECONDS + GUEST_BYTE_SECONDS * (request_bytes + response)


def request_label(opcode, body, version=2):
    """Timing label: mailbox opcode, or the frames an EXCHANGE carries ('+'-joined in v3/v4)."""
    if opcode != wire.EXCHANGE:
        return {wire.HELLO: 'hello', wire.OPEN: 'open', wire.CLOSE: 'close'}[opcode]
    count = (body[0] if version >= 3 else int.from_bytes(body[:2], 'little')) if len(body) >= 2 else 0
    labels, at = [], 2
    for _ in range(count):
        if at + 2 + files.RAW_HEADER.size > len(body):
            break
        size = int.from_bytes(body[at:at+2], 'little')
        kind = files.RAW_HEADER.unpack(body[at+2:at+2+files.RAW_HEADER.size])[2]
        if kind == live.FILE_REQUEST and size > files.RAW_HEADER.size:
            operation = body[at+2+files.RAW_HEADER.size]
            labels.append('file-' + {op.value: op.name.lower() for op in files.Operation}.get(operation, str(operation)))
        else:
            labels.append({live.FILE_EVENT_ACK: 'file-ack', live.CHILD_REQUEST: 'child-request',
                           live.CHILD_EVENT_ACK: 'child-ack'}.get(kind, f'kind-{kind}'))
        at += 2 + size
    return '+'.join(labels) or 'poll'


class Mailbox:
    def __init__(self, memory, guard, *, nonce=None, clock=time.monotonic, sleep=time.sleep, event=None,
                 offer_v3=False, offer_v4=False):
        self.memory, self.guard = memory, guard
        # Negotiated by open(): the highest offered version the daemon answers.
        self.offer_v3, self.offer_v4, self.version, self.applied = offer_v3, offer_v4, 2, None
        self.capability = None
        self.nonce = nonce or secrets.randbits(64) or 1
        self.epoch = 0
        self.transaction = 0
        self.clock, self.sleep = clock, sleep
        self.event = event
        self.failed = False
        self.last_reply = None

    def request(self, opcode, body=b'', *, accepted=None, version=None):
        if self.failed:
            raise ProtocolError('mailbox unresolved; no window reuse or replay')
        version = self.version if version is None else version
        counters = getattr(self.memory, 'counters', lambda: {})
        timing = dict(label=request_label(opcode, body, version), opcode=opcode, request_bytes=64+len(body),
                      polls=0, version=version)
        before, marks, outcome = counters(), [self.clock()], 'failed'
        try:
            status, payload = self._request(opcode, body, accepted, timing, marks, version)
            outcome = 'ok'
            return status, payload
        finally:
            if self.event is not None:
                marks += [self.clock()] * (5 - len(marks))
                after = counters()
                phases = ('check', 'commit', 'poll', 'read')
                self.event('mailbox-request', outcome=outcome, transaction=self.transaction, **timing,
                           **{f'{name}_ms': round((marks[i+1]-marks[i])*1000, 3) for i, name in enumerate(phases)},
                           total_ms=round((marks[-1]-marks[0])*1000, 3),
                           **{name: (after[name]-before[name] if after.get(name) is not None and
                                     before.get(name) is not None else None) for name in after})

    def _request(self, opcode, body, accepted, timing, marks, version):
        """``marks`` gains the end of the checks, of window write+commit with the first
        status/header poll, of any later polls, and of the response body read."""
        try:
            checks = self.memory.run([Read(MAILBOX, 0xffffffff, 0x4d420100), Read(MAILBOX+4, 1, 0), Read(MAILBOX+8)])
            if checks[0] != 0x4d420100:
                raise ProtocolError('mailbox hardware capability unavailable')
            if checks[1] & 1:
                raise ProtocolError('mailbox pending; no window reuse')
            previous = checks[2]
            marks.append(self.clock())
            self.transaction += 1
            if self.transaction == previous:
                self.transaction += 1
            if self.transaction >= 2**32:
                raise ProtocolError('mailbox transaction IDs exhausted')
            request = wire.Record(opcode, self.transaction, self.epoch, self.nonce, body, version=version)
            data = request.encode()
            descriptor = wire.descriptor_digest(data)
            # One durable binding before any WRITE. A crash leaves its outcome
            # unknown even if SEQ was not sent; never infer safe replay from phase.
            # The guard keeps the host's SHA-256 of the request in every version.
            self.guard.update(mailbox_epoch=self.epoch, mailbox_nonce=self.nonce,
                mailbox_transaction=self.transaction, mailbox_request_sha256=hashlib.sha256(data).hexdigest(),
                phase='prepared-or-committed')
            deadline, wait = [], reply_seconds(opcode, len(data))
            timing['reply_ms'] = round(wait*1000, 3)
            committed = lambda: deadline.append(self.clock()+wait)
            # The reply deadline starts no later than SEQ transmission. Status
            # and header share the commit run; a pending status ends that run
            # before the header read.
            poll = [Read(MAILBOX+4, 1, 0), Load(WINDOW, 64)]
            commit = [Store(WINDOW, data, accepted), Write(MAILBOX+16, len(data)), Write(MAILBOX+20, 0),
                      Store(MAILBOX+32, MARKER), Store(MAILBOX+64, descriptor), Mark(committed),
                      Write(MAILBOX+8, self.transaction)]
            results = self.memory.run(commit + poll)[len(commit):]
            marks.append(self.clock())
            while len(results) < len(poll):
                if self.clock() >= deadline[0]:
                    raise ProtocolError('mailbox response timeout; outcome unresolved')
                self.sleep(.05)
                timing['polls'] += 1
                results = self.memory.run(poll)
            marks.append(self.clock())
            if self.clock() >= deadline[0]:
                raise ProtocolError('late mailbox response; outcome unresolved')
            header = results[-1]
            if len(header) != 64:
                raise ProtocolError('short mailbox response header')
            count = int.from_bytes(header[12:16], 'little')
            if count > wire.LIMIT-64:
                raise ProtocolError('mailbox response length exceeds bound')
            response = header+self.memory.run([Load(WINDOW+64, count)])[0]
            marks.append(self.clock())
            if wire.older_answer(request, response):
                # Read-only HELLO refused by an older daemon: the sole fallback signal.
                self.last_reply = (wire.Record.decode(response, response=True), wire.MALFORMED,
                                   hashlib.sha256(response).hexdigest())
                return wire.MALFORMED, b''
            value, status, payload = wire.reply(request, response)
            if opcode == wire.HELLO and status == wire.OK:
                if payload != wire.CAPABILITIES[version]:
                    raise ProtocolError('mailbox Files service unavailable; explicitly select relay for legacy images')
                self.epoch, self.capability = value.epoch, payload
            if status != wire.OK and version >= 3 and opcode == wire.EXCHANGE:
                self.applied = int.from_bytes(payload, 'little')
                raise ProtocolError(f'mailbox service status {status}; {self.applied} leading frames applied; '
                                    'no fallback or replay')
            if status != wire.OK and not (opcode == wire.CLOSE and status == wire.BUSY):
                raise ProtocolError(f'mailbox service status {status}; no fallback or replay')
            self.last_reply = (value, status, hashlib.sha256(response).hexdigest())
            return status, payload
        except BaseException:
            self.failed = True
            raise

    def open(self, expected_epoch=None):
        # Highest offered version first. Only an older daemon's verified bare
        # MALFORMED permits the next lower HELLO; version 2 has no fallback.
        offered = [4, 3, 2] if self.offer_v4 else [3, 2] if self.offer_v3 else [2]
        for version in offered:
            status, _ = self.request(wire.HELLO, version=version)
            if status != wire.MALFORMED:
                self.version = version
                break
        if expected_epoch is not None and self.epoch != expected_epoch:
            self.failed = True
            raise ProtocolError('mailbox daemon changed after readiness check; outcome unresolved')
        return self.request(wire.OPEN)[1]

    def exchange(self, frames=(), *, accepted=None, wait=wire.NO_WAIT):
        body = wire.batch(frames, self.nonce, version=self.version, wait=wait)
        staged = None
        if accepted is not None:
            if not frames:
                raise ProtocolError('payload progress requires one upload frame')
            frame = frames[-1]
            request = wire.files.Request.parse(frame, self.nonce, frame.base, frame.seq)
            if request.operation != wire.files.Operation.CHUNK:
                raise ProtocolError('payload progress requires upload CHUNK')
            # Payload is the encoded body's suffix. Do not count mailbox record,
            # batch/envelope/request headers or final word-alignment padding.
            start = 64 + len(body) - len(request.data)
            staged = lambda count: accepted(min(len(request.data), max(0, count - start)))
        _, body = self.request(wire.EXCHANGE, body, accepted=staged)
        try:
            return wire.parse_batch(body, self.nonce, version=self.version)
        except BaseException:
            self.failed = True
            raise

    def close(self):
        deadline = self.clock()+7
        while True:
            status, body = self.request(wire.CLOSE)
            if status == wire.OK:
                if body:
                    self.failed = True
                    raise ProtocolError('mailbox CLOSE trailing bytes')
                return
            if self.clock() >= deadline:
                self.failed = True
                raise ProtocolError('mailbox CLOSE cleanup unproven')
            self.sleep(.05)
