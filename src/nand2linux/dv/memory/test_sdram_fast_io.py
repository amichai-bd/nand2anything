"""100 MHz pin oracle with a bounded I/O propagation envelope.

This checks digital capture against BOTH extremes, not physical closure.
External ISSI/board input delay remains [1.7,7.0] ns. The outward
pad-to-D envelope [1.4,4.0] ns covers all fitted09de996 input transitions.
At nominal -3 ns, data is valid by READ+28 ns and the next beat may change
at +30.1 ns. Terminal-register and clock terms are checked separately in
sdram_io_window: conservative setup/hold margins are 0.740/0.400 ns.
The ideal-clock digital campaign and exact-fit STA remain separate evidence.
"""
import os
import cocotb
from cocotb.triggers import Timer
from src.nand2linux.dv.memory.sdram_board_device import Device, POISON, WRITE, READ
from src.nand2linux.dv.memory.sdram_g3_oracle import Operation, addresses, pattern
from src.nand2linux.dv.memory.sdram_io_window import PAD_MIN_PS, PAD_MAX_PS


class Driver:
    def __init__(self, dut, check_response_latency=True, hold_before_capture=False):
        self.d = dut
        self.check_response_latency = check_response_latency
        self.hold_before_capture = hold_before_capture
        self.model = Device(1, clock_hz=100_000_000)
        self.cycle = 0
        self.total = 0
        self.start_offset_ps = 100
        self.crossing = hasattr(dut, "clk_cpu")
        self.launch = POISON
        self.responses = []
        self.read_launch = None
        self.last_slow_safe = False
        self.warm_completions = 0
        self.first_pre = None
        self.slow_read_edges = []
        self.fast_read_edges = []
        self.device_read_edges = []
        self.slow_response_edges = []

    async def step(self, op=None, valid=False, reset=False):
        d = self.d
        op = op or Operation(0)
        d.rst.value = reset
        for name, value in (('request_valid', valid), ('request_write', op.write),
                            ('request_address', op.address), ('request_data', op.data),
                            ('request_mask', op.mask)):
            getattr(d, name).value = int(value)
        # Starts 100 ps after the controller rising edge. Earliest change
        # of the previous beat: -3ns + external1.7ns + pad minimum1.4ns.
        earliest = -3000 + 1700 + PAD_MIN_PS
        # An off-edge reset may arrive after this transition; its asynchronous
        # safe-output checks already invalidated the old read window.
        assert earliest >= self.start_offset_ps or reset
        poison_at = max(earliest, self.start_offset_ps)
        if poison_at > self.start_offset_ps:
            await Timer(poison_at - self.start_offset_ps, unit='ps')
        self.start_offset_ps = 100
        d.device_data.value = POISON
        await Timer(5000 - poison_at, unit='ps')
        d.clk.value = 0
        await Timer(2000, unit='ps')
        # Device accepts the command 7 ns after the physical register launch.
        if not reset and int(d.dram_cke.value):
            self.cycle += 1
            cmd = int(d.dram_ras_n.value) * 4 + int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value)
            if cmd == READ:
                self.read_launch = self.cycle
                self.device_read_edges.append(self.total * 10 + 7)
            if cmd == 2 and self.first_pre is None:
                self.first_pre = self.cycle
            old_launch = self.launch
            self.launch = self.model.pins(self.cycle, cmd, int(d.dram_addr.value),
                int(d.dram_bank.value), int(d.dram_data.value), int(d.dram_dqm.value))
            d.device_drive.value = int(not (cmd == WRITE or self.model.write is not None))
        else:
            old_launch = POISON
            d.device_drive.value = 1
        latest = -3000 + 7000 + PAD_MAX_PS
        await Timer(latest - 7000, unit='ps')
        # Previous launch was -3ns; external7ns + pad4ns arrives at +8ns.
        d.device_data.value = old_launch
        if self.hold_before_capture:
            # Internal minimum1ns makes next beat's earliest transition
            # -3+1.7+1=-0.3ns before capture; maximum arrival stays unchanged.
            await Timer(7000 + 1700 + 1000 - latest, unit='ps')
            d.device_data.value = POISON
            await Timer(200, unit='ps')
        else:
            await Timer(9900 - latest, unit='ps')
        aligned = not self.crossing or ((self.total + 1) % 4 == 0)
        accepted = valid and not reset and aligned and bool(int(d.request_ready.value))
        if self.crossing and aligned:
            self.last_slow_safe = bool(int(d.memory_safe.value))
            if not reset and int(d.reinit_done.value): self.warm_completions += 1
        if self.crossing and aligned and not reset and int(d.response_valid.value):
            self.responses.append(int(d.response_data.value))
            self.slow_response_edges.append((self.total + 1) * 10)
        if self.crossing and accepted and not op.write:
            self.slow_read_edges.append((self.total + 1) * 10)
        if self.crossing and not reset and int(d.valid.value) and int(d.ready.value) and not int(d.write.value):
            self.fast_read_edges.append((self.total + 1) * 10)
        await Timer(100, unit='ps')
        if self.crossing:
            if (self.total + 1) % 4 == 0: d.clk_cpu.value = 1
            elif (self.total + 1) % 4 == 2: d.clk_cpu.value = 0
        d.clk.value = 1
        self.total += 1
        await Timer(100, unit='ps')
        if not reset and int(d.dram_ras_n.value) * 4 + int(d.dram_cas_n.value) * 2 + int(d.dram_we_n.value) == WRITE:
            d.device_drive.value = 0
        if not self.crossing and not reset and int(d.response_valid.value):
            self.responses.append(int(d.response_data.value))
            assert self.read_launch is not None
            if self.check_response_latency:
                assert self.cycle - self.read_launch == 6, 'response must follow all four IO-to-line transfers'
        if self.crossing and not int(d.qualified_rst.value):
            assert int(d.mem_last.value) == int(self.total % 4 == 3), ('phase', self.total)
        return accepted

    async def operation(self, op):
        before = len(self.responses)
        deadline = self.cycle + 100
        while not await self.step(op, valid=True):
            assert self.cycle < deadline
        while not int(self.d.idle.value) or (self.crossing and not op.write and len(self.responses) == before):
            await self.step()
            assert self.cycle < deadline
        assert len(self.responses) == before + int(not op.write)
        return None if op.write else self.responses[-1]


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def fast_io_timing(d):
    assert int(os.environ['DV_CLOCK_HZ']) == 100_000_000
    d.clk.value = 1
    d.rst.value = 1
    d.device_data.value = POISON
    d.device_drive.value = 1
    d.request_valid.value = 0
    await Timer(100, unit='ps')
    driver = Driver(d)
    for _ in range(4):
        await driver.step(reset=True)
    while not int(d.request_ready.value):
        await driver.step()
        assert driver.cycle < 20200
    assert driver.first_pre == 20000
    assert driver.model.init == [2] + [1] * 8 + [0]
    for n, address in enumerate(addresses()):
        value = pattern(n)
        await driver.operation(Operation(address, True, value))
        assert await driver.operation(Operation(address)) == value, ('capture', address)
    value = pattern(0)
    await driver.operation(Operation(0, True, value))
    for lane in range(16):
        replacement = pattern(50 + lane)
        await driver.operation(Operation(0, True, replacement, 1 << lane))
        value = (value & ~(255 << (lane * 8))) | (replacement & (255 << (lane * 8)))
        assert await driver.operation(Operation(0)) == value, ('lane', lane)
    for n in range(240):
        await driver.operation(Operation((n % 4) << 24, True, pattern(n)))
    assert len(driver.model.refresh) >= 3
    assert driver.model.write_beats == driver.model.write_commands * 4
    d._log.info('PASS CL+1 fast IO, max setup/min next-beat hold, lanes/banks/refresh; cycles=%d', driver.cycle)


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def fast_crossing_timing(d):
    d.clk_cpu.value = 1
    d.clk.value = 1
    d.rst.value = 1
    d.device_data.value = POISON
    d.device_drive.value = 1
    d.request_valid.value = 0
    d.quiesce.value = 0
    d.commit_pending.value = 0
    d.reset_commit.value = 0
    await Timer(100, unit='ps')
    driver = Driver(d)
    for _ in range(8): await driver.step(reset=True)
    while not int(d.request_ready.value):
        await driver.step()
        assert driver.total < 20300
    for n, address in enumerate(addresses()):
        value = pattern(n)
        await driver.operation(Operation(address, True, value))
        assert await driver.operation(Operation(address)) == value, ('crossing line', address)
        if n == 0:
            slow, fast, device, delivered = (driver.slow_read_edges[-1], driver.fast_read_edges[-1],
                                            driver.device_read_edges[-1], driver.slow_response_edges[-1])
            assert fast - slow == 40, ('mailbox take', slow, fast)
            assert device - fast == 27, ('registered READ launch plus device acceptance', fast, device)
            assert delivered - slow == 200, ('registered held delivery', slow, delivered)
            d._log.info('nominal read CPU accept=%dns fast take/ACT=%dns READ device=%dns held CPU delivery=%dns', slow,fast,device,delivered)
    value = pattern(0)
    await driver.operation(Operation(0, True, value))
    for lane in range(16):
        replacement = pattern(50 + lane)
        await driver.operation(Operation(0, True, replacement, 1 << lane))
        value = (value & ~(255 << (lane * 8))) | (replacement & (255 << (lane * 8)))
        assert await driver.operation(Operation(0)) == value, ('crossing lane', lane)
    for n in range(80):
        await driver.operation(Operation((n % 4) << 24, True, pattern(n)))
    # Keep valid asserted through credit stalls and across alternating owners.
    # Each payload changes only after the slow acceptance, independently
    # scoreboarding one response per accepted read and exact pin command count.
    stream = []
    expected = []
    for n in range(32):
        address = ((n % 4) << 24) | ((n + 1) << 4)
        value = pattern(300 + n)
        stream.extend([Operation(address, True, value), Operation(address)])
        expected.append(value)
    initial_responses = len(driver.responses)
    initial_commands = driver.model.read_commands + driver.model.write_commands
    deadline = driver.total + 5000
    index = 0
    while index < len(stream):
        if await driver.step(stream[index], valid=True): index += 1
        assert driver.total < deadline
    while not int(d.idle.value) or len(driver.responses) < initial_responses + len(expected):
        await driver.step()
        assert driver.total < deadline
    assert driver.responses[initial_responses:] == expected
    assert driver.model.read_commands + driver.model.write_commands - initial_commands == len(stream)
    for _ in range(2400): await driver.step()
    assert len(driver.model.refresh) >= 3
    assert len(driver.responses) == driver.model.read_commands
    # The slow supervisor samples an OLD hold view, then emits its commit
    # for consumption at the next aligned edge. Never respond to a new view.
    while driver.total % 4: await driver.step()
    d.quiesce.value = 1
    d.commit_pending.value = 1
    deadline = driver.total + 1000
    while not (driver.total % 4 == 0 and driver.last_slow_safe and driver.cycle - driver.model.last_ref >= 650):
        await driver.step()
        assert driver.total < deadline
    d.reset_commit.value = 1
    d.commit_pending.value = 0
    for _ in range(4): await driver.step()
    driver.model.mode = None
    driver.model.init = []
    driver.model.powerup_cycles = driver.cycle + 1
    d.reset_commit.value = 0
    d.quiesce.value = 0
    before = driver.warm_completions
    deadline = driver.total + 400
    while driver.warm_completions == before:
        await driver.step()
        assert int(d.dram_cke.value), 'warm reset must retain CKE'
        assert driver.total < deadline
    assert driver.model.init == [2] + [1] * 8 + [0]
    for _ in range(16): await driver.step()
    assert driver.warm_completions == before + 1
    value = pattern(201)
    await driver.operation(Operation(0, True, value))
    assert await driver.operation(Operation(0)) == value
    # Cold reset during a physically accepted read, between clock edges.
    before_reads = driver.model.read_commands
    while not await driver.step(Operation(0), valid=True): pass
    deadline = driver.total + 100
    while driver.model.read_commands == before_reads:
        await driver.step()
        assert driver.total < deadline
    # Driver.step opens 100ps after an edge. Assertion is observed 200ps
    # later without moving the clock; the next step compensates this offset.
    d.rst.value = 1
    await Timer(200, unit='ps')
    assert int(d.qualified_rst.value) == 1
    assert int(d.dram_cke.value) == 0 and int(d.dram_cs_n.value) == 1
    assert int(d.io_drive.value) == 0
    assert int(d.response_valid.value) == 0 and int(d.request_ready.value) == 0
    driver.start_offset_ps = 300
    memory = driver.model.memory
    driver.model = Device(1,clock_hz=100_000_000)
    driver.model.memory = memory
    driver.cycle = 0
    driver.launch = POISON
    driver.responses = []
    for _ in range(8): await driver.step(reset=True)
    deadline = driver.total + 20200
    while not int(d.request_ready.value):
        await driver.step()
        assert driver.total < deadline
        assert not driver.responses, 'old-epoch response escaped reset'
    value = pattern(202)
    await driver.operation(Operation(0, True, value))
    assert await driver.operation(Operation(0)) == value
    assert driver.total <= 60000
    d._log.info('PASS controller-side crossing, warm REINIT, registered commit permission; register-qualified phase/credit/held responses, lanes/refresh; cycles=%d', driver.total)


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def capture_mutant_rejected(d):
    """The same physical oracle must reject early and late capture profiles."""
    d.clk.value = 1
    d.rst.value = 1
    d.device_data.value = POISON
    d.device_drive.value = 1
    d.request_valid.value = 0
    await Timer(100, unit='ps')
    driver = Driver(d, check_response_latency=False)
    for _ in range(4): await driver.step(reset=True)
    while not int(d.request_ready.value):
        await driver.step()
        assert driver.cycle < 20200
    expected = pattern(901)
    await driver.operation(Operation(0, True, expected))
    observed = await driver.operation(Operation(0))
    assert observed != expected, 'wrong capture edge unexpectedly preserved all four beats'
    d._log.info('PASS wrong-edge mutant rejected by independent pins: expected=%032x observed=%032x', expected, observed)


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def hold_budget_mutant_rejected(d):
    """Reject insufficient minimum propagation at the correct CL+1 edge."""
    d.clk.value = 1
    d.rst.value = 1
    d.device_data.value = POISON
    d.device_drive.value = 1
    d.request_valid.value = 0
    await Timer(100, unit='ps')
    driver = Driver(d, hold_before_capture=True)
    for _ in range(4): await driver.step(reset=True)
    while not int(d.request_ready.value):
        await driver.step()
        assert driver.cycle < 20200
    expected = pattern(902)
    await driver.operation(Operation(0, True, expected))
    observed = await driver.operation(Operation(0))
    assert observed != expected, 'unsafe next-beat minimum unexpectedly preserved the line'
    d._log.info('PASS min-hold mutant rejected at CL+1 with unchanged max-arrival/setup; observed=%032x', observed)


