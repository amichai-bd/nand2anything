"""Pin-level host scoreboard for the CPU-free UART/SDRAM DMA experiment."""
from collections import deque
import os
import struct
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, Timer
from cocotb.utils import get_sim_time


def crc128(data):
    """Independent bitwise reference for CRC128-N2P over stored bytes."""
    value = 0
    mask = (1 << 128) - 1
    for byte in data:
        value ^= byte << 120
        for _ in range(8):
            value = ((value << 1) ^ (0x87 if value >> 127 else 0)) & mask
    return value


async def exercise(dut, bit_clks):
    assert int(os.environ.get("DV_SEED", "1")) == 1
    assert int(os.environ.get("DV_MAX_CYCLES", "2000000")) == 2_000_000
    dut.clk.value = 0
    dut.rst.value = 1
    dut.uart_rx.value = 1
    received = deque()
    cycle = lambda: int(get_sim_time(unit="ns") // 80)

    async def watchdog():
        await Timer(2_000_000 * 80, unit="ns")
        raise AssertionError("DMA whole-test cycle watchdog")

    async def sample_uart():
        while True:
            await FallingEdge(dut.uart_tx)
            await ClockCycles(dut.clk, bit_clks // 2)
            await ReadOnly()
            assert int(dut.uart_tx.value) == 0, "short start bit"
            value = 0
            for index in range(8):
                await ClockCycles(dut.clk, bit_clks)
                await ReadOnly()
                value |= int(dut.uart_tx.value) << index
            await ClockCycles(dut.clk, bit_clks)
            await ReadOnly()
            assert int(dut.uart_tx.value) == 1, f"bad stop bit after {value:02x}"
            received.append(value)

    async def send(data):
        for value in data:
            await FallingEdge(dut.clk)
            dut.uart_rx.value = 0
            await ClockCycles(dut.clk, bit_clks, edge_type=FallingEdge)
            for index in range(8):
                dut.uart_rx.value = (value >> index) & 1
                await ClockCycles(dut.clk, bit_clks, edge_type=FallingEdge)
            dut.uart_rx.value = 1
            await ClockCycles(dut.clk, bit_clks, edge_type=FallingEdge)

    async def expect(label, expected):
        for index, wanted in enumerate(expected):
            start = cycle()
            while not received:
                assert cycle() - start < 20_000, f"{label}[{index}] response timeout"
                await ClockCycles(dut.clk, 20)
            got = received.popleft()
            assert got == wanted, f"{label}[{index}] wanted={wanted:02x} got={got:02x}"

    def frame(seq, address, data, *, bad_crc=False):
        body = bytes((seq,)) + struct.pack("<I", address) + data
        crc = zlib.crc32(body) ^ (1 if bad_crc else 0)
        return b"W" + body + struct.pack("<I", crc)

    def read_request(seq, address, length):
        body = bytes((seq,)) + struct.pack("<IH", address, length)
        return b"R" + body + struct.pack("<I", zlib.crc32(body))

    def read_reply(seq, data):
        body = bytes((seq,)) + struct.pack("<H", len(data)) + data
        return b"D" + body + struct.pack("<I", zlib.crc32(body))

    def verify_request(seq, address, data, *, expected=None):
        digest = crc128(data) if expected is None else expected
        body = bytes((seq,)) + struct.pack("<II", address, len(data)) + digest.to_bytes(16, "little")
        return b"V" + body + struct.pack("<I", zlib.crc32(body))

    def verify_reply(seq, passed, epoch, data):
        body = bytes((seq, passed)) + struct.pack("<I", epoch) + crc128(data).to_bytes(16, "little")
        return b"v" + body + struct.pack("<I", zlib.crc32(body))

    clocks = [cocotb.start_soon(Clock(dut.clk, 80, unit="ns").start(start_high=False)),
              cocotb.start_soon(sample_uart()), cocotb.start_soon(watchdog())]
    try:
        await ClockCycles(dut.clk, 5)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await expect("initial credits", b"C\x02")
        assert int(dut.initialized.value) == 1
        patterns = [bytes((index * (29 + 2 * seq) + 7 + 13 * seq) & 255
                          for index in range(256)) for seq in range(8)]
        start = cycle()
        for pair in range(0, 8, 2):
            await send(frame(pair, 0x1000 + 256 * pair, patterns[pair]) +
                       frame(pair + 1, 0x1000 + 256 * (pair + 1), patterns[pair + 1]))
            await expect(f"pipelined commits {pair}",
                         b"A" + bytes((pair, 1)) + b"A" + bytes((pair + 1, 1)))
        write_cycles = cycle() - start
        assert int(dut.committed_frames.value) == 8
        assert int(dut.line_writes.value) == 128
        assert int(dut.model_writes.value) == 128
        start = cycle()
        for seq, pattern in enumerate(patterns):
            await send(read_request(20 + seq, 0x1000 + 256 * seq, 256))
            await expect(f"exact SDRAM read {seq}", read_reply(20 + seq, pattern))
        read_cycles = cycle() - start
        assert int(dut.line_reads.value) == 128
        assert int(dut.model_reads.value) == 128
        image = b"".join(patterns)
        verify_start = cycle()
        await send(verify_request(40, 0x1000, image))
        await expect("stored image CRC128", verify_reply(40, 1, 8, image))
        verify_cycles = cycle() - verify_start
        assert int(dut.verified.value) == 1
        replacement = bytes(value ^ 0xff for value in patterns[0])
        await send(frame(8, 0x1000, replacement))
        await expect("mutation committed", b"A\x08\x01")
        assert int(dut.verified.value) == 0
        changed_image = replacement + image[256:]
        await send(verify_request(41, 0x1000, changed_image, expected=crc128(image)))
        await expect("stale digest fails", verify_reply(41, 0, 9, changed_image))
        assert int(dut.verified.value) == 0
        await send(verify_request(42, 0x1000, changed_image))
        await expect("repaired image passes", verify_reply(42, 1, 9, changed_image))
        assert int(dut.verified.value) == 1
        assert int(dut.line_reads.value) == 512
        assert int(dut.model_reads.value) == 512
        before = int(dut.model_writes.value)
        await send(frame(9, 0x2000, patterns[0], bad_crc=True))
        await expect("bad CRC", b"N\x09\x01")
        await send(frame(10, 0x2001, patterns[0]))
        await expect("misaligned address", b"N\x0a\x01")
        await send(frame(11, 0x04000000, patterns[0]))
        await expect("out-of-range address", b"N\x0b\x01")
        assert int(dut.model_writes.value) == before
        assert int(dut.committed_frames.value) == 9
        assert int(dut.frame_errors.value) == 0
        assert int(dut.fault.value) == 0
        assert not received, f"unexpected UART replies: {list(received)}"
        await send(b"W\x0d")
        await ClockCycles(dut.clk, 5)
        assert int(dut.fault.value) == 1, "skipped sequence did not stop admission"
        assert int(dut.model_writes.value) == before
        dut._log.info("DMA bit_clks=%d write2048_cycles=%d read2048_cycles=%d "
                      "verify2048_cycles=%d "
                      "SDRAM lines W=%d R=%d waits=%d refresh=%d",
                      bit_clks, write_cycles, read_cycles, verify_cycles,
                      int(dut.line_writes.value), int(dut.line_reads.value),
                      int(dut.wait_cycles.value), int(dut.model_refreshes.value))
    finally:
        for task in clocks:
            task.cancel()


@cocotb.test()
async def dma_500k(dut):
    await exercise(dut, 25)


@cocotb.test()
async def dma_961k(dut):
    await exercise(dut, 13)


@cocotb.test()
async def dma_2083k(dut):
    await exercise(dut, 6)


@cocotb.test()
async def dma_board_phase(dut):
    await exercise(dut, 6)
