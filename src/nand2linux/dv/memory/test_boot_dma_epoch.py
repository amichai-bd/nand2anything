"""Manifest and two-credit ordering, checked against independent role extents."""

import os

import cocotb
from cocotb.triggers import Timer


BASES = (0x80200000, 0x80400000, 0x83FF0000)


@cocotb.test()
async def boot_dma_epoch_order(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 235)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.manifest_start.value = 0
    dut.manifest_attempt.value = 0
    dut.writes_drained.value = 1
    dut.sdram_idle.value = 1
    dut.scan_busy.value = 0
    dut.link_fault.value = 0
    dut.accepted_valid.value = 0
    dut.commit_valid.value = 0
    for role, length in zip(('firmware', 'kernel', 'dtb'), (4097, 1, 1)):
        getattr(dut, f'manifest_{role}_addr').value = BASES[('firmware', 'kernel', 'dtb').index(role)]
        getattr(dut, f'manifest_{role}_len').value = length
        getattr(dut, f'manifest_{role}_crc').value = (1 << (8 * (('firmware', 'kernel', 'dtb').index(role) + 1))) - 1
    dut.manifest_entry_addr.value = BASES[0]
    dut.manifest_dtb_ptr.value = BASES[2]
    for prefix in ('accepted', 'commit'):
        for name in ('role', 'seq_num', 'generation', 'address', 'length'):
            getattr(dut, f'{prefix}_{name}').value = 0

    async def tick():
        await Timer(2, unit='ns')
        dut.clk.value = 1
        await Timer(2, unit='ns')
        dut.clk.value = 0
        await Timer(2, unit='ns')

    async def pulse(name):
        getattr(dut, name).value = 1
        await tick()
        getattr(dut, name).value = 0
        await Timer(1, unit='ns')

    for _ in range(2):
        await tick()
    dut.rst.value = 0
    dut.manifest_entry_addr.value = BASES[0] + 4
    await pulse('manifest_start')
    assert (int(dut.manifest_valid.value), int(dut.fault.value)) == (0, 0)
    dut.manifest_entry_addr.value = BASES[0]
    await pulse('manifest_start')
    assert (int(dut.manifest_valid.value), int(dut.generation.value),
            int(dut.expected_role.value), int(dut.expected_seq_num.value)) == (1, 1, 0, 0)

    async def event(prefix, role, sequence, offset, length):
        getattr(dut, f'{prefix}_role').value = role
        getattr(dut, f'{prefix}_seq_num').value = sequence
        getattr(dut, f'{prefix}_generation').value = int(dut.generation.value)
        getattr(dut, f'{prefix}_address').value = BASES[role] + offset
        getattr(dut, f'{prefix}_length').value = length
        await pulse(f'{prefix}_valid')

    await event('accepted', 0, 0, 0, 4096)
    await event('accepted', 0, 1, 4096, 1)
    assert (int(dut.outstanding.value), int(dut.expected_role.value),
            int(dut.expected_seq_num.value), int(dut.expected_offset.value)) == (2, 1, 2, 0)
    dut.writes_drained.value = 0
    await event('commit', 0, 0, 0, 4096)
    await event('accepted', 1, 2, 0, 1)
    await event('commit', 0, 1, 4096, 1)
    await event('accepted', 2, 3, 0, 1)
    await event('commit', 1, 2, 0, 1)
    await event('commit', 2, 3, 0, 1)
    assert (int(dut.outstanding.value), int(dut.all_committed.value)) == (0, 0)
    dut.writes_drained.value = 1
    await Timer(1, unit='ns')
    assert (int(dut.all_committed.value), int(dut.fault.value)) == (1, 0)

    # A malformed replacement also revokes the prior image authorization.
    dut.manifest_entry_addr.value = BASES[0] + 4
    await pulse('manifest_start')
    assert (int(dut.manifest_valid.value), int(dut.all_committed.value),
            int(dut.fault.value)) == (0, 0, 0)
    dut.manifest_entry_addr.value = BASES[0]
    # A valid replacement allocates a new generation and restarts sequence 0.
    await pulse('manifest_start')
    assert (int(dut.generation.value), int(dut.all_committed.value),
            int(dut.expected_seq_num.value)) == (2, 0, 0)
    await event('accepted', 0, 0, 0, 4096)
    await event('commit', 0, 0, 0, 1)  # wrong committed length must fail closed
    assert (int(dut.fault.value), int(dut.manifest_valid.value),
            int(dut.all_committed.value)) == (1, 0, 0)

    # A cold reset clears fault and all prior image authorization.
    dut.rst.value = 1
    await tick()
    dut.rst.value = 0
    await Timer(1, unit='ns')
    assert (int(dut.fault.value), int(dut.manifest_valid.value),
            int(dut.all_committed.value)) == (0, 0, 0)
