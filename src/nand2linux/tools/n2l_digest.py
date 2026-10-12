"""Mailbox Files integrity digests (hostbridge/HAS.md "Version 4: xxHash32 digests").

v2 and v3 sessions use SHA-256; v4 uses xxHash32 with seed 0, carried in the
same 32-byte field as four little-endian value bytes and 28 zero bytes. Both
detect accidental corruption only. Host identity, receipts and records keep
SHA-256 regardless of the session's digest.
"""
import hashlib
import struct

SHA256, XXH32 = 'sha256', 'xxh32'
KINDS = (SHA256, XXH32)
_P1, _P2, _P3, _P4, _P5 = 0x9E3779B1, 0x85EBCA77, 0xC2B2AE3D, 0x27D4EB2F, 0x165667B1
_M = 0xFFFFFFFF


def xxh32(data) -> int:
    """xxHash32 of ``data`` with seed 0, from the published XXH32 specification."""
    data = bytes(data)
    n = len(data)
    stripes = n // 16 * 16
    if n >= 16:
        v1, v2, v3, v4 = (_P1 + _P2) & _M, _P2, 0, (-_P1) & _M
        for a, b, c, d in struct.iter_unpack('<4I', data[:stripes]):
            v1 = (v1 + a * _P2) & _M; v1 = ((v1 << 13 | v1 >> 19) & _M) * _P1 & _M
            v2 = (v2 + b * _P2) & _M; v2 = ((v2 << 13 | v2 >> 19) & _M) * _P1 & _M
            v3 = (v3 + c * _P2) & _M; v3 = ((v3 << 13 | v3 >> 19) & _M) * _P1 & _M
            v4 = (v4 + d * _P2) & _M; v4 = ((v4 << 13 | v4 >> 19) & _M) * _P1 & _M
        h = ((v1 << 1 | v1 >> 31) + (v2 << 7 | v2 >> 25) + (v3 << 12 | v3 >> 20) + (v4 << 18 | v4 >> 14)) & _M
    else:
        h = _P5
    h = (h + n) & _M
    at = stripes
    while at + 4 <= n:
        h = (h + struct.unpack_from('<I', data, at)[0] * _P3) & _M
        h = ((h << 17 | h >> 15) & _M) * _P4 & _M
        at += 4
    for byte in data[at:]:
        h = (h + byte * _P5) & _M
        h = ((h << 11 | h >> 21) & _M) * _P1 & _M
    h ^= h >> 15; h = h * _P2 & _M
    h ^= h >> 13; h = h * _P3 & _M
    return h ^ h >> 16


def field(kind, data) -> bytes:
    """The 32-byte digest field of ``data`` for a session digest kind."""
    if kind == XXH32:
        return xxh32(data).to_bytes(4, 'little') + bytes(28)
    if kind == SHA256:
        return hashlib.sha256(data).digest()
    raise ValueError('unknown mailbox digest kind')


def value(kind, data) -> str:
    """The digest as receipts record it: 8 hex digits for xxHash32, 64 for SHA-256."""
    return field(kind, data)[:4][::-1].hex() if kind == XXH32 else field(kind, data).hex()
