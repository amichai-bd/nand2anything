"""Wire codec for the nand2linux UART host bridge (wiki/src/nand2linux/hostbridge/HAS.md).

Pure functions shared by the DV test and the console: build 16-byte requests, parse
16-byte responses and READ_BURST payloads, and split the board's byte stream into console text and
packets (the board escapes a console 0xA5 or 0x5A as 0xA5 <byte> only while a host owns the bridge). Host ->
board console text needs no escape: the mux returns any 0xA5-opened bytes that do not form a
CRC-valid packet to the console unchanged. No I/O here.
"""
from __future__ import annotations
from dataclasses import dataclass

REQ_SOF, RESP_SOF, VERSION = 0xA5, 0x5A, 0x01
PACKET_BYTES, CRC_BYTES, MAX_BURST_WORDS = 16, 14, 16
CMD = {'READ': 0x00, 'WRITE': 0x01, 'READ_BURST': 0x02, 'WRITE_BURST': 0x03, 'HALT': 0x10, 'RESET_PC': 0x11,
       'RESUME': 0x12, 'LOAD_IMAGE': 0x13, 'PING': 0x7F}
STATUS = {0x00: 'OK', 0x01: 'MALFORMED', 0x02: 'UNSUPPORTED_VERSION', 0x03: 'UNKNOWN_OPCODE', 0x04: 'MISALIGNED_ADDR',
          0x05: 'DECODE_MISS', 0x06: 'READ_ONLY_WRITE', 0x07: 'ILLEGAL_BYTE_EN', 0x08: 'CRC_ERROR', 0x09: 'BUSY',
          0x0A: 'HALT_REQUIRED', 0x0B: 'MEMORY_ERROR'}
BULK_VERSION, BULK_WORDS, BULK_CAPABILITY = 2, 64, 1 << 18
FRAME_CAPABILITY = 1 << 19
FRAME_BASE, FRAME_BYTES = 0x30001000, 2400
CMD.update(FRAME=0x04, FRAME_CANCEL=0x05)
FRAME_DONE, FRAME_CANCELLED = 0x0d, 0x0e
STATUS.update({FRAME_DONE: 'FRAME_DONE', FRAME_CANCELLED: 'FRAME_CANCELLED'})
STATUS[0x0c] = "BULK_READY"
MODE_RUN = 0


