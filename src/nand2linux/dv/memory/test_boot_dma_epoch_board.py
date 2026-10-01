"""CPU-held boot mux, autonomous image order and stored-SDRAM digest."""

import os
import struct
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.memory.sdram_board_device import POISON
from src.nand2linux.dv.memory.test_boot_dma_board import Driver
from src.nand2linux.dv.memory.test_boot_dma_crc import crc128_division
from src.nand2linux.tools.n2l_dma_codec import (
    decode_status_reply, encode_manifest, encode_status_query, encode_write,
)


@cocotb.test(timeout_time=8, timeout_unit='ms')
async def boot_dma_epoch_stored_image(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 90000, 236)
    driver = Driver(dut, max_cycles=90_000)
    firmware = bytes((index * 23 + 11) & 0xFF for index in range(4097))
    kernel, dtb = b'KERNEL', b'DTB'
    payloads = (firmware, kernel, dtb)
    bases = (0x80200000, 0x80400000, 0x83FF0000)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0
    dut.use_epoch.value = 1
    dut.use_wire_manifest.value = 1
    dut.use_replies.value = 0
    dut.use_verify.value = 0
    dut.use_release.value = 0
    dut.uart_rx_idle.value = 1
    dut.boot_tx_ready.value = 0
    dut.boot_tx_drained.value = 0
    dut.status_tx_ready.value = 0
    dut.manifest_start.value = 0
    dut.manifest_valid.value = 0
    dut.expected_role.value = 3
    dut.expected_seq_num.value = 0
    dut.expected_generation.value = 0
    dut.expected_offset.value = 0
    for role, base, data in zip(('firmware', 'kernel', 'dtb'), bases, payloads):
        getattr(dut, f'manifest_{role}_addr').value = base
        getattr(dut, f'{role}_len').value = len(data)
        getattr(dut, f'{role}_expected').value = crc128_division(data)
    dut.manifest_entry_addr.value = bases[0]
    dut.manifest_dtb_ptr.value = bases[2]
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
    await driver.send(encode_manifest(dict(zip(('firmware', 'kernel', 'dtb'), payloads))))
    assert (int(dut.epoch_generation.value), int(dut.epoch_fault.value)) == (1, 0)

    async def commit(sequence):
        await driver.wait(dut.commit_valid, limit=18000)
        assert int(dut.commit_seq_num.value) == sequence
        dut.commit_ready.value = 1
        await driver.step()
        dut.commit_ready.value = 0

    # Two admitted chunks occupy both physical slots before either commits.
    await driver.send(encode_write('firmware', 0, 1, 0, firmware[:4096], len(firmware)))
    bad_tail = bytearray(encode_write('firmware', 1, 1, 4096,
                                      firmware[4096:], len(firmware)))
    bad_tail[16] ^= 1
    await driver.send(bad_tail)
    assert (int(dut.reject_valid.value), int(dut.reject_seq_num.value),
            int(dut.credits.value), int(dut.epoch_fault.value)) == (1, 1, 1, 0)
    dut.reject_ready.value = 1
    await driver.step()
    dut.reject_ready.value = 0
    await driver.send(encode_write('firmware', 1, 1, 4096, firmware[4096:], len(firmware)))
    assert (int(dut.credits.value), int(dut.all_committed.value),
            int(dut.epoch_fault.value)) == (0, 0, 0)
    # A Q command can arrive while both writes are accepted but SDRAM commit
    # is still pending. It must report only the committed cursor after drain.
    await driver.send(encode_status_query(1))
    assert (int(dut.status_tx_valid.value), int(dut.status_fault.value)) == (0, 0)
    await commit(0)
    assert int(dut.status_tx_valid.value) == 0
    await commit(1)
    await driver.wait(dut.status_tx_valid, limit=500)
    reply = bytearray()
    for _ in range(19):
        assert int(dut.status_tx_valid.value) == 1
        reply.append(int(dut.status_tx_byte.value))
        dut.status_tx_ready.value = 1
        await driver.step()
        dut.status_tx_ready.value = 0
    expected_head = struct.pack('<BIIBIB', ord('q'), 1, 2, 1, 0, 2)
    assert bytes(reply) == expected_head + struct.pack('<I', zlib.crc32(expected_head))
    cursor = decode_status_reply(reply, 1, {'firmware': len(firmware),
                                              'kernel': len(kernel), 'dtb': len(dtb)})
    assert (cursor.next_sequence, cursor.next_role, cursor.next_offset) == (2, 1, 0)
    await driver.send(encode_write('kernel', 2, 1, 0, kernel, len(kernel)))
    await commit(2)
    await driver.send(encode_write('dtb', 3, 1, 0, dtb, len(dtb)))
    await commit(3)
    await driver.wait(dut.all_committed, limit=500)
    assert (int(dut.credits.value), int(dut.scan_fault.value),
            int(dut.epoch_fault.value)) == (2, 0, 0)

    await driver.wait(dut.scan_ready, limit=500)
    dut.scan_start.value = 1
    await driver.step()
    dut.scan_start.value = 0
    await driver.wait(dut.scan_valid, limit=25000)
    assert (int(dut.verified.value), int(dut.verified_generation.value),
            int(dut.line_reads.value)) == (1, 1, 259)
    assert [int(dut.firmware_actual.value), int(dut.kernel_actual.value),
            int(dut.dtb_actual.value)] == [crc128_division(data) for data in payloads]

    # The same bytes still reside in SDRAM, but a new generation has zero
    # committed chunks and must not inherit the old scan's authorization.
    dut.scan_ack.value = 1
    await driver.step()
    dut.scan_ack.value = 0
    await driver.wait(dut.epoch_ready, limit=500)
    prior_reads = driver.model.read_commands
    damaged_manifest = bytearray(encode_manifest(dict(zip(
        ('firmware', 'kernel', 'dtb'), payloads))))
    damaged_manifest[34] ^= 1
    await driver.send(damaged_manifest)
    assert (int(dut.epoch_generation.value), int(dut.verified.value),
            int(dut.dispatch_fault.value), int(dut.epoch_ready.value)) == (0, 0, 0, 1)
    await driver.send(encode_manifest(dict(zip(('firmware', 'kernel', 'dtb'), payloads))))
    assert (int(dut.epoch_generation.value), int(dut.all_committed.value),
            int(dut.verified.value), int(dut.scan_ready.value)) == (2, 0, 0, 0)
    dut.scan_start.value = 1
    await driver.step()
    dut.scan_start.value = 0
    for _ in range(12):
        await driver.step()
    assert (driver.model.read_commands, int(dut.scan_valid.value),
            int(dut.verified.value), int(dut.cpu_run.value)) == (
                prior_reads, 0, 0, 0)

    dut.rst.value = 1
    await driver.step(reset=True)
    dut.rst.value = 0
    await Timer(1, unit='ns')
    assert (int(dut.verified.value), int(dut.all_committed.value),
            int(dut.epoch_generation.value)) == (0, 0, 0)
