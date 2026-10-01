"""A framed serial image reaches the first real ROM and firmware retirement."""

import os

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.memory.test_boot_dma_pin import PinDriver
from src.nand2linux.tools.n2l_dma_codec import (
    decode_boot_reply, decode_manifest_reply, decode_verify_reply,
    decode_write_reply, encode_boot_commit, encode_boot_request,
    encode_manifest, encode_verify_query, encode_write,
)


class RomPinDriver(PinDriver):
    def __init__(self, dut):
        super().__init__(dut)
        self.retired = []
        self.allow_engine_fault = False
        self.expect_cpu_held = False

    async def step(self, reset=False):
        d = self.d
        await Timer(35, unit='ns')
        d.clk.value = 1
        await Timer(1, unit='ns')
        self.cycles += 1
        assert self.cycles <= self.max_cycles
        if not reset:
            if self.expect_cpu_held:
                assert not int(d.cpu_run.value), 'CPU released during rejected handoff'
            if int(d.retire_valid.value):
                assert int(d.cpu_run.value), 'CPU retired before verified release'
                self.retired.append((int(d.retire_pc.value),
                                     int(d.retire_instruction.value)))
            if int(d.cpu_run.value):
                assert not int(d.boot_rx_valid.value)
            if not self.allow_engine_fault:
                assert not int(d.engine_fault.value)
            assert not int(d.mux_fault.value)
        await Timer(39, unit='ns')
        d.clk.value = 0
        await Timer(5, unit='ns')
        self.levels.append(int(d.serial_tx.value))


@cocotb.test(timeout_time=30, timeout_unit='ms')
async def boot_dma_pin_rom_first_firmware_retire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 100_000, 262)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.serial_rx.value = 1
    driver = RomPinDriver(dut)
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    await driver.wait(dut.sdram_initialized, limit=5100)
    assert not int(dut.cpu_run.value)

    await driver.identify()
    assert not int(dut.handoff_fault.value)

    firmware = (0x00000013).to_bytes(4, 'little') + (
        0x0000006f).to_bytes(4, 'little') + b'\x13\x00\x00\x00' * 2
    images = {'firmware': firmware, 'kernel': bytes(range(19)),
              'dtb': b'D' * 11}
    await driver.send(encode_manifest(images), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    for index, (name, payload) in enumerate(images.items()):
        await driver.send(encode_write(name, index, generation, 0,
                                       payload, len(payload)), fast=True)
        assert decode_write_reply(await driver.receive(13, fast=True),
                                  generation) == (index, True)
    assert not driver.retired
    await driver.send(encode_verify_query(generation), fast=True)
    assert decode_verify_reply(await driver.receive(70, fast=True),
                               generation, images).verified
    assert not driver.retired
    await driver.send(encode_boot_request(generation), fast=True)
    decode_boot_reply(await driver.receive(10, fast=True), generation)
    assert not int(dut.cpu_run.value)
    assert not driver.retired
    await driver.send(encode_boot_commit(generation), fast=True)
    await driver.wait(dut.cpu_run, limit=1000)
    assert (int(dut.record_valid.value), int(dut.record_generation.value),
            int(dut.record_entry.value), int(dut.record_dtb.value)) == (
                1, generation, 0x80200000, 0x83ff0000)
    assert (int(dut.line_writes.value), int(dut.line_reads.value)) == (4, 4)
    for _ in range(1500):
        await driver.step()
        if any(pc == 0x80200000 for pc, _ in driver.retired):
            break
    else:
        raise AssertionError('ROM did not retire the serial-loaded firmware')
    assert driver.retired[0][0] == 0x80000000, driver.retired[:4]
    firmware_index = next(index for index, (pc, _) in enumerate(driver.retired)
                          if pc == 0x80200000)
    assert firmware_index > 0
    assert driver.retired[firmware_index] == (0x80200000, 0x00000013)
    assert int(dut.model_writes.value) >= 4
    assert int(dut.model_reads.value) >= 4

    # Repeat the same real pin-to-ROM path with hostile handoff traffic.  The
    # CPU must remain held even when a valid commit is followed immediately
    # by another serial byte, before the required quiet guard can complete.
    for extra_byte in (None, b'G'):
        dut.clk.value = 0
        dut.rst.value = 1
        dut.serial_rx.value = 1
        driver = RomPinDriver(dut)
        for _ in range(4):
            await driver.step(reset=True)
        dut.rst.value = 0
        await driver.wait(dut.sdram_initialized, limit=5100)
        await driver.identify()
        assert not driver.retired
        await driver.send(encode_manifest(images), fast=True)
        generation, credits = decode_manifest_reply(
            await driver.receive(11, fast=True))
        assert credits == 2
        for index, (name, payload) in enumerate(images.items()):
            await driver.send(encode_write(name, index, generation, 0,
                                           payload, len(payload)), fast=True)
            assert decode_write_reply(await driver.receive(13, fast=True),
                                      generation) == (index, True)
        await driver.send(encode_verify_query(generation), fast=True)
        assert decode_verify_reply(await driver.receive(70, fast=True),
                                   generation, images).verified
        await driver.send(encode_boot_request(generation), fast=True)
        decode_boot_reply(await driver.receive(10, fast=True), generation)
        writes = int(dut.line_writes.value)
        backing_writes = int(dut.model_writes.value)
        reads = int(dut.line_reads.value)
        token = bytearray(encode_boot_commit(generation))
        if extra_byte is None:
            token[1] ^= 1  # stale generation and invalid frame CRC
        else:
            token.extend(extra_byte)  # pipelined during the quiet guard
        driver.allow_engine_fault = True
        driver.expect_cpu_held = True
        await driver.send(token, fast=True)
        await driver.wait(dut.engine_fault, limit=1000)
        for _ in range(100):
            await driver.step()
        assert not driver.retired
        assert (int(dut.cpu_run.value), int(dut.record_valid.value),
                int(dut.line_writes.value), int(dut.model_writes.value),
                int(dut.line_reads.value)) == (
                    0, 0, writes, backing_writes, reads)