def crc16(data: bytes, init: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, MSB first, init 0xFFFF, no reflection, no xorout."""
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def request(opcode: int, seq: int, *, address: int = 0, data: int = 0, byte_en: int = 0, burst: int = 0,
            version: int = VERSION) -> bytes:
    body = bytes([REQ_SOF, version, opcode & 0xFF, seq & 0xFF]) + (address & 0xFFFFFFFF).to_bytes(4, 'little') \
        + (data & 0xFFFFFFFF).to_bytes(4, 'little') + bytes([byte_en & 0xFF, burst & 0xFF])
    return body + crc16(body).to_bytes(2, 'big')


def ping(seq: int, token: int) -> bytes:
    """token != 0 claims or refreshes; a PING with data 0 and address == token releases."""
    return request(CMD['PING'], seq, data=token)


def release(seq: int, token: int) -> bytes:
    return request(CMD['PING'], seq, address=token, data=0)


def read(seq: int, address: int) -> bytes:
    return request(CMD['READ'], seq, address=address, byte_en=0xF)


def read_burst(seq: int, address: int, words: int, *, version: int = VERSION) -> bytes:
    return request(CMD['READ_BURST'], seq, address=address, byte_en=0xF, burst=words, version=version)


def write_burst_header(seq, address, words):
    if address & 3 or not 1 <= words <= BULK_WORDS:
        raise ValueError('aligned bulk write of1..64 words required')
    return request(CMD['WRITE_BURST'], seq, address=address, byte_en=15,
                   burst=words, version=BULK_VERSION)


def burst_payload(data):
    if type(data) is not bytes or not 4 <= len(data) <= 4*BULK_WORDS or len(data) % 4:
        raise ValueError('bulk payload requires aligned4..256 bytes')
    return data + crc16(data).to_bytes(2, 'big')


def frame_request(seq: int, identity: int, *, cancel: bool = False) -> bytes:
    if not 1 <= identity <= 0xffffffff:
        raise ValueError('nonzero32-bit frame identity required')
    return request(CMD['FRAME_CANCEL' if cancel else 'FRAME'], seq, address=FRAME_BASE,
                   data=identity, byte_en=0 if cancel else 15, version=BULK_VERSION)


@dataclass(frozen=True)
class Response:
    status: int
    seq: int
    address: int
    data: int
    byte_en: int
    burst: int
    payload: tuple[int, ...] = ()

    @property
    def ok(self):
        return self.status == 0

    @property
    def status_name(self):
        return STATUS.get(self.status, f'0x{self.status:02x}')


def parse_response(packet: bytes) -> Response:
    if len(packet) != PACKET_BYTES or packet[0] != RESP_SOF:
        raise ValueError('not a 16-byte response')
    if int.from_bytes(packet[14:16], 'big') != crc16(packet[:14]):
        raise ValueError('response CRC mismatch')
    if packet[1] != VERSION:
        raise ValueError(f'response version {packet[1]}')
    return Response(status=packet[2], seq=packet[3], address=int.from_bytes(packet[4:8], 'little'),
                    data=int.from_bytes(packet[8:12], 'little'), byte_en=packet[12], burst=packet[13])


def parse_payload(header: Response, payload: bytes) -> Response:
    """The READ_BURST payload: burst words little endian + CRC16 (big endian) over the word bytes."""
    if len(payload) != header.burst * 4 + 2:
        raise ValueError(f'payload length {len(payload)} for {header.burst} words')
    if int.from_bytes(payload[-2:], 'big') != crc16(payload[:-2]):
        raise ValueError('payload CRC mismatch')
    words = tuple(int.from_bytes(payload[4 * i:4 * i + 4], 'little') for i in range(header.burst))
    return Response(header.status, header.seq, header.address, header.data, header.byte_en, header.burst, words)


HUNT_LIMIT = 16384   # bytes a readout resync may discard before a CRC-valid header


@dataclass(frozen=True)
class Resync:
    """Readout framing loss: bytes were discarded up to the next CRC-valid header.
    `header` is the CRC-valid readout chunk header whose payload failed, else None."""
    reason: str
    header: Response | None = None


class ResyncFailed(ValueError):
    """No CRC-valid header within HUNT_LIMIT discarded bytes; never tolerated."""


class _Rescan(Exception):
    def __init__(self, data: bytes):
        self.data = data


class Splitter:
    """Board -> host byte stream: console text (while a host owns the bridge the board sends a console
    0xA5 or 0x5A as 0xA5 <byte>; the prefix is dropped here) and 0x5A-framed responses, followed by
    their READ_BURST payload when the header says so.

    `readout` is set only while a FRAME readout is outstanding: a predicate naming its chunk headers.
    Then a readout payload CRC failure or any header CRC failure appends a Resync record instead of
    raising, and bytes are discarded (never console text) until the next CRC-valid header. Every other
    failure, and every failure while `readout` is None, keeps the strict/legacy behavior."""

    def __init__(self, escaped: bool = True, *, strict: bool = False):
        self.escaped = escaped
        self.strict = strict
        self.text = bytearray()
        self.responses: list[Response | Resync] = []
        self.readout = None
        self.hunting = False
        self.discarded = 0
        self._hunt_run = 0
        self._packet = bytearray()
        self._payload: tuple[Response, int] | None = None
        self._pending_a5 = False

    def feed(self, data: bytes):
        """Split bytes; a frame that fails to parse (a bare 0x5A in unowned console text, a corrupt
        response byte) is re-read one byte later: its first byte becomes text, the rest are fed again."""
        pending, i = bytearray(data), 0
        while i < len(pending):
            byte = pending[i]; i += 1
            try:
                self._feed_byte(byte)
            except _Rescan as rescan:
                pending[i:i] = rescan.data
            except ResyncFailed:
                self._packet.clear(); self._payload = None
                raise
            except ValueError:
                if self.strict:
                    self._packet.clear(); self._payload = None
                    raise
                bad = bytes(self._packet); self._packet.clear(); self._payload = None
                self.text.append(bad[0])
                pending[i:i] = bad[1:]

    def abandon(self):
        """Readout only: a partial block that stopped arriving is framing loss. Its bytes are rescanned
        while discarding, so a later header (such as a probe reply) is not consumed as payload."""
        if self.readout is None or not self._packet:
            return
        data, header = bytes(self._packet), self._payload[0] if self._payload else None
        self._packet.clear(); self._payload = None
        self._hunt('partial block abandoned', header)
        if header is None:
            data = data[1:]
            self._discard()
        self.feed(data)

    def _discard(self):
        self.discarded += 1
        self._hunt_run += 1
        if self._hunt_run > HUNT_LIMIT:
            raise ResyncFailed(f'bridge readout resync failed: no valid header within {HUNT_LIMIT} bytes')

    def _hunt(self, reason: str, header: Response | None = None):
        if not self.hunting:
            self.responses.append(Resync(reason, header))
        self.hunting, self._pending_a5 = True, False

    def _feed_byte(self, byte: int):
        if self._payload is not None:
            header, need = self._payload
            self._packet.append(byte)
            if len(self._packet) == need:
                body = bytes(self._packet)
                if (self.readout is not None and self.readout(header) and
                        int.from_bytes(body[-2:], 'big') != crc16(body[:-2])):
                    self._packet.clear(); self._payload = None
                    self._hunt('payload CRC mismatch', header)
                    raise _Rescan(body)
                self.responses.append(parse_payload(header, body))
                self._packet.clear(); self._payload = None
            return
        if self._packet:
            self._packet.append(byte)
            if len(self._packet) == PACKET_BYTES:
                packet = bytes(self._packet)
                if self.readout is not None and int.from_bytes(packet[14:16], 'big') != crc16(packet[:14]):
                    self._packet.clear()
                    self._hunt('header CRC mismatch')
                    self._discard()
                    raise _Rescan(packet[1:])
                header = parse_response(packet)
                self.hunting, self._hunt_run = False, 0
                if self.strict and header.burst > BULK_WORDS:
                    raise ValueError('response exceeds64-word payload bound')
                self._packet.clear()
                if header.ok and header.burst:
                    self._payload = (header, header.burst * 4 + 2)
                else:
                    self.responses.append(header)
            return
        if self.hunting:                        # resync: only a CRC-valid header ends the discard
            if byte == RESP_SOF:
                self._packet.append(byte)
            else:
                self._discard()
            return
        if self._pending_a5:                    # 0xA5 <byte>: the byte is console text (0xA5 or 0x5A)
            self._pending_a5 = False
            self.text.append(byte); return
        if byte == RESP_SOF:
            self._packet.append(byte)
        elif byte == REQ_SOF and self.escaped:
            self._pending_a5 = True
        else:
            self.text.append(byte)


# ----------------------------------------------------------------------------------------------
# Keyboard: host bytes -> Set-2 scancode sequences the PS/2 driver (n2l_ps2_kbd) understands;
# the translation is the common JTAG keyboard's (tools/jtag), shared with nand2tetris.
# ----------------------------------------------------------------------------------------------
from tools.jtag.n2a_jtag_keyboard import (  # noqa: E402,F401  re-exported for the console and its tests
    SET2, SHIFTED, SHIFT, CTRL, RELEASE, EXTENDED, EXTENDED_KEYS, keys_to_scancodes, split_trailing_escape)