async def initialized_crossing(d):
    d.clk_cpu.value = 1
    d.clk.value = 1
    d.rst.value = 1
    d.device_data.value = POISON
    d.device_drive.value = 1
    d.request_valid.value = 0
    d.quiesce.value = 0
    d.commit_pending.value = 0
    d.reset_commit.value = 0
    await Timer(100, unit='ps')
    driver = Driver(d)
    for _ in range(8): await driver.step(reset=True)
    while not int(d.request_ready.value):
        await driver.step()
        assert driver.total < 20300
    while driver.total % 4: await driver.step()
    return driver


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def crossing_peer_error(d):
    """Deliberately fail the unchanged owner or held-completion assertion."""
    driver = await initialized_crossing(d)
    d.quiesce.value = 1
    for _ in range(8): await driver.step()
    raise AssertionError('injected peer violation escaped the RTL assertion')


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def crossing_stale_credit(d):
    driver = await initialized_crossing(d)
    # Withdraw peer readiness after the aligned credit view was installed.
    # The slow mailbox may admit one request, retaining its registered payload
    # while the fast peer stalls. It must not grant a second slot from stale credit.
    d.commit_pending.value = 1
    operation = Operation(0,True,pattern(903))
    initial_commands = driver.model.write_commands
    admissions = 0
    for _ in range(24): admissions += int(await driver.step(operation,valid=True))
    assert admissions == 1
    assert not int(d.request_ready.value)
    assert driver.model.write_commands == initial_commands
    d.commit_pending.value = 0
    deadline = driver.total + 100
    while not int(d.idle.value):
        await driver.step()
        assert driver.total < deadline
    assert driver.model.write_commands == initial_commands + 1
    assert await driver.operation(Operation(0)) == operation.data
    d._log.info('PASS stale credit: one slow admission, stable pending payload, one physical take after readiness returns')


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def crossing_held_view_error(d):
    """The first pulse lands aligned; a second arrives before CPU delivery."""
    driver = await initialized_crossing(d)
    while driver.total % 4 != 3: await driver.step()
    d.quiesce.value = 1
    await driver.step()  # first completion loads the aligned hold directly
    assert int(d.reinit_done.value) == 1
    await driver.step()  # next fast edge must reject before slow delivery
    raise AssertionError('held-view overrun escaped the next-edge assertion')


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def crossing_bench_drain(d):
    """An idle engine cannot retire a pending mailbox or held read response."""
    driver = await initialized_crossing(d)
    for _ in range(8):
        await driver.step()
    assert int(d.crossing_drained.value)
    # FAULT_KIND3 withdraws peer readiness after its old credit was installed.
    d.commit_pending.value = 1
    operation = Operation(0, True, pattern(628))
    admitted = False
    for _ in range(24):
        admitted |= await driver.step(operation, valid=not admitted)
        if admitted:
            assert not int(d.crossing_drained.value), "pending mailbox reported drained"
    assert admitted and driver.model.write_commands == 0
    d.commit_pending.value = 0
    for _ in range(100):
        await driver.step()
        if int(d.crossing_drained.value):
            break
    else:
        raise AssertionError('write completion never drained')
    assert driver.model.write_commands == 1
    before = len(driver.responses)
    while not await driver.step(Operation(0), valid=True):
        assert driver.total < 21000
    # The read remains old-epoch work until the CPU consumes its held view.
    saw_response = False
    for _ in range(100):
        if int(d.response_valid.value):
            saw_response = True
            assert not int(d.crossing_drained.value), "held response reported drained"
        await driver.step()
        if int(d.crossing_drained.value):
            assert len(driver.responses) == before + 1
            break
    else:
        raise AssertionError('read completion never drained')
    assert saw_response and driver.responses[-1] == operation.data
    # Park exactly at a physical refresh boundary, retain the SDRAM contents,
    # then release quiesce before waiting for readiness (no reset_commit).
    refreshes = len(driver.model.refresh)
    while len(driver.model.refresh) == refreshes:
        await driver.step()
        assert driver.total < 23000
    d.quiesce.value = 1
    d.commit_pending.value = 1
    for _ in range(100):
        await driver.step()
        if int(d.memory_safe.value):
            break
    else:
        raise AssertionError('refresh-boundary SAFE_HOLD never arrived')
    assert int(d.crossing_drained.value)
    d.quiesce.value = 0
    d.commit_pending.value = 0
    for _ in range(100):
        await driver.step()
        if int(d.request_ready.value):
            break
    else:
        raise AssertionError('SAFE_HOLD exit waited on quiesce-blocked readiness')
    assert await driver.operation(Operation(0)) == operation.data
    assert driver.warm_completions == 0, 'bench park unexpectedly reinitialized SDRAM'
