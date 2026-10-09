"""Literal program, committed architectural tuple and coherent held READ."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import FallingEdge,RisingEdge,ReadOnly,Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source
from .linux_driver import initialize,load_words,retire
from .canonical_baremetal import (program,expected,check,check_record,check_commit,
    check_guard,SIGNATURE_ADDRESS,STARTUP,EXECUTION,HALT,READ,MAX_CYCLES)

async def edge(dut,*,halt=None,command=None):
    updates={}
    if halt is not None:updates['halt']=halt
    if command is not None:
        updates.update(host_cmd=command,host_address=SIGNATURE_ADDRESS,host_mask=15,host_data=0)
    if updates:await launch_cpu_source(dut,**updates)
    await FallingEdge(dut.clk)
    await Timer(1,unit='ns');await ReadOnly()
    before=int(dut.retire_count.value);old_tail=int(dut.retire_tail.value)
    raw=retire(dut) if int(dut.retire_valid.value) else None
    response=(int(dut.host_status.value),int(dut.host_read_data.value))
    if int(dut.halted.value):assert raw is None
    await RisingEdge(dut.clk);await ReadOnly()
    after=int(dut.retire_count.value)
    check_commit(before,after,old_tail,int(dut.retire_tail.value),raw)
    return raw,response,int(dut.halted.value),[before,after]

@cocotb.test(timeout_time=MAX_CYCLES*40,timeout_unit='ns')
async def canonical_baremetal_soc(dut):
    assert (int(os.environ['DV_CLOCK_HZ']),int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED']))==(25000000,MAX_CYCLES,85)
    records=[];commits=[];drain=[];responses=[];cycles=0;first=None;result=None
    try:
        await initialize(dut);await load_words(dut,program())
        wanted=expected()
        for cycle in range(STARTUP+EXECUTION):
            raw,_,_,counts=await edge(dut);cycles+=1
            if first is None:assert cycle<STARTUP,'first retirement startup bound'
            else:assert cycle-first<EXECUTION,'instruction bound'
            if raw is None:continue
            if first is None:first=cycle
            check_record(raw,wanted[len(records)])
            records.append(raw);commits.append(dict(cycle=cycles,counts=counts))
            if len(records)==len(wanted):break
        else:raise AssertionError('baremetal completion bound')
        for _ in range(HALT):
            raw,_,halted,counts=await edge(dut,halt=1);cycles+=1
            check_guard(raw)
            if raw is not None:drain.append(dict(raw=raw,counts=counts))
            if halted:break
        else:raise AssertionError('halt drain bound')
        # Cache-coherent host READ is held, not the old two-edge raw-RAM helper.
        # Capture DONE and data together BEFORE their consuming edge. Clear
        # the held request at the next registered-source launch after the
        # response sample, before another admission.
        signature=None
        for _ in range(READ):
            raw,response,halted,_=await edge(dut,command=1);cycles+=1
            assert raw is None and halted
            responses.append(response)
            assert response[0] in (0,1),response
            if response[0]==1:signature=response;break
        else:raise AssertionError('coherent signature READ bound')
        raw,_,halted,_=await edge(dut,command=0);cycles+=1
        assert raw is None and halted and cycles<MAX_CYCLES
        result=check(records,signature)
        dut._log.info('C6_BAREMETAL PASS seed=85 cycles=%d retirements=11 memory_effects=3 signature=00000024',cycles)
    finally:
        Path('canonical-baremetal.json').write_text(json.dumps(dict(seed=85,cycles=cycles,
            max_cycles=MAX_CYCLES,first_retirement=first,records=records,commits=commits,
            drain=drain,responses=responses,witness=result),indent=2)+'\n')
