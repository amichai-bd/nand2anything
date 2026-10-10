"""Bounded c2c UART transactions. Dry-run unless --execute is explicit.

Addresses and counts are 32-bit word units. Binary files are little-endian
words, one protocol frame (1..256 words) per command. A failed exchange is
never retried automatically: a write may already have changed remote memory.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from src.nand2playground.tools import c2c_frames as f

# Node's 2^20-cycle inter-byte timeout at 25 MHz, rounded up with margin.
RECOVERY_SECONDS = 0.050


class C2cHost:
    """One host, one outstanding frame, bounded serial-like read/write calls."""

    def __init__(self, port, *, timeout=2.0, clock=time.monotonic, sleep=time.sleep):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.port, self.timeout = port, timeout
        self.clock, self.sleep = clock, sleep
        self.needs_recovery = False
        self.transactions = self.tx_bytes = self.rx_bytes = 0

    def recover(self, *, timeout=None):
        """Drain queued output and require a full frame-timeout of input quiet.

        The node can still be sending a 256-word reply after a host deadline;
        a single sleep/flush does not establish a fresh frame boundary. Wait
        for the transport TX queue to empty, discard incoming bytes, and reset
        the quiet interval whenever either queue has activity. Failure leaves
        the host blocked. No request is replayed or newly transmitted here.
        """
        timeout = max(2.0, self.timeout) if timeout is None else timeout
        if timeout <= RECOVERY_SECONDS:
            raise ValueError("recovery deadline must exceed the quiet interval")
        self.needs_recovery = True
        deadline = self.clock() + timeout
        quiet_since = self.clock()
        while self.clock() < deadline:
            queued = self.port.out_waiting
            chunk = self.port.read(1)
            now = self.clock()
            if now >= deadline:
                break
            if queued or self.port.out_waiting or chunk:
                quiet_since = now
            elif now - quiet_since >= RECOVERY_SECONDS:
                self.needs_recovery = False
                return
            # Bound CPU use even for a nonblocking serial implementation.
            if not chunk:
                self.sleep(0.001)
        raise f.C2cError("recovery timed out without a drained, quiet link; "
                         "inspect/reset the transport before another request")

    def _read_exact(self, count, deadline):
        data = bytearray()
        while len(data) < count:
            if self.clock() >= deadline:
                raise f.C2cError(f"response timeout: got {len(data)}/{count} bytes")
            chunk = self.port.read(count - len(data))
            if self.clock() >= deadline:
                raise f.C2cError(f"response timeout: got {len(data)}/{count} bytes")
            data.extend(chunk)
            self.rx_bytes += len(chunk)
        return bytes(data)

    def transact(self, op, address, *, hops=1, count=1, words=None):
        frame = f.request(op, address, hops=hops, count=count, words=words)
        count = len(words) if words is not None else count
        if self.needs_recovery:
            raise f.C2cError("previous exchange was incomplete; call recover before a new request")
        deadline = self.clock() + self.timeout
        try:
            written = self.port.write(frame)
            self.tx_bytes += written or 0
            if written != len(frame):
                raise f.C2cError(f"short write: sent {written}/{len(frame)} bytes")
            status = self._read_exact(1, deadline)[0]
            if status not in f.STATUS_NAMES:
                raise f.C2cError(f"unknown status 0x{status:02x}")
            response = bytes([status]) + self._read_exact(
                f.response_length(op, count, status) - 1, deadline)
        except (OSError, f.C2cError):
            self.needs_recovery = True
            raise
        self.transactions += 1
        status, result = f.decode_response(op, count, response)
        if status != f.STATUS_OK:
            raise f.C2cError(f.STATUS_NAMES[status])
        return result

    def verify(self, address, words, *, hops=1):
        got = self.transact(f.OP_MEM_READ, address, hops=hops, count=len(words))
        if got != words:
            index = next(i for i, pair in enumerate(zip(got, words)) if pair[0] != pair[1])
            raise f.C2cError(f"verify mismatch at word {address + index}: "
                             f"0x{got[index]:08x} != 0x{words[index]:08x}")
        return got


def read_words(path):
    data = path.read_bytes()
    if len(data) % 4 or not 4 <= len(data) <= f.MAX_WORDS * 4:
        raise f.C2cError("input must contain 1..256 little-endian 32-bit words")
    return list(struct.unpack(f"<{len(data) // 4}I", data))


def number(text):
    return int(text, 0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--timeout", type=float, default=2.0,
                        help="whole-exchange deadline in seconds")
    parser.add_argument("--hops", type=int, default=1)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="open the serial port and send")
    mode.add_argument("--dry-run", action="store_true", help="print the frame without opening a port (default)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("peek", "poke", "burst-read", "burst-write", "verify"):
        sub = commands.add_parser(name)
        sub.add_argument("address", type=number)
        if name == "poke":
            sub.add_argument("word", type=number)
        if name in ("burst-write", "verify"):
            sub.add_argument("input", type=Path)
        if name == "burst-read":
            sub.add_argument("count", type=number)
            sub.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.execute and not args.port:
        parser.error("--execute requires --port")
    if args.timeout <= 0 or args.baud <= 0:
        parser.error("timeout and baud must be positive")
    try:
        words = read_words(args.input) if args.command in ("burst-write", "verify") else None
        if args.command == "poke":
            if not 0 <= args.word <= 0xFFFFFFFF:
                raise f.C2cError("word must fit unsigned 32 bits")
            words = [args.word]
        op = {"peek": f.OP_CR_READ, "poke": f.OP_CR_WRITE,
              "burst-read": f.OP_MEM_READ, "burst-write": f.OP_MEM_WRITE,
              "verify": f.OP_MEM_READ}[args.command]
        count = len(words) if words is not None else getattr(args, "count", 1)
        payload = words if not f.is_read(op) else None
        frame = f.request(op, args.address, hops=args.hops, count=count, words=payload)
        plan = {"command": args.command, "hops": args.hops, "word_address": args.address,
                "words": count, "request_hex": frame.hex(), "execute": args.execute}
        if not args.execute:
            print(json.dumps(plan, sort_keys=True))
            return 0
        # Lazy dependency: planning and unit tests do not need pyserial or a board.
        import serial
        with serial.Serial(args.port, args.baud, timeout=min(0.05, args.timeout),
                           write_timeout=args.timeout) as port:
            host = C2cHost(port, timeout=args.timeout)
            # An earlier CLI may have exited mid-frame or mid-response.
            # Establish a drained, quiet stream; never blindly replay a write.
            host.recover()
            if args.command == "verify":
                result = host.verify(args.address, words, hops=args.hops)
            else:
                result = host.transact(op, args.address, hops=args.hops, count=count, words=payload)
            if args.command == "burst-read":
                args.output.write_bytes(struct.pack(f"<{len(result)}I", *result))
            print(json.dumps({"status": "OK", "words": result,
                              "transactions": host.transactions,
                              "tx_bytes": host.tx_bytes, "rx_bytes": host.rx_bytes}, sort_keys=True))
        return 0
    except (OSError, f.C2cError, ImportError) as error:
        print(f"c2c: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
