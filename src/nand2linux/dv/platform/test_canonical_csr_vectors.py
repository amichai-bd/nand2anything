"""Canonical public-edge execution of retained CSR/counter/WARL programs."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source

from .linux_driver import initialize, load_words, retire
from .canonical_baremetal import check_commit
from .canonical_csr_vectors import CODE, SEED, MAX_CYCLES, STARTUP, HALT, cases, Oracle


async def edge(dut, *, first=False, halt=None):
    # load_words returns on the reset-deasserting falling edge. Do not skip the
    # first live rising edge: it is the explicit zero origin of mcycle.
    if halt is not None:await launch_cpu_source(dut,halt=halt)
    if not first:await FallingEdge(dut.clk)
    await Timer(1, unit='ns')
    await ReadOnly()
    assert not int(dut.rst.value) and not int(dut.rst_func.value)
    cycle = int(dut.cycles.value)
    before, old_tail = int(dut.retire_count.value), int(dut.retire_tail.value)
    raw = retire(dut) if int(dut.retire_valid.value) else None
    observation = int(dut.csr_observe.value)
    advance, request, trap = (bool(observation & (1<<bit)) for bit in (69,68,67))
    accept = ((observation>>32)&0xffffffff, observation&0xffffffff,
              (observation>>64)&7) if request else None
    if first:
        assert cycle == before == old_tail == 0 and raw is None
    if int(dut.halted.value):
        assert raw is None
    await RisingEdge(dut.clk)
    await ReadOnly()
    after, new_tail = int(dut.retire_count.value), int(dut.retire_tail.value)
    assert int(dut.cycles.value) == cycle + 1
    check_commit(before, after, old_tail, new_tail, raw)
    return dict(cycle=cycle, raw=raw, counts=[before, after],
                tails=[old_tail, new_tail], halted=int(dut.halted.value),
                accept=accept,advance=advance,trap=trap)


async def reset_witness(dut):
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    dut.halt.value = 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    witness = dict(reset=int(dut.rst_func.value), cycles=int(dut.cycles.value),
                   count=int(dut.retire_count.value), tail=int(dut.retire_tail.value))
    assert witness == dict(reset=1, cycles=0, count=0, tail=0)
    return witness


@cocotb.test(timeout_time=MAX_CYCLES * 40, timeout_unit='ns')
async def canonical_csr_vectors(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, MAX_CYCLES, SEED)
    observed = []
    total = 0
    try:
        await initialize(dut)
        for case in cases():
            record = dict(name=case['name'], records=[], drain=[], passed=False)
            observed.append(record)
            record['reset'] = await reset_witness(dut)
            await load_words(dut, case['words'])
            oracle = Oracle(case['words'])
            first_retirement = None
            for i in range(STARTUP + case['execution']):
                sample = await edge(dut, first=i == 0)
                oracle.tick(sample['cycle'], sample['raw'],accept=sample['accept'],
                            advance=sample['advance'],trap=sample['trap'])
                record['cycles'] = oracle.epoch.edge
                if first_retirement is None:
                    assert sample['cycle'] < STARTUP
                else:
                    assert sample['cycle'] - first_retirement < case['execution']
                if sample['raw'] is not None:
                    if first_retirement is None:
                        first_retirement = sample['cycle']
                    record['records'].append(sample)
                    if len(record['records']) == len(case['words']):
                        break
            else:
                raise AssertionError('CSR completion bound')
            for _ in range(HALT):
                sample = await edge(dut, halt=1)
                if sample['raw'] is not None:
                    assert sample['raw']['pc'] == CODE + 4 * (len(case['words']) - 1)
                    assert sample['raw']['instruction'] == 0x6f
                oracle.tick(sample['cycle'], sample['raw'],accept=sample['accept'],
                            advance=sample['advance'],trap=sample['trap'])
                record['cycles'] = oracle.epoch.edge
                record['drain'].append(sample)
                if sample['halted']:
                    break
            else:
                raise AssertionError('CSR halt bound')
            assert oracle.epoch.edge < case['budget']
            record.update(first_retirement=first_retirement, witness=oracle.summary(), passed=True)
            total += oracle.epoch.edge
            assert total < MAX_CYCLES
        assert len(observed) == 30
        dut._log.info('C6_CSR_VECTORS PASS seed=85 cases=30 cycles=%d', total)
    finally:
        Path('canonical-csr-vectors.json').write_text(json.dumps(dict(seed=SEED,
            max_cycles=MAX_CYCLES, cycles=sum(c.get('cycles', 0) for c in observed),
            cases=observed), indent=2) + '\n')
