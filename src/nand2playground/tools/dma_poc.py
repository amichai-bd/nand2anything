"""Bounded host POC for the CPU-free DMA board, never run without --execute.

Run with native Python and pyserial only in a firstmate-owned board slot.
An uncertain reply aborts; this tool never blindly replays a write.
"""
import argparse
import struct
import time
import zlib


def crc128(data):
    value = 0
    mask = (1 << 128) - 1
    for byte in data:
        value ^= byte << 120
        for _ in range(8):
            value = ((value << 1) ^ (0x87 if value >> 127 else 0)) & mask
    return value


def write_frame(seq, offset, data):
    if len(data) != 256:
        raise ValueError("write frame must contain exactly 256 bytes")
    body = bytes((seq,)) + struct.pack("<I", offset) + data
    return b"W" + body + struct.pack("<I", zlib.crc32(body))


def verify_frame(seq, offset, data):
    body = (bytes((seq,)) + struct.pack("<II", offset, len(data)) +
            crc128(data).to_bytes(16, "little"))
    return b"V" + body + struct.pack("<I", zlib.crc32(body))


def read_frame(seq, offset, length):
    body = bytes((seq,)) + struct.pack("<IH", offset, length)
    return b"R" + body + struct.pack("<I", zlib.crc32(body))


def read_exact(link, count, timeout):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while len(data) < count:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"uncertain UART reply: received {len(data)}/{count} bytes")
        data.extend(link.read(count - len(data)))
    return bytes(data)


def run(link, offset, data, timeout):
    if read_exact(link, 2, timeout) != b"C\x02":
        raise RuntimeError("missing initial two-credit announcement")
    start = time.monotonic()
    for first in range(0, len(data), 512):
        frames = []
        for within in (0, 256):
            index = first + within
            seq = index // 256
            frames.append(write_frame(seq, offset + index, data[index:index + 256]))
        link.write(b"".join(frames))
        link.flush()
        for within in (0, 1):
            seq = first // 256 + within
            reply = read_exact(link, 3, timeout)
            if reply != b"A" + bytes((seq, 1)):
                raise RuntimeError(f"write completion uncertain at frame {seq}: {reply.hex()}")
    write_seconds = time.monotonic() - start
    link.write(verify_frame(40, offset, data))
    link.flush()
    reply = read_exact(link, 27, timeout)
    if reply[0:1] != b"v" or reply[1] != 40:
        raise RuntimeError("unexpected verification reply")
    if zlib.crc32(reply[1:23]) != struct.unpack("<I", reply[23:27])[0]:
        raise RuntimeError("verification response CRC mismatch")
    if reply[2] != 1 or reply[7:23] != crc128(data).to_bytes(16, "little"):
        raise RuntimeError("stored-SDRAM digest mismatch")
    epoch = struct.unpack("<I", reply[3:7])[0]
    if epoch != len(data) // 256:
        raise RuntimeError(f"unexpected write epoch {epoch}")
    for index in range(0, len(data), 256):
        seq = 64 + index // 256
        link.write(read_frame(seq, offset + index, 256))
        link.flush()
        reply = read_exact(link, 264, timeout)
        if reply[0:1] != b"D" or reply[1] != seq or reply[2:4] != b"\x00\x01":
            raise RuntimeError(f"bad exact read header at offset {index}")
        if zlib.crc32(reply[1:260]) != struct.unpack("<I", reply[260:264])[0]:
            raise RuntimeError(f"exact read CRC mismatch at offset {index}")
        if reply[4:260] != data[index:index + 256]:
            raise RuntimeError(f"exact read mismatch at offset {index}")
    return write_seconds, epoch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="explicit native serial port")
    parser.add_argument("--baud", type=int, default=2_083_333)
    parser.add_argument("--offset", type=lambda value: int(value, 0), default=0x1000)
    parser.add_argument("--size", type=int, default=2048)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--execute", action="store_true", help="open the port and run the POC")
    args = parser.parse_args()
    if not (512 <= args.size <= 4096 and args.size % 512 == 0):
        parser.error("size must be a multiple of 512 in [512,4096]")
    if args.offset < 0 or args.offset % 256 or args.offset + args.size > 64 * 1024 * 1024:
        parser.error("offset must be 256-byte aligned and fit inside 64 MiB")
    if args.baud <= 0 or args.timeout <= 0:
        parser.error("baud and timeout must be positive")
    data = bytes((index * 29 + 7) & 255 for index in range(args.size))
    if not args.execute:
        print(f"DRY RUN port={args.port} baud={args.baud} offset={args.offset:#x} "
              f"bytes={args.size} frames={args.size // 256}; no port opened")
        return
    import serial
    with serial.Serial(args.port, baudrate=args.baud, timeout=0.2, write_timeout=args.timeout) as link:
        write_seconds, epoch = run(link, args.offset, data, args.timeout)
    print(f"PASS stored CRC128 and exact SDRAM readout; {args.size} bytes, "
          f"write={write_seconds:.3f}s, epoch={epoch}")


if __name__ == "__main__":
    main()
