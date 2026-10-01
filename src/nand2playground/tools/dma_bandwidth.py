"""Bounded 32-credit UART/SDRAM bandwidth experiment. Default is dry-run."""
import argparse
from collections import deque
from pathlib import Path
import random
import struct
import sys
import time
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dma_poc

FRAME_BYTES = 256
READ_BYTES = 65520
CREDITS = 32
SDRAM_BYTES = 64 * 1024 * 1024


def payload(size):
    return random.Random(0x2D4A2026).randbytes(size)


def bounded_read(link, count, deadline, timeout):
    stop = min(deadline, time.monotonic() + timeout)
    data = bytearray()
    while len(data) < count:
        if time.monotonic() >= stop:
            raise TimeoutError(f"uncertain UART reply: received {len(data)}/{count} bytes")
        data.extend(link.read(min(4096, count - len(data))))
    return bytes(data)


def write_exact(link, data):
    written = link.write(data)
    if written != len(data):
        raise RuntimeError(f"uncertain UART write: accepted {written}/{len(data)} bytes")
    link.flush()


def checked_digest_reply(reply, seq, status, epoch, expected_actual):
    if (reply[0:3] != b"v" + bytes((seq, status)) or
            struct.unpack("<I", reply[3:7])[0] != epoch or
            reply[7:23] != expected_actual or
            zlib.crc32(reply[1:23]) != struct.unpack("<I", reply[23:27])[0]):
        raise RuntimeError(f"stored-SDRAM digest response failed: {reply.hex()}")


def run(link, offset, data, timeout=60, whole_timeout=180):
    if len(data) < 512 or len(data) % FRAME_BYTES or offset % FRAME_BYTES:
        raise ValueError("aligned offset and at least two full frames required")
    expected_actual = dma_poc.crc128(data).to_bytes(16, "little")
    positive = dma_poc.verify_frame(40, offset, data)
    wrong = bytes((data[0] ^ 1,)) + data[1:]
    negative = dma_poc.verify_frame(41, offset, wrong)
    deadline = time.monotonic() + whole_timeout
    if bounded_read(link, 2, deadline, timeout) != b"C\x20":
        raise RuntimeError("missing 32-credit startup announcement")
    print("CREDIT_OK 32", flush=True)
    campaign_start = time.monotonic()
    write_start = campaign_start
    sent = 0
    acknowledged = 0
    credits = CREDITS
    frames = len(data) // FRAME_BYTES
    outstanding = deque()
    while acknowledged < frames:
        if time.monotonic() >= deadline:
            raise TimeoutError("whole-run deadline expired during write")
        if credits and sent < frames:
            count = min(credits, frames - sent)
            batch = b"".join(dma_poc.write_frame(seq & 255, offset + seq * FRAME_BYTES,
                                                  data[seq * FRAME_BYTES:(seq + 1) * FRAME_BYTES])
                             for seq in range(sent, sent + count))
            write_exact(link, batch)
            outstanding.extend(range(sent, sent + count))
            sent += count
            credits -= count
        if outstanding:
            response = bounded_read(link, 3, deadline, timeout)
            seq = outstanding.popleft()
            if response != b"A" + bytes((seq & 255, 1)):
                raise RuntimeError(f"uncertain write acknowledgement frame {seq}: {response.hex()}")
            acknowledged += 1
            credits += 1
            if acknowledged % 1024 == 0:
                print(f"WRITE_PROGRESS bytes={acknowledged * FRAME_BYTES}", flush=True)
    write_s = time.monotonic() - write_start
    verify_start = time.monotonic()
    write_exact(link, positive)
    checked_digest_reply(bounded_read(link, 27, deadline, timeout), 40, 1, frames,
                         expected_actual)
    verify_s = time.monotonic() - verify_start
    negative_start = time.monotonic()
    write_exact(link, negative)
    checked_digest_reply(bounded_read(link, 27, deadline, timeout), 41, 0, frames,
                         expected_actual)
    negative_s = time.monotonic() - negative_start
    read_start = time.monotonic()
    for index in range(0, len(data), READ_BYTES):
        if time.monotonic() >= deadline:
            raise TimeoutError("whole-run deadline expired during readout")
        count = min(READ_BYTES, len(data) - index)
        seq = (index // READ_BYTES) & 255
        write_exact(link, dma_poc.read_frame(seq, offset + index, count))
        response = bounded_read(link, count + 8, deadline, timeout)
        if (response[0:2] != b"D" + bytes((seq,)) or
                response[2:4] != struct.pack("<H", count) or
                zlib.crc32(response[1:-4]) != struct.unpack("<I", response[-4:])[0] or
                response[4:-4] != data[index:index + count]):
            raise RuntimeError(f"exact SDRAM readback mismatch at {index:#x}")
        if index + count >= len(data) or (index // READ_BYTES + 1) % 4 == 0:
            print(f"READ_PROGRESS bytes={index + count}", flush=True)
    read_s = time.monotonic() - read_start
    return dict(bytes=len(data), frames=frames, write_s=write_s, verify_s=verify_s,
                negative_s=negative_s, read_s=read_s,
                total_s=time.monotonic() - campaign_start)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--baud", type=int, default=2_000_000)
    parser.add_argument("--offset", type=lambda value: int(value, 0), default=0x1000)
    parser.add_argument("--size", type=int, default=2 * 1024 * 1024)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--whole-timeout", type=float, default=180)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not (512 <= args.size <= 2 * 1024 * 1024 and args.size % FRAME_BYTES == 0):
        parser.error("size must be 256-byte aligned in [512,2097152]")
    if args.offset < 0 or args.offset % FRAME_BYTES or args.offset + args.size > SDRAM_BYTES:
        parser.error("offset must be 256-byte aligned and fit in 64 MiB")
    if args.baud <= 0 or not (0 < args.timeout <= args.whole_timeout <= 600):
        parser.error("baud and finite timeouts must be positive")
    if not args.execute:
        print(f"DRY RUN port={args.port} baud={args.baud} offset={args.offset:#x} "
              f"bytes={args.size} frames={args.size // FRAME_BYTES} credits={CREDITS}; "
              "no port opened")
        return
    data = payload(args.size)
    import serial
    with serial.Serial(args.port, baudrate=args.baud, timeout=0.2,
                       write_timeout=min(10, args.timeout)) as link:
        print(f"PORT_OPEN {args.port} baud={args.baud} bytes={args.size}", flush=True)
        result = run(link, args.offset, data, args.timeout, args.whole_timeout)
    print("PASS " + " ".join(f"{key}={value:.3f}" if isinstance(value, float)
                              else f"{key}={value}" for key, value in result.items()), flush=True)


if __name__ == "__main__":
    main()
