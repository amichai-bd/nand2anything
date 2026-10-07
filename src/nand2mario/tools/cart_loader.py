#!/usr/bin/env python3
"""Host side of the nand2mario UART cartridge loader protocol.

Frames the loader protocol (wiki/src/nand2mario/uart/HAS.md): SYNC, command,
24-bit address, length-1, payload (WRITE), CRC-16/CCITT-FALSE; and the
response SYNC, status, command, address, length-1, payload (READ), CRC. The
pure functions here are shared by the simulation benches; `Session` drives
any byte transport (a pyserial port on the board, a fake in tests) with
stop-and-wait retries, and the command line loads an image file into the
cartridge backing while the console is held in reset, optionally reading it
back for verification, then releases the console.
"""
import argparse
from dataclasses import dataclass
from pathlib import Path
import sys
import time

SYNC = 0xA5
CRC_INIT, CRC_POLY = 0xFFFF, 0x1021
CMD_PING, CMD_HOLD, CMD_RELEASE, CMD_WRITE, CMD_READ = 0x01, 0x02, 0x03, 0x04, 0x05
COMMANDS = {'ping': CMD_PING, 'hold': CMD_HOLD, 'release': CMD_RELEASE, 'write': CMD_WRITE, 'read': CMD_READ}
STATUS_OK, STATUS_BAD_CRC, STATUS_BAD_COMMAND, STATUS_BAD_ARGUMENT, STATUS_NOT_HELD, STATUS_BAD_ADDRESS = range(6)
STATUS_NAMES = {STATUS_OK: 'ok', STATUS_BAD_CRC: 'bad-crc', STATUS_BAD_COMMAND: 'bad-command',
                STATUS_BAD_ARGUMENT: 'bad-argument', STATUS_NOT_HELD: 'not-held', STATUS_BAD_ADDRESS: 'bad-address'}
ADDRESS_RAM_BIT = 21
ROM_BYTES, RAM_BYTES = 1 << 21, 1 << 15
MAX_PAYLOAD = 256
HEADER_BYTES = 7                 # SYNC status command address(3) length-1
CRC_BYTES = 2
DEFAULT_BAUD = 115200


