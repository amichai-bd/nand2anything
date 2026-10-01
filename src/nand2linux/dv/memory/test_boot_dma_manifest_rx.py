"""Wire-byte manifest parser, including errors before any epoch mutation."""

import os
import struct
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.tools.n2l_dma_codec import encode_manifest


@cocotb.test()
async def boot_dma_manifest_wire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 237)
    images = {'firmware': b'F' * 17, 'kernel': bytes(range(33)),
              'dtb': b'\x00D\x00'}
    good = encode_manifest(images)
    assert (int(dut.chunk_bytes.value), int(dut.line_bytes.value),
            int(dut.sdram_bytes.value)) == (4096, 16, 64 * 1024 * 1024)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.start.value = 0
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0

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
        assert int(dut.ready.value) == 1

    async def start():
        dut.start.value = 1
        await tick()
        dut.start.value = 0

    async def body(frame):
        assert frame[0] == ord('M') and len(frame) == 86
        await start()
        result = None
        for index, value in enumerate(frame[1:], 1):
            dut.rx_valid.value = 1
            dut.rx_byte.value = value
            await Timer(1, unit='ns')
            if index == 85:
                result = (int(dut.manifest_valid.value),
                          int(dut.manifest_rejected.value))
                if result == (1, 0):
                    assert (int(dut.firmware_addr.value), int(dut.firmware_len.value),
                            int(dut.kernel_addr.value), int(dut.kernel_len.value),
                            int(dut.dtb_addr.value), int(dut.dtb_len.value)) == (
                                0x80200000, 17, 0x80400000, 33, 0x83FF0000, 3)
                    assert (int(dut.entry_addr.value), int(dut.dtb_ptr.value)) == (
                        0x80200000, 0x83FF0000)
            await tick()
        dut.rx_valid.value = 0
        await Timer(1, unit='ns')
        assert (int(dut.ready.value), int(dut.fault.value)) == (1, 0)
        return result

    await reset()
    assert await body(good) == (1, 0)
    damaged = bytearray(good)
    damaged[34] ^= 1
    assert await body(damaged) == (0, 1)
    old_version = bytearray(good)
    old_version[1] = 2
    old_version[-4:] = struct.pack('<I', zlib.crc32(old_version[:-4]))
    assert await body(old_version) == (0, 1)
    assert await body(good) == (1, 0)

    # A truncated command cannot leave the parser receptive to a new M.
    await start()
    dut.rx_valid.value = 1
    dut.rx_byte.value = 1
    await tick()
    dut.rx_valid.value = 0
    for _ in range(17):
        await tick()
    assert (int(dut.fault.value), int(dut.ready.value),
            int(dut.manifest_valid.value)) == (1, 0, 0)
    await reset()
    await start()
    dut.rx_errors.value = 1
    await tick()
    assert (int(dut.fault.value), int(dut.manifest_valid.value)) == (1, 0)
