"""Directed canonical controller + CL2 pin model; no storage backdoor.

A shadow of the independent board device (Device(delay=1)) runs on the same
pins: every read beat it drives must be on the model's DQ at the same device
edge (platform DV "G3 directed SDRAM controller boundary").

One proposed target:25MHz/seed102/20,000cycles/60s. Source checkpoint only;
actual compile/run requires the firstmate's separate inventory/run gates.
"""
import os

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.memory.sdram_board_device import Device
from src.nand2linux.dv.memory.sdram_g3_oracle import (
    INTERVAL, MAX_CYCLES, OP_PERIOD, REFRESH, Operation, Oracle, addresses, pattern)


class Driver:
    def __init__(self, dut):
        self.d = dut
        self.oracle = Oracle()
        self.board = Device(delay=1, clock_hz=25_000_000)
        self.read_beats = 0
        self.cycle = 0
        self.priority_refreshes = 0

    async def step(self, operation=None, *, valid=False, reset=False):
        d = self.d
        op = operation or Operation(0)
        d.request_valid.value = int(valid)
        d.request_write.value = int(op.write)
        d.request_address.value = op.address
        d.request_data.value = op.data
        d.request_mask.value = op.mask
        # Entry is1ns after the preceding falling edge.19+1+19+1ns
        # keeps successive controller rising edges exactly40ns apart.
        await Timer(19, unit='ns')
        # The handshake belongs to the PRE-edge request/ready pair. Sampling
        # post-edge ready would miss the accepted transaction as IDLE ends.
        accepted = not reset and valid and bool(int(d.request_ready.value))
        due_idle = (not reset and int(d.initialized.value) and int(d.idle.value)
                    and not int(d.request_ready.value))
        if not reset and int(d.initialized.value) and int(d.idle.value):
            reference = max(self.oracle.mode_cycle or 0, self.oracle.last_refresh or 0)
            # MODE/REFRESH pins precede their completed reset-of-age edge by
            # one controller edge. This public-edge margin is explicit; an
            # always-ready mutant cannot evade the independent due check.
            if self.cycle - reference >= INTERVAL + 1:
                assert not int(d.request_ready.value), ('ready when refresh due', self.cycle, reference)
        if accepted:
            self.oracle.accept(op, self.cycle + 1)
        d.clk.value = 1
        await Timer(1, unit='ns')
        if not reset:
            self.cycle += 1
            assert self.cycle <= MAX_CYCLES, 'G3 cycle cap'
            if int(d.response_valid.value):
                self.oracle.response(int(d.response_data.value), self.cycle)
        await Timer(19, unit='ns')
        d.clk.value = 0  # actual DRAM_CLK rising edge; device samples pins
        await Timer(1, unit='ns')
        if not reset:
            assert int(d.dram_cke.value) == 1 and int(d.dram_cs_n.value) == 0
            command = (int(d.dram_ras_n.value) * 4 +
                       int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value))
            self.oracle.pins(self.cycle, command, int(d.dram_addr.value),
                             int(d.dram_bank.value), int(d.dram_data.value),
                             int(d.dram_dqml.value), int(d.dram_dqmh.value))
            # The board device's beat for this device edge, then its step on
            # the same pins; a model beat one edge early or late carries
            # another halfword of the line (all eight are distinct)
            expected = self.board.reads.get(self.cycle)
            self.board.pins(self.cycle, command, int(d.dram_addr.value),
                            int(d.dram_bank.value), int(d.dram_data.value),
                            int(d.dram_dqml.value) | (int(d.dram_dqmh.value) << 1))
            if expected is not None:
                assert int(d.dram_data.value) == expected, (
                    'read beat edge differs from the board device', self.cycle,
                    hex(int(d.dram_data.value)), hex(expected))
                self.read_beats += 1
            if due_idle:
                assert not accepted and command == REFRESH, ('refresh priority', self.cycle, command)
                if valid:
                    self.priority_refreshes += 1
            elif command == REFRESH and self.oracle.mode_cycle is not None:
                # An early (opportunistic) refresh never displaces a request
                assert not valid, ('early refresh in front of a request', self.cycle)
        return accepted

    async def operation(self, op):
        deadline = self.cycle + 250
        while not await self.step(op, valid=True):
            assert self.cycle < deadline, ('accept timeout', op)
        while not int(self.d.idle.value):
            # Public request inputs change while not valid and while the
            # captured transaction is busy. Pins/data must still match op.
            poison = Operation((op.address ^ 0x1000800) & 0x3fffff0,
                               not op.write, pattern(self.cycle), self.cycle & 0xffff)
            await self.step(poison)
            assert self.cycle < deadline, ('completion timeout', op)


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def canonical_sdram_directed(dut):
    assert int(os.environ['DV_SEED']) == 102
    assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
    assert int(os.environ['DV_MAX_CYCLES']) == MAX_CYCLES
    dut._log.info('G3 seed102 clock25MHz CL2 refresh160/195 max20000cycles')
    dut.clk.value = 0
    dut.rst.value = 1
    drive = Driver(dut)
    for _ in range(4):
        await drive.step(reset=True)
    dut.rst.value = 0
    while not int(dut.initialized.value):
        assert not int(dut.request_ready.value), 'ready during initialization'
        await drive.step()
        assert drive.cycle < 5100, 'initialization did not finish'
    while not int(dut.idle.value):
        await drive.step()

    locations = addresses()
    for tag, address in enumerate(locations):
        await drive.operation(Operation(address, True, pattern(tag)))
    for address in locations:
        await drive.operation(Operation(address))

    # All16 byte-enable positions individually, all disabled, all enabled,
    # and alternating low/high bytes. Other bytes must retain prior data.
    masks = [0, 0xffff, 0x5555, 0xaaaa] + [1 << bit for bit in range(16)]
    for tag, mask in enumerate(masks, 40):
        address = locations[tag % len(locations)]
        await drive.operation(Operation(address, True, pattern(tag), mask))
        await drive.operation(Operation(address))

    # Continuous valid, next payload changes only AFTER exact acceptance.
    # This forces real refresh arbitration while requests remain pending.
    stream = [Operation(locations[n % len(locations)], n % 3 == 0,
                        pattern(100 + n), 0xaaaa if n % 2 else 0x5555)
              for n in range(96)]
    index = 0
    first_act = len(drive.oracle.act_cycles)
    while index < len(stream):
        if await drive.step(stream[index], valid=True):
            index += 1
    # Chained operations (captured at a read's response or a write's
    # precharge) start every 13 cycles; a refresh only ever adds to a gap
    gaps = [b - a for a, b in zip(drive.oracle.act_cycles[first_act:], drive.oracle.act_cycles[first_act + 1:])]
    assert min(gaps) == OP_PERIOD and gaps.count(OP_PERIOD) >= 64, ('chained ACT spacing', gaps)
    while not int(dut.idle.value):
        await drive.step()
    # Hold no request across two more refresh intervals: duplicate responses
    # and phantom accepted/column transactions still fail the same monitor.
    for _ in range(400):
        await drive.step()
    drive.oracle.finish()
    assert drive.priority_refreshes >= 3, ('insufficient loaded refresh witnesses', drive.priority_refreshes)
    assert int(dut.model_unwritten.value) == 0
    assert int(dut.model_reads.value) == drive.oracle.accepted_reads
    assert int(dut.model_writes.value) == drive.oracle.accepted_writes
    assert int(dut.model_refreshes.value) == 8 + len(drive.oracle.periodic_refreshes)
    # The shadow board device saw every column command and checked every beat
    assert drive.board.read_commands == drive.oracle.accepted_reads
    assert drive.board.write_commands == drive.oracle.accepted_writes
    assert drive.read_beats == 8 * drive.oracle.accepted_reads
    # These diagnostic counts corroborate, never replace, observed command pins.
    # The diagnostic count publishes at the next controller edge after a pin
    # REFRESH command. Compare that declared observation timing explicitly.
    await drive.step()
    assert int(dut.refresh_count.value) == sum(
        cycle < drive.cycle for cycle in drive.oracle.periodic_refreshes)
    drive.oracle.finish()
    dut._log.info('G3 cycles=%d accepted=%d reads=%d writes=%d pin_refreshes=%d loaded_priority=%d '
                  'board_beats=%d',
                  drive.cycle, drive.oracle.accepted, drive.oracle.accepted_reads,
                  drive.oracle.accepted_writes, len(drive.oracle.periodic_refreshes),
                  drive.priority_refreshes, drive.read_beats)
