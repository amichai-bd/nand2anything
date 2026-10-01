"""Host side of the file drop through the UART host bridge (#162, hostbridge/HAS.md "Drop protocol").

A file goes to Linux as chunks of at most one window (64 KiB): each chunk is written word by word into
the shared window, described in the mailbox (SIZE, OFFSET, NAME, SHA256 of the whole file) and
committed with a new SEQ; the host then polls STATUS until Linux acknowledged before the next chunk.
The caller owns the bridge (a claimed token) and passes an `Exchange` (n2l_bridge_session) — every wire
step has that module's deadlines and its retry-once-then-fault rule for reads; a WRITE is never
replayed after a lost response (the word may have landed), it is a fault instead.
"""
from __future__ import annotations
import hashlib
import time

from src.nand2linux.tools import n2l_hostbridge_client as hb

WINDOW_BASE, WINDOW_BYTES = 0x2001_0000, 0x1_0000
MAILBOX = 0x2000_0200
STATUS, SEQ, SIZE, OFFSET, NAME, SHA256 = 0x04, 0x08, 0x10, 0x14, 0x20, 0x40
NAME_BYTES = 32
ACK_DEADLINE_S = 5.0
ACK_POLL_S = 0.05


class DropError(Exception):
    pass


def valid_name(name: str) -> bytes:
    """The mailbox NAME: 1..31 bytes, no '/', not '.' or '..'; NUL-padded to 32."""
    raw = name.encode('utf-8')
    if not 1 <= len(raw) <= NAME_BYTES - 1 or b'/' in raw or b'\0' in raw or raw in (b'.', b'..') or raw.startswith(b'.n2l-'):
        raise DropError(f'illegal drop name {name!r}')
    return raw.ljust(NAME_BYTES, b'\0')


def chunks(data: bytes, size: int = WINDOW_BYTES):
    for start in range(0, len(data), size):
        yield start, data[start:start + size]
    if not data:
        yield 0, b''


def _write_word(exchange, address: int, word: int, *, byte_en: int = 0xF, fault):
    packet = hb.request(hb.CMD['WRITE'], exchange.next_seq(), address=address, data=word, byte_en=byte_en)
    response = exchange.transact(packet, retries=0)          # never replay a write
    if not response.ok:
        fault(f'bridge WRITE {address:#010x} refused: {response.status_name}')
    return response


def _read_word(exchange, address: int, *, fault):
    response = exchange.transact(hb.read(exchange.next_seq(), address))
    if not response.ok:
        fault(f'bridge READ {address:#010x} refused: {response.status_name}')
    return response.data


def drop(exchange, data: bytes, name: str, *, seq: int, publish=lambda kind, value: None,
         fault=None, sleep=time.sleep, monotonic=time.monotonic) -> dict:
    """Send `data` as /host/<name>; `seq` is the first SEQ to use (the caller keeps it unique across drops).
    Returns {'chunks', 'words', 'seq'} — the SEQ of the last commit — or raises DropError/faults."""
    fault = fault or (lambda reason: (_ for _ in ()).throw(DropError(reason)))
    session = getattr(exchange, 's', None)
    if session is not None:
        session._guest_write_guard()
        if session.guest_guard.owned is not None:
            raise DropError('active guest owner; legacy drop cannot interleave with Files')
    padded = valid_name(name)
    digest = hashlib.sha256(data).digest()
    words = 0
    count = 0
    for offset, chunk in chunks(data):
        if _read_word(exchange, MAILBOX + STATUS, fault=fault) & 1:
            raise DropError('mailbox pending; legacy drop cannot reuse the window')
        # 1. The chunk's words (the tail word is lane-masked)
        for i in range(0, len(chunk), 4):
            piece = chunk[i:i + 4]
            byte_en = (1 << len(piece)) - 1
            _write_word(exchange, WINDOW_BASE + i, int.from_bytes(piece.ljust(4, b'\0'), 'little'), byte_en=byte_en, fault=fault)
            words += 1
        # 2. The descriptor, then the commit
        _write_word(exchange, MAILBOX + SIZE, len(chunk), fault=fault)
        _write_word(exchange, MAILBOX + OFFSET, 0, fault=fault)          # chunks always start at the window base
        for i in range(0, NAME_BYTES, 4):
            _write_word(exchange, MAILBOX + NAME + i, int.from_bytes(padded[i:i + 4], 'little'), fault=fault)
        for i in range(0, 32, 4):
            _write_word(exchange, MAILBOX + SHA256 + i, int.from_bytes(digest[i:i + 4], 'little'), fault=fault)
        seq = (seq + 1) & 0xFFFF_FFFF or 1
        _write_word(exchange, MAILBOX + SEQ, seq, fault=fault)
        count += 1
        publish('drop', {'name': name, 'chunk': count, 'bytes': offset + len(chunk), 'total': len(data), 'seq': seq})
        # 3. Wait for Linux to consume it
        deadline = monotonic() + ACK_DEADLINE_S
        while _read_word(exchange, MAILBOX + STATUS, fault=fault) & 1:
            if monotonic() > deadline:
                fault(f'drop {name!r}: chunk {count} not acknowledged within {ACK_DEADLINE_S:.0f} s (SEQ {seq})')
            sleep(ACK_POLL_S)
    return {'chunks': count, 'words': words, 'seq': seq, 'sha256': digest.hex()}
