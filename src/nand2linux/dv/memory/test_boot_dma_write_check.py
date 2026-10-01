"""Independent pinned-map oracle for one boot DMA W header."""

import os
import random

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.tools import n2l_boot


@cocotb.test()
async def boot_dma_write_header_contract(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 230)
    layout = n2l_boot.pinned_layout()
    names = ('firmware', 'kernel', 'dtb')
    bases = tuple(layout[name]['base'] for name in names)
    limits = tuple(layout[name]['size'] for name in names)
    assert bases == (0x80200000, 0x80400000, 0x83ff0000)
    manifest = (264680, 21498064, 2336)
    fields = dict(role=0, seq_num=0, generation=9, offset=0, length=4096,
                  reserved=0, firmware_len=manifest[0], kernel_len=manifest[1],
                  dtb_len=manifest[2], expected_role=0,
                  expected_seq_num=0, expected_seq_exhausted=0,
                  expected_generation=9, expected_offset=0)

    def oracle(row):
        role = row['role']
        if role not in range(3):
            return 0, 0
        cap = limits[role]
        extent = row[f'{names[role]}_len']
        offset = row['offset']
        length = row['length']
        ok = (0 < extent <= cap and role == row['expected_role'] and
              not row['expected_seq_exhausted'] and
              row['seq_num'] == row['expected_seq_num'] and
              row['generation'] != 0 and
              row['generation'] == row['expected_generation'] and
              row['reserved'] == 0 and offset == row['expected_offset'] and
              offset % 4096 == 0 and 0 < length <= 4096 and
              offset <= extent and length <= extent - offset and
              (length == 4096 or length == extent - offset) and
              bases[role] + offset + length <= 0x84000000)
        return int(ok), bases[role] + offset if ok else 0

    async def check(change):
        row = dict(fields, **change)
        for name, value in row.items():
            getattr(dut, name).value = value
        await Timer(1, unit='ns')
        expected_valid, expected_address = oracle(row)
        assert (int(dut.valid.value), int(dut.sdram_addr.value)) == (
            expected_valid, expected_address), row

    for role in range(3):
        extent = manifest[role]
        final_offset = (extent - 1) // 4096 * 4096
        for offset in (0, final_offset):
            length = min(4096, extent - offset)
            await check(dict(role=role, expected_role=role, offset=offset,
                             expected_offset=offset, length=length))
    invalid = (
        dict(role=3), dict(expected_role=1), dict(seq_num=1),
        dict(expected_seq_num=1), dict(expected_seq_exhausted=1),
        dict(generation=0),
        dict(expected_generation=8), dict(reserved=1), dict(offset=1),
        dict(expected_offset=4096), dict(length=0), dict(length=4097),
        dict(length=4095), dict(offset=4096, expected_offset=4096,
             length=4096, firmware_len=4097),
        dict(firmware_len=0), dict(firmware_len=limits[0] + 1),
        dict(offset=0xFFFFF000, expected_offset=0xFFFFF000),
    )
    for mutation in invalid:
        await check(mutation)

    rng = random.Random(230)
    for _ in range(100):
        role = rng.randrange(3)
        extent = rng.randint(1, limits[role])
        offset = rng.randrange((extent - 1) // 4096 + 1) * 4096
        change = dict(role=role, expected_role=role, offset=offset,
                      expected_offset=offset,
                      length=min(4096, extent - offset),
                      **{f'{names[role]}_len': extent})
        await check(change)
        change['reserved'] = 1
        await check(change)
    dut._log.info('boot DMA W header pinned-map and chunk boundaries PASS')
