"""Composed M/W/a/Q/retry and stored-SDRAM scan through the boot mux."""

import os

import cocotb

from src.nand2linux.dv.memory.sdram_board_device import POISON
from src.nand2linux.dv.memory.test_boot_dma_board import Driver
from src.nand2linux.tools.n2l_dma_codec import (
    decode_manifest_reply, decode_status_reply, decode_verify_reply,
    decode_write_reply, encode_manifest, encode_status_query,
    encode_verify_query, encode_write,
)


@cocotb.test(timeout_time=8, timeout_unit='ms')
async def boot_dma_reply_recovery_board(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 90000, 240)
    driver = Driver(dut, max_cycles=90_000)
    images = {'firmware': bytes((index * 17 + 3) & 255 for index in range(4097)),
              'kernel': b'KERNEL!', 'dtb': b'DTB'}
    bases = {'firmware': 0x80200000, 'kernel': 0x80400000,
             'dtb': 0x83FF0000}
    dut.clk.value = 0
    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0
    dut.use_epoch.value = 1
    dut.use_wire_manifest.value = 1
    dut.use_replies.value = 1
    dut.use_verify.value = 1
    dut.use_release.value = 0
    dut.uart_rx_idle.value = 1
    dut.boot_tx_ready.value = 0
    dut.boot_tx_drained.value = 1
    dut.status_tx_ready.value = 0
    dut.manifest_start.value = 0
    dut.manifest_valid.value = 0
    dut.expected_role.value = 3
    dut.expected_seq_num.value = 0
    dut.expected_generation.value = 0
    dut.expected_offset.value = 0
    for role, data in images.items():
        getattr(dut, f'manifest_{role}_addr').value = bases[role]
        getattr(dut, f'{role}_len').value = len(data)
        getattr(dut, f'{role}_expected').value = 0
    dut.manifest_entry_addr.value = bases['firmware']
    dut.manifest_dtb_ptr.value = bases['dtb']
    dut.scan_start.value = 0
    dut.scan_ack.value = 0
    dut.commit_ready.value = 0
    dut.reject_ready.value = 0
    dut.diag_req_valid.value = 0
    dut.diag_req_address.value = 0
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    await driver.wait(dut.epoch_ready, limit=500)

    read_index = 0

    async def take(count, limit=30000):
        nonlocal read_index
        for _ in range(limit):
            if len(driver.tx_bytes) >= read_index + count:
                result = bytes(driver.tx_bytes[read_index:read_index + count])
                read_index += count
                return result
            await driver.step()
        raise AssertionError(
            'boot DMA reply did not finish: '
            f'bytes={len(driver.tx_bytes)} cursor={read_index} '
            f'logical_credits={int(dut.logical_credits.value)} '
            f'reply_fault={int(dut.reply_fault.value)} '
            f'epoch_fault={int(dut.epoch_fault.value)} '
            f'writer_fault={int(dut.writer_fault.value)} '
            f'rx_fault={int(dut.rx_fault.value)} '
            f'status_fault={int(dut.status_fault.value)} '
            f'dispatch_fault={int(dut.dispatch_fault.value)} '
            f'commit_valid={int(dut.commit_valid.value)} '
            f'reject_valid={int(dut.reject_valid.value)} '
            f'next_sequence={int(dut.committed_next_sequence.value)} '
            f'line_writes={int(dut.line_writes.value)} '
            f'writer_req_valid={int(dut.writer_req_valid.value)} '
            f'frame_valid={int(dut.frame_valid.value)} '
            f'credits={int(dut.credits.value)}')

    await driver.send(encode_manifest(images))
    dut.boot_tx_drained.value = 0
    dut.boot_tx_ready.value = 1
    generation, count = decode_manifest_reply(await take(11))
    assert (int(dut.logical_credits.value), int(dut.status_tx_valid.value)) == (0, 0)
    dut.boot_tx_drained.value = 1
    await driver.wait(dut.logical_credits, value=2, limit=20)
    assert (generation, count, int(dut.logical_credits.value)) == (1, 2, 2)

    # Hold TX so both logical credits are consumed before either returns.
    dut.boot_tx_ready.value = 0
    dut.boot_tx_drained.value = 0
    firmware = images['firmware']
    await driver.send(encode_write('firmware', 0, generation, 0,
                                   firmware[:4096], len(firmware)))
    damaged = bytearray(encode_write('firmware', 1, generation, 4096,
                                     firmware[4096:], len(firmware)))
    damaged[16] ^= 1
    await driver.send(damaged)
    assert (int(dut.logical_credits.value), int(dut.reply_fault.value),
            int(dut.epoch_fault.value)) == (0, 0, 0)
    await driver.send(encode_status_query(generation))
    assert (int(dut.status_tx_valid.value), int(dut.reply_fault.value)) == (0, 0)
    dut.boot_tx_ready.value = 1
    assert decode_write_reply(await take(13), generation) == (0, True)
    assert (int(dut.logical_credits.value), int(dut.status_tx_valid.value),
            len(driver.tx_bytes)) == (0, 0, 24)
    dut.boot_tx_drained.value = 1
    await driver.wait(dut.logical_credits, value=1, limit=20)
    dut.boot_tx_drained.value = 0
    assert decode_write_reply(await take(13), generation) == (1, False)
    assert (int(dut.logical_credits.value), int(dut.status_tx_valid.value),
            len(driver.tx_bytes)) == (1, 0, 37)
    dut.boot_tx_drained.value = 1
    await driver.wait(dut.logical_credits, value=2, limit=20)
    cursor = decode_status_reply(await take(19), generation,
                                 {role: len(data) for role, data in images.items()})
    assert (cursor.next_sequence, cursor.next_role, cursor.next_offset,
            cursor.credits) == (1, 0, 4096, 2)

    # The failed final byte was never stored. Retry only that chunk, then
    # complete the other two manifest ranges and scan all stored bytes.
    await driver.send(encode_write('firmware', 1, generation, 4096,
                                   firmware[4096:], len(firmware)))
    assert decode_write_reply(await take(13), generation) == (1, True)
    await driver.send(encode_write('kernel', 2, generation, 0,
                                   images['kernel'], len(images['kernel'])))
    assert decode_write_reply(await take(13), generation) == (2, True)
    await driver.send(encode_write('dtb', 3, generation, 0,
                                   images['dtb'], len(images['dtb'])))
    assert decode_write_reply(await take(13), generation) == (3, True)
    await driver.wait(dut.all_committed, limit=500)
    await driver.send(encode_verify_query(generation))
    await driver.wait(dut.scan_busy, limit=500)
    dut.boot_tx_drained.value = 0
    result = decode_verify_reply(await take(70), generation, images)
    assert result.verified
    assert (int(dut.scan_valid.value), int(dut.scan_busy.value),
            int(dut.verify_fault.value)) == (1, 1, 0)
    dut.boot_tx_drained.value = 1
    await driver.wait(dut.scan_busy, value=0, limit=20)
    assert (int(dut.verified.value), int(dut.verified_generation.value),
            int(dut.line_reads.value), int(dut.cpu_run.value)) == (1, 1, 259, 0)
    assert (int(dut.reply_fault.value), int(dut.status_fault.value),
            int(dut.rx_fault.value), int(dut.writer_fault.value)) == (0, 0, 0, 0)

    # A reply that cannot leave TX revokes this verified epoch. The board
    # fixture uses an accelerated timeout; the synthesizable default is 1 s.
    dut.scan_ack.value = 1
    await driver.step()
    dut.scan_ack.value = 0
    await driver.wait(dut.scan_ready, limit=20)
    dut.boot_tx_ready.value = 0
    await driver.send(encode_manifest(images))
    assert (int(dut.verified.value), int(dut.cpu_run.value)) == (0, 0)
    await driver.wait(dut.reply_fault, limit=30_100)
    assert (int(dut.epoch_fault.value), int(dut.dispatch_fault.value),
            int(dut.scan_ready.value), int(dut.verified.value),
            int(dut.cpu_run.value), int(dut.boot_tx_valid.value),
            int(dut.logical_credits.value)) == (1, 1, 0, 0, 0, 0, 0)
