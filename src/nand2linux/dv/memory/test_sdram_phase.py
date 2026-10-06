"""Physically timed board-clock capture: the device edge comes from the PLL source.

The driver toggles the controller clock at DV_CLOCK_HZ (the DE10-Lite's
12.5 MHz or the DE2-115's 25 MHz). The SDRAM device edge is placed at the
board PLL's c1 phase shift (picoseconds, read from the altpll source by
n2l_pll_facts) modulo the period after the controller edge, not at a
position the test assumes. The device sees the command pins as they are at
its edge; when the two edges coincide it sees the pre-edge values, because
the FPGA clock-to-output exceeds the device hold time. CL2 beat k leaves the
device tAC after device edge n+1+k (valid by edge n+2+k) and the bus is
invalid (poison) tOH after the following device edge. The controller's
capture offset is the boards' CL-1: DQ is sampled two controller periods
after the READ edge, which is inside the beat-0 window only with the
180-degree device clock. The fixture's dram_clk (the controller's ~clk) is
not either board's DRAM_CLK pin and is ignored.
"""
import os

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from src.nand2linux.dv.memory.sdram_board_device import Device, POISON, WRITE
from src.nand2linux.dv.memory.sdram_g3_oracle import Operation, addresses, pattern
from src.nand2linux.tools import n2l_pll_facts

MAX_CYCLES = 20_000
# IS42S16320D-7, CL2: access time from the device clock edge (max) and output
# hold after the next edge (min), picoseconds
T_AC_PS = 6_000
T_OH_PS = 2_500


