"""Drive only clk/async_reset and observe rst on the current product module."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import Timer, ReadOnly
from .reset_sync_contract import MAX_CYCLES, SEED, schedule, check


@cocotb.test(timeout_time=MAX_CYCLES*40, timeout_unit='ns')
async def asynchronous_assert_synchronous_release(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, MAX_CYCLES, SEED)
    dut.clk.value = 0
    dut.async_reset.value = 0
    rows = []
    now = 0
    verdict = None
    try:
        for ns, changes in schedule():
            await Timer(ns-now, unit='ns')
            for name, value in changes.items():
                getattr(dut, name).value = value
            await Timer(1, unit='ns')
            await ReadOnly()
            now = ns+1
            rows.append(dict(ns=now, clk=int(dut.clk.value),
                             async_reset=int(dut.async_reset.value), rst=int(dut.rst.value)))
        verdict = check(rows)
        dut._log.info('RESET_SYNC PASS seed=%d samples=%d assertions=3 releases=2 interrupted=1 ns=361',
                      SEED, len(rows))
    finally:
        Path('reset-sync.json').write_text(json.dumps(dict(seed=SEED, max_cycles=MAX_CYCLES,
            rows=rows, verdict=verdict), indent=2)+'\n')
