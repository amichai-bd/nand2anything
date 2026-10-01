"""Actual SDRAM controller and independent public-pin device for boot DMA."""

import os
import struct
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.memory.sdram_board_device import Device, POISON, WRITE
from src.nand2linux.tools.n2l_dma_codec import encode_write


class Driver:
    def __init__(self, dut, max_cycles=50_000, allow_cpu_run=False):
        self.d = dut
        self.max_cycles = max_cycles
        self.model = Device(1)
        self.cycle = 0
        self.total = 0
        self.responses = []
        self.tx_bytes = bytearray()
        self.allow_cpu_run = allow_cpu_run

    async def step(self, reset=False):
        d = self.d
        await Timer(35, unit='ns')
        diag_accepted = not reset and bool(int(d.diag_req_valid.value)) and bool(
            int(d.diag_req_ready.value))
        if (not reset and int(d.boot_tx_valid.value) and
                int(d.boot_tx_ready.value)):
            self.tx_bytes.append(int(d.boot_tx_byte.value))
        d.clk.value = 1
        await Timer(1, unit='ns')
        self.total += 1
        assert self.total <= self.max_cycles, 'bounded controller campaign'
        if not reset:
            assert self.allow_cpu_run or int(d.cpu_run.value) == 0, (
                'CPU released before verified boot')
            assert int(d.mux_fault.value) == 0, 'boot mux rejected DMA path'
            self.cycle += 1
            if int(d.diag_resp_valid.value):
                self.responses.append(int(d.diag_resp_data.value))
        cmd = int(d.dram_ras_n.value) * 4 + int(d.dram_cas_n.value) * 2 + int(
            d.dram_we_n.value)
        d.device_drive.value = int(reset or not (cmd == WRITE or self.model.write is not None))
        await Timer(39, unit='ns')
        d.clk.value = 0
        await Timer(1, unit='ns')
        if not reset:
            assert int(d.dram_clk.value) == 1
            assert int(d.dram_cke.value) == 1 and int(d.dram_cs_n.value) == 0
            value = self.model.pins(self.cycle, cmd, int(d.dram_addr.value),
                                    int(d.dram_bank.value), int(d.dram_data.value),
                                    int(d.dram_dqml.value) | (int(d.dram_dqmh.value) << 1))
            await Timer(3, unit='ns')
            d.device_data.value = value
            await Timer(1, unit='ns')
        else:
            await Timer(4, unit='ns')
        return diag_accepted

    async def wait(self, signal, value=1, limit=20_000):
        for _ in range(limit):
            if int(signal.value) == value:
                return
            await self.step()
        raise AssertionError(
            f'{signal._name} did not reach {value}: '
            f'credits={int(self.d.credits.value)} '
            f'line_writes={int(self.d.line_writes.value)} '
            f'rx_fault={int(self.d.rx_fault.value)} '
            f'writer_fault={int(self.d.writer_fault.value)} '
            f'partial_unknown={int(self.d.partial_unknown.value)} '
            f'idle={int(self.d.idle.value)} '
            f'initialized={int(self.d.initialized.value)} '
            f'device_writes={self.model.write_commands}')

    async def send(self, data):
        for value in data:
            self.d.rx_byte.value = value
            self.d.rx_valid.value = 1
            await self.step()
            self.d.rx_valid.value = 0
            await self.step()

    async def diag_read(self, address):
        d = self.d
        before = len(self.responses)
        d.diag_req_address.value = address
        d.diag_req_valid.value = 1
        for _ in range(500):
            if await self.step():
                break
        else:
            raise AssertionError('diagnostic read not admitted')
        d.diag_req_valid.value = 0
        for _ in range(500):
            if len(self.responses) == before + 1:
                return self.responses[-1]
            await self.step()
        raise AssertionError('diagnostic SDRAM response missing')


