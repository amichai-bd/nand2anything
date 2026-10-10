"""Directed DV of the telemetry primitives and the exclusive CPI classifier.

Owner: wiki/src/nand2linux/perf/DV.md "Monitor DV". n2l_perf_unit_fixture
exposes every monitor input as a port. Stimulus is generated here (seeded by
DV_SEED); expectations come from independent Python reference counting of the
same stimulus, never from the SV implementation. The CPI scenarios drive a
reference six-stage slot model whose stalls, holds and redirects have
hand-derived bubble costs (a k-cycle fetch stall is k front-end cycles, a
branch redirect two redirect cycles, and so on).
"""
import os
import random
from collections import Counter, defaultdict
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from src.nand2linux.tools.n2l_perf_report import parse_counters


def seed():
    return int(os.environ.get('DV_SEED', '221'))


async def reset(dut):
    await FallingEdge(dut.clk)
    for name in ('en', 'phase', 'dump', 'count_inc', 'hist_valid', 'hist_value', 'burst_cond', 'hs_valid',
                 'hs_ready', 'occupancy', 'bank_inc', 'recent_push', 'recent_line'):
        getattr(dut, name).value = 0
    cpi_idle(dut)
    dut.rst.value = 1
    await Timer(100, unit='ns')
    await FallingEdge(dut.clk)
    dut.rst.value = 0


def cpi_idle(dut):
    for name in ('valid_Q100H', 'fetch_advance_Q100H', 'fetch_redirect_Q100H', 'redirect_Q100H',
                 'fetch_xlate_ready_Q100H', 'imem_ready_Q101H', 'debug_halt_req', 'ic_bypass', 'ic_inv_busy',
                 'ic_fetch_line', 'ic_owner_state0', 'ic_owner_state1', 'ic_owner_line0', 'ic_owner_line1',
                 'instruction_valid_Q101H', 'ctrl_valid_q_Q102H', 'ctrl_valid_q_Q103H', 'ctrl_valid_Q104H',
                 'ctrl_valid_Q105H', 'ready_Q101H', 'advance_Q102H', 'next_ctrl_valid_Q103H', 'pipe_hold',
                 'debug_halt_ack', 'store_quota_hold', 'flush_Q101H', 'branch_taken_Q102H',
                 'refetch_redirect_Q102H', 'trap_redirect_Q102H', 'replay_flush', 'replay_Q104H', 'hint_miss',
                 'q103_replay', 'q103_replay_miss', 'load_use_hazard_Q102H', 'csr_counter_hazard_Q102H',
                 'irq_settle_hazard_Q102H', 'guard_hazard_Q102H', 'muldiv_stall_Q102H', 'walk_hold_Q102H',
                 'mmu_stall_Q102H', 'atomic_stall_Q102H', 'dmem_stall_Q102H', 'wfi_stall_Q102H',
                 'retire_trap_Q105H', 'fe_sub', 'admit_sub', 'dmiss_sub', 'fe_admit_sub', 'fe_l1_sub',
                 'itlb_sub', 'dwalk_sub', 'held_sub'):
        getattr(dut, name).value = 0


async def dump(dut):
    await FallingEdge(dut.clk)
    dut.dump.value = 1
    await FallingEdge(dut.clk)
    dut.dump.value = 0
    for _ in range(6):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.dumped.value):
            return parse_counters(Path('perf_counters.txt').read_text())
    raise AssertionError('dump did not complete')


def lin_bin(value, bins):
    return min(value, bins - 1)


def log2_bin(value, bins):
    return min(value.bit_length(), bins - 1)


