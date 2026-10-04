"""Generic memory-access trace format for offline cache studies.

A trace is an 8-byte magic ``CMTRACE1`` followed by fixed 16-byte
little-endian records, optionally gzip-compressed as a whole file:

====== ===== ===============================================================
offset bytes field
====== ===== ===============================================================
0      4     time: cycle on a stall-free timeline; only differences matter
4      4     address: byte address (marker value for markers)
8      4     pc: program counter of the access, or 0 when unknown
12     1     op: 0 data read, 1 data write, 2 instruction fetch, 3 marker
13     1     size: access size in bytes (1, 2, 4, or a line size for fetches)
14     2     tag: marker kind for markers, otherwise 0
====== ===== ===============================================================

Records are in the order the caches observe them. Markers split a replay
into windows (for example frames); their address and tag label the window
they close.
"""

from __future__ import annotations

import gzip
import struct
from pathlib import Path
from typing import BinaryIO, Iterable, Iterator, NamedTuple

MAGIC = b"CMTRACE1"
RECORD = struct.Struct("<IIIBBH")
OP_READ, OP_WRITE, OP_FETCH, OP_MARKER = 0, 1, 2, 3
OP_NAMES = {OP_READ: "read", OP_WRITE: "write", OP_FETCH: "fetch", OP_MARKER: "marker"}


class Record(NamedTuple):
    time: int
    address: int
    pc: int
    op: int
    size: int
    tag: int = 0


def _open(path: Path, mode: str) -> BinaryIO:
    path = Path(path)
    if "r" in mode:
        with path.open("rb") as probe:
            gz = probe.read(2) == b"\x1f\x8b"
        return gzip.open(path, "rb") if gz else path.open("rb")
    return gzip.open(path, "wb", compresslevel=6) if path.suffix == ".gz" else path.open("wb")


def write_trace(path: Path, records: Iterable[Record]) -> int:
    """Write records; a ``.gz`` suffix compresses. Returns the record count."""
    count = 0
    with _open(path, "w") as sink:
        sink.write(MAGIC)
        batch = bytearray()
        for record in records:
            if record.op not in OP_NAMES:
                raise ValueError(f"invalid op {record.op}")
            batch += RECORD.pack(record.time & 0xFFFFFFFF, record.address & 0xFFFFFFFF,
                                 record.pc & 0xFFFFFFFF, record.op, record.size, record.tag)
            count += 1
            if len(batch) >= 1 << 20:
                sink.write(batch)
                batch.clear()
        sink.write(batch)
    return count


def read_trace(path: Path) -> Iterator[Record]:
    """Yield records from a plain or gzip trace; reject a bad header or tail."""
    with _open(path, "r") as source:
        if source.read(len(MAGIC)) != MAGIC:
            raise ValueError(f"{path}: not a {MAGIC.decode()} trace")
        tail = b""
        while chunk := source.read(RECORD.size * 65536):
            data = tail + chunk
            usable = len(data) - len(data) % RECORD.size
            for fields in RECORD.iter_unpack(data[:usable]):
                yield Record(*fields)
            tail = data[usable:]
        if tail:
            raise ValueError(f"{path}: truncated record ({len(tail)} trailing bytes)")
