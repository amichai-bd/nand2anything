"""Canonical execution of retained precise-trap/MRET/selfmod obligations."""
import json
import os
from pathlib import Path

import cocotb

from .linux_driver import initialize, load_words
from .test_canonical_baremetal import edge
from .canonical_trap_vectors import SEED, MAX_CYCLES, STARTUP, HALT, cases, expected, check_record, check_guard, check


@cocotb.test(timeout_time=MAX_CYCLES*40,timeout_unit='ns')
async def canonical_trap_vectors(dut):
    assert (int(os.environ['DV_CLOCK_HZ']),int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED']))==(25000000,MAX_CYCLES,SEED)
    records=[];total=0
    try:
        await initialize(dut)
        for case in cases():
            record=dict(name=case['name'],records=[],commits=[],drain=[],passed=False)
            records.append(record)
            await load_words(dut,case['words'])
            wanted=expected(case);first=None;used=0
            for cycle in range(STARTUP+case['execution']):
                raw,_,_,counts=await edge(dut);used+=1
                record['cycles']=used
                if first is None:assert cycle<STARTUP
                else:assert cycle-first<case['execution']
                if raw is None:continue
                if first is None:first=cycle
                check_record(raw,wanted[len(record['records'])][1])
                record['records'].append(raw)
                record['commits'].append(dict(cycle=used,counts=counts))
                if len(record['records'])==len(wanted):break
            else:raise AssertionError('trap program completion bound')
            for _ in range(HALT):
                raw,_,halted,counts=await edge(dut,halt=1);used+=1
                record['cycles']=used
                check_guard(raw,case)
                if raw is not None:record['drain'].append(dict(raw=raw,counts=counts))
                if halted:break
            else:raise AssertionError('trap program halt bound')
            assert used<case['budget']
            record.update(first_retirement=first,witness=check(record['records'],case),passed=True)
            total+=used;assert total<MAX_CYCLES
        assert len(records)==25
        dut._log.info('C6_TRAP_VECTORS PASS seed=85 cases=25 cycles=%d',total)
    finally:
        Path('canonical-trap-vectors.json').write_text(json.dumps(dict(seed=SEED,
            max_cycles=MAX_CYCLES,cycles=sum(c.get('cycles',0) for c in records),
            cases=records),indent=2)+'\n')