async def primitives_exact(dut):
    """Counters, histograms, runs, handshakes, occupancy and banks count exactly per phase."""
    rng = random.Random(seed())
    cocotb.log.info('primitives seed=%d', seed())
    await reset(dut)
    expect = defaultdict(Counter)           # name -> phase -> count
    lin = defaultdict(Counter)
    log2 = defaultdict(Counter)
    hist_sum = Counter()
    hist_max = Counter()
    occ = defaultdict(Counter)
    runs = defaultdict(Counter)
    open_run = 0
    recent = []
    last_pushed = None
    cycles = 800
    for cycle in range(cycles):
        # Phase changes every cycle in one stretch: no loss or double count at boundaries.
        phase = 3 if 300 <= cycle < 340 and cycle % 2 else (1 if cycle >= 400 else 0)
        en = not (500 <= cycle < 520)
        stim = {
            'count_inc': rng.random() < 0.3, 'hist_valid': rng.random() < 0.5,
            'hist_value': rng.choice([0, 1, 2, 3, 4, 5, 6, 100, 1 << 20, (1 << 32) - 1]),
            'burst_cond': rng.random() < 0.6, 'hs_valid': rng.random() < 0.6, 'hs_ready': rng.random() < 0.5,
            'occupancy': rng.randrange(0, 6), 'bank_inc': rng.randrange(0, 8),
            'recent_push': rng.random() < 0.4, 'recent_line': rng.randrange(0, 8),
        }
        await FallingEdge(dut.clk)
        dut.en.value = int(en)
        dut.phase.value = phase
        for name, value in stim.items():
            getattr(dut, name).value = int(value)
        await ReadOnly()
        # Combinational recent-line outputs against the reference history.
        if stim['recent_push']:
            hit = stim['recent_line'] in recent[-4:]
            seq = last_pushed is not None and stim['recent_line'] == last_pushed + 1
            assert int(dut.recent_hit.value) == hit and int(dut.recent_seq.value) == seq, f'recent cycle {cycle}'
            recent.append(stim['recent_line'])
            last_pushed = stim['recent_line']
        if en:
            assert int(dut.burst_run.value) == (open_run + 1 if stim['burst_cond'] else 0)
        if not en:
            open_run = 0
            continue
        if stim['count_inc']:
            expect['u.count'][phase] += 1
        if stim['hist_valid']:
            value = stim['hist_value']
            lin[phase][lin_bin(value, 6)] += 1
            log2[phase][log2_bin(value, 33)] += 1
            hist_sum[phase] += value
            hist_max[phase] = max(hist_max[phase], value)
        if stim['burst_cond']:
            expect['u.burst.cycles'][phase] += 1
            if open_run == 0:
                expect['u.burst.runs'][phase] += 1
            open_run += 1
        elif open_run:
            runs[phase][log2_bin(open_run, 33)] += 1
            open_run = 0
        v, r = stim['hs_valid'], stim['hs_ready']
        expect['u.hs.valid'][phase] += v
        expect['u.hs.accept'][phase] += v and r
        expect['u.hs.ready_idle'][phase] += (not v) and r
        expect['u.hs.blocked.cycles'][phase] += v and not r
        occ[phase][lin_bin(stim['occupancy'], 6)] += 1
        expect['u.occ.full.cycles'][phase] += stim['occupancy'] >= 4
        for bit, name in enumerate(('u.bank.a', 'u.bank.b', 'u.bank.c')):
            expect[name][phase] += (stim['bank_inc'] >> bit) & 1
    await FallingEdge(dut.clk)
    dut.burst_cond.value = 0
    dut.en.value = 0
    raw = await dump(dut)
    for name, phases in expect.items():
        for phase, value in phases.items():
            got = raw.counters.get(name, {}).get(phase, 0)
            assert got == value, f'{name} phase {phase}: {got} != {value}'
    for phase in occ:
        assert dict(raw.hist['u.occ.occ'][phase]) == {k: v for k, v in occ[phase].items() if v}, f'occ phase {phase}'
        # Every enabled cycle is exactly one occupancy sample.
        assert raw.hist_stats['u.occ.occ'][phase][0] == sum(occ[phase].values())
    for phase in lin:
        assert dict(raw.hist['u.lin'][phase]) == {k: v for k, v in lin[phase].items() if v}, f'lin phase {phase}'
        assert dict(raw.hist['u.log2'][phase]) == {k: v for k, v in log2[phase].items() if v}, f'log2 {phase}'
        assert raw.hist_stats['u.lin'][phase][1:] == [hist_sum[phase], hist_max[phase]]
    for phase in runs:
        assert dict(raw.hist['u.burst.len'][phase]) == {k: v for k, v in runs[phase].items() if v}
    assert raw.hist_kind['u.lin'] == ('lin', 6) and raw.hist_kind['u.log2'] == ('log2', 33)
    total = sum(sum(c.values()) for c in occ.values())
    assert total == cycles - 20, 'occupancy samples must equal enabled cycles'


