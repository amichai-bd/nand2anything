"""Stored-SDRAM hardware digest and verified-epoch behavior on board pins."""

import os

import cocotb

from src.nand2linux.dv.memory.test_boot_dma_board import Driver
from src.nand2linux.dv.memory.test_boot_dma_crc import crc128_division
from src.nand2linux.dv.memory.sdram_board_device import POISON
from src.nand2linux.tools.n2l_dma_codec import encode_write


@cocotb.test(timeout_time=8, timeout_unit='ms')
async def boot_dma_stored_digest_gate(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 90000, 234)
    driver = Driver(dut, max_cycles=90_000)
    firmware = bytes((index * 17 + 13) & 0xFF for index in range(4115))
    kernel = b'HELLO'
    dtb = b'DTB'
    correct = [crc128_division(data) for data in (firmware, kernel, dtb)]

    dut.clk.value = 0
    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0
    dut.firmware_len.value = len(firmware)
    dut.kernel_len.value = len(kernel)
    dut.dtb_len.value = len(dtb)
    dut.expected_role.value = 0
    dut.expected_seq_num.value = 0
    dut.expected_generation.value = 9
    dut.expected_offset.value = 0
    dut.use_epoch.value = 0
    dut.use_wire_manifest.value = 0
    dut.use_replies.value = 0
    dut.use_verify.value = 0
    dut.use_release.value = 0
    dut.uart_rx_idle.value = 1
    dut.boot_tx_ready.value = 0
    dut.boot_tx_drained.value = 0
    dut.manifest_valid.value = 1
    dut.firmware_expected.value = correct[0]
    dut.kernel_expected.value = correct[1] ^ 1
    dut.dtb_expected.value = correct[2]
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

    async def store(role, sequence, offset, data, extent):
        dut.expected_role.value = {'firmware': 0, 'kernel': 1, 'dtb': 2}[role]
        dut.expected_seq_num.value = sequence
        dut.expected_offset.value = offset
        await driver.send(encode_write(role, sequence,
                                       int(dut.expected_generation.value),
                                       offset, data, extent))
        await driver.wait(dut.commit_valid)
        assert int(dut.commit_seq_num.value) == sequence
        dut.commit_ready.value = 1
        await driver.step()
        dut.commit_ready.value = 0
        assert int(dut.credits.value) == 2

    await store('firmware', 0, 0, firmware[:4096], len(firmware))
    await store('firmware', 1, 4096, firmware[4096:], len(firmware))
    await store('kernel', 2, 0, kernel, len(kernel))
    await store('dtb', 3, 0, dtb, len(dtb))
    assert driver.model.write_commands == 260
    await driver.wait(dut.scan_ready, limit=500)

    async def scan():
        dut.scan_start.value = 1
        await driver.step()
        dut.scan_start.value = 0
        await driver.wait(dut.scan_valid, limit=25000)
        assert [int(dut.firmware_actual.value), int(dut.kernel_actual.value),
                int(dut.dtb_actual.value)] == correct

    await scan()
    assert (int(dut.verified.value), int(dut.verified_generation.value),
            int(dut.line_reads.value), int(dut.scan_fault.value)) == (0, 0, 260, 0)
    dut.scan_ack.value = 1
    await driver.step()
    dut.scan_ack.value = 0
    dut.kernel_expected.value = correct[1]
    dut.expected_generation.value = 10
    await driver.wait(dut.scan_ready)
    await scan()
    assert (int(dut.verified.value), int(dut.verified_generation.value),
            int(dut.line_reads.value), int(dut.scan_fault.value)) == (1, 10, 520, 0)

    dut.dtb_expected.value = correct[2] ^ 1
    await driver.step()
    assert (int(dut.verified.value), int(dut.scan_valid.value),
            int(dut.scan_fault.value)) == (0, 0, 0)
    dut.dtb_expected.value = correct[2]
    dut.expected_generation.value = 11
    await driver.wait(dut.scan_ready)
    await scan()
    assert (int(dut.verified.value), int(dut.verified_generation.value),
            int(dut.line_reads.value)) == (1, 11, 780)

    dut.scan_ack.value = 1
    await driver.step()
    dut.scan_ack.value = 0
    await store('kernel', 0, 0, b'WORLD', len(kernel))
    assert (int(dut.verified.value), int(dut.verified_generation.value),
            int(dut.scan_valid.value), int(dut.scan_fault.value)) == (0, 0, 0, 0)
    assert driver.model.write_commands == 261
    assert len(driver.model.refresh) >= 3
    dut._log.info('backing SDRAM CRC128 over %d bytes, three scans, %d reads in %d cycles',
                  len(firmware) + len(kernel) + len(dtb),
                  driver.model.read_commands, driver.total)
