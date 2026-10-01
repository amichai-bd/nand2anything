"""Pinned-map oracle for the first boot DMA Linux image manifest."""

import os
import random

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.tools import n2l_boot


@cocotb.test()
async def boot_dma_manifest_contract(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 229)
    layout = n2l_boot.pinned_layout()
    roles = ('firmware', 'kernel', 'dtb')
    base = {role: layout[role]['base'] for role in roles}
    size = {role: layout[role]['size'] for role in roles}
    assert [(base[role], size[role]) for role in roles] == [
        (0x80200000, 0x200000), (0x80400000, 0x2000000),
        (0x83ff0000, 0x10000)]
    fields = {f'{role}_addr': base[role] for role in roles}
    fields.update({f'{role}_len': 1 for role in roles})
    fields.update(entry_addr=base['firmware'], dtb_ptr=base['dtb'])

    async def check(change, expected):
        candidate = dict(fields, **change)
        for name, value in candidate.items():
            getattr(dut, name).value = value & 0xFFFFFFFF
        await Timer(1, unit='ns')
        assert int(dut.valid.value) == expected, candidate

    await check({}, 1)
    for role in roles:
        await check({f'{role}_len': size[role]}, 1)
        for length in (0, size[role] + 1, 0xFFFFFFFF):
            await check({f'{role}_len': length}, 0)
        for address in (base[role] - 1, base[role] + 1,
                        base[roles[(roles.index(role) + 1) % 3]],
                        0xFFFFFFFF):
            await check({f'{role}_addr': address}, 0)
    await check({'entry_addr': base['firmware'] + 4}, 0)
    await check({'dtb_ptr': base['dtb'] + 4}, 0)

    rng = random.Random(229)
    for _ in range(100):
        candidate = {f'{role}_len': rng.randint(1, size[role]) for role in roles}
        await check(candidate, 1)
        role = rng.choice(roles)
        candidate[f'{role}_len'] = size[role] + rng.randint(1, 4096)
        await check(candidate, 0)
    dut._log.info('boot DMA fixed-window manifest PASS')
