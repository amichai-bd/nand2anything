"""Public request/mask scoreboard for CRC-gated boot DMA line stores."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from src.nand2linux.tools.n2l_dma_codec import encode_write


@cocotb.test()
async def boot_dma_stores_commit_after_idle(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 40000, 232)
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0
    dut.firmware_len.value = 4115
    dut.kernel_len.value = 5
    dut.dtb_len.value = 1
    dut.expected_role.value = 0
    dut.expected_seq_num.value = 0
    dut.expected_generation.value = 9
    dut.expected_offset.value = 0
    dut.ctrl_allow.value = 0
    dut.initialized.value = 1
    dut.commit_ready.value = 0
    dut.reject_ready.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst.value = 0

    accepted = []
    stop_monitor = [False]

    async def monitor():
        while not stop_monitor[0]:
            await FallingEdge(dut.clk)
            await Timer(1, unit='ns')
            if int(dut.accepted_valid.value):
                accepted.append((int(dut.accepted_address.value),
                                 int(dut.accepted_data.value),
                                 int(dut.accepted_mask.value)))

    monitor_task = cocotb.start_soon(monitor())

    async def send(data):
        for value in data:
            dut.rx_byte.value = value
            dut.rx_valid.value = 1
            await RisingEdge(dut.clk)
            await Timer(1, unit='ns')
            dut.rx_valid.value = 0
            await RisingEdge(dut.clk)
            await Timer(1, unit='ns')

    async def wait_for(signal, expected=1, limit=12000):
        for _ in range(limit):
            await RisingEdge(dut.clk)
            await Timer(1, unit='ns')
            if int(signal.value) == expected:
                return
        raise AssertionError(f'{signal._name} did not reach {expected}')

    async def acknowledge_commit():
        dut.commit_ready.value = 1
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        dut.commit_ready.value = 0

    data = bytes((i * 11 + 3) & 0xFF for i in range(4096))
    await send(encode_write('firmware', 0, 9, 0, data, 4115))
    await wait_for(dut.line_writes, 0, 100)
    assert (int(dut.credits.value), int(dut.commit_valid.value),
            len(accepted)) == (1, 0, 0)
    dut.ctrl_allow.value = 1
    await wait_for(dut.commit_valid)
    assert (int(dut.commit_seq_num.value), int(dut.commit_address.value),
            int(dut.commit_length.value), int(dut.credits.value),
            int(dut.line_writes.value), int(dut.partial_unknown.value)) == (
                0, 0x80200000, 4096, 1, 256, 0)
    assert len(accepted) == 256
    for index, (address, line, mask) in enumerate(accepted):
        assert (address, mask) == (0x200000 + index * 16, 0xFFFF)
        assert line.to_bytes(16, 'little') == data[index * 16:(index + 1) * 16]
    await acknowledge_commit()
    assert int(dut.credits.value) == 2

    dut.expected_seq_num.value = 1
    dut.expected_offset.value = 4096
    tail = bytes(range(19))
    await send(encode_write('firmware', 1, 9, 4096, tail, 4115))
    await wait_for(dut.commit_valid)
    assert (int(dut.commit_seq_num.value), int(dut.commit_address.value),
            int(dut.commit_length.value), int(dut.line_writes.value)) == (
                1, 0x80201000, 19, 258)
    assert len(accepted) == 258
    assert accepted[-2][0] == 0x201000
    assert accepted[-2][2] == 0xFFFF
    assert accepted[-2][1].to_bytes(16, 'little') == tail[:16]
    assert accepted[-1][0] == 0x201010
    assert accepted[-1][2] == 0x0007
    assert accepted[-1][1].to_bytes(16, 'little')[:3] == tail[16:]
    await acknowledge_commit()
    assert int(dut.credits.value) == 2

    dut.expected_role.value = 1
    dut.expected_seq_num.value = 2
    dut.expected_offset.value = 0
    corrupt = bytearray(encode_write('kernel', 2, 9, 0, b'hello', 5))
    corrupt[16] ^= 1
    await send(corrupt)
    assert (int(dut.reject_valid.value), int(dut.commit_valid.value),
            int(dut.line_writes.value), len(accepted)) == (1, 0, 258, 258)

    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst.value = 0
    dut.firmware_len.value = 17
    dut.expected_role.value = 0
    dut.expected_seq_num.value = 0
    dut.expected_offset.value = 0
    accepted.clear()
    await send(encode_write('firmware', 0, 9, 0, bytes(range(17)), 17))
    await wait_for(dut.line_writes)
    dut.initialized.value = 0
    await wait_for(dut.writer_fault)
    assert (int(dut.partial_unknown.value), int(dut.commit_valid.value),
            int(dut.credits.value)) == (1, 0, 1)
    assert len(accepted) == 1
    stop_monitor[0] = True
    monitor_task.cancel()
    dut._log.info('full and masked-tail stores, commit drain, CRC and partial fault PASS')
