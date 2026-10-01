"""Independent pin-level scoreboard for deep UART credits and long SDRAM readout."""
from collections import deque
import os
import struct
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, Timer
from cocotb.utils import get_sim_time


def crc128(data):
    value = 0
    for byte in data:
        value ^= byte << 120
        for _ in range(8):
            value = ((value << 1) ^ (0x87 if value >> 127 else 0)) & ((1 << 128) - 1)
    return value


@cocotb.test()
async def dma_bandwidth(dut):
    assert int(os.environ.get("DV_SEED", "1")) == 1
    assert int(os.environ.get("DV_MAX_CYCLES", "12000000")) == 12_000_000
    dut.clk.value = 0
    dut.rst.value = 1
    dut.uart_rx.value = 1
    received = deque()
    tasks = []
    cycle = lambda: int(get_sim_time(unit="ns") // 80)

    async def watchdog():
        await Timer(12_000_000 * 80, unit="ns")
        raise AssertionError("bandwidth DMA cycle watchdog")

    async def sample_uart():
        while True:
            await FallingEdge(dut.uart_tx)
            await ClockCycles(dut.clk, 3)
            await ReadOnly()
            assert int(dut.uart_tx.value) == 0, "short start bit"
            value = 0
            for bit in range(8):
                await ClockCycles(dut.clk, 6)
                await ReadOnly()
                value |= int(dut.uart_tx.value) << bit
            await ClockCycles(dut.clk, 6)
            await ReadOnly()
            assert int(dut.uart_tx.value) == 1, "bad stop bit"
            received.append(value)

    async def send(data):
        for value in data:
            await FallingEdge(dut.clk)
            dut.uart_rx.value = 0
            await ClockCycles(dut.clk, 6, edge_type=FallingEdge)
            for bit in range(8):
                dut.uart_rx.value = (value >> bit) & 1
                await ClockCycles(dut.clk, 6, edge_type=FallingEdge)
            dut.uart_rx.value = 1
            await ClockCycles(dut.clk, 6, edge_type=FallingEdge)

    async def expect(label, expected, *, first_byte_limit=100_000):
        for offset, wanted in enumerate(expected):
            waited = 0
            while not received:
                await ClockCycles(dut.clk, 20)
                waited += 20
                assert waited < (first_byte_limit if offset == 0 else 100_000), (
                    f"{label} byte {offset} timed out")
            actual = received.popleft()
            assert actual == wanted, (f"{label} byte {offset}: got {actual:02x}, "
                                      f"expected {wanted:02x}")

    def write_frame(seq, offset, payload):
        body = bytes((seq,)) + struct.pack("<I", offset) + payload
        return b"W" + body + struct.pack("<I", zlib.crc32(body))

    def read_request(seq, offset, count):
        body = bytes((seq,)) + struct.pack("<IH", offset, count)
        return b"R" + body + struct.pack("<I", zlib.crc32(body))

    def read_response(seq, payload):
        body = bytes((seq,)) + struct.pack("<H", len(payload)) + payload
        return b"D" + body + struct.pack("<I", zlib.crc32(body))

    frame_count = 260
    data = bytes((((index * 29) ^ ((index >> 8) * 17) ^
                   ((index >> 16) * 7)) + 11) & 255
                 for index in range(frame_count * 256))
    tasks = [cocotb.start_soon(Clock(dut.clk, 80, unit="ns").start(start_high=False)),
             cocotb.start_soon(sample_uart()), cocotb.start_soon(watchdog())]
    try:
        await ClockCycles(dut.clk, 5)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await expect("initial credit", b"C\x20")
        write_start = cycle()
        for first in range(0, frame_count, 32):
            count = min(32, frame_count - first)
            batch = b"".join(write_frame(seq & 255, 0x1000 + seq * 256,
                                         data[seq * 256:(seq + 1) * 256])
                             for seq in range(first, first + count))
            await send(batch)
            acknowledgements = b"".join(b"A" + bytes((seq & 255, 1))
                                        for seq in range(first, first + count))
            await expect(f"write batch {first}", acknowledgements)
        write_cycles = cycle() - write_start
        assert int(dut.committed_frames.value) == frame_count
        assert int(dut.model_writes.value) == frame_count * 16
        assert int(dut.frame_errors.value) == 0
        assert int(dut.fault.value) == 0

        body = (bytes((40,)) + struct.pack("<II", 0x1000, len(data)) +
                crc128(data).to_bytes(16, "little"))
        await send(b"V" + body + struct.pack("<I", zlib.crc32(body)))
        verified = bytes((40, 1)) + struct.pack("<I", frame_count) + crc128(data).to_bytes(16, "little")
        await expect("stored-SDRAM digest", b"v" + verified + struct.pack("<I", zlib.crc32(verified)),
                     first_byte_limit=2_000_000)
        assert int(dut.verified.value) == 1

        wrong_digest = crc128(data) ^ 1
        wrong_body = (bytes((41,)) + struct.pack("<II", 0x1000, len(data)) +
                      wrong_digest.to_bytes(16, "little"))
        await send(b"V" + wrong_body + struct.pack("<I", zlib.crc32(wrong_body)))
        mismatch = bytes((41, 0)) + struct.pack("<I", frame_count) + crc128(data).to_bytes(16, "little")
        await expect("wrong digest rejected", b"v" + mismatch + struct.pack("<I", zlib.crc32(mismatch)),
                     first_byte_limit=2_000_000)
        assert int(dut.verified.value) == 0

        read_start = cycle()
        for seq, offset, count in ((50, 0, 65520), (51, 65520, len(data)-65520)):
            await send(read_request(seq, 0x1000 + offset, count))
            await expect(f"long read {seq}", read_response(seq, data[offset:offset+count]))
        read_cycles = cycle() - read_start
        assert int(dut.model_reads.value) == 3 * frame_count * 16
        assert int(dut.frame_errors.value) == 0
        assert int(dut.fault.value) == 0
        assert not received
        before = int(dut.model_writes.value)
        body = bytes((frame_count & 255,)) + struct.pack("<I", 0x30000) + data[:256]
        await send(b"W" + body + struct.pack("<I", zlib.crc32(body) ^ 1))
        await expect("bad frame rejected", b"N" + bytes((frame_count & 255, 1)))
        assert int(dut.model_writes.value) == before
        assert int(dut.fault.value) == 0
        dut._log.info("BANDWIDTH PASS frames=%d bytes=%d write_cycles=%d read_cycles=%d "
                      "line_writes=%d line_reads=%d",
                      frame_count, len(data), write_cycles, read_cycles,
                      int(dut.line_writes.value), int(dut.line_reads.value))
    finally:
        for task in tasks:
            task.cancel()