def crc16(data, crc=CRC_INIT):
    """CRC-16/CCITT-FALSE over `data` continuing from `crc`."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ CRC_POLY) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def address_field(offset, ram=False):
    space = RAM_BYTES if ram else ROM_BYTES
    if not 0 <= offset < space:
        raise ValueError(f'offset {offset:#x} outside the {"RAM" if ram else "ROM"} space')
    return offset | (ram << ADDRESS_RAM_BIT)


def encode_request(command, address=0, payload=b'', length=1):
    """One request frame. `address` is the 24-bit address field (see
    `address_field`); WRITE takes the payload, READ the byte count."""
    if command == CMD_WRITE:
        if not 1 <= len(payload) <= MAX_PAYLOAD:
            raise ValueError('a WRITE carries 1 to 256 bytes')
        length = len(payload)
    elif payload:
        raise ValueError('only WRITE carries a payload')
    if not 1 <= length <= MAX_PAYLOAD:
        raise ValueError('length must be 1 to 256')
    body = bytes([command & 0xFF, address & 0xFF, (address >> 8) & 0xFF, (address >> 16) & 0xFF, length - 1]) + bytes(payload)
    crc = crc16(body)
    return bytes([SYNC]) + body + bytes([crc & 0xFF, crc >> 8])


@dataclass(frozen=True)
class Response:
    status: int
    command: int
    address: int
    length: int
    payload: bytes
    crc_ok: bool

    @property
    def code(self):
        return self.status & 0x07

    @property
    def ok(self):
        return self.crc_ok and self.code == STATUS_OK

    @property
    def held(self):
        return bool(self.status & 0x80)

    @property
    def initialized(self):
        return bool(self.status & 0x40)

    @property
    def framing(self):
        return bool(self.status & 0x20)

    @property
    def timeout(self):
        return bool(self.status & 0x10)

    @property
    def overrun(self):
        return bool(self.status & 0x08)

    @property
    def ram(self):
        return bool(self.address >> ADDRESS_RAM_BIT & 1)

    @property
    def offset(self):
        return self.address & (ROM_BYTES - 1)

    def describe(self):
        flags = ''.join(name[0] if getattr(self, name) else '-' for name in ('held', 'initialized', 'framing', 'timeout', 'overrun'))
        return f'{STATUS_NAMES.get(self.code, self.code)} flags={flags} cmd={self.command:#04x} address={self.address:#08x} length={self.length}'


def response_total_length(header):
    """Frame length implied by a response header (the first 7 bytes)."""
    if len(header) < HEADER_BYTES or header[0] != SYNC:
        raise ValueError('response header must start with SYNC')
    status, command, length = header[1], header[2], header[6] + 1
    payload = length if (status & 0x07) == STATUS_OK and command == CMD_READ else 0
    return HEADER_BYTES + payload + CRC_BYTES


def decode_response(frame):
    """Parse one complete response frame."""
    frame = bytes(frame)
    if len(frame) < HEADER_BYTES + CRC_BYTES or frame[0] != SYNC:
        raise ValueError('malformed response frame')
    total = response_total_length(frame[:HEADER_BYTES])
    if len(frame) != total:
        raise ValueError(f'response frame has {len(frame)} bytes, expected {total}')
    body, crc = frame[1:-CRC_BYTES], frame[-1] << 8 | frame[-2]
    address = body[2] | body[3] << 8 | body[4] << 16
    return Response(status=body[0], command=body[1], address=address, length=body[5] + 1,
                    payload=body[6:], crc_ok=crc16(body) == crc)


def chunks(image, size=MAX_PAYLOAD):
    """(offset, bytes) pieces of an image in WRITE-sized chunks."""
    return [(offset, bytes(image[offset:offset + size])) for offset in range(0, len(image), size)]


class LoaderError(Exception):
    pass


class Session:
    """Stop-and-wait exchanges over a byte transport with `write(bytes)` and
    `read(count) -> bytes` (returning fewer bytes on timeout)."""

    def __init__(self, transport, retries=3, log=None):
        self.transport = transport
        self.retries = retries
        self.log = log or (lambda message: None)

    def exchange(self, frame):
        self.transport.write(frame)
        header = self.transport.read(HEADER_BYTES)
        if len(header) < HEADER_BYTES:
            raise LoaderError('response timeout')
        rest = self.transport.read(response_total_length(header) - HEADER_BYTES)
        response = decode_response(header + rest)
        if not response.crc_ok:
            raise LoaderError('response CRC mismatch')
        return response

    def command(self, command, address=0, payload=b'', length=1):
        frame = encode_request(command, address, payload, length)
        last = None
        for attempt in range(self.retries + 1):
            try:
                response = self.exchange(frame)
            except LoaderError as error:
                last = str(error)
                self.log(f'retry {attempt + 1}: {last}')
                time.sleep(0.05)
                continue
            if response.ok:
                return response
            last = response.describe()
            if response.code in (STATUS_BAD_COMMAND, STATUS_BAD_ARGUMENT, STATUS_NOT_HELD, STATUS_BAD_ADDRESS):
                break
            self.log(f'retry {attempt + 1}: {last}')
        raise LoaderError(f'command {command:#04x} failed: {last}')

    def ping(self):
        return self.command(CMD_PING)

    def hold(self):
        return self.command(CMD_HOLD)

    def release(self):
        return self.command(CMD_RELEASE)

    def write(self, offset, data, ram=False):
        return self.command(CMD_WRITE, address_field(offset, ram), bytes(data))

    def read(self, offset, length, ram=False):
        response = self.command(CMD_READ, address_field(offset, ram), length=length)
        if len(response.payload) != length:
            raise LoaderError('short READ payload')
        return response.payload

    def load_image(self, image, verify=True, release=True):
        """Hold the console, write every chunk, optionally read every chunk
        back and compare, then release. Returns the number of bytes written."""
        if not 1 <= len(image) <= ROM_BYTES:
            raise LoaderError('image must be 1 byte to 2 MiB')
        self.hold()
        for offset, data in chunks(image):
            self.write(offset, data)
        if verify:
            for offset, data in chunks(image):
                observed = self.read(offset, len(data))
                if observed != data:
                    raise LoaderError(f'verify mismatch at {offset:#07x}')
        if release:
            self.release()
        return len(image)


class DumpTransport:
    """Records request frames to a file; every response is a fabricated OK so
    a load can be inspected without a board."""

    def __init__(self, path):
        self.path = Path(path)
        self.frames = []
        self.pending = None

    def write(self, frame):
        self.frames.append(bytes(frame))
        command = frame[1]
        body = bytes([0x80, command]) + bytes(frame[2:6])
        if command == CMD_READ:
            body += bytes(frame[5] + 1)
        crc = crc16(body)
        self.pending = bytes([SYNC]) + body + bytes([crc & 0xFF, crc >> 8])

    def read(self, count):
        data, self.pending = self.pending[:count], self.pending[count:]
        return data

    def close(self):
        self.path.write_bytes(b''.join(self.frames))


def open_serial(port, baud):
    try:
        import serial
    except ImportError as error:
        raise LoaderError('live serial requires optional pyserial; install pyserial in the host Python environment') from error
    return serial.Serial(port, baud, timeout=1.0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--image', type=Path, help='cartridge image to load')
    parser.add_argument('--port', help='serial device of the board (pyserial)')
    parser.add_argument('--baud', type=int, default=DEFAULT_BAUD)
    parser.add_argument('--dump', type=Path, help='write the request frames to this file instead of a port')
    parser.add_argument('--no-verify', action='store_true', help='skip the readback comparison')
    parser.add_argument('--no-release', action='store_true', help='leave the console held after loading')
    parser.add_argument('--ping', action='store_true', help='only exchange a PING and print the status')
    args = parser.parse_args(argv)
    if (args.port is None) == (args.dump is None):
        parser.error('give exactly one of --port or --dump')
    if not args.ping and args.image is None:
        parser.error('--image is required unless --ping')
    transport = None
    try:
        transport = DumpTransport(args.dump) if args.dump else open_serial(args.port, args.baud)
        session = Session(transport, log=lambda message: print(message, file=sys.stderr))
        if args.ping:
            print(session.ping().describe())
            return 0
        image = args.image.read_bytes()
        started = time.monotonic()
        count = session.load_image(image, verify=not args.no_verify, release=not args.no_release)
        print(f'{args.image}: {count} bytes loaded{"" if args.no_verify else " and verified"} in {time.monotonic() - started:.2f} s')
        return 0
    except (OSError, ValueError, LoaderError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    finally:
        if transport is not None and hasattr(transport, 'close'):
            transport.close()


if __name__ == '__main__':
    raise SystemExit(main())
