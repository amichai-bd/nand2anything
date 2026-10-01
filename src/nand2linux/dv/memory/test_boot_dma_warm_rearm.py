"""Boot UART and image epoch after a simulated safe warm-reset boundary."""

import os
import zlib

import cocotb

from src.nand2linux.dv.memory.sdram_board_device import POISON
from src.nand2linux.dv.memory.test_boot_dma_pin import PinDriver
from src.nand2linux.tools.n2l_dma_codec import (
    crc128_n2p, decode_boot_reply, decode_manifest_reply, decode_verify_reply,
    decode_write_reply, encode_boot_commit, encode_boot_request,
    encode_manifest, encode_verify_query, encode_write,
)


async def initialize(dut):
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = PinDriver(dut)
    driver.max_cycles = 220_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.initialized, limit=5100)
    return driver


async def identify_and_switch(driver):
    dut = driver.d
    assert int(dut.high_rate.value) == 0
    await driver.identify()


async def load_and_release(driver, images):
    dut = driver.d
    await driver.send(encode_manifest(images), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    for sequence, (role, payload) in enumerate(images.items()):
        await driver.send(encode_write(role, sequence, generation, 0,
                                       payload, len(payload)), fast=True)
        assert decode_write_reply(await driver.receive(13, fast=True),
                                  generation) == (sequence, True)
    await driver.send(encode_verify_query(generation), fast=True)
    assert decode_verify_reply(await driver.receive(70, fast=True),
                               generation, images).verified
    await driver.send(encode_boot_request(generation), fast=True)
    decode_boot_reply(await driver.receive(10, fast=True), generation)
    assert int(dut.cpu_run.value) == 0
    await driver.send(encode_boot_commit(generation), fast=True)
    await driver.wait(dut.cpu_run, limit=1000)
    assert int(dut.record_valid.value) == 1
    # The CPU-owned epoch holds the boot PHY in reset. Give that registered
    # boundary time to clear its old high-rate handoff before warm reset.
    for _ in range(4):
        await driver.step()
    assert int(dut.high_rate.value) == 0


async def safe_warm_pulse(driver):
    dut = driver.d
    assert int(dut.cpu_run.value) == 1
    dut.warm_rst.value = 1
    for _ in range(16):
        await driver.step()
        assert int(dut.cpu_run.value) == 0
    dut.warm_rst.value = 0
    await driver.wait(dut.high_rate, expected=0, limit=100)
    for _ in range(8):
        await driver.step()
    assert int(dut.record_valid.value) == 0
    assert int(dut.cpu_run.value) == 0
    assert (int(dut.handoff_fault.value), int(dut.engine_fault.value),
            int(dut.mux_fault.value)) == (0, 0, 0)


@cocotb.test(timeout_time=20, timeout_unit='ms')
async def warm_rearm_requires_second_verified_image(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 220_000, 251)
    driver = await initialize(dut)
    await identify_and_switch(driver)
    first = {'firmware': b'F' * 17, 'kernel': b'K' * 19, 'dtb': b'D' * 11}
    await load_and_release(driver, first)
    assert int(dut.line_writes.value) == 5
    await safe_warm_pulse(driver)
    # No old record or release may survive. The serial boot protocol must
    # identify again at exact 2 Mbaud, with no host rate change, before
    # receiving any image frame.
    await identify_and_switch(driver)
    assert int(dut.cpu_run.value) == 0
    replacement = {'firmware': b'X' * 17, 'kernel': b'Y' * 19, 'dtb': b'Z' * 11}
    await load_and_release(driver, replacement)
    assert int(dut.line_writes.value) == 5
    assert int(dut.line_reads.value) == 5
    assert (int(dut.handoff_fault.value), int(dut.engine_fault.value),
            int(dut.mux_fault.value)) == (0, 0, 0)
    # Even bytes left in SDRAM by the second image cannot stand in for a
    # verified third epoch. A CRC-valid manifest with a false image digest
    # must report the bytes actually read and refuse CPU release.
    await safe_warm_pulse(driver)
    await identify_and_switch(driver)
    bad_manifest = bytearray(encode_manifest(replacement))
    bad_manifest[10] ^= 1
    bad_manifest[-4:] = zlib.crc32(bad_manifest[:-4]).to_bytes(4, 'little')
    await driver.send(bad_manifest, fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    for sequence, (role, payload) in enumerate(replacement.items()):
        await driver.send(encode_write(role, sequence, generation, 0,
                                       payload, len(payload)), fast=True)
        assert decode_write_reply(await driver.receive(13, fast=True),
                                  generation) == (sequence, True)
    await driver.send(encode_verify_query(generation), fast=True)
    response = await driver.receive(70, fast=True)
    assert response[:1] == b'v' and response[5] == 0
    assert int.from_bytes(response[-4:], 'little') == zlib.crc32(response[:-4])
    assert int.from_bytes(response[6:22], 'little') == crc128_n2p(replacement['firmware'])
    assert (int(dut.record_valid.value), int(dut.cpu_run.value)) == (0, 0)
    await driver.send(encode_boot_request(generation), fast=True)
    await driver.wait(dut.engine_fault, limit=500)
    assert int(dut.cpu_run.value) == 0
    dut._log.info('warm boot UART and second stored-SDRAM image PASS cycles=%d',
                  driver.cycles)


@cocotb.test(timeout_time=12, timeout_unit='ms')
async def warm_rearm_rejects_incomplete_second_image(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 120_000, 252)
    driver = await initialize(dut)
    await identify_and_switch(driver)
    first = {'firmware': b'F' * 17, 'kernel': b'K' * 19, 'dtb': b'D' * 11}
    await load_and_release(driver, first)
    await safe_warm_pulse(driver)
    await identify_and_switch(driver)
    replacement = {'firmware': b'X' * 17, 'kernel': b'Y' * 19, 'dtb': b'Z' * 11}
    await driver.send(encode_manifest(replacement), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    await driver.send(encode_write('firmware', 0, generation, 0,
                                   replacement['firmware'], 17), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True),
                              generation) == (0, True)
    assert int(dut.cpu_run.value) == 0
    await driver.send(encode_boot_request(generation), fast=True)
    await driver.wait(dut.engine_fault, limit=500)
    assert (int(dut.cpu_run.value), int(dut.record_valid.value)) == (0, 0)
    dut._log.info('incomplete second image denied CPU release PASS cycles=%d',
                  driver.cycles)
