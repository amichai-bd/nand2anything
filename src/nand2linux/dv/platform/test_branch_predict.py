"""Directed branch-prediction programs on the cached SoC (platform MAS "Branch
prediction"): every retirement against the reference, plus the trained
back-edge timing witness (branch_predict_vectors.py)."""
import json
import os
from pathlib import Path

import cocotb

from .linux_driver import initialize, load_hex
from .test_canonical_baremetal import edge
from .branch_predict_vectors import (SEED, MAX_CYCLES, STARTUP, HALT, cases, expected, hex_image,
                                     check_record, check_witness)


def check_guard(raw, case):
    if raw is not None:
        check_record(raw, dict(pc=case['guard'], instruction=0x6f, rf_write_en=0, mem_valid=0,
                               csr_valid=0, csr_write=0, trap=0, priv=3))


@cocotb.test(timeout_time=MAX_CYCLES * 40, timeout_unit='ns')
async def branch_predict(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, MAX_CYCLES, SEED)
    results = []
    total = 0
    try:
        await initialize(dut)
        for case in cases():
            record = dict(name=case['name'], retirements=0, passed=False)
            results.append(record)
            image = Path.cwd() / f"bp-{case['name']}.hex"
            image.write_text(hex_image(case))
            await load_hex(dut, image)
            wanted = expected(case)
            records, cycles, first, used = [], [], None, 0
            for cycle in range(STARTUP + case['execution']):
                raw, _, _, _ = await edge(dut)
                used += 1
                if first is None:
                    assert cycle < STARTUP, 'first retirement startup bound'
                else:
                    assert cycle - first < case['execution'], 'program completion bound'
                if raw is None:
                    continue
                if first is None:
                    first = cycle
                check_record(raw, wanted[len(records)][1])
                records.append(raw)
                cycles.append(used)
                if len(records) == len(wanted):
                    break
            else:
                raise AssertionError(f"{case['name']}: completion bound")
            for _ in range(HALT):
                raw, _, halted, _ = await edge(dut, halt=1)
                used += 1
                check_guard(raw, case)
                if halted:
                    break
            else:
                raise AssertionError(f"{case['name']}: halt bound")
            assert used < case['budget']
            record.update(retirements=len(records), traps=sum(r['trap'] for r in records),
                          cycles=used, witness=check_witness(case, records, cycles), passed=True)
            total += used
        assert total < MAX_CYCLES and all(r['passed'] for r in results) and len(results) == len(cases())
        dut._log.info('BRANCH_PREDICT PASS seed=%d cases=%d cycles=%d', SEED, len(results), total)
    finally:
        Path('branch-predict.json').write_text(json.dumps(dict(seed=SEED, max_cycles=MAX_CYCLES,
                                                               cases=results), indent=2) + '\n')
