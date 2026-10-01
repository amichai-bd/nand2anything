"""First-version boot DMA wire codec; no transport or board access."""

from dataclasses import dataclass
from functools import lru_cache
import struct
import zlib

from src.nand2linux.tools import n2l_boot


ROLE_IDS = {'firmware': 0, 'kernel': 1, 'dtb': 2}
CHUNK_BYTES = 4096
CRC128_MASK = (1 << 128) - 1


@dataclass(frozen=True)
class StatusCursor:
    generation: int
    next_sequence: int
    next_role: int
    next_offset: int
    credits: int


@dataclass(frozen=True)
class VerifyResult:
    generation: int
    verified: bool
    actual: tuple[int, int, int]
    write_wait_cycles: int
    scan_wait_cycles: int
    scan_cycles: int


def _checked_reply(frame, opcode, length):
    if len(frame) != length or frame[:1] != opcode:
        raise ValueError('unexpected boot DMA reply frame')
    if struct.unpack_from('<I', frame, length - 4)[0] != zlib.crc32(frame[:-4]):
        raise ValueError('boot DMA reply CRC mismatch')


def decode_manifest_reply(frame):
    """Return the allocated generation and credits from one complete m reply."""
    _checked_reply(frame, b'm', 11)
    status, generation, credits = struct.unpack_from('<BIB', frame, 1)
    if (status == 1 and generation != 0 and credits == 2):
        return generation, credits
    if status == 0 and generation == 0 and credits == 0:
        return 0, 0
    raise ValueError('invalid boot DMA manifest reply state')


def decode_write_reply(frame, generation):
    """Return sequence and commit result; one reply returns one host credit."""
    _check_generation(generation)
    _checked_reply(frame, b'a', 13)
    got_generation, sequence, status, credit_return = struct.unpack_from(
        '<IHBB', frame, 1)
    if got_generation != generation or status not in (0, 1) or credit_return != 1:
        raise ValueError('invalid boot DMA write reply state')
    return sequence, bool(status)


def _check_generation(generation):
    if not 1 <= generation <= 0xFFFFFFFF:
        raise ValueError('generation must be a nonzero u32')


def encode_status_query(generation):
    """Ask for a drained committed cursor before retrying an uncertain W."""
    _check_generation(generation)
    head = struct.pack('<BI', ord('Q'), generation)
    return head + struct.pack('<I', zlib.crc32(head))


def encode_verify_query(generation):
    """Ask hardware to digest all declared bytes from backing SDRAM."""
    _check_generation(generation)
    head = struct.pack('<BI', ord('V'), generation)
    return head + struct.pack('<I', zlib.crc32(head))


def encode_readback_query(generation, role, offset, length, role_length):
    """Request at most 4 KiB of declared bytes from backing SDRAM."""
    _check_generation(generation)
    if role not in ROLE_IDS:
        raise ValueError('unknown diagnostic read role')
    if not isinstance(role_length, int) or not 1 <= role_length <= _role_limits()[role]:
        raise ValueError('diagnostic role length outside pinned region')
    if not isinstance(offset, int) or not isinstance(length, int) or not (
            0 <= offset < role_length and 1 <= length <= CHUNK_BYTES and
            length <= role_length - offset):
        raise ValueError('diagnostic read outside declared bytes')
    head = struct.pack('<BIBIH', ord('R'), generation, ROLE_IDS[role],
                       offset, length)
    return head + struct.pack('<I', zlib.crc32(head))


def decode_readback_reply(frame, generation, role, offset, length):
    """Return exact SDRAM bytes after checking identity, range and CRC32."""
    _check_generation(generation)
    if role not in ROLE_IDS or not 0 <= offset <= 0xFFFFFFFF or not 1 <= length <= CHUNK_BYTES:
        raise ValueError('invalid diagnostic read expectation')
    _checked_reply(frame, b'r', 16 + length)
    got_generation, got_role, got_offset, got_length = struct.unpack_from(
        '<IBIH', frame, 1)
    if (got_generation, got_role, got_offset, got_length) != (
            generation, ROLE_IDS[role], offset, length):
        raise ValueError('diagnostic read response names a different range')
    return frame[12:-4]


def encode_boot_request(generation):
    """Request handoff of the already verified generation, without addresses."""
    _check_generation(generation)
    head = struct.pack('<BI', ord('G'), generation)
    return head + struct.pack('<I', zlib.crc32(head))


def decode_boot_reply(frame, generation):
    """Validate the drained handoff acknowledgment before sending C."""
    _check_generation(generation)
    _checked_reply(frame, b'g', 10)
    got_generation, status = struct.unpack_from('<IB', frame, 1)
    if got_generation != generation or status != 1:
        raise ValueError('boot DMA handoff was not accepted')


def encode_boot_commit(generation):
    """One-shot final commit token; the transport must never replay it."""
    _check_generation(generation)
    head = struct.pack('<BI', ord('C'), generation)
    return head + struct.pack('<I', zlib.crc32(head))


