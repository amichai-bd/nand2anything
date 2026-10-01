"""Independent polynomial-division and zlib checks for boot DMA CRC bytes."""

import os
import random
import zlib

import cocotb
from cocotb.triggers import Timer


def crc128_division(data):
    """Divide message*x^128 by the full generator, without RTL byte steps."""
    generator = (1 << 128) | 0x87
    value = int.from_bytes(data, 'big') << 128
    while value.bit_length() > 128:
        value ^= generator << (value.bit_length() - 129)
    return value


@cocotb.test()
async def boot_dma_crc_contract(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 228)
    assert (int(dut.chunk_bytes.value), int(dut.line_bytes.value),
            int(dut.sdram_bytes.value)) == (4096, 16, 64 * 1024 * 1024)
    rng = random.Random(228)
    vectors = (b'', b'123456789', bytes(range(16)),
               bytes(rng.randrange(256) for _ in range(4096)))
    for data in vectors:
        crc32 = 0xFFFFFFFF
        crc128 = 0
        for value in data:
            dut.crc32_state.value = crc32
            dut.crc128_state.value = crc128
            dut.data_byte.value = value
            await Timer(1, unit='ns')
            crc32 = int(dut.crc32_next.value)
            crc128 = int(dut.crc128_next.value)
        assert (crc32 ^ 0xFFFFFFFF) == zlib.crc32(data), len(data)
        assert crc128 == crc128_division(data), len(data)
    assert zlib.crc32(b'123456789') == 0xCBF43926
    dut._log.info('boot DMA CRC32/CRC128 independent vectors PASS')
