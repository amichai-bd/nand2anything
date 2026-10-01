"""Independent wire and release-boundary checks for the boot-only G/g/C gate."""

import os

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.tools.n2l_dma_codec import (
    decode_boot_reply, encode_boot_commit, encode_boot_request,
)


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def boot_dma_release_wire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 242)
    cycles = 0
    sent = bytearray()

    async def step():
        nonlocal cycles
        await Timer(35, unit='ns')
        if int(dut.tx_valid.value) and int(dut.tx_ready.value):
            sent.append(int(dut.tx_byte.value))
        dut.clk.value = 1
        await Timer(40, unit='ns')
        dut.clk.value = 0
        await Timer(5, unit='ns')
        cycles += 1
        assert cycles < 5000

    async def reset():
        dut.rst.value = 1
        dut.start_g.value = 0
        dut.start_c.value = 0
        dut.rx_valid.value = 0
        dut.rx_byte.value = 0
        dut.rx_idle.value = 1
        dut.rx_errors.value = 0
        dut.link_fault.value = 0
        dut.manifest_valid.value = 1
        dut.generation.value = 7
        dut.verified.value = 1
        dut.verified_generation.value = 7
        dut.credits.value = 2
        dut.writes_drained.value = 1
        dut.earlier_replies_drained.value = 1
        dut.sdram_idle.value = 1
        dut.dma_drained.value = 1
        dut.entry_addr.value = 0x80200000
        dut.dtb_addr.value = 0x83FF0000
        dut.tx_ready.value = 1
        dut.tx_drained.value = 1
        for _ in range(3):
            await step()
        dut.rst.value = 0
        await step()
        assert int(dut.ready_g.value) == 1
        assert int(dut.record_valid.value) == 0

    async def command(frame, name):
        start = getattr(dut, name)
        start.value = 1
        dut.rx_valid.value = 1
        dut.rx_byte.value = frame[0]
        await step()
        start.value = 0
        dut.rx_valid.value = 0
        await step()
        for index, value in enumerate(frame[1:], start=1):
            dut.rx_valid.value = 1
            dut.rx_byte.value = value
            if index == 8:
                await Timer(1, unit='ns')
                assert int(dut.rx_done.value) == 1
            await step()
            dut.rx_valid.value = 0
            await step()

    await reset()
    await command(encode_boot_request(7), 'start_g')
    dut.tx_drained.value = 0
    for _ in range(30):
        if len(sent) == 10:
            break
        await step()
    assert len(sent) == 10, sent
    decode_boot_reply(bytes(sent), 7)
    assert int(dut.ready_c.value) == 0
    for _ in range(5):
        await step()
    assert int(dut.verified_release.value) == 0
    dut.tx_drained.value = 1
    await step()
    assert int(dut.ready_c.value) == 1
    # Refresh may make the controller temporarily non-idle while C arrives.
    dut.sdram_idle.value = 0
    dut.dma_drained.value = 0
    await command(encode_boot_commit(7), 'start_c')
    assert int(dut.record_valid.value) == 0
    for _ in range(90):
        assert int(dut.verified_release.value) == 0
        assert int(dut.fault.value) == 0
        await step()
    dut.sdram_idle.value = 1
    dut.dma_drained.value = 1
    await Timer(1, unit='ns')
    assert int(dut.verified_release.value) == 1
    await step()
    assert int(dut.record_valid.value) == 1
    assert (int(dut.record_generation.value), int(dut.record_entry.value),
            int(dut.record_dtb.value)) == (7, 0x80200000, 0x83FF0000)

    # The CPU owns UART after release. Its bytes and errors cannot revoke the
    # cold-reset-stable boot record, even if old DMA command flags pulse.
    dut.rx_valid.value = 1
    dut.rx_byte.value = ord('G')
    dut.rx_errors.value = 1
    dut.link_fault.value = 1
    dut.start_g.value = 1
    dut.start_c.value = 1
    for _ in range(3):
        await step()
        assert int(dut.record_valid.value) == 1
        assert int(dut.fault.value) == 0
        assert (int(dut.record_generation.value), int(dut.record_entry.value),
                int(dut.record_dtb.value)) == (7, 0x80200000, 0x83FF0000)
    dut.rst.value = 1
    await step()
    assert int(dut.record_valid.value) == 0

    # A separate epoch with a corrupt C never produces a release or record.
    await reset()
    sent.clear()
    await command(encode_boot_request(7), 'start_g')
    for _ in range(30):
        if len(sent) == 10:
            break
        await step()
    assert len(sent) == 10
    await step()
    assert int(dut.ready_c.value) == 1
    broken = bytearray(encode_boot_commit(7))
    broken[-1] ^= 1
    await command(broken, 'start_c')
    assert int(dut.fault.value) == 1
    for _ in range(90):
        assert int(dut.verified_release.value) == 0
        assert int(dut.record_valid.value) == 0
        await step()

    # G is not admitted from an unverified epoch, regardless of host bytes.
    await reset()
    dut.verified.value = 0
    await Timer(1, unit='ns')
    assert int(dut.ready_g.value) == 0
    dut.start_g.value = 1
    dut.rx_valid.value = 1
    dut.rx_byte.value = ord('G')
    await step()
    assert int(dut.fault.value) == 1
    assert int(dut.verified_release.value) == 0
