"""Command-engine park, safe offer, commit/refresh exclusion and REINIT at the pins.

Oracle from the reset MAS ("Integration": engine row) and the registered
refresh-boundary contract, checked on n2l_sdram_warm_fixture's public ports:
- after the cold power-up the engine is ready (first IDLE) and refreshes;
- mem_quiesce parks it from IDLE: request_ready falls, refresh continues,
  memory_safe rises only while commit_pending is high and age + 2 < R, with
  R = REFRESH_DEADLINE - (tRC + 2), within the derived SAFE bound;
- a one-cycle reset_commit right after a sampled offer never coincides with a
  REFRESH command or a mandatory-refresh age, and starts REINIT: PRECHARGE ALL
  (A10), eight REFRESH commands, MODE with the package mode word, then
  reinit_done pulsing exactly once after MODE and engine_ready again;
  initialized is low from the commit until MODE and high from MODE on (it
  rises at MODE entry, before the tMRD wait), CKE stays high and CS# low
  throughout (no power-down, no reset of the engine); refresh_count does not
  count the REINIT refreshes (they run in the INIT_REFRESH phase);
- commit/refresh coincidence: pending raised below INTERVAL with the
  supervisor withholding its commit defers the optional refresh across
  [INTERVAL, R), the mandatory refresh issues at age R while the offer is
  withdrawn (age + 2 >= R), and the offer and the one-cycle commit follow it;
  the mandatory refresh precedes the commit, and no commit lands at age >= R;
- dropping mem_quiesce without a commit returns the engine to IDLE.
The same test runs on the 25 MHz simulation profile and the 12.5 MHz board
profile (n2l_sdram_warm_board_fixture); the profile is read back from ports.

Prepared and NOT yet run under Verilator; nothing here is RTL evidence.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

from src.nand2linux.dv.reset.warm_reset_block_model import SdramProfile, derive_bounds

CMD_REFRESH = 0b001
CMD_PRECHARGE = 0b010
CMD_MODE = 0b000
CMD_NOP = 0b111
INIT_REFRESHES = 8
CASES = 3
CASE_MARGIN = 88          # park, offer/commit, REINIT (38) and slack
ALIGN_MARGIN = 8          # age alignment waits for one periodic refresh: <= DEADLINE + 8 cycles


def cycle_budget(powerup, deadline):
    """Power-up and the cold chain, the initial age alignment, then three
    parked cases each bounded by three refresh deadlines (wait below
    INTERVAL, wait to the mandatory age R, one refresh) plus margin and its
    own re-alignment; asserted equal to the registry's max_cycles."""
    align = deadline + ALIGN_MARGIN
    return powerup + 64 + align + CASES * (3 * deadline + CASE_MARGIN + align)


async def registered_commit(dut, edge, drive):
    """Offer visible after N is sampled at N+1; engine consumes at N+2.

    Pending stays high through supervisor acceptance. Return the device command
    before consumption (possibly NOP); the following device edge sees REINIT P.
    """
    assert int(dut.memory_safe.value) == 1
    assert int(dut.commit_pending.value) == 1
    assert int(dut.reset_commit.value) == 0
    await edge()  # N+1 samples the previously visible, registered offer
    assert int(dut.commit_pending.value) == 1
    assert int(dut.reset_commit.value) == 0
    await drive(reset_commit=1, commit_pending=0)
    return await edge()  # N+2 consumes the registered commit


async def reinit_samples(first_command, edge):
    """Include consumption-cycle pins, then at most 63 further device samples."""
    yield first_command
    for _ in range(63):
        yield await edge()


def check_periodic_count(previous_count, previous_periodic_command, count):
    if previous_count is not None:
        assert count == (previous_count + int(previous_periodic_command)) & 0xffffffff, (
            'periodic count must advance once at the edge after its command',
            previous_count, previous_periodic_command, count)


async def before_optional_refresh(edge, sampled_age, interval):
    """Stop one cycle before the direct optional command, with a finite wait."""
    for _ in range(interval + 1):
        age = sampled_age()
        if age == interval - 1:
            return
        assert -1 <= age < interval - 1, ('missed optional pending boundary', age, interval)
        await edge()
    raise AssertionError('optional pending-boundary wait did not progress')


async def registered_drive(dut, period_ns, **values):
    """Emulate registered supervisor outputs, settled before the device edge."""
    assert int(get_sim_time(unit='ns')) % period_ns == 0, 'drive must follow host rising edge'
    await Timer(1, unit='ns')  # leave ReadOnly; still before DRAM_CLK rising
    for name, value in values.items():
        getattr(dut, name).value = int(value)


