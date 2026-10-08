"""25 MHz (DE2-115) pin-level boot: exact 2 Mbaud handoff, DMA and release.

The fixture runs the DE2-115 parameters (EXACT_2M_QUARTERS = 50, CLK_SCALE = 2,
SDRAM refresh 160/195). The host drives exact 500 ns bits (12.5 clocks: 12/13)
and samples replies at 12.5 clocks per bit; the board SDRAM device model is
clocked at the 180-degree device clock as in the 12.5 MHz test.
"""

import os

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.memory.sdram_board_device import Device, POISON, WRITE
from src.nand2linux.dv.memory.test_boot_dma_pin import PinDriver
from src.nand2linux.tools.n2l_dma_codec import (
    decode_boot_reply, decode_manifest_reply, decode_readback_reply,
    decode_verify_reply, decode_write_reply, encode_boot_commit,
    encode_boot_request, encode_manifest, encode_readback_query,
    encode_verify_query, encode_write,
)


class PinDriver25(PinDriver):
    """The 12.5 MHz pin driver at a 40 ns clock and 12.5 clocks per bit."""

    def __init__(self, dut):
        super().__init__(dut)
        self.device = Device(1, clock_hz=25_000_000)

    async def step(self, reset=False):
        d = self.d
        await Timer(15, unit='ns')
        d.clk.value = 1
        await Timer(1, unit='ns')
        self.cycles += 1
        assert self.cycles <= self.max_cycles
        if int(d.cpu_run.value):
            assert int(d.boot_rx_valid.value) == 0, 'boot DMA received a post-release byte'
        command = (int(d.dram_ras_n.value) * 4 +
                   int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value))
        d.device_drive.value = int(reset or not (
            command == WRITE or self.device.write is not None))
        await Timer(19, unit='ns')
        d.clk.value = 0
        await Timer(1, unit='ns')
        if not reset:
            self.model_cycle += 1
            data = self.device.pins(
                self.model_cycle, command, int(d.dram_addr.value),
                int(d.dram_bank.value), int(d.dram_data.value),
                int(d.dram_dqm.value))
            await Timer(3, unit='ns')
            d.device_data.value = data
            await Timer(1, unit='ns')
        else:
            await Timer(4, unit='ns')
        self.levels.append(int(d.serial_tx.value))

    async def identify(self):
        """I/B exchange at exact 2 Mbaud, then the host's four-character guard."""
        await self.send(b'I', fast=True)
        assert await self.receive(8, fast=True) == b'N2DMA\x01\x02\n'
        await self.send(b'B', fast=True)
        assert await self.receive(1, fast=True) == b'b'
        await self.wait(self.d.high_rate, limit=1000)
        for _ in range(250):
            await self.step()

    async def send(self, payload, fast=False):
        """fast: exact 2 Mbaud (12/13 clocks); otherwise 50 clocks (500 kbaud)."""
        d = self.d
        for value in payload:
            for bit in [0] + [(value >> index) & 1 for index in range(8)] + [1]:
                d.serial_rx.value = bit
                period = 50
                if fast:
                    period = 13 if self.tx_quarter & 1 else 12
                    self.tx_quarter = (self.tx_quarter + 1) & 3
                for _ in range(period):
                    await self.step()
        d.serial_rx.value = 1

    async def receive(self, count, fast=False, limit=60_000):
        return await self._receive_at(count, 12.5 if fast else 50, limit)

    async def _receive_at(self, count, period, limit):
        data = bytearray()
        while len(data) < count:
            while True:
                for index in range(max(1, self.cursor), len(self.levels)):
                    if self.levels[index-1] == 1 and self.levels[index] == 0:
                        start = index
                        break
                else:
                    self.cursor = max(1, len(self.levels) - 1)
                    if limit <= 0:
                        raise AssertionError(
                            'serial reply start missing: '
                            f'handoff={int(self.d.handoff_fault.value)} '
                            f'engine={int(self.d.engine_fault.value)} '
                            f'mux={int(self.d.mux_fault.value)}')
                    limit -= 1
                    await self.step()
                    continue
                break
            stop = start + round(9.5 * period)
            while len(self.levels) <= stop:
                if limit <= 0:
                    raise AssertionError('serial reply stop missing')
                limit -= 1
                await self.step()
            assert self.levels[stop] == 1, 'UART stop bit low'
            value = 0
            for bit in range(8):
                value |= self.levels[start + round((1.5 + bit) * period)] << bit
            data.append(value)
            self.cursor = stop + 1
        return bytes(data)


async def boot_dma_pin_campaign(dut, driver_type=PinDriver25):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25_000_000, 200_000, 307)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.warm_rst.value = 0
    dut.serial_rx.value = 1
    dut.device_drive.value = 1
    dut.device_data.value = POISON
    driver = driver_type(dut)
    driver.max_cycles = 200_000
    for _ in range(4):
        await driver.step(reset=True)
    dut.rst.value = 0
    # 5000-cycle power-up wait: 200 us at 25 MHz
    await driver.wait(dut.initialized, limit=5200)
    assert int(dut.cpu_run.value) == 0

    await driver.identify()
    assert int(dut.handoff_fault.value) == 0

    images = {'firmware': b'F' * 17, 'kernel': bytes(range(19)),
              'dtb': b'D' * 11}
    await driver.send(encode_manifest(images), fast=True)
    generation, credits = decode_manifest_reply(await driver.receive(11, fast=True))
    assert (generation, credits) == (1, 2)
    for _ in range(40):
        await driver.step()
    await driver.send(encode_write('firmware', 0, generation, 0,
                                   images['firmware'], 17), fast=True)
    await driver.send(encode_write('kernel', 1, generation, 0,
                                   images['kernel'], 19), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (0, True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (1, True)
    await driver.send(encode_write('dtb', 2, generation, 0,
                                   images['dtb'], 11), fast=True)
    assert decode_write_reply(await driver.receive(13, fast=True), generation) == (2, True)
    assert int(dut.rx_frame_errors.value) == 0
    await driver.send(encode_verify_query(generation), fast=True)
    assert decode_verify_reply(await driver.receive(70, fast=True),
                               generation, images).verified
    await driver.send(encode_readback_query(generation, 'kernel', 3, 16, 19), fast=True)
    readback = await driver.receive(32, fast=True)
    assert decode_readback_reply(readback, generation, 'kernel', 3, 16) == (
        images['kernel'][3:19])
    await driver.send(encode_boot_request(generation), fast=True)
    decode_boot_reply(await driver.receive(10, fast=True), generation)
    assert int(dut.cpu_run.value) == 0
    await driver.send(encode_boot_commit(generation), fast=True)
    await driver.wait(dut.cpu_run, limit=2000)
    assert (int(dut.record_valid.value), int(dut.record_generation.value),
            int(dut.record_entry.value), int(dut.record_dtb.value)) == (
                1, generation, 0x80200000, 0x83ff0000)
    assert (int(dut.handoff_fault.value), int(dut.engine_fault.value),
            int(dut.mux_fault.value), int(dut.line_writes.value),
            int(dut.line_reads.value)) == (0, 0, 0, 5, 5)
    # Refresh kept running at the 25 MHz schedule through the transfer
    assert int(dut.refresh_count.value) > 0
    dut._log.info('25 MHz pin-level boot DMA PASS cycles=%d refreshes=%d',
                  driver.cycles, int(dut.refresh_count.value))


@cocotb.test(timeout_time=12, timeout_unit='ms')
async def boot_dma_pin_verified_handoff_25mhz(dut):
    await boot_dma_pin_campaign(dut)
