"""Bounded canonical execution of all retained arithmetic pairs; no compiler."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source

from .linux_driver import initialize, load_words, retire
from .canonical_m_vectors import (SEED, MAX_CYCLES, STARTUP, HALT, batches,
                                   expected, check_record, check_commit, check)


async def edge(dut, halt=None):
    if halt is not None:await launch_cpu_source(dut,halt=halt)
    await FallingEdge(dut.clk)
    await Timer(1, unit='ns')
    await ReadOnly()
    before, old_tail = int(dut.retire_count.value), int(dut.retire_tail.value)
    raw = retire(dut) if int(dut.retire_valid.value) else None
    if int(dut.halted.value):
        assert raw is None
    await RisingEdge(dut.clk)
    await ReadOnly()
    after = int(dut.retire_count.value)
    check_commit(before, after, old_tail, int(dut.retire_tail.value), raw)
    return raw, int(dut.halted.value), (before, after)


@cocotb.test(timeout_time=MAX_CYCLES * 40, timeout_unit='ns')
async def canonical_m_vectors(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, MAX_CYCLES, SEED)
    cases = []
    total = 0
    try:
        await initialize(dut)
        for batch in batches():
            case = dict(start=batch['start'], records=[], commits=[], drain=[], passed=False)
            cases.append(case)
            await load_words(dut, batch['words'])
            wanted = expected(batch['words'])
            first = None
            used = 0
            for cycle in range(STARTUP + batch['execution']):
                raw, _, counts = await edge(dut)
                used += 1
                case['cycles'] = used
                if first is None:
                    assert cycle < STARTUP
                else:
                    assert cycle - first < batch['execution']
                if raw is None:
                    continue
                if first is None:
                    first = cycle
                check_record(raw, wanted[len(case['records'])])
                case['records'].append(raw)
                case['commits'].append(dict(cycle=used, counts=counts))
                if len(case['records']) == len(wanted):
                    break
            else:
                raise AssertionError('M batch completion bound')
            for _ in range(HALT):
                raw, halted, counts = await edge(dut, halt=1)
                used += 1
                case['cycles'] = used
                if raw is not None:
                    check_record(raw, wanted[-1])
                    case['drain'].append(dict(raw=raw, counts=counts))
                if halted:
                    break
            else:
                raise AssertionError('M batch halt bound')
            assert used < batch['budget']
            case.update(cycles=used, first_retirement=first,
                        witness=check(case['records'], batch), passed=True)
            total += used
            assert total < MAX_CYCLES
        assert len(cases) == 9 and sum(c['witness']['pairs'] for c in cases) == 81
        dut._log.info('C6_M_VECTORS PASS seed=85 pairs=81 m_operations=729 batches=9 cycles=%d', total)
    finally:
        Path('canonical-m-vectors.json').write_text(json.dumps(dict(
            seed=SEED, cycles=sum(c.get('cycles', 0) for c in cases),
            max_cycles=MAX_CYCLES, cases=cases), indent=2) + '\n')