class SlotModel:
    """Reference six-stage slot-valid model with the n2l_ctrl update rules."""

    STALLS = {'load_use': 'load_use_hazard_Q102H', 'muldiv': 'muldiv_stall_Q102H',
              'walk': 'walk_hold_Q102H', 'admit': 'dmem_stall_Q102H', 'csr': 'csr_counter_hazard_Q102H',
              'atomic': 'atomic_stall_Q102H', 'wfi': 'wfi_stall_Q102H'}
    REDIRECTS = {'branch': 'branch_taken_Q102H', 'trap': 'trap_redirect_Q102H',
                 'refetch': 'refetch_redirect_Q102H'}

    def __init__(self):
        self.v = [0, 0, 0, 0, 0]       # Q101..Q105

    def drive(self, dut, event, corrupt=False):
        cpi_idle(dut)
        v101, v102, v103, v104, v105 = self.v
        hold = event.get('hold')
        pipe_hold = hold is not None
        stall = event.get('stall') if v102 and not pipe_hold else None
        redirect = event.get('redirect') if v102 and not pipe_hold and not stall else None
        halt = hold == 'halt'
        ready101 = not pipe_hold and not stall
        fetch_cause = event.get('fetch')
        fetch_ok = fetch_cause is None
        fetch_advance = ready101 and not halt and fetch_ok and not redirect
        dut.valid_Q100H.value = 1
        dut.fetch_xlate_ready_Q100H.value = int(fetch_cause != 'itlb')
        dut.imem_ready_Q101H.value = int(fetch_cause not in ('l1', 'mem'))
        dut.ic_fetch_line.value = 5
        if fetch_cause in ('l1', 'mem'):
            dut.ic_owner_state0.value = 1 if fetch_cause == 'l1' else 5
            dut.ic_owner_line0.value = 5
            dut.fe_sub.value = event.get('fe_sub', 0)
            dut.fe_l1_sub.value = event.get('fe_l1_sub', 0)
        dut.itlb_sub.value = event.get('itlb_sub', 0)
        dut.debug_halt_req.value = int(halt)
        dut.debug_halt_ack.value = int(halt)
        dut.store_quota_hold.value = int(hold == 'quota')
        dut.pipe_hold.value = int(pipe_hold)
        dut.dmiss_sub.value = event.get('dmiss_sub', 0)
        if stall:
            getattr(dut, self.STALLS[stall]).value = 1
            dut.admit_sub.value = event.get('admit_sub', 0)
            dut.dwalk_sub.value = event.get('dwalk_sub', 0)
        if redirect:
            getattr(dut, self.REDIRECTS[redirect]).value = 1
            dut.flush_Q101H.value = 1
            dut.fetch_redirect_Q100H.value = 1
            dut.redirect_Q100H.value = 1
        dut.ready_Q101H.value = int(ready101)
        dut.advance_Q102H.value = int(ready101)
        dut.fetch_advance_Q100H.value = int(fetch_advance)
        dut.next_ctrl_valid_Q103H.value = int(bool(v102 and not stall))
        dut.instruction_valid_Q101H.value = v101
        dut.ctrl_valid_q_Q102H.value = v102
        dut.ctrl_valid_q_Q103H.value = v103
        dut.ctrl_valid_Q104H.value = int(v104 ^ corrupt)
        dut.ctrl_valid_Q105H.value = v105
        # Next state, exactly the RTL enables (decode_reset wins over ready).
        n101 = 0 if redirect else (int(fetch_advance) if ready101 else v101)
        n102 = int(bool(v101 and not redirect)) if ready101 else v102
        if pipe_hold:
            n103, n104, n105 = v103, v104, v105
        else:
            n103, n104, n105 = int(bool(v102 and not stall)), v103, v104
        self.v = [n101, n102, n103, n104, n105]


CPI_EVENTS = [
    ('steady', [{}] * 30, {}),
    ('fetch_l1_stall', [{'fetch': 'l1'}] * 5 + [{}] * 10, {'CPI_FE_L1': 5}),
    ('fetch_mem_stall', [{'fetch': 'mem', 'fe_sub': 5}] * 7 + [{}] * 10, {'CPI_FE_MEM': 7}),
    ('itlb_walk', [{'fetch': 'itlb'}] * 4 + [{}] * 10, {'CPI_XLATE_ITLB': 4}),
    ('branch', [{'redirect': 'branch'}] + [{}] * 10, {'CPI_REDIRECT_BRANCH': 2}),
    ('trap_redirect', [{'redirect': 'trap'}] + [{}] * 10, {'CPI_REDIRECT_TRAP': 2}),
    ('refetch', [{'redirect': 'refetch'}] + [{}] * 10, {'CPI_REDIRECT_REFETCH': 2}),
    ('load_use', [{'stall': 'load_use'}] * 3 + [{}] * 10, {'CPI_LOAD_USE': 3}),
    ('muldiv', [{'stall': 'muldiv'}] * 6 + [{}] * 10, {'CPI_MULDIV': 6}),
    ('data_walk', [{'stall': 'walk'}] * 4 + [{}] * 10, {'CPI_XLATE_DWALK': 4}),
    ('admission', [{'stall': 'admit', 'admit_sub': 2}] * 5 + [{}] * 10, {'CPI_MEM_ADMIT': 5}),
    ('csr_serialize', [{'stall': 'csr'}] * 2 + [{}] * 10, {'CPI_SERIAL_CSR': 2}),
    ('dcache_miss', [{'hold': 'dmiss', 'dmiss_sub': 5}] * 9 + [{}] * 10, {'CPI_DCACHE_MISS': 9}),
    ('store_quota', [{'hold': 'quota'}] * 3 + [{}] * 10, {'CPI_STORE_QUOTA': 3}),
    ('halt', [{'hold': 'halt'}] * 4 + [{}] * 10, {'CPI_HALTED': 4}),
    ('stall_then_hold', [{'stall': 'load_use'}] * 2 + [{'hold': 'dmiss'}] * 3 + [{}] * 10,
     {'CPI_LOAD_USE': 2, 'CPI_DCACHE_MISS': 3}),
]


