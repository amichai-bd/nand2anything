"""Two architectural cold-reset images; not whole-SoC warm restart evidence."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import FallingEdge,RisingEdge,ReadOnly,Timer
from .linux_driver import initialize,load_hex,retire
from .reset_reservation_program import images
from .reset_reservation_oracle import check_boundary,check_records

def boundary(dut):
    return dict(rst=int(dut.rst.value),rst_func=int(dut.rst_func.value),
                count=int(dut.retire_count.value),tail=int(dut.retire_tail.value),
                reservation=int(dut.warm_live.value)&1)

async def capture_reset(dut):
    rows=[]
    for _ in range(2):
        await RisingEdge(dut.clk);await ReadOnly()
        rows.append(boundary(dut))
    return rows

async def run_image(dut,stop):
    records=[]
    for cycle in range(26490):
        await FallingEdge(dut.clk);await Timer(1,unit='ns');await ReadOnly()
        before=int(dut.retire_count.value)
        r=retire(dut) if int(dut.retire_valid.value) else None
        await RisingEdge(dut.clk);await ReadOnly()
        assert int(dut.retire_count.value)==before+(r is not None)
        if r is not None:
            assert not r['trap'],r
            records.append((cycle,r))
            if r['pc']==stop:return cycle+1,records
    raise AssertionError('reservation reset image exceeded26500-cycle allowance')

@cocotb.test(timeout_time=2120,timeout_unit='us')
async def canonical_reset_reservation(dut):
    assert (int(os.environ['DV_MAX_CYCLES']),int(os.environ['DV_CLOCK_HZ']),
            int(os.environ['DV_SEED']))==(53000,25000000,85)
    pair,names=images()
    paths=[]
    for label,words in zip(('prior-lr','after-reset'),pair):
        path=Path(label+'.hex')
        assert not path.exists()
        path.write_text('@0\n'+''.join(f'{word:08x}\n' for word in words))
        paths.append(path)
    await initialize(dut)
    await load_hex(dut,paths[0])
    first_cycles,first=await run_image(dut,names['lr_before'])
    prior=boundary(dut)
    # No signature store or trap between the retired LR and cold reset.
    # The existing loader holds actual rst through two host rising edges.
    watch=cocotb.start_soon(capture_reset(dut))
    await load_hex(dut,paths[1])
    active=await watch
    await Timer(1,unit='ns');await ReadOnly()
    released=boundary(dut)
    check_boundary(prior,active,released)
    second_cycles,second=await run_image(dut,names['stop'])
    record=dict(seed=85,cycles=[first_cycles,second_cycles],prior=prior,
                reset_edges=active,released=released,first=first,second=second)
    Path('reset-reservation.json').write_text(json.dumps(record,indent=2)+'\n')
    result=check_records(first,second)
    Path('reset-reservation-witness.json').write_text(json.dumps(result,indent=2)+'\n')
    dut._log.info('RESET_RESERVATION PASS seed=85 images=2 cycles=%d/%d prior_lr=7 failed_sc=nonzero fresh_sc=0 readback=27 stores=1',
                  first_cycles,second_cycles)
