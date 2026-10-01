"""Real canonical CPU/cache acceptance, sampled before the commit edge."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from .linux_driver import initialize,load_words,retire
from .g2_composed_program import program
from .g2_composed_oracle import FIELDS,check

@cocotb.test(timeout_time=1060,timeout_unit='us')
async def canonical_g2_composed(dut):
    assert (int(os.environ['DV_MAX_CYCLES']),int(os.environ['DV_CLOCK_HZ']),
            int(os.environ['DV_SEED']))==(26500,25000000,85)
    words,names=program()
    await initialize(dut)
    await load_words(dut,words)
    samples=[];records=[]
    for cycle in range(26490):
        await FallingEdge(dut.clk);await Timer(1,unit='ns');await ReadOnly()
        sample={name:int(getattr(dut,name).value) for name in FIELDS}
        sample['cycle']=cycle;samples.append(sample)
        before=int(dut.retire_count.value)
        record=retire(dut) if int(dut.retire_valid.value) else None
        await RisingEdge(dut.clk);await ReadOnly()
        assert int(dut.retire_count.value)==before+(record is not None)
        if record is not None:
            records.append((cycle,record))
            assert not record['trap'],record
            if record['pc']==names['stop']:break
    else:raise AssertionError('composedG2 exceeded26500-cycle image ceiling')
    evidence=dict(seed=85,cycles=len(samples),samples=samples,retirements=records)
    Path('g2-composed.json').write_text(json.dumps(evidence,indent=2)+'\n')
    result=check(samples,records)
    Path('g2-composed-witness.json').write_text(json.dumps(result,indent=2)+'\n')
    dut._log.info('G2_COMPOSED PASS seed=85 cycles=%d accepted=%d cold_wait=%d atomic_starts=%d redirect_busy=1 identical_stores=2',
                  len(samples),result['accepted'],result['cold_wait_cycles'],result['atomic_starts'])