async def cpi_exclusive_classes(dut):
    """Every cycle has exactly one class; directed events cost their hand-derived cycles."""
    await reset(dut)
    model = SlotModel()
    expected = Counter()
    cycles = 0
    # Fill the pipeline: the first cycles before any instruction are STARTUP.
    schedule = [{}] * 10
    for _name, events, cost in CPI_EVENTS:
        schedule += events
        expected.update(cost)
    for event in schedule:
        await FallingEdge(dut.clk)
        model.drive(dut, event)
        dut.en.value = 1
        dut.phase.value = CPI_PHASE        # a bank no other check uses
        cycles += 1
    await FallingEdge(dut.clk)
    dut.en.value = 0
    raw = await dump(dut)
    got = {name[4:]: table.get(CPI_PHASE, 0) for name, table in raw.counters.items()
           if name.startswith('cpi.CPI_') and table.get(CPI_PHASE, 0)}
    assert int(dut.mismatches.value) == 0, 'tracker diverged from the reference slot model'
    assert sum(got.values()) == cycles, f'classes {sum(got.values())} != cycles {cycles}'
    for name, value in expected.items():
        assert got.get(name, 0) == value, f'{name}: {got.get(name, 0)} != {value}'
    # Only startup fill, retirement and the directed events appear.
    extra = {k: v for k, v in got.items() if k not in expected and k not in ('CPI_STARTUP', 'CPI_RETIRE')}
    assert not extra, f'unexpected classes {extra}'
    assert got['CPI_STARTUP'] <= 6, 'pipeline fill longer than the six stages'


async def cpi_causality_subtags(dut):
    """A bubble keeps the causality sub-tag captured when it was created."""
    await reset(dut)
    model = SlotModel()
    dut.en.value = 1
    seen = Counter()
    schedule = [{}] * 10 + [{'fetch': 'mem', 'fe_sub': 6}] * 3 + [{}] * 8 + \
        [{'stall': 'admit', 'admit_sub': 3}] * 2 + [{}] * 8 + [{'hold': 'dmiss', 'dmiss_sub': 4}] * 2 + [{}] * 8 + \
        [{'fetch': 'itlb', 'itlb_sub': 9}] * 3 + [{}] * 8 + [{'fetch': 'l1', 'fe_l1_sub': 1}] * 2 + [{}] * 8 + \
        [{'stall': 'walk', 'dwalk_sub': 6}] * 2 + [{}] * 8
    for event in schedule:
        await FallingEdge(dut.clk)
        model.drive(dut, event)
        await ReadOnly()
        seen[(int(dut.cycle_class.value), int(dut.cycle_sub.value))] += 1
    fe_l1, fe_mem, itlb, dwalk, mem_admit, dmiss = 3, 5, 9, 10, 14, 13
    assert seen[(fe_mem, 6)] == 3 and seen[(mem_admit, 3)] == 2 and seen[(dmiss, 4)] == 2, seen
    # The 4-bit walker and front-end sub-tags ride the same slots (#316)
    assert seen[(itlb, 9)] == 3 and seen[(fe_l1, 1)] == 2 and seen[(dwalk, 6)] == 2, seen


async def cpi_mismatch_detected(dut):
    """A slot-valid disagreement is counted: the self-check is live."""
    await reset(dut)
    model = SlotModel()
    dut.en.value = 1
    await ReadOnly()
    before = int(dut.mismatches.value)
    for index in range(30):
        await FallingEdge(dut.clk)
        model.drive(dut, {}, corrupt=(index == 20))
    await FallingEdge(dut.clk)
    dut.en.value = 0
    await ReadOnly()
    assert int(dut.mismatches.value) == before + 1


CPI_PHASE = 7


@cocotb.test()
async def perf_monitor(dut):
    """The monitor DV contract, in order (one registry testcase)."""
    for check in (primitives_exact, cpi_exclusive_classes, cpi_causality_subtags, cpi_mismatch_detected):
        cocotb.log.info('monitor check: %s', check.__name__)
        await check(dut)
