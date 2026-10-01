"""Independent V/v wire framing, scan gating, drain and fail-closed behavior."""

import os
import struct
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.tools.n2l_dma_codec import (
    crc128_n2p, decode_verify_reply, encode_verify_query,
)


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def boot_dma_verify_wire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 241)
    cycles = 0
    tx_bytes = bytearray()

    async def step():
        nonlocal cycles
        await Timer(35, unit='ns')
        if int(dut.tx_valid.value) and int(dut.tx_ready.value):
            tx_bytes.append(int(dut.tx_byte.value))
        dut.clk.value = 1
        await Timer(40, unit='ns')
        dut.clk.value = 0
        await Timer(5, unit='ns')
        cycles += 1
        assert cycles < 5000

    async def reset():
        dut.rst.value = 1
        dut.start.value = 0
        dut.rx_valid.value = 0
        dut.rx_byte.value = 0
        dut.rx_errors.value = 0
        dut.link_fault.value = 0
        dut.manifest_valid.value = 1
        dut.generation.value = 7
        dut.image_complete.value = 1
        dut.credits.value = 0
        dut.writes_drained.value = 0
        dut.earlier_replies_drained.value = 0
        dut.sdram_idle.value = 0
        dut.uart_rx_idle.value = 0
        dut.scan_ready.value = 0
        dut.scan_valid.value = 0
        dut.scan_verified.value = 0
        dut.scan_fault.value = 0
        dut.firmware_actual.value = 0
        dut.kernel_actual.value = 0
        dut.dtb_actual.value = 0
        dut.write_wait_cycles.value = 17
        dut.scan_wait_cycles.value = 23
        dut.tx_ready.value = 0
        dut.tx_drained.value = 0
        for _ in range(3):
            await step()
        dut.rst.value = 0
        await step()
        assert int(dut.ready.value) == 1

    async def query(frame):
        dut.start.value = 1
        await step()
        dut.start.value = 0
        for index, value in enumerate(frame[1:], start=1):
            dut.rx_valid.value = 1
            dut.rx_byte.value = value
            if index == 8:
                await Timer(1, unit='ns')
                assert int(dut.rx_done.value) == 1
            await step()
            dut.rx_valid.value = 0
            await step()

    async def drain_inputs():
        dut.credits.value = 2
        dut.writes_drained.value = 1
        dut.earlier_replies_drained.value = 1
        dut.sdram_idle.value = 1
        dut.uart_rx_idle.value = 1
        dut.scan_ready.value = 1
        await Timer(1, unit='ns')
        assert int(dut.scan_start.value) == 1
        await step()
        dut.scan_ready.value = 0
        assert int(dut.scan_start.value) == 0

    async def reply(images, match):
        for _ in range(5):
            await step()
        dut.scan_verified.value = int(match)
        for role in images:
            getattr(dut, f'{role}_actual').value = crc128_n2p(images[role])
        dut.scan_valid.value = 1
        dut.tx_ready.value = 1
        before = len(tx_bytes)
        for _ in range(100):
            if len(tx_bytes) == before + 70:
                break
            await step()
        else:
            raise AssertionError('70-byte verification reply missing')
        frame = bytes(tx_bytes[before:])
        assert frame[0] == ord('v') and len(frame) == 70
        assert struct.unpack_from('<I', frame, 66)[0] == zlib.crc32(frame[:66])
        assert (int(dut.scan_ack.value), int(dut.ready.value)) == (0, 0)
        dut.tx_drained.value = 1
        await Timer(1, unit='ns')
        assert int(dut.scan_ack.value) == 1
        await step()
        dut.scan_valid.value = 0
        dut.tx_drained.value = 0
        assert int(dut.ready.value) == 1
        return frame

    dut.clk.value = 0
    await reset()
    assert (int(dut.chunk_bytes.value), int(dut.line_bytes.value),
            int(dut.sdram_bytes.value)) == (4096, 16, 64 * 1024 * 1024)
    images = {'firmware': b'FW', 'kernel': bytes(range(17)), 'dtb': b'\x00'}
    await query(encode_verify_query(7))
    assert int(dut.fault.value) == 0 and int(dut.scan_start.value) == 0
    # Hold each gate independently while scan_ready is high. No clock edge
    # sees all gates true until the final admitted scan_start pulse.
    gates = ('image_complete', 'credits', 'writes_drained',
             'earlier_replies_drained', 'sdram_idle', 'uart_rx_idle')
    for signal in gates:
        getattr(dut, signal).value = 2 if signal == 'credits' else 1
    dut.scan_ready.value = 1
    for signal in gates:
        getattr(dut, signal).value = 0
        await Timer(1, unit='ns')
        assert int(dut.scan_start.value) == 0, signal
        getattr(dut, signal).value = 2 if signal == 'credits' else 1
        await Timer(1, unit='ns')
        assert int(dut.scan_start.value) == 1, signal
    await drain_inputs()
    frame = await reply(images, True)
    result = decode_verify_reply(frame, 7, images)
    assert result.verified and result.generation == 7
    assert (result.write_wait_cycles, result.scan_wait_cycles) == (17, 23)
    assert result.scan_cycles > 0

    # A completed scan with one wrong stored digest reports actual data but
    # cannot advertise success. The host codec independently checks status.
    await query(encode_verify_query(7))
    dut.scan_ready.value = 1
    await Timer(1, unit='ns')
    assert int(dut.scan_start.value) == 1
    await step()
    dut.scan_ready.value = 0
    actual = dict(images, dtb=b'\xff')
    frame = await reply(actual, False)
    result = decode_verify_reply(frame, 7, images)
    assert not result.verified and result.actual[2] == crc128_n2p(b'\xff')

    # Bad request CRC faults before scan; a stalled reply faults before ACK.
    await reset()
    bad = bytearray(encode_verify_query(7))
    bad[-1] ^= 1
    await query(bad)
    assert int(dut.fault.value) == 1 and int(dut.scan_start.value) == 0
    await reset()
    await query(encode_verify_query(8))
    assert int(dut.fault.value) == 1 and int(dut.scan_start.value) == 0
    await reset()
    await query(encode_verify_query(7))
    await drain_inputs()
    for _ in range(605):
        await step()
    assert (int(dut.fault.value), int(dut.tx_valid.value),
            int(dut.scan_ack.value)) == (1, 0, 0)
    await reset()
    await query(encode_verify_query(7))
    await drain_inputs()
    dut.scan_valid.value = 1
    dut.tx_ready.value = 1
    before = len(tx_bytes)
    for _ in range(75):
        if len(tx_bytes) == before + 70:
            break
        await step()
    assert len(tx_bytes) == before + 70
    assert int(dut.scan_ack.value) == 0
    for _ in range(65):
        await step()
    assert (int(dut.fault.value), int(dut.scan_ack.value),
            int(dut.ready.value)) == (1, 0, 0)
    await reset()
    await query(encode_verify_query(7))
    await drain_inputs()
    dut.scan_valid.value = 1
    dut.tx_ready.value = 0
    for _ in range(65):
        await step()
    assert int(dut.fault.value) == 1
    assert (int(dut.tx_valid.value), int(dut.scan_ack.value)) == (0, 0)
