"""Host helper for the Hack UART debug bridge: peek, poke, block read, the
screen as a PNG, and print streaming.

Protocol (8-N-1 at 115200 baud, 16-bit fields big-endian):

    'R' addr_hi addr_lo                   -> data_hi data_lo
    'W' addr_hi addr_lo data_hi data_lo   -> 'K'
    'B' addr_hi addr_lo count_hi count_lo -> count words, data_hi data_lo each

Addresses are 15-bit Hack data-space word addresses. The bridge shares the
transmitter with the program's UART_TX prints; a print byte already in
flight precedes a response, so peek and poke are reliable while the program
is not printing. ``stream`` shows whatever the program prints. ``frame``
block-reads the 8192 SCREEN words (about 1.5 s at 115200 baud) into a
512x256 PNG; ``read_frame`` is the same readout as rows of pixels for other
tools.

The bridge drops a command whose next byte is more than 32 bit periods
(about 0.3 ms at 115200 baud) late, so each command is written in one call
and ``--timeout`` (default 2 s) is far longer than that limit: a retry after
a timeout starts from a clean bridge.

Command line (never opens a port in unit tests; the transport is injected):

    python3 src/nand2tetris/tools/hack_uart.py --port /dev/ttyUSB0 peek 0x6002
    python3 src/nand2tetris/tools/hack_uart.py --port /dev/ttyUSB0 poke 100 0x1234
    python3 src/nand2tetris/tools/hack_uart.py --port /dev/ttyUSB0 stream
    python3 src/nand2tetris/tools/hack_uart.py --port /dev/ttyUSB0 frame workdir/frame.png
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.nand2tetris.tools.hack_emu import (  # noqa: E402
    SCREEN_HEIGHT, SCREEN_WIDTH, SCREEN_WORDS, screen_words_png_bytes)

BAUD = 115200
BRIDGE_IDLE_LIMIT_BITS = 32  # hack_uart_bridge IDLE_LIMIT_BITS, in bit periods
BRIDGE_IDLE_LIMIT_SECONDS = BRIDGE_IDLE_LIMIT_BITS / BAUD  # about 0.28 ms
ADDRESS_LIMIT = 0x8000
WORD_LIMIT = 0x10000
CMD_READ = b"R"
CMD_WRITE = b"W"
CMD_BLOCK = b"B"
ACK_WRITE = b"K"
NAMED_ADDRESSES = {
    "SCREEN": 0x4000,
    "KBD": 0x6000,
    "UART_TX": 0x6001,
    "FRAME": 0x6002,
}


class BridgeError(Exception):
    """A malformed request or an incomplete/unexpected bridge response."""


def encode_peek(address: int) -> bytes:
    return CMD_READ + _address_bytes(address)


def encode_poke(address: int, value: int) -> bytes:
    if not 0 <= value < WORD_LIMIT:
        raise BridgeError(f"value {value:#x} is not a 16-bit word")
    return CMD_WRITE + _address_bytes(address) + value.to_bytes(2, "big")


def encode_block(address: int, count: int) -> bytes:
    if not 1 <= count < WORD_LIMIT:
        raise BridgeError(f"count {count} is not 1..{WORD_LIMIT - 1}")
    return CMD_BLOCK + _address_bytes(address) + count.to_bytes(2, "big")


def decode_word(response: bytes) -> int:
    if len(response) != 2:
        raise BridgeError(f"expected 2 response bytes, got {response!r}")
    return int.from_bytes(response, "big")


def decode_block(response: bytes, count: int) -> list[int]:
    if len(response) != 2 * count:
        raise BridgeError(f"expected {2 * count} response bytes, got {len(response)}")
    return [int.from_bytes(response[i:i + 2], "big") for i in range(0, len(response), 2)]


def screen_rows(words: list[int]) -> list[list[int]]:
    """The 8192 screen words as 256 rows of 512 pixels (1 = white); bit 0 of a
    word is its leftmost pixel, 32 words per row."""
    if len(words) != SCREEN_WORDS:
        raise BridgeError(f"expected {SCREEN_WORDS} screen words, got {len(words)}")
    return [[(words[y * 32 + (x >> 4)] >> (x & 15)) & 1 for x in range(SCREEN_WIDTH)]
            for y in range(SCREEN_HEIGHT)]


def decode_ack(response: bytes) -> None:
    if response != ACK_WRITE:
        raise BridgeError(f"expected {ACK_WRITE!r} acknowledge, got {response!r}")


def parse_address(text: str) -> int:
    """Decimal, 0x-prefixed hex, or a memory-map name (KBD, UART_TX, FRAME, SCREEN)."""
    address = NAMED_ADDRESSES.get(text.upper())
    if address is None:
        try:
            address = int(text, 0)
        except ValueError as error:
            raise BridgeError(f"bad address {text!r}") from error
    if not 0 <= address < ADDRESS_LIMIT:
        raise BridgeError(f"address {address:#x} is outside the 15-bit data space")
    return address


def parse_word(text: str) -> int:
    try:
        value = int(text, 0)
    except ValueError as error:
        raise BridgeError(f"bad value {text!r}") from error
    if not 0 <= value < WORD_LIMIT:
        raise BridgeError(f"value {value:#x} is not a 16-bit word")
    return value


def _address_bytes(address: int) -> bytes:
    if not 0 <= address < ADDRESS_LIMIT:
        raise BridgeError(f"address {address:#x} is outside the 15-bit data space")
    return address.to_bytes(2, "big")


class Bridge:
    """Peek/poke over a transport with ``write(bytes)`` and ``read(n) -> bytes``.

    ``read`` may return fewer bytes than asked when the port times out; that
    is reported as a BridgeError rather than silently retried.
    """

    def __init__(self, transport) -> None:
        self.transport = transport

    def peek(self, address: int) -> int:
        self.transport.write(encode_peek(address))
        return decode_word(self.transport.read(2))

    def poke(self, address: int, value: int) -> None:
        self.transport.write(encode_poke(address, value))
        decode_ack(self.transport.read(1))

    def read_block(self, address: int, count: int) -> list[int]:
        """``count`` consecutive words from ``address`` in one command; the
        port timeout applies between reads, not to the whole block."""
        self.transport.write(encode_block(address, count))
        response = bytearray()
        while len(response) < 2 * count:
            data = self.transport.read(2 * count - len(response))
            if not data:
                break
            response += data
        return decode_block(bytes(response), count)

    def read_screen(self) -> list[int]:
        """The 8192 SCREEN words, about 1.5 s at 115200 baud."""
        return self.read_block(NAMED_ADDRESSES["SCREEN"], SCREEN_WORDS)

    def stream(self, sink) -> int:
        """Copy program prints to ``sink`` until a read returns nothing (the
        port's timeout elapsed with the line idle). Returns the byte count."""
        count = 0
        while True:
            data = self.transport.read(1)
            if not data:
                return count
            sink.write(data.decode("latin-1"))
            sink.flush()
            count += len(data)


def read_frame(transport) -> list[list[int]]:
    """The current screen over ``transport`` as 256 rows of 512 pixels (1 = white)."""
    return screen_rows(Bridge(transport).read_screen())


def open_serial(port: str, timeout: float):
    """Open a real serial port (pyserial); only the command line calls this."""
    import serial  # optional dependency, imported late so tests never need it

    return serial.Serial(port, baudrate=BAUD, bytesize=8, parity="N", stopbits=1,
                         timeout=timeout, write_timeout=timeout)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", required=True, help="serial port path")
    parser.add_argument("--timeout", type=float, default=2.0,
                        help="read/write timeout in seconds (must exceed the bridge idle limit); "
                             "stream stops after this idle time")
    commands = parser.add_subparsers(dest="command", required=True)
    peek = commands.add_parser("peek", help="read one word")
    peek.add_argument("address")
    poke = commands.add_parser("poke", help="write one word")
    poke.add_argument("address")
    poke.add_argument("value")
    commands.add_parser("stream", help="print program output until the line is idle")
    frame = commands.add_parser("frame", help="read the screen into a 512x256 PNG")
    frame.add_argument("png", type=Path)
    return parser


def main(argv=None, open_transport=open_serial, out=None) -> int:
    out = sys.stdout if out is None else out
    args = build_parser().parse_args(argv)
    try:
        if args.timeout <= BRIDGE_IDLE_LIMIT_SECONDS:
            raise BridgeError(
                f"timeout {args.timeout} s must exceed the bridge idle limit "
                f"({BRIDGE_IDLE_LIMIT_SECONDS * 1000:.2f} ms)")
        if args.command == "peek":
            address = parse_address(args.address)
        elif args.command == "poke":
            address = parse_address(args.address)
            value = parse_word(args.value)
        transport = open_transport(args.port, args.timeout)
        try:
            bridge = Bridge(transport)
            if args.command == "peek":
                out.write(f"{bridge.peek(address):#06x}\n")
            elif args.command == "poke":
                bridge.poke(address, value)
                out.write("K\n")
            elif args.command == "frame":
                words = bridge.read_screen()
                args.png.write_bytes(screen_words_png_bytes(words))
                white = sum(bin(word).count("1") for word in words)
                out.write(f"{args.png}: {SCREEN_WIDTH}x{SCREEN_HEIGHT}, {white} white pixels\n")
            else:
                bridge.stream(out)
        finally:
            transport.close()
    except BridgeError as error:
        print(f"hack_uart: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