@cocotb.test(timeout_time=5, timeout_unit='ms')
async def boot_dma_backing_sdram_roundtrip(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 50000, 233)
    driver = Driver(dut)
    dut.clk.value = 0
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
    dut.use_epoch.value = 0
    dut.use_wire_manifest.value = 0
    dut.use_replies.value = 0
    dut.use_verify.value = 0
    dut.use_release.value = 0
    dut.uart_rx_idle.value = 1
    dut.boot_tx_ready.value = 0
    dut.boot_tx_drained.value = 0
    dut.manifest_valid.value = 1
    dut.firmware_expected.value = 0
    dut.kernel_expected.value = 0
    dut.dtb_expected.value = 0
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
    assert driver.model.init == [2] + [1] * 8 + [0]

    payload = bytes((index * 29 + 7) & 0xFF for index in range(4115))
    await driver.send(encode_write('firmware', 0, 9, 0, payload[:4096], 4115))
    await driver.wait(dut.commit_valid)
    assert (int(dut.commit_seq_num.value), int(dut.commit_address.value),
            int(dut.commit_length.value), int(dut.credits.value)) == (
                0, 0x80200000, 4096, 1)
    dut.commit_ready.value = 1
    await driver.step()
    dut.commit_ready.value = 0
    assert int(dut.credits.value) == 2

    dut.expected_seq_num.value = 1
    dut.expected_offset.value = 4096
    await driver.send(encode_write('firmware', 1, 9, 4096, payload[4096:], 4115))
    await driver.wait(dut.commit_valid)
    assert (int(dut.commit_seq_num.value), int(dut.commit_length.value),
            int(dut.line_writes.value), int(dut.partial_unknown.value)) == (
                1, 19, 258, 0)
    dut.commit_ready.value = 1
    await driver.step()
    dut.commit_ready.value = 0
    assert (int(dut.credits.value), driver.model.write_commands,
            driver.model.write_beats) == (2, 258, 258 * 8)

    for line_index in range(258):
        observed = await driver.diag_read(0x200000 + line_index * 16)
        expected = payload[line_index * 16:(line_index + 1) * 16]
        expected += bytes(16 - len(expected))
        assert observed.to_bytes(16, 'little') == expected, line_index
    assert driver.model.read_commands == 258
    assert len(driver.responses) == 258

    dut.expected_role.value = 1
    dut.expected_seq_num.value = 2
    dut.expected_offset.value = 0
    corrupted = bytearray(encode_write('kernel', 2, 9, 0, b'hello', 5))
    corrupted[16] ^= 1
    before = driver.model.write_commands
    await driver.send(corrupted)
    assert (int(dut.reject_valid.value), int(dut.rx_fault.value),
            int(dut.writer_fault.value)) == (1, 0, 0)
    assert driver.model.write_commands == before
    assert await driver.diag_read(0x201010) == int.from_bytes(
        payload[4112:] + bytes(13), 'little')

    # A well-formed frame CRC cannot make an out-of-range address legal.
    dut.reject_ready.value = 1
    await driver.step()
    dut.reject_ready.value = 0
    bad_offset = bytearray(encode_write('kernel', 2, 9, 0, b'hello', 5))
    bad_offset[8:12] = struct.pack('<I', 4096)
    bad_offset[-4:] = struct.pack('<I', zlib.crc32(bad_offset[:-4]))
    await driver.send(bad_offset)
    assert (int(dut.reject_valid.value), int(dut.rx_fault.value),
            int(dut.writer_fault.value)) == (1, 0, 0)
    assert driver.model.write_commands == before

    # Zero length is a malformed header: fault the epoch before any store.
    dut.reject_ready.value = 1
    await driver.step()
    dut.reject_ready.value = 0
    bad_length = bytearray(encode_write('kernel', 2, 9, 0, b'hello', 5))
    bad_length[12:14] = b'\x00\x00'
    await driver.send(bad_length[:16])
    assert (int(dut.rx_fault.value), int(dut.cpu_run.value)) == (1, 0)
    assert driver.model.write_commands == before
    assert len(driver.model.refresh) >= 3
    dut._log.info('real controller stored %d bytes, %d lines, %d refreshes in %d cycles',
                  len(payload), driver.model.write_commands,
                  len(driver.model.refresh), driver.total)
