"""Canonical board timing and wrong-capture negative; public ports only."""
import os

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.memory.sdram_board_device import Device, POISON, WRITE
from src.nand2linux.dv.memory.sdram_g3_oracle import Operation, addresses, pattern

MAX_CYCLES = 20_000


class Driver:
    def __init__(self, dut):
        self.d = dut
        self.total = 0
        self.cycle = 0
        self.responses = []
        self.model = None
        self.first_pre = None

    async def step(self, op=None, valid=False, reset=False):
        d = self.d
        op = op or Operation(0)
        for name, value in (('request_valid', valid), ('request_write', op.write),
                            ('request_address', op.address), ('request_data', op.data),
                            ('request_mask', op.mask)):
            getattr(d, name).value = int(value)
        # Entry5ns after the device edge: next controller edge is35ns away.
        await Timer(35, unit='ns')
        accepted = valid and not reset and bool(int(d.request_ready.value))
        d.clk.value = 1
        await Timer(1, unit='ns')
        self.total += 1
        assert self.total <= MAX_CYCLES
        if not reset:
            self.cycle += 1
            if int(d.response_valid.value):
                self.responses.append(int(d.response_data.value))
        cmd = int(d.dram_ras_n.value) * 4 + int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value)
        # Release model DQ before the device samples any controller WRITE beat.
        # No private controller drive-enable or state is inspected.
        d.device_drive.value = int(reset or not (cmd == WRITE or self.model.write is not None))
        await Timer(39, unit='ns')
        d.clk.value = 0
        await Timer(1, unit='ns')
        if not reset:
            assert int(d.dram_clk.value) == 1
            assert int(d.dram_cke.value) == 1 and int(d.dram_cs_n.value) == 0
            if cmd == 2 and self.first_pre is None: self.first_pre = self.cycle
            data = self.model.pins(self.cycle, cmd, int(d.dram_addr.value),
                                   int(d.dram_bank.value), int(d.dram_data.value),
                                   int(d.dram_dqm.value))
            # Four ns after device edge, well before next controller edge.
            await Timer(3, unit='ns')
            d.device_data.value = data
            await Timer(1, unit='ns')
        else:
            await Timer(4, unit='ns')
        # Each subsequent call has exactly80ns elapsed, with40ns half-periods.
        return accepted

    async def reset(self, delay):
        self.model = Device(delay)
        self.first_pre = None
        self.cycle = 0
        self.responses = []
        self.d.clk.value = 0
        self.d.rst.value = 1
        self.d.device_data.value = POISON
        self.d.device_drive.value = 1
        for _ in range(4):
            await self.step(reset=True)
        self.d.rst.value = 0
        while not int(self.d.request_ready.value):
            await self.step()
            assert self.cycle < 5100
        assert self.first_pre == 5000, 'legacy programmed power-up wait'
        assert self.model.init == [2] + [1] * 8 + [0]

    async def operation(self, op):
        before = len(self.responses)
        reads, writes = self.model.read_commands, self.model.write_commands
        deadline = self.cycle + 220
        while not await self.step(op, valid=True):
            assert self.cycle < deadline
        while not int(self.d.idle.value):
            await self.step()
            assert self.cycle < deadline
        assert self.model.read_commands == reads + int(not op.write)
        assert self.model.write_commands == writes + int(op.write)
        assert len(self.responses) == before + int(not op.write), 'read-only exact completion'
        return None if op.write else self.responses[-1]


async def campaign(dut, capture):
    assert int(os.environ['DV_SEED']) == 102
    assert int(os.environ['DV_CLOCK_HZ']) == 12_500_000
    assert int(os.environ['DV_MAX_CYCLES']) == MAX_CYCLES
    driver = Driver(dut)
    matches = mismatches = 0
    for delay in (1, 2):
        await driver.reset(delay)
        value = pattern(17)
        await driver.operation(Operation(0, True, value))
        observed = await driver.operation(Operation(0))
        for _ in range(4):
            await driver.step()
        assert len(driver.responses) == driver.model.read_commands, 'late/duplicate response'
        if capture != delay:
            assert observed != value, 'wrong capture/device schedule did not discriminate'
            mismatches += 1
            continue
        assert observed == value
        matches += 1
        # Retained geometry/mask obligations use the matching schedule only.
        for n, address in enumerate(addresses()):
            value = pattern(n)
            await driver.operation(Operation(address, True, value))
            assert await driver.operation(Operation(address)) == value
        value = pattern(0)
        for lane in range(16):
            replacement = pattern(50 + lane)
            await driver.operation(Operation(0, True, replacement, 1 << lane))
            value = (value & ~(255 << (lane * 8))) | (replacement & (255 << (lane * 8)))
            assert await driver.operation(Operation(0)) == value
        for _ in range(300):
            await driver.step()
        assert len(driver.model.refresh) >= 3
        assert driver.model.write_beats == driver.model.write_commands * 4
        assert len(driver.responses) == driver.model.read_commands
        assert not driver.model.reads and driver.model.write is None
    assert matches == mismatches == 1
    dut._log.info('G3 board capture=%d matches=%d mismatches=%d total_cycles=%d',
                  capture, matches, mismatches, driver.total)


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def canonical_board_capture(dut):
    await campaign(dut, 1)


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def canonical_wrong_capture(dut):
    await campaign(dut, 2)