class Driver:
    def __init__(self, dut, clock_hz, shift_ps):
        self.d = dut
        self.period_ps = 10**12 // clock_hz
        self.shift_ps = shift_ps % self.period_ps
        assert self.shift_ps + T_AC_PS < self.period_ps
        self.total = 0
        self.cycle = 0
        self.responses = []
        self.model = None
        # The beat the device launches tAC after its latest edge, and whether
        # the latest controller edge sampled reset (its device edge follows)
        self.driven = POISON
        self.edge_reset = True
        # Simulation times of every controller rising edge and device edge:
        # the campaign asserts the spacing is exactly one period and the
        # device edge sits exactly shift_ps after the controller edge
        self.rise_times = []
        self.device_edge_times = []

    def _device_edge(self, reset):
        """The device registers the pins now; returns the beat it will launch."""
        d = self.d
        cmd = int(d.dram_ras_n.value) * 4 + int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value)
        if reset:
            return POISON
        assert int(d.dram_cke.value) == 1 and int(d.dram_cs_n.value) == 0
        self.cycle += 1
        return self.model.pins(self.cycle, cmd, int(d.dram_addr.value),
                               int(d.dram_bank.value), int(d.dram_data.value),
                               int(d.dram_dqml.value) | (int(d.dram_dqmh.value) << 1))

    async def step(self, op=None, valid=False, reset=False):
        """Exactly one controller period: starts 1 ns after rising edge k
        (the request inputs for edge k+1 are applied), runs edge k's device
        events, samples the pre-edge state 1 ns before edge k+1, raises the
        clock at k+1 and returns 1 ns after it."""
        d = self.d
        op = op or Operation(0)
        for name, value in (('request_valid', valid), ('request_write', op.write),
                            ('request_address', op.address), ('request_data', op.data),
                            ('request_mask', op.mask)):
            getattr(d, name).value = int(value)
        now = 1_000
        events = [(self.period_ps // 2, 'fall')]
        if self.shift_ps:
            events.append((self.shift_ps, 'edge'))
        # A coincident device edge was sampled just before edge k; its beat
        # still leaves tAC after that edge and the old one holds tOH
        events += [(self.shift_ps + T_OH_PS, 'hold'), (self.shift_ps + T_AC_PS, 'drive')]
        for at, what in sorted(events):
            if at > now:
                await Timer(at - now, unit='ps')
                now = at
            if what == 'fall':
                d.clk.value = 0
            elif what == 'edge':
                # This device edge follows controller edge k: the reset flag
                # is the one that edge sampled, not this step's
                self.device_edge_times.append(get_sim_time('ps'))
                self.driven = self._device_edge(self.edge_reset)
            elif what == 'hold':
                d.device_data.value = POISON
            else:
                d.device_data.value = self.driven
        await Timer(self.period_ps - 1_000 - now, unit='ps')
        accepted = valid and not reset and bool(int(d.request_ready.value))
        if self.shift_ps == 0:
            # Coincident edges: the device registers the pins of the period
            # that ends at the next controller edge, one period after a
            # shifted device clock would have (every command, so the model's
            # spacing checks are unchanged); recorded at that edge's time.
            # The period belongs to the edge that opened it (edge_reset).
            self.driven = self._device_edge(self.edge_reset)
            self.device_edge_times.append(get_sim_time('ps') + 1_000)
        await Timer(1_000, unit='ps')
        d.clk.value = 1
        self.edge_reset = reset
        self.rise_times.append(get_sim_time('ps'))
        await Timer(1_000, unit='ps')
        self.total += 1
        assert self.total <= MAX_CYCLES
        if not reset and int(d.response_valid.value):
            self.responses.append(int(d.response_data.value))
        cmd = int(d.dram_ras_n.value) * 4 + int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value)
        # Release the device's DQ drive while the controller drives a WRITE burst
        d.device_drive.value = int(reset or not (cmd == WRITE or self.model.write is not None))
        return accepted

    def check_timing(self):
        """Every controller edge one period after the previous one; every
        device edge exactly shift_ps after a controller edge."""
        gaps = {b - a for a, b in zip(self.rise_times, self.rise_times[1:])}
        assert gaps == {self.period_ps}, f'rising-edge spacing {sorted(gaps)} != {self.period_ps} ps'
        rises = set(self.rise_times)
        for when in self.device_edge_times:
            assert (when - self.shift_ps) in rises, f'device edge at {when} ps is not {self.shift_ps} ps after a controller edge'
        # One device edge per controller period; the last rise's period is open
        assert len(self.device_edge_times) == len(self.rise_times) - 1

    async def reset(self, clock_hz):
        self.model = Device(1, clock_hz=clock_hz)
        self.cycle = 0
        self.responses = []
        self.driven = POISON
        self.edge_reset = True
        self.rise_times = []
        self.device_edge_times = []
        # The first step starts as if 1 ns after a rising edge
        self.d.clk.value = 1
        self.d.rst.value = 1
        self.d.device_data.value = POISON
        self.d.device_drive.value = 1
        await Timer(1_000, unit='ps')
        self.rise_times.append(get_sim_time('ps') - 1_000)
        for _ in range(4):
            await self.step(reset=True)
        self.d.rst.value = 0
        while not int(self.d.request_ready.value):
            await self.step()
            assert self.cycle < 5100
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


async def campaign(dut, shift_ps, expect_match):
    clock_hz = int(os.environ['DV_CLOCK_HZ'])
    assert int(os.environ['DV_MAX_CYCLES']) == MAX_CYCLES
    driver = Driver(dut, clock_hz, shift_ps)
    await driver.reset(clock_hz)
    value = pattern(17)
    await driver.operation(Operation(0, True, value))
    observed = await driver.operation(Operation(0))
    for _ in range(4):
        await driver.step()
    assert len(driver.responses) == driver.model.read_commands, 'late/duplicate response'
    if not expect_match:
        assert observed != value, 'in-phase device clock did not discriminate'
        driver.check_timing()
        dut._log.info('NEGATIVE shift=%d ps period=%d ps expected=%032x observed=%032x',
                      driver.shift_ps, driver.period_ps, value, observed)
        return
    assert observed == value, f'CL2 window expected={value:032x} observed={observed:032x}'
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
    for _ in range(3 * driver.model.refresh_deadline + 100):
        await driver.step()
    assert len(driver.model.refresh) >= 3
    assert driver.model.write_beats == driver.model.write_commands * 8
    assert len(driver.responses) == driver.model.read_commands
    assert not driver.model.reads and driver.model.write is None
    driver.check_timing()
    dut._log.info('PASS board=%s clock=%d shift=%d ps reads=%d refreshes=%d total_cycles=%d sim_ns=%d',
                  n2l_pll_facts.BOARD_CLOCK_HZ[clock_hz], clock_hz, driver.shift_ps,
                  driver.model.read_commands, len(driver.model.refresh), driver.total,
                  get_sim_time('ns'))


@cocotb.test(timeout_time=4, timeout_unit='ms')
async def pll_phase_capture(dut):
    """The board's own PLL phase at this clock; the capture must match."""
    clock_hz = int(os.environ['DV_CLOCK_HZ'])
    board = n2l_pll_facts.BOARD_CLOCK_HZ[clock_hz]
    await campaign(dut, n2l_pll_facts.device_clock_shift_ps(board), True)


@cocotb.test(timeout_time=4, timeout_unit='ms')
async def in_phase_device_clock_misses_cl2(dut):
    """A device clock in phase with the controller (a whole-period shift, the
    #161 DE2-115 PLL at 25 MHz) makes CL-1 capture a released bus."""
    assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
    await campaign(dut, 0, False)
