#!/usr/bin/env python3
"""Bounded N2D1 host commands; serial is imported only for explicit live use."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import sys
import time

import n2d_image as image
import n2d_uart_debug_host as wire

CONFIG = json.loads((Path(__file__).resolve().parents[1] / "cfg/uart.json").read_text())
ROOT = Path(__file__).resolve().parents[3]


class HostError(Exception):
    """Transport or device failure; command effects may be uncertain."""


class BulkError(HostError):
    """A checked device error can report a committed prefix; loss is unknown."""

    def __init__(self, message, *, completed=None):
        super().__init__(message)
        self.completed = completed


def integer(value, name, low=0, high=0xFFFFFFFF):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in {low}..{high}")
    return value


def memory_range(address, count):
    integer(address, "address")
    integer(count, "word count", 1, wire.MAX_WORDS)
    if address % 4 or not any(start <= address and address + count * 4 <= end
                              for start, end in CONFIG["memory_windows"]):
        raise ValueError("unaligned address or burst outside one debug memory window")


@dataclass(frozen=True)
class Segment:
    address: int
    data: bytes
    name: str


@dataclass(frozen=True)
class Manifest:
    entry: int
    segments: tuple[Segment, ...]


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate manifest key: {key}")
        result[key] = value
    return result


def validate_manifest(path: Path) -> Manifest:
    """Snapshot every byte before opening; do not re-read files during loading."""
    manifest = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    for key, expected in (("schema_version", 1), ("architecture", image.ARCH),
                          ("abi", image.ABI), ("endianness", "little"),
                          ("memory_map_revision", image.MEMORY_MAP_REVISION)):
        if type(manifest.get(key)) is not type(expected) or manifest[key] != expected:
            raise ValueError(f"unsupported manifest {key}")
    entry = integer(manifest.get("entry_address", manifest.get("entry")), "entry")
    if "entry" in manifest and manifest["entry"] != entry:
        raise ValueError("conflicting entry fields")
    if entry % 4 or entry >= CONFIG["memory_windows"][0][1]:
        raise ValueError("entry must be aligned SDRAM")
    entries = manifest.get("segments")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 256:
        raise ValueError("manifest requires 1..256 segments")
    segments = []
    root = path.resolve().parent
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("segment must be an object")
        address = integer(item.get("address"), "segment address")
        length = integer(item.get("byte_length"), "segment byte_length", 1, 0x4000000)
        if address % 4 or address + length > CONFIG["memory_windows"][0][1]:
            raise ValueError("segments require aligned starts and must fit SDRAM")
        name = item.get("file", item.get("path"))
        if not isinstance(name, str) or not name or ("path" in item and item["path"] != name):
            raise ValueError("segment requires one unambiguous file/path")
        # Both slash styles are checked even when validating a Windows plan on Linux.
        if "\\" in name or ":" in name or Path(name).is_absolute():
            raise ValueError("segment file must be a portable relative path")
        source = (root / name).resolve()
        if not source.is_relative_to(root):
            raise ValueError("segment file escapes manifest directory")
        if any(address < previous.address + len(previous.data) and
               previous.address < address + length for previous in segments):
            raise ValueError("overlapping segments")
        if source.stat().st_size != length:
            raise ValueError(f"segment length mismatch: {name}")
        data = source.read_bytes()
        if len(data) != length or hashlib.sha256(data).hexdigest() != item.get("sha256"):
            raise ValueError(f"segment SHA-256/length mismatch: {name}")
        segments.append(Segment(address, data, name))
    if not any(s.address <= entry and entry + 4 <= s.address + len(s.data) for s in segments):
        raise ValueError("entry instruction is not contained in a segment")
    # High SDRAM is the reserved game-data window, including manifests stripped
    # of provenance. The build recipe remains the owner of the pinned facts.
    import n2d_doom as doom
    if "engine" in manifest or "game_data" in manifest or any(
            s.address + len(s.data) > doom.WAD_ADDRESS or s.name.lower().endswith(".wad")
            for s in segments):
        expected_engine = dict(name="doomgeneric", revision=doom.ENGINE_REVISION,
                               archive_sha256=doom.ENGINE_SHA256,
                               license=doom.ENGINE_LICENSE, url=doom.ENGINE_URL)
        expected_game = dict(name="Freedoom Phase 1", version=doom.FREEDOOM_VERSION,
                             archive_sha256=doom.FREEDOOM_SHA256,
                             wad_sha256=doom.WAD_SHA256, license="BSD-3-Clause",
                             url=doom.FREEDOOM_URL, byte_length=doom.WAD_BYTE_LENGTH,
                             address=doom.WAD_ADDRESS)
        if manifest.get("engine") != expected_engine or manifest.get("game_data") != expected_game:
            raise ValueError("Doom engine/game-data provenance does not match pinned recipe")
        assets = [s for s in segments if s.address == doom.WAD_ADDRESS]
        if len(assets) != 1 or len(assets[0].data) != doom.WAD_BYTE_LENGTH or hashlib.sha256(
                assets[0].data).hexdigest() != doom.WAD_SHA256:
            raise ValueError("Doom asset segment does not match pinned WAD")
    return Manifest(entry, tuple(sorted(segments, key=lambda s: s.address)))


def open_serial(port, timeout):
    try:
        import serial
    except ImportError as error:
        raise HostError("live serial requires optional pyserial; install pyserial in the host Python environment") from error
    connection = serial.Serial(port=None, baudrate=CONFIG["baudrate"], bytesize=8,
                               parity="N", stopbits=1, timeout=0, write_timeout=timeout,
                               xonxoff=False, rtscts=False, dsrdtr=False)
    try:
        connection.dtr = False
        connection.rts = False
        connection.port = port
        connection.open()
    except Exception:
        connection.close()
        raise
    return connection


class Client:
    """One outstanding request. Any failure poisons this session; never retry."""

    def __init__(self, transport, timeout, *, clock=time.monotonic, sleep=time.sleep):
        if type(timeout) not in (float, int) or not math.isfinite(timeout) or not .01 <= timeout <= 60:
            raise ValueError("timeout must be finite and in 0.01..60 seconds")
        self.transport, self.timeout = transport, timeout
        self.clock, self.sleep = clock, sleep
        self.sequence = 0
        self.failed = False
        self._capabilities = None
        self.operation_deadline = None

    def _deadline(self):
        now = self.clock()
        if self.operation_deadline is not None:
            if (not math.isfinite(self.operation_deadline) or
                    now + self.timeout > self.operation_deadline):
                raise HostError("whole-operation budget cannot reserve one complete transaction")
        return now + self.timeout

    def _read(self, count, deadline):
        data = bytearray()
        while len(data) < count:
            if self.clock() >= deadline:
                raise HostError(f"response timeout after {len(data)}/{count} bytes")
            part = self.transport.read(count - len(data))
            if self.clock() >= deadline:
                raise HostError("response deadline exceeded")
            if len(part) > count - len(data):
                raise HostError("transport returned excess bytes")
            data.extend(part)
            if not part:
                self.sleep(min(0.001, max(0, deadline - self.clock())))
        return bytes(data)

    def command(self, command, *, address=0, words=(), count=None, byte_enable=0):
        if self.failed:
            raise HostError("session failed; explicit operator recovery required")
        sequence = self.sequence
        self.sequence = (sequence + 1) & 255
        packet = wire.request(command, sequence, address=address, words=words,
                              count=count, byte_enable=byte_enable)
        expected = (2 if command == wire.CMD_PING else 3 if command == wire.CMD_CAPS
                    else count if command == wire.CMD_PEEK else 0)
        deadline = self._deadline()
        try:
            # A short write is uncertain, not an invitation to send a second frame.
            if self.transport.write(packet) != len(packet):
                raise HostError("short write; transaction completion uncertain")
            if self.clock() >= deadline:
                raise HostError("write deadline exceeded; completion uncertain")
            header = self._read(6, deadline)
            if header[0] != wire.RESPONSE_SOF or header[1] != wire.VERSION:
                raise HostError("invalid response framing/version")
            if header[2] != command | 0x80 or header[3] != sequence:
                raise HostError("stale/wrong response command or sequence")
            status, returned = header[4:6]
            if status > wire.ST_BUSY or returned != (0 if status else expected):
                raise HostError("invalid response status/count")
            response = wire.decode_response(header + self._read(1 + 4 * returned, deadline))
            if response.status:
                raise HostError(f"device status 0x{response.status:02x}")
            if command == wire.CMD_PING and (response.words[0] != CONFIG["identity"] or
                                             response.words[1] not in (0, 1)):
                raise HostError("device is not the expected N2D1 endpoint")
            return response.words
        except Exception as error:
            self.failed = True
            raise HostError(f"command 0x{command:02x} sequence {sequence}: {error}; no retry") from error

    def capabilities(self):
        """Negotiate once per connection, before issuing any bulk command."""
        if self.failed:
            raise HostError("session failed; explicit operator recovery required")
        if self._capabilities is None:
            words = self.command(wire.CMD_CAPS)
            if words != (wire.BULK_IDENTITY, wire.BULK_LIMIT, 3):
                self.failed = True
                raise HostError("unsupported bulk capabilities; no legacy fallback")
            self._capabilities = words
        return self._capabilities

    def _bulk(self, command, address, length, data=b""):
        if self.failed:
            raise HostError("session failed; explicit operator recovery required")
        if self._capabilities is None:
            raise ValueError("call capabilities() once before bulk transfers")
        packet = wire.bulk_request(command, self.sequence, address, length, data)
        deadline = self._deadline()
        sequence = self.sequence
        self.sequence = (sequence + 1) & 255
        try:
            if self.transport.write(packet) != len(packet):
                raise BulkError("short bulk write; completion uncertain")
            if self.clock() >= deadline:
                raise BulkError("bulk write deadline exceeded; completion uncertain")
            header = self._read(13, deadline)
            if (header[:2] != b"\x6a\x02" or header[2] != command | 128 or
                    header[3] != sequence or int.from_bytes(header[5:9], "little") != address):
                raise BulkError("stale/wrong bulk framing/version/command/sequence/address")
            status = header[4]
            returned = int.from_bytes(header[9:11], "little")
            completed = int.from_bytes(header[11:13], "little")
            expected = length if not status and command == wire.CMD_BULK_READ else 0
            if (status > 0x0D or returned != expected or completed % 4 or
                    completed > length or (not status and completed != length) or
                    (status in (1, 2, 3, 4, 5, 6, 10) and completed != 0)):
                raise BulkError("invalid bulk status/length/completed count")
            response = wire.decode_bulk_response(header + self._read(returned + 4, deadline))
            if status:
                raise BulkError(f"bulk device status 0x{status:02x}; checked prefix {completed}",
                                completed=completed)
            return response.data
        except Exception as error:
            self.failed = True
            raise BulkError(f"bulk command 0x{command:02x} sequence {sequence}: {error}; no retry",
                            completed=error.completed if isinstance(error, BulkError) else None) from error

    def bulk_write(self, address, data):
        """Write one checked aligned block; no automatic retry on any failure."""
        self._bulk(wire.CMD_BULK_WRITE, address, len(data), data)

    def bulk_read(self, address, length):
        """Return complete CRC32-verified bytes or raise (never partial data)."""
        return self._bulk(wire.CMD_BULK_READ, address, length)


def load(client, manifest, *, verify=False, resume=False, report=print, bulk=False):
    if bulk:
        if not verify:
            raise ValueError("bulk load requires complete readback verification")
        client.capabilities()
    client.command(wire.CMD_HALT)
    acknowledged = 0
    started = time.monotonic()
    total = sum(len(s.data) for s in manifest.segments)
    next_report = 65536
    try:
        for segment in manifest.segments:
            report(f"segment {segment.name}: address=0x{segment.address:08x} bytes={len(segment.data)}")
            block_size = wire.BULK_LIMIT if bulk else 32
            for offset in range(0, len(segment.data), block_size):
                chunk = segment.data[offset:offset + block_size]
                full = len(chunk) // 4 * 4
                address = segment.address + offset
                if full:
                    words = tuple(int.from_bytes(chunk[i:i + 4], "little") for i in range(0, full, 4))
                    if bulk:
                        client.bulk_write(address, chunk[:full])
                    else:
                        client.command(wire.CMD_LOAD, address=address, words=words, byte_enable=15)
                    acknowledged += full
                if full < len(chunk):
                    tail = chunk[full:]
                    client.command(wire.CMD_POKE, address=address + full,
                                   words=(int.from_bytes(tail, "little"),), byte_enable=(1 << len(tail)) - 1)
                    acknowledged += len(tail)
                if verify:
                    if bulk:
                        observed = client.bulk_read(address, full) if full else b""
                        if full < len(chunk):
                            tail_word = client.command(wire.CMD_PEEK, address=address+full, count=1)[0]
                            observed += tail_word.to_bytes(4, "little")[:len(chunk)-full]
                    else:
                        words = client.command(wire.CMD_PEEK, address=address, count=(len(chunk) + 3) // 4)
                        observed = b"".join(w.to_bytes(4, "little") for w in words)[:len(chunk)]
                    if observed != chunk:
                        raise HostError(f"readback mismatch at 0x{address:08x}")
                if acknowledged >= next_report or acknowledged == total:
                    elapsed = max(time.monotonic() - started, 1e-9)
                    rate = acknowledged / elapsed
                    report(f"acknowledged {acknowledged}/{total} bytes; {rate:.0f} B/s; ETA {(total - acknowledged) / rate:.1f}s")
                    next_report = acknowledged + 65536
        client.command(wire.CMD_RESET_PC, address=manifest.entry)
        if resume:
            client.command(wire.CMD_RESUME)
    except Exception as error:
        client.failed = True
        raise HostError(f"load stopped after {acknowledged}/{total} acknowledged bytes: {error}; no further commands sent") from error


def output_file(name, root=ROOT):
    relative = Path(name)
    if (relative.is_absolute() or "\\" in str(name) or ":" in str(name) or
            ".." in relative.parts or len(relative.parts) < 2 or relative.parts[0] != "workdir"):
        raise ValueError("output must be a fresh file below relative workdir/")
    current = root.resolve()
    for index, part in enumerate(relative.parts):
        current /= part
        if current.is_symlink():
            raise ValueError("output symlinks are forbidden")
        if current.exists() and (index == len(relative.parts)-1 or not current.is_dir()):
            raise ValueError("output exists or ancestor is not a directory")
    return current


def dump(client, address, length):
    """Dump bytes under maintained Halt; not a coherent-frame capture protocol."""
    client.capabilities()
    state = client.command(wire.CMD_PING)
    if state[1] != 1:
        raise HostError("dump requires an already maintained Halt; no implicit Halt/Resume")
    data = bytearray()
    for offset in range(0, length, wire.BULK_LIMIT):
        data.extend(client.bulk_read(address+offset, min(wire.BULK_LIMIT, length-offset)))
    return bytes(data)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--port", help="explicit OS port; operator must own the identified N2D1 bench")
    result.add_argument("--timeout", type=float, default=1.0, help="whole transaction seconds (0.01..60)")
    result.add_argument("--budget", type=float, default=1800.0,
                        help="finite whole-operation seconds, reserving each complete transaction")
    result.add_argument("--dry-run", "--plan", action="store_true", help="validate and plan without serial import/open")
    commands = result.add_subparsers(dest="command", required=True)
    number = lambda value: int(value, 0)
    for name in ("ping", "halt", "resume", "caps"):
        commands.add_parser(name)
    reset = commands.add_parser("reset-pc")
    reset.add_argument("address", type=number)
    peek = commands.add_parser("peek")
    peek.add_argument("address", type=number)
    peek.add_argument("count", type=number)
    poke = commands.add_parser("poke")
    poke.add_argument("address", type=number)
    poke.add_argument("words", nargs="+", type=number)
    poke.add_argument("--byte-enable", type=number, default=15)
    event = commands.add_parser("input")
    event.add_argument("event", type=number, help="Set-2 {extended, break, scan_code}, 0..1023")
    loader = commands.add_parser("load")
    loader.add_argument("manifest", type=Path)
    loader.add_argument("--verify", action="store_true", help="read back each <=32-byte chunk")
    loader.add_argument("--resume", action="store_true", help="resume only after the complete load/reset-PC succeeds")
    loader.add_argument("--bulk", action="store_true", help="CRC32 blocks, requires --verify and capabilities")
    reader = commands.add_parser("dump")
    reader.add_argument("address", type=number)
    reader.add_argument("length", type=number)
    reader.add_argument("--output", required=True)
    reader.add_argument("--bulk", action="store_true", required=True)
    return result


def plan(args):
    if not math.isfinite(args.timeout) or not 0.01 <= args.timeout <= 60:
        raise ValueError("timeout must be finite and in 0.01..60 seconds")
    if not math.isfinite(args.budget) or not args.timeout <= args.budget <= 86400:
        raise ValueError("budget must be finite, at least one timeout, and at most 86400 seconds")
    if args.port is not None and not args.port.strip():
        raise ValueError("port must not be empty")
    if not args.dry_run and not args.port:
        raise ValueError("live commands require --port and exclusive ownership of the identified N2D1 bench")
    manifest = None
    kwargs = {}
    command = None if args.command == "dump" else getattr(wire, "CMD_" + args.command.upper().replace("-", "_"))
    if args.command in ("peek", "poke"):
        count = args.count if args.command == "peek" else len(args.words)
        memory_range(args.address, count)
        kwargs = dict(address=args.address, count=count)
        if args.command == "poke":
            for word in args.words:
                integer(word, "word")
            integer(args.byte_enable, "byte enable", 1, 15)
            kwargs.update(words=tuple(args.words), byte_enable=args.byte_enable)
    elif args.command == "reset-pc":
        integer(args.address, "reset-PC", 0, CONFIG["memory_windows"][0][1] - 4)
        if args.address % 4:
            raise ValueError("reset-PC must be aligned")
        kwargs = dict(address=args.address)
    elif args.command == "input":
        integer(args.event, "Set-2 event", 0, 1023)
        kwargs = dict(address=wire.INPUT_ADDRESS, words=(args.event,), byte_enable=15)
    elif args.command == "load":
        if args.bulk and not args.verify:
            raise ValueError("bulk load requires --verify")
        manifest = validate_manifest(args.manifest)
    elif args.command == "dump":
        integer(args.address, "dump address")
        integer(args.length, "dump length", 4, 0x4000000)
        if args.address % 4 or args.length % 4 or not any(
                start <= args.address and args.address+args.length <= end
                for start, end in ((0, 0x4000000), (0x10000000, 0x10010000))):
            raise ValueError("dump must be aligned and fit one bulk-read window")
        output_file(args.output)
    return command, kwargs, manifest


def main(argv=None, *, opener=open_serial):
    args = parser().parse_args(argv)
    try:
        command, kwargs, manifest = plan(args)
    except (ValueError, OSError) as error:
        print(f"validation error: {error}", file=sys.stderr)
        return 2
    print(f"N2D1 {args.command}: {CONFIG['baudrate']} baud 8-N-1; deadline={args.timeout}s; no retries")
    if manifest:
        size = sum(len(s.data) for s in manifest.segments)
        block = wire.BULK_LIMIT if args.bulk else 32
        packets = sum((len(s.data)//4*4 + block-1)//block + bool(len(s.data)%4)
                      for s in manifest.segments)
        print(f"validated {len(manifest.segments)} segments, {size} bytes; at least {packets} write acknowledgements")
        print(f"wire-only lower bound {(size + packets * 18) * 10 / CONFIG['baudrate']:.1f}s; USB/device latency adds one round trip per packet; verify={args.verify}; resume={args.resume}")
    elif args.command == "dump":
        print(f"validated {args.length} dump bytes in {(args.length+4095)//4096} bulk reads; no frame coherence claim")
    else:
        print(f"request sequence 0: {wire.request(command, 0, **kwargs).hex()}")
    if args.dry_run:
        return 0
    connection = None
    try:
        connection = opener(args.port, args.timeout)
        client = Client(connection, args.timeout)
        client.operation_deadline = client.clock() + args.budget
        identity = client.command(wire.CMD_PING)
        if manifest:
            load(client, manifest, verify=args.verify, resume=args.resume, bulk=args.bulk)
        elif args.command == "dump":
            data = dump(client, args.address, args.length)
            target = output_file(args.output)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
            print(f"complete dump: bytes={len(data)} sha256={hashlib.sha256(data).hexdigest()}; CPU remains halted")
        elif args.command == "caps":
            print("OK capabilities", client.capabilities())
        else:
            words = identity if command == wire.CMD_PING else client.command(command, **kwargs)
            print("OK" + "".join(f" 0x{word:08x}" for word in words))
        return 0
    except (HostError, OSError, ValueError) as error:
        print(f"transport/device error: {error}; inspect endpoint state before another invocation", file=sys.stderr)
        return 3
    finally:
        if connection is not None:
            try:
                connection.close()
            except OSError as error:
                print(f"transport close failed: {error}", file=sys.stderr)
                return 3


if __name__ == "__main__":
    raise SystemExit(main())
