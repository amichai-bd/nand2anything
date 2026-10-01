"""M/W/V/R/G/C through actual SDRAM pins and the one-way boot owner mux."""

import os
import struct
import zlib

import cocotb

from src.nand2linux.dv.memory.sdram_board_device import POISON
from src.nand2linux.dv.memory.test_boot_dma_board import Driver
from src.nand2linux.tools.n2l_dma_codec import (
    decode_boot_reply, decode_manifest_reply, decode_readback_reply,
    decode_verify_reply, encode_readback_query,
    decode_write_reply, encode_boot_commit, encode_boot_request,
    encode_manifest, encode_verify_query, encode_write,
)


@cocotb.test(timeout_time=8, timeout_unit='ms')
async def boot_dma_verified_handoff_board(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 60_000, 243)
    driver = Driver(dut, max_cycles=60_000, allow_cpu_run=True)
    images = {'firmware': b'F' * 17,
              'kernel': bytes(range(256)) * 16, 'dtb': b'D' * 11}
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
    dut.use_release.value = 1
    dut.uart_rx_idle.value = 1
    dut.boot_tx_ready.value = 1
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

    cursor = 0

    async def receive(count, limit=20000):
        nonlocal cursor
        for _ in range(limit):
            if len(driver.tx_bytes) >= cursor + count:
                frame = bytes(driver.tx_bytes[cursor:cursor + count])
                cursor += count
                return frame
            await driver.step()
        raise AssertionError(
            f'reply missing: wanted={count} got={len(driver.tx_bytes)-cursor} '
            f'faults={(int(dut.dispatch_fault.value), int(dut.release_fault.value), int(dut.epoch_fault.value))} '
            f'lines={int(dut.line_writes.value)} credits={int(dut.logical_credits.value)} '
            f'commit={int(dut.commit_valid.value)} idle={int(dut.idle.value)}')

    await driver.send(encode_manifest(images))
    generation, credits = decode_manifest_reply(await receive(11))
    assert (generation, credits) == (1, 2)
    await driver.wait(dut.logical_credits, value=2, limit=50)
    for sequence, (role, payload) in enumerate(images.items()):
        await driver.send(encode_write(role, sequence, generation, 0,
                                       payload, len(payload)))
        assert decode_write_reply(await receive(13), generation) == (sequence, True)
        await driver.wait(dut.logical_credits, value=2, limit=50)
    await driver.wait(dut.all_committed, limit=100)
    await driver.send(encode_verify_query(generation))
    result = decode_verify_reply(await receive(70), generation, images)
    assert result.verified
    await driver.wait(dut.scan_busy, value=0, limit=50)
    assert int(dut.verified.value) == 1
    assert int(dut.cpu_run.value) == 0

    # Read an unaligned interval spanning two stored SDRAM lines. The digest
    # already passed; R is optional diagnostic evidence, not release input.
    await driver.send(encode_readback_query(generation, 'kernel', 3, 16, 4096))
    readback = await receive(32, limit=1500)
    assert decode_readback_reply(readback, generation, 'kernel', 3, 16) == (
        images['kernel'][3:19])
    assert driver.model.read_commands == 261
    assert int(dut.verified.value) == 1
    await driver.step()  # Model the drained stop bit before the next opcode.
    await driver.send(encode_readback_query(generation, 'kernel', 0, 4096, 4096))
    full_readback = await receive(4112, limit=10000)
    assert decode_readback_reply(full_readback, generation, 'kernel', 0, 4096) == (
        images['kernel'])
    assert driver.model.read_commands == 517
    await driver.step()

    await driver.send(encode_boot_request(generation))
    decode_boot_reply(await receive(10), generation)
    assert int(dut.cpu_run.value) == 0
    assert (int(dut.release_fault.value), int(dut.verified.value)) == (0, 1)
    for _ in range(3):
        await driver.step()
    await driver.send(encode_boot_commit(generation))
    await driver.wait(dut.record_valid, limit=120)
    await driver.wait(dut.cpu_run, limit=10)
    assert (int(dut.record_generation.value), int(dut.record_entry.value),
            int(dut.record_dtb.value)) == (
                generation, bases['firmware'], bases['dtb'])
    assert (int(dut.release_fault.value), int(dut.epoch_fault.value),
            int(dut.mux_fault.value), int(dut.line_writes.value),
            int(dut.line_reads.value)) == (0, 0, 0, 259, 259)

    # A malformed or out-of-range R must fault before any SDRAM read. Each
    # attempt starts a fresh cold-reset epoch, so failure cannot be hidden by
    # the already released CPU or retained verified record.
    valid_read = encode_readback_query(1, 'firmware', 0, 1, 17)
    bad_crc = valid_read[:-1] + bytes([valid_read[-1] ^ 1])
    bad_range_head = struct.pack('<BIBIH', ord('R'), 1, 0, 17, 1)
    bad_range = bad_range_head + struct.pack('<I', zlib.crc32(bad_range_head))
    for invalid in (bad_crc, bad_range):
        bad_driver = Driver(dut, max_cycles=30_000)
        dut.rst.value = 1
        dut.rx_valid.value = 0
        dut.device_drive.value = 1
        dut.device_data.value = POISON
        for _ in range(4):
            await bad_driver.step(reset=True)
        dut.rst.value = 0
        await bad_driver.wait(dut.initialized, limit=5100)
        await bad_driver.wait(dut.epoch_ready, limit=500)
        await bad_driver.send(encode_manifest(images))
        for _ in range(100):
            if len(bad_driver.tx_bytes) >= 11:
                break
            await bad_driver.step()
        assert decode_manifest_reply(bytes(bad_driver.tx_bytes[:11])) == (1, 2)
        await bad_driver.send(invalid)
        assert int(dut.dispatch_fault.value) == 1
        assert int(dut.cpu_run.value) == 0
        assert bad_driver.model.read_commands == 0
