"""Host frames of the c2c experiment (wiki/src/nand2playground/c2c/HAS.md).

A request is: command, count-1, address low, address high, then for writes
4*count little-endian data bytes. The command byte holds the hop count in
bits 7:6 and the operation in bits 1:0. A response is one status byte, then
4*count data bytes for a successful read.
"""

from __future__ import annotations

import struct

OP_CR_WRITE = 0
OP_CR_READ = 1
OP_MEM_WRITE = 2
OP_MEM_READ = 3

STATUS_OK = 0x4B
STATUS_BAD_CMD = 0x43
STATUS_RANGE = 0x52
STATUS_NO_ROUTE = 0x4E
STATUS_NAMES = {
    STATUS_OK: "OK",
    STATUS_BAD_CMD: "BAD_CMD",
    STATUS_RANGE: "RANGE",
    STATUS_NO_ROUTE: "NO_ROUTE",
}

CR_ID = 0
CR_SCRATCH0 = 1
CR_SCRATCH1 = 2
CR_LED = 3
CR_STATUS = 4
CR_TX_BYTES = 5
CR_RX_BYTES = 6
CR_REQUESTS = 7
CR_MEM_WORDS = 8
CR_WORDS = 16
ID_MAGIC = 0xC2C0

MAX_HOPS = 3
MAX_WORDS = 256


class C2cError(Exception):
    """A malformed request or response."""


def is_read(op: int) -> bool:
    return op in (OP_CR_READ, OP_MEM_READ)


def request(op: int, address: int, *, hops: int = 0, count: int = 1,
            words: list[int] | None = None) -> bytes:
    """Encode one request; writes take their word count from ``words``."""
    if op not in (OP_CR_WRITE, OP_CR_READ, OP_MEM_WRITE, OP_MEM_READ):
        raise C2cError(f"unknown operation {op}")
    if not 0 <= hops <= MAX_HOPS:
        raise C2cError(f"hops must be 0..{MAX_HOPS}")
    if not 0 <= address <= 0xFFFF:
        raise C2cError("address must fit 16 bits")
    if is_read(op):
        if words is not None:
            raise C2cError("a read request carries no data")
    else:
        if not words:
            raise C2cError("a write request needs at least one word")
        count = len(words)
    if not 1 <= count <= MAX_WORDS:
        raise C2cError(f"count must be 1..{MAX_WORDS}")
    frame = bytes((hops << 6 | op, count - 1)) + struct.pack("<H", address)
    if words:
        frame += struct.pack(f"<{count}I", *(w & 0xFFFFFFFF for w in words))
    return frame


def response_length(op: int, count: int, status: int) -> int:
    """Total response bytes, given its first (status) byte."""
    return 1 + (4 * count if status == STATUS_OK and is_read(op) else 0)


def decode_response(op: int, count: int, data: bytes) -> tuple[int, list[int]]:
    """Return (status, words) and reject a response of the wrong length."""
    if not data:
        raise C2cError("empty response")
    status = data[0]
    wanted = response_length(op, count, status)
    if len(data) != wanted:
        raise C2cError(f"response has {len(data)} bytes, wanted {wanted}")
    payload = data[1:]
    return status, list(struct.unpack(f"<{len(payload) // 4}I", payload))


def node_id(id_word: int) -> int:
    """The node ID field of a CR_ID value, after checking the magic."""
    if id_word >> 16 != ID_MAGIC:
        raise C2cError(f"bad CR_ID 0x{id_word:08x}")
    return id_word & 0xF
