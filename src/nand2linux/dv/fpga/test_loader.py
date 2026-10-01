"""Donor45c N2L1 smoke vectors/oracles, expressed through public cocotb ports.

Complete deliberate negative frames test firmware responses, not a host retry
policy. R observes CPU/cache-coherent bytes; retired stores are not SDRAM proof.
"""
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import struct
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

ENTRY, DTB, SIG = 0x80400000, 0x83FF0000, 0x82400000
PROGRAM = (0x82400337, 0x600DC2B7, 0x0DE28293, 0x00532023,
           0x00B32223, 0x00A32423, 0x0000006F, 0x00000013)


async def observe_commits(dut, accept, emit):
    """Capture combinational Q104 before the edge that commits it."""
    while True:
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        await ReadOnly()
        sample = None
        if not int(dut.rst.value) and accept() and int(dut.retire_valid.value):
            sample = tuple(int(getattr(dut, name).value) for name in
                           ('retire_pc', 'retire_mem_valid', 'retire_mem_write',
                            'retire_mem_addr', 'retire_mem_wdata'))
        await RisingEdge(dut.clk)
        await ReadOnly()
        if sample is not None and not int(dut.rst.value):
            emit(sample)


async def run_protocol_smoke(dut, rom_sha, initial_bit_clks=108):
    # BOARD1 ROM initial loading uses the private simulator cwd, before reset.
    # Execution preparation must copy this exact artifact before launching it.
    assert hashlib.sha256(Path("n2l_boot_rom.hex").read_bytes()).hexdigest() == rom_sha
    seed = int(os.environ.get("DV_SEED", "85"))
    limit = int(os.environ.get("DV_MAX_CYCLES", "6000000"))
    assert seed == 85 and limit == 6_000_000
    dut._log.info("seed=%d max_cycles=%d SoC=12500000Hz model_capture=CL2", seed, limit)
    dut.clk.value = 0
    dut.pixel_clk.value = 0
    dut.rst.value = 1
    dut.phy_rx.value = 1
    bit_clks = initial_bit_clks
    rx = deque()
    stores = []
    first_pc = None
    go = False
    checks = 0
    tx_count = 0
    cycle = lambda: int(get_sim_time(unit="ns") // 80)

    async def watchdog():
        await Timer(limit * 80, unit="ns")
        raise AssertionError("cached N2L1 whole-test cycle watchdog")

    async def sample_uart():
        while True:
            await FallingEdge(dut.phy_tx)
            period = bit_clks  # Freeze this byte at the old rate through B ACK.
            await ClockCycles(dut.clk, period // 2)
            await ReadOnly()
            assert int(dut.phy_tx.value) == 0, "UART start bit did not hold"
            value = 0
            for i in range(8):
                await ClockCycles(dut.clk, period)
                await ReadOnly()
                value |= int(dut.phy_tx.value) << i
            await ClockCycles(dut.clk, period)
            await ReadOnly()
            assert int(dut.phy_tx.value) == 1, f"UART stop bit low: {value:02x}"
            rx.append(value)

    def retired(sample):
        nonlocal first_pc
        pc, valid, write, address, data = sample
        if ENTRY <= pc < ENTRY + 32:
            if first_pc is None:
                first_pc = pc
            if valid and write:
                stores.append((address, data))

    async def send(data):
        nonlocal tx_count
        for value in data:
            await FallingEdge(dut.clk)
            dut.phy_rx.value = 0
            await ClockCycles(dut.clk, bit_clks, edge_type=FallingEdge)
            for i in range(8):
                dut.phy_rx.value = (value >> i) & 1
                await ClockCycles(dut.clk, bit_clks, edge_type=FallingEdge)
            dut.phy_rx.value = 1
            await ClockCycles(dut.clk, bit_clks, edge_type=FallingEdge)
            tx_count += 1

    async def expect(name, data):
        nonlocal checks
        for index, expected in enumerate(data):
            start = cycle()
            while not rx:
                assert cycle() - start <= 400_000, f"{name}[{index}]: byte timeout"
                await RisingEdge(dut.clk)
            actual = rx.popleft()
            checks += 1
            assert actual == expected, f"cycle={cycle()} {name}[{index}] expected={expected:02x} actual={actual:02x}"

    def u32(value):
        return struct.pack("<I", value)

    clocks = [cocotb.start_soon(Clock(dut.clk, 80, unit="ns").start(start_high=False)),
              cocotb.start_soon(Clock(dut.pixel_clk, 40, unit="ns").start(start_high=False))]
    tasks = [cocotb.start_soon(watchdog()), cocotb.start_soon(sample_uart()),
             cocotb.start_soon(observe_commits(dut, lambda: go, retired))]
    try:
        await ClockCycles(dut.clk, 5)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await expect("banner", b"\r\nn2l-boot N2L1\r\n")
        assert int(dut.console_bit_clks.value) == initial_bit_clks
        await send(b"P")
        await expect("P", b"\x06N2L1")
        if initial_bit_clks == 25:
            # Explicit diagnostic legacy rate; never a guessed recovery fallback.
            await send(b"B\x6c\x00")
            await expect("B-500k-ACK", b"\x06")
            await ClockCycles(dut.clk, 216)
            assert int(dut.console_bit_clks.value) == 108
            bit_clks = 108
            await send(b"P")
            await expect("P-explicit-legacy", b"\x06N2L1")
        await send(b"B\x19\x00")
        await expect("B-old-rate", b"\x06")
        await ClockCycles(dut.clk, 216)
        assert int(dut.console_bit_clks.value) == 25
        bit_clks = 25
        await send(b"P")
        await expect("P-fast", b"\x06N2L1")
        payload = struct.pack("<8I", *PROGRAM)
        crc = u32(zlib.crc32(payload))
        start = cycle()
        await send(b"W" + u32(ENTRY) + u32(32) + payload + crc)
        await expect("W", b"\x06" + crc)
        dut._log.info("write32 cycles=%d bit_clks=25", cycle() - start)
        await send(b"R" + u32(ENTRY) + u32(32))
        await expect("R-full", b"\x06" + payload + crc)
        await send(b"W" + u32(ENTRY + 0x100) + u32(4) + b"\x11\x22\x33\x44" + u32(0xDEADBEEF))
        await expect("bad-crc-no-rollback-claim", b"\x15\x01")
        await send(b"W" + u32(ENTRY + 0x100) + u32(3))
        await expect("bad-length", b"\x15\x03")
        await send(b"X")
        await expect("unknown", b"\x15\x04")
        await send(b"Z" + u32(SIG) + u32(64))
        await expect("Z", b"\x06")
        await send(b"R" + u32(SIG) + u32(64))
        await expect("Z-full-readback", b"\x06" + bytes(64) + u32(zlib.crc32(bytes(64))))
        go = True
        await send(b"G" + u32(ENTRY) + u32(DTB))
        await expect("G", b"\x06")
        start = cycle()
        while len(stores) < 3:
            assert cycle() - start <= 200_000, f"G retirement timeout first_pc={first_pc} stores={stores}"
            await RisingEdge(dut.clk)
        assert first_pc == ENTRY, f"G first entry PC {first_pc}"
        assert stores[:3] == [(SIG, 0x600DC0DE), (SIG + 4, DTB), (SIG + 8, 0)], stores
        assert int(dut.phy_frame_errors.value) == 0
        assert int(dut.sdram_initialized.value) == 1
        assert not rx, f"stray reply bytes: {list(rx)}"
        dut._log.info("N2L1 summary checks=%d cycles=%d TX=%d SDRAM reads=%d writes=%d",
                      checks, cycle(), tx_count, int(dut.model_reads.value), int(dut.model_writes.value))
    finally:
        for task in tasks + clocks:
            task.cancel()


@cocotb.test()
async def cached_loader_smoke(dut):
    """Historical artifact binding retained; shared protocol vectors unchanged."""
    await run_protocol_smoke(dut, '7f97b71e2d58dccc295c51a1c1e0bc913bd0057f473a8bc1d10e56f0149c1a77')


@cocotb.test()
async def new_rom_loader_smoke(dut):
    """New qualified artifact, not an implicit replacement of historical input."""
    from .loader_oe_oracle import ROM_SHA
    await run_protocol_smoke(dut, ROM_SHA, initial_bit_clks=25)
