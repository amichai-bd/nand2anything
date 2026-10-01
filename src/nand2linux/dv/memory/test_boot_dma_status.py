"""Drained committed-cursor response and fail-closed Q parser."""

import os
import struct
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.tools.n2l_dma_codec import encode_status_query


@cocotb.test()
async def boot_dma_status_wire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 6000, 238)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.start.value = 0
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0
    dut.link_fault.value = 0
    dut.manifest_valid.value = 1
    dut.generation.value = 7
    dut.committed_next_sequence.value = 2
    dut.committed_next_role.value = 1
    dut.committed_next_offset.value = 0
    dut.credits.value = 0
    dut.writes_drained.value = 0
    dut.earlier_replies_drained.value = 0
    dut.sdram_idle.value = 0
    dut.uart_rx_idle.value = 1
    dut.tx_ready.value = 0

    async def tick():
        await Timer(2, unit='ns')
        dut.clk.value = 1
        await Timer(2, unit='ns')
        dut.clk.value = 0
        await Timer(2, unit='ns')

    async def reset():
        dut.rst.value = 1
        await tick()
        dut.rst.value = 0
        await Timer(1, unit='ns')
        assert (int(dut.ready.value), int(dut.fault.value)) == (1, 0)

    async def query(frame):
        assert frame[:1] == b'Q' and len(frame) == 9
        dut.start.value = 1
        await tick()
        dut.start.value = 0
        for index, value in enumerate(frame[1:], 1):
            dut.rx_valid.value = 1
            dut.rx_byte.value = value
            await Timer(1, unit='ns')
            if index == 8:
                assert int(dut.rx_done.value) == 1
            await tick()
        dut.rx_valid.value = 0
        await Timer(1, unit='ns')

    await reset()
    await query(encode_status_query(7))
    assert (int(dut.busy.value), int(dut.tx_valid.value),
            int(dut.fault.value)) == (1, 0, 0)
    for _ in range(5):
        await tick()
        assert int(dut.tx_valid.value) == 0
    for blocked in ('writes_drained', 'earlier_replies_drained',
                    'sdram_idle', 'credits', 'uart_rx_idle'):
        dut.writes_drained.value = 1
        dut.earlier_replies_drained.value = 1
        dut.sdram_idle.value = 1
        dut.credits.value = 2
        dut.uart_rx_idle.value = 1
        getattr(dut, blocked).value = 0
        for _ in range(2):
            await tick()
            assert (int(dut.tx_valid.value), int(dut.fault.value)) == (0, 0)
    dut.uart_rx_idle.value = 1
    await tick()
    assert int(dut.tx_valid.value) == 1

    # Once the drain snapshot is taken, live cursor changes cannot alter it.
    dut.committed_next_sequence.value = 3
    dut.committed_next_role.value = 2
    dut.committed_next_offset.value = 4096
    wire = bytearray()
    for index in range(19):
        if index % 3 == 0:
            dut.tx_ready.value = 0
            before = int(dut.tx_byte.value)
            await tick()
            assert (int(dut.tx_valid.value), int(dut.tx_byte.value)) == (1, before)
        dut.tx_ready.value = 1
        await Timer(1, unit='ns')
        wire.append(int(dut.tx_byte.value))
        assert int(dut.tx_done.value) == (index == 18)
        await tick()
    dut.tx_ready.value = 0
    expected_head = struct.pack('<BIIBIB', ord('q'), 7, 2, 1, 0, 2)
    assert bytes(wire) == expected_head + struct.pack('<I', zlib.crc32(expected_head))
    assert (int(dut.ready.value), int(dut.fault.value)) == (1, 0)

    # A CRC error, a missing RX byte, or a stalled drain cannot emit a q reply.
    bad = bytearray(encode_status_query(7))
    bad[2] ^= 1
    await query(bad)
    assert (int(dut.fault.value), int(dut.tx_valid.value)) == (1, 0)
    await reset()
    dut.start.value = 1
    await tick()
    dut.start.value = 0
    for _ in range(17):
        await tick()
    assert (int(dut.fault.value), int(dut.tx_valid.value)) == (1, 0)
    await reset()
    dut.writes_drained.value = 0
    dut.credits.value = 0
    await query(encode_status_query(7))
    for _ in range(25):
        await tick()
    assert (int(dut.fault.value), int(dut.tx_valid.value)) == (1, 0)

    await reset()
    dut.writes_drained.value = 1
    dut.credits.value = 2
    await query(encode_status_query(7))
    await tick()
    assert int(dut.tx_valid.value) == 1
    for _ in range(17):
        await tick()
    assert (int(dut.fault.value), int(dut.tx_valid.value)) == (1, 0)