async def device_cycle(dut):
    """Capture physical pins at DRAM_CLK rising; check next host-edge count."""
    await FallingEdge(dut.clk)  # DRAM_CLK = ~clk
    await ReadOnly()
    sample = {name: int(getattr(dut, port).value) for name, port in (
        ('rst', 'rst'), ('cke', 'dram_cke'), ('cs_n', 'dram_cs_n'),
        ('address', 'dram_addr'), ('bank', 'dram_ba'),
        ('initialized', 'initialized'), ('reinit_done', 'reinit_done'),
        ('reset_commit', 'reset_commit'), ('commit_pending', 'commit_pending'),
        ('refresh_count', 'refresh_count'))}
    sample['command'] = None if sample['cs_n'] else (
        (int(dut.dram_ras_n.value) << 2) | (int(dut.dram_cas_n.value) << 1) |
        int(dut.dram_we_n.value))
    await RisingEdge(dut.clk)
    await ReadOnly()
    if sample['rst']:
        assert int(dut.refresh_count.value) == 0
    else:
        check_periodic_count(sample['refresh_count'],
                             sample['command'] == CMD_REFRESH and bool(sample['initialized']),
                             int(dut.refresh_count.value))
    return sample


def reinit_command(sample, mode_value):
    """Decode only the command/address captured together at the device edge."""
    if sample['command'] == CMD_PRECHARGE:
        assert sample['address'] & (1 << 10), 'REINIT precharge is not PRECHARGE ALL'
        return 'P'
    if sample['command'] == CMD_REFRESH:
        return 'R'
    if sample['command'] == CMD_MODE:
        assert sample['address'] == mode_value and sample['bank'] == 0
        return 'M'
    assert sample['command'] == CMD_NOP, 'unexpected REINIT device command'
    return None


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def sdram_warm_engine(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    period_ns = 1_000_000_000 // clock_hz
    dut.rst.value = 1
    dut.mem_quiesce.value = 0
    dut.commit_pending.value = 0
    dut.reset_commit.value = 0
    dut.clk.value = 0
    cocotb.start_soon(Clock(dut.clk, period_ns, unit="ns").start())
    await RisingEdge(dut.clk)
    await ReadOnly()
    interval = int(dut.refresh_interval_o.value)
    deadline = int(dut.refresh_deadline_o.value)
    trc = int(dut.trc_o.value)
    powerup = int(dut.powerup_o.value)
    mode_value = int(dut.mode_value_o.value)
    R = deadline - (trc + 2)
    profile = SdramProfile(refresh_interval=interval, refresh_deadline=deadline, read_capture=2, trc=trc)
    bounds = derive_bounds(profile)
    budget = cycle_budget(powerup, deadline)
    cocotb.log.info("sdram_warm_engine seed=%d clock_hz=%d profile=%d/%d R=%d budget=%d max_cycles=%d",
                    seed, clock_hz, interval, deadline, R, budget, max_cycles)
    assert max_cycles == budget, (max_cycles, budget)
    assert (interval, deadline) in ((160, 195), (62, 97)), (interval, deadline)

    cycles = 0
    age = None            # post-host-edge age; zero after consuming REFRESH
    last_refresh_age = None  # refresh_age in the cycle the last REFRESH command was on the pins
    refresh_seen = 0      # REFRESH commands decoded at the pins since power-up
    cke_low = False
    pin_sample = {}

    async def edge():
        """One device edge and following host edge, with separate observations."""
        nonlocal cycles, age, refresh_seen, cke_low, last_refresh_age
        nonlocal pin_sample
        cycles += 1
        assert cycles <= max_cycles, f"cycle budget exceeded: {cycles}>{max_cycles}"
        pin_sample = await device_cycle(dut)
        pin_sample['age'] = age
        if pin_sample['rst'] == 0 and pin_sample['cke'] == 0:
            cke_low = True
        cmd = pin_sample['command']
        if cmd == CMD_REFRESH:
            refresh_seen += 1
            last_refresh_age = age
            age = 0
        elif age is not None:
            age += 1
        return cmd

    async def drive(**values):
        await registered_drive(dut, period_ns, **values)

    # Cold power-up: initialized and ready, CS# low and CKE high from release
    await edge()
    await drive(rst=0)
    for _ in range(powerup + 64):
        await edge()
        if int(dut.engine_ready.value):
            break
    assert int(dut.engine_ready.value) == 1 and int(dut.initialized.value) == 1, "engine not ready after the cold chain"
    assert int(dut.dram_cs_n.value) == 0 and int(dut.dram_cke.value) == 1
    # align the age tracker on the first periodic refresh
    for _ in range(deadline + ALIGN_MARGIN):
        if await edge() == CMD_REFRESH:
            break
    assert age == 0, "no periodic refresh observed"

    async def park_and_commit(*, pending_at_age, withhold_until_mandatory):
        """Park the engine, raise pending at the given age (below INTERVAL),
        optionally withhold the commit until the mandatory refresh at age R has
        issued, then take the next offer with a one-cycle commit and check
        REINIT at the pins."""
        nonlocal age, last_refresh_age
        assert pending_at_age < interval
        await drive(mem_quiesce=1)
        park_cycle = cycles
        await edge()
        for _ in range(4):
            if int(dut.request_ready.value) == 0 and int(dut.idle.value) == 0:
                break
            await edge()
        assert int(dut.request_ready.value) == 0, "parked engine still accepts requests"
        # wait for the requested age with pending low (an optional refresh may pass)
        while age < pending_at_age:
            await edge()
            assert int(dut.memory_safe.value) == 0, "offer without pending"
        await drive(commit_pending=1)
        pending_cycle = cycles
        mandatory_seen = 0
        offer_cycle = None
        for _ in range(3 * deadline):
            cmd = await edge()
            if cmd == CMD_REFRESH:
                # with pending high the only legal refresh is the mandatory one
                assert last_refresh_age >= R, f"refresh at age {last_refresh_age} < R while pending"
                mandatory_seen += 1
                assert int(dut.memory_safe.value) == 0, "offer on a refresh edge"
            if int(dut.memory_safe.value):
                assert age <= R - 2, f"offer visible at age {age} violates the margin"
                if withhold_until_mandatory and mandatory_seen == 0:
                    continue          # the supervisor does not commit yet
                offer_cycle = cycles
                break
        assert offer_cycle is not None, "no safe offer"
        if withhold_until_mandatory:
            assert mandatory_seen == 1, f"expected exactly one mandatory refresh before the commit, saw {mandatory_seen}"
        else:
            assert mandatory_seen == 0, "unexpected refresh before the offer"
            assert offer_cycle - park_cycle <= bounds["safe_bound"], "offer later than the derived SAFE bound"
        # Preserve the actual supervisor's registered offer-to-commit edge.
        cmd = await registered_commit(dut, edge, drive)
        assert cmd == CMD_NOP, "commit device cycle must not issue another command"
        assert pin_sample['reset_commit'] == 1 and pin_sample['commit_pending'] == 0
        assert int(dut.initialized.value) == 0, 'commit did not enter REINIT'
        assert pin_sample['age'] < R, f"commit at mandatory-refresh age {pin_sample['age']}"
        age = None  # REINIT starts a new refresh sequence; do not infer its age
        await drive(reset_commit=0, mem_quiesce=0)
        # REINIT at the pins: PRECHARGE ALL, eight REFRESH, MODE, tMRD, IDLE;
        # initialized low until MODE, high after; reinit_done once after MODE
        count_before = int(dut.refresh_count.value)
        seen = []
        done_pulses = 0
        mode_seen = False
        async for cmd in reinit_samples(cmd, edge):
            decoded = reinit_command(pin_sample, mode_value)
            if decoded is not None:
                seen.append(decoded)
            if decoded == 'M':
                mode_seen = True
            if not mode_seen:
                if not pin_sample['reset_commit']:
                    assert pin_sample['initialized'] == 0, "initialized high before MODE during REINIT"
                assert pin_sample['reinit_done'] == 0, "reinit_done before MODE"
            elif cmd != CMD_MODE:
                assert pin_sample['initialized'] == 1, "initialized low after MODE"
            if pin_sample['reinit_done']:
                done_pulses += 1
                assert mode_seen, "reinit_done before MODE"
            if done_pulses and int(dut.engine_ready.value):
                break
        assert seen == ["P"] + ["R"] * INIT_REFRESHES + ["M"], f"REINIT chain at the pins: {seen}"
        assert done_pulses == 1 and int(dut.engine_ready.value) == 1 and int(dut.initialized.value) == 1
        assert int(dut.refresh_count.value) == count_before, "REINIT (INIT_REFRESH phase) refreshes counted as periodic"
        assert int(dut.response_valid.value) == 0
        # the age tracker restarts from the last REINIT refresh; re-align on
        # the next periodic refresh
        age = None
        for _ in range(deadline + ALIGN_MARGIN):
            if await edge() == CMD_REFRESH:
                break
        assert age == 0

    # Case A: pending from the park; the offer arrives early and commits
    # without any refresh
    await park_and_commit(pending_at_age=0, withhold_until_mandatory=False)
    # Case B: commit/refresh coincidence. Pending raised below INTERVAL, the
    # supervisor withholds its commit: the optional refresh is deferred across
    # [INTERVAL, R), the mandatory refresh issues at age R with the offer
    # withdrawn, then the offer returns and the commit follows the refresh
    await park_and_commit(pending_at_age=max(interval - 4, 0), withhold_until_mandatory=True)
    # Case C: a pending-low parked refresh is emitted exactly at INTERVAL;
    # then hold pending across [INTERVAL, R) with no refresh and release the
    # park without a commit. edge() checks each command's next-edge count.
    await drive(mem_quiesce=1)
    for _ in range(4):
        await edge()
    for _ in range(deadline + ALIGN_MARGIN):
        if await edge() == CMD_REFRESH:
            break
    assert age == 0 and last_refresh_age == interval, 'missing or late optional parked refresh'
    await before_optional_refresh(edge, lambda: age, interval)
    await drive(commit_pending=1)
    for _ in range(R - 3 - age if R - 3 > age else 0):
        cmd = await edge()
        assert cmd != CMD_REFRESH, "optional refresh not deferred while pending"
    await drive(commit_pending=0, mem_quiesce=0)
    for _ in range(deadline):
        await edge()
        if int(dut.request_ready.value):
            break
    assert int(dut.request_ready.value) == 1 and int(dut.idle.value) == 1, "engine did not return to IDLE"
    assert int(dut.memory_safe.value) == 0
    assert not cke_low, "CKE was lowered"
    cocotb.log.info("sdram_warm_engine cycles=%d refreshes_seen=%d", cycles, refresh_seen)