def decode_verify_reply(frame, generation, images, *, manifest_digests=None):
    """Validate stored digests and status against the exact sent manifest."""
    _check_generation(generation)
    _checked_reply(frame, b'v', 70)
    if set(images) != set(ROLE_IDS):
        raise ValueError('verification images must cover all three roles')
    got_generation, status = struct.unpack_from('<IB', frame, 1)
    if got_generation != generation or status not in (0, 1):
        raise ValueError('invalid boot DMA verification generation or status')
    actual = tuple(int.from_bytes(frame[6 + 16 * role:22 + 16 * role], 'little')
                   for role in range(3))
    expected = tuple(crc128_n2p(images[role]) for role in ROLE_IDS)
    if manifest_digests is not None:
        if (not isinstance(manifest_digests, tuple) or len(manifest_digests) != 3 or
                any(type(value) is not int or not 0 <= value <= CRC128_MASK
                    for value in manifest_digests)):
            raise ValueError('invalid sent manifest digests')
        expected = manifest_digests
    if bool(status) != (actual == expected):
        raise ValueError('boot DMA verification status disagrees with digests')
    write_wait_cycles, scan_wait_cycles, scan_cycles = struct.unpack_from(
        '<III', frame, 54)
    return VerifyResult(got_generation, bool(status), actual,
                        write_wait_cycles, scan_wait_cycles, scan_cycles)


def _expected_cursor(lengths, next_sequence):
    if set(lengths) != set(ROLE_IDS):
        raise ValueError('status lengths must cover the three pinned roles')
    for role in ROLE_IDS:
        length = lengths[role]
        if not isinstance(length, int) or not 1 <= length <= _role_limits()[role]:
            raise ValueError('status length outside pinned region')
    remaining = next_sequence
    for role, role_id in ROLE_IDS.items():
        length = lengths[role]
        chunks = (length + CHUNK_BYTES - 1) // CHUNK_BYTES
        if remaining < chunks:
            return role_id, remaining * CHUNK_BYTES
        remaining -= chunks
    if remaining == 0:
        return 3, 0
    raise ValueError('status cursor exceeds declared image')


def decode_status_reply(frame, generation, lengths):
    """Validate q against the host's pinned manifest; return its safe cursor."""
    _check_generation(generation)
    _checked_reply(frame, b'q', 19)
    got_generation, next_sequence, role, offset, credits = struct.unpack_from(
        '<IIBIB', frame, 1)
    expected_role, expected_offset = _expected_cursor(lengths, next_sequence)
    if (got_generation != generation or credits != 2 or
            (role, offset) != (expected_role, expected_offset)):
        raise ValueError('invalid boot DMA committed cursor')
    return StatusCursor(got_generation, next_sequence, role, offset, credits)


@lru_cache(maxsize=1)
def _crc128_table():
    table = []
    for value in range(256):
        crc = value << 120
        for _ in range(8):
            crc = ((crc << 1) ^ (0x87 if crc & (1 << 127) else 0)) & CRC128_MASK
        table.append(crc)
    return tuple(table)


def crc128_n2p(payload):
    """CRC128-N2P of stored bytes; accidental-error detection only."""
    crc = 0
    table = _crc128_table()
    for value in payload:
        crc = ((crc << 8) & CRC128_MASK) ^ table[(crc >> 120) ^ value]
    return crc


def encode_manifest(images):
    """Encode the pinned three-role 86-byte M frame, including its CRC32."""
    if set(images) != set(ROLE_IDS):
        raise ValueError('manifest must contain firmware, kernel and dtb')
    layout = n2l_boot.pinned_layout()
    frame = bytearray(b'M\x01')
    for role in ROLE_IDS:
        payload = images[role]
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise TypeError(f'{role} image must be bytes-like')
        length = len(payload)
        if not 1 <= length <= layout[role]['size']:
            raise ValueError(f'{role} length outside pinned region')
        frame.extend(struct.pack('<II', layout[role]['base'], length))
        frame.extend(crc128_n2p(payload).to_bytes(16, 'little'))
    frame.extend(struct.pack('<II', layout['firmware']['base'], layout['dtb']['base']))
    assert len(frame) == 82
    frame.extend(struct.pack('<I', zlib.crc32(frame)))
    return bytes(frame)


@lru_cache(maxsize=1)
def _role_limits():
    layout = n2l_boot.pinned_layout()
    return {role: layout[role]['size'] for role in ROLE_IDS}


def encode_write(role, sequence, generation, offset, payload, role_length):
    """Return one CRC-protected W frame for a pinned image role.

    The caller owns manifest generation, sequence allocation, credits and
    transport deadlines. This function cannot authorize a target write.
    """
    if role not in ROLE_IDS:
        raise ValueError('unknown boot DMA role')
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError('payload must be bytes-like')
    payload = bytes(payload)
    if not 0 <= sequence <= 0xFFFF:
        raise ValueError('sequence outside first-generation wire range')
    if not 1 <= generation <= 0xFFFFFFFF:
        raise ValueError('generation must be a nonzero u32')
    if not 1 <= role_length <= _role_limits()[role]:
        raise ValueError('role length outside pinned region')
    if not 0 <= offset <= 0xFFFFFFFF or offset % CHUNK_BYTES:
        raise ValueError('chunk offset must be a nonnegative 4 KiB multiple')
    length = len(payload)
    if not 1 <= length <= CHUNK_BYTES or offset + length > role_length:
        raise ValueError('chunk outside declared image bytes')
    if length != CHUNK_BYTES and offset + length != role_length:
        raise ValueError('only the final chunk may be short')
    header = struct.pack('<BBHIIHH', ord('W'), ROLE_IDS[role], sequence,
                         generation, offset, length, 0)
    return header + payload + struct.pack('<I', zlib.crc32(header + payload))
