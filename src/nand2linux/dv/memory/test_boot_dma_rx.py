"""Receive-slot behavior for complete CRC-gated boot DMA W frames."""

import os
import struct
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

from src.nand2linux.tools.n2l_dma_codec import encode_write


@cocotb.test()
async def boot_dma_rx_contract(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 50000, 231)
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0
    dut.firmware_len.value = 8192
    dut.kernel_len.value = 1
    dut.dtb_len.value = 1
    dut.expected_role.value = 0
    dut.expected_seq_num.value = 0
    dut.expected_seq_exhausted.value = 0
    dut.expected_generation.value = 9
    dut.expected_offset.value = 0
    dut.done_valid.value = 0
    dut.done_slot.value = 0
    dut.read_slot.value = 0
    dut.read_offset.value = 0
    dut.reject_ready.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    assert (int(dut.credits.value), int(dut.frame_valid.value),
            int(dut.fault.value)) == (2, 0, 0)

    async def send(data):
        for value in data:
            dut.rx_byte.value = value
            dut.rx_valid.value = 1
            await RisingEdge(dut.clk)
            await Timer(1, unit='ns')
            dut.rx_valid.value = 0
            await RisingEdge(dut.clk)
            await Timer(1, unit='ns')

    async def release(slot):
        dut.done_slot.value = slot
        dut.done_valid.value = 1
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        dut.done_valid.value = 0

    async def clear_reject():
        assert int(dut.reject_valid.value) == 1
        dut.reject_ready.value = 1
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        dut.reject_ready.value = 0
        assert int(dut.reject_valid.value) == 0

    data0 = bytes(range(256)) * 16
    data1 = bytes((i * 7) & 0xFF for i in range(4096))
    await send(encode_write('firmware', 0, 9, 0, data0, 8192))
    assert (int(dut.credits.value), int(dut.frame_valid.value),
            int(dut.frame_slot.value), int(dut.frame_seq_num.value),
            int(dut.frame_address.value), int(dut.frame_length.value)) == (
                1, 1, 0, 0, 0x80200000, 4096)
    for offset in (0, 1, 255, 256, 4095):
        dut.read_slot.value = 0
        dut.read_offset.value = offset
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        assert int(dut.read_byte.value) == data0[offset], offset

    dut.expected_seq_num.value = 1
    dut.expected_offset.value = 4096
    await send(encode_write('firmware', 1, 9, 4096, data1, 8192))
    assert (int(dut.credits.value), int(dut.frame_slot.value),
            int(dut.frame_seq_num.value)) == (0, 0, 0)
    await release(0)
    assert (int(dut.credits.value), int(dut.frame_slot.value),
            int(dut.frame_seq_num.value), int(dut.frame_address.value)) == (
                1, 1, 1, 0x80201000)
    for offset in (0, 123, 4095):
        dut.read_slot.value = 1
        dut.read_offset.value = offset
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        assert int(dut.read_byte.value) == data1[offset], offset
    await release(1)
    assert (int(dut.credits.value), int(dut.frame_valid.value)) == (2, 0)

    dut.expected_seq_num.value = 2
    dut.expected_offset.value = 0
    bad_crc = bytearray(encode_write('firmware', 2, 9, 0, data0, 8192))
    bad_crc[16] ^= 1
    await send(bad_crc)
    assert (int(dut.credits.value), int(dut.frame_valid.value),
            int(dut.reject_valid.value), int(dut.reject_seq_num.value),
            int(dut.fault.value)) == (2, 0, 1, 2, 0)
    await clear_reject()

    bad_role = bytearray(encode_write('firmware', 2, 9, 0, b'X' * 4096, 8192))
    bad_role[1] = 0x40
    bad_role[-4:] = struct.pack('<I', zlib.crc32(bad_role[:-4]))
    await send(bad_role)
    assert (int(dut.credits.value), int(dut.frame_valid.value),
            int(dut.reject_valid.value), int(dut.fault.value)) == (2, 0, 1, 0)
    await clear_reject()

    malformed = bytearray(encode_write('firmware', 2, 9, 0, b'X' * 4096, 8192))
    malformed[12:14] = b'\x00\x00'
    await send(malformed[:16])
    assert int(dut.fault.value) == 1
    assert (int(dut.credits.value), int(dut.frame_valid.value)) == (0, 0)

    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.firmware_len.value = 1
    dut.kernel_len.value = 1
    dut.expected_role.value = 0
    dut.expected_seq_num.value = 0
    dut.expected_offset.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst.value = 0
    await send(encode_write('firmware', 0, 9, 0, b'A', 1))
    assert (int(dut.credits.value), int(dut.frame_length.value),
            int(dut.frame_address.value)) == (1, 1, 0x80200000)
    dut.read_slot.value = 0
    dut.read_offset.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    assert int(dut.read_byte.value) == ord('A')
    dut.expected_role.value = 1
    dut.expected_seq_num.value = 1
    await send(encode_write('kernel', 1, 9, 0, b'B', 1))
    assert int(dut.credits.value) == 0
    await send(b'W')
    assert (int(dut.fault.value), int(dut.frame_valid.value),
            int(dut.credits.value)) == (1, 0, 0)

    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst.value = 0
    dut.rx_errors.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    assert int(dut.fault.value) == 1
    dut._log.info('two boot DMA credits, stored bytes, CRC/header rejection PASS')
