"""CPU MMIO consumer, actual serial input, bounded paused queueing boundary."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import FallingEdge,ClockCycles,ReadOnly
from src.nand2linux.dv.platform.linux_driver import initialize,load_words
from .software_console_driver import edge
from .software_console import (PLAN,BYTES,HALF_BIT,GAP,STARTUP,EXECUTION,HALT,
    READ,SIGNATURE,MAX_CYCLES,frame,expected,check_record,check_guard,check)


@cocotb.test(timeout_time=MAX_CYCLES*40,timeout_unit='ns')
async def software_console(dut):
    assert (int(os.environ['DV_CLOCK_HZ']),int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED']))==(25000000,MAX_CYCLES,74)
    records=[];samples=[];pause=[];serial=[];drain=[];responses=[]
    first=None;paused_count=None;result=None;signature=None
    wanted=expected();active=0
    def consume(sample):
        if sample['raw'] is not None:
            check_record(sample['raw'],wanted[len(records)])
            records.append(sample['raw']);samples.append(sample)
    try:
        dut.dv_ps2_clk.value=1;dut.dv_ps2_data.value=1
        await initialize(dut);await load_words(dut,PLAN['words'])
        for cycle in range(STARTUP+EXECUTION):
            sample=await edge(dut,first=cycle==0);active+=1
            if first is None:assert cycle<STARTUP
            else:assert active-first<EXECUTION
            consume(sample)
            if sample['raw'] is not None:
                if first is None:first=active
                if sample['raw']['pc']==PLAN['marker']:break
        else:raise AssertionError('software setup marker missing')
        for _ in range(HALT):
            sample=await edge(dut,halt=1);consume(sample);pause.append(sample)
            assert all(r['pc']<PLAN['consume'] for r in records)
            if sample['halted']:break
        else:raise AssertionError('setup did not acknowledge halt inside runway')
        paused_count=len(records)
        baseline=(int(dut.retire_count.value),int(dut.retire_tail.value))
        assert baseline[0]==paused_count
        async def hold(clocks,byte,bit,level):
            await ClockCycles(dut.clk,clocks);await ReadOnly()
            assert int(dut.halted.value)==1 and not int(dut.rst_func.value)
            assert (int(dut.retire_count.value),int(dut.retire_tail.value))==baseline
            serial.append(dict(cycle=int(dut.cycles.value),byte=byte,bit=bit,
                               level=level,count=baseline[0],tail=baseline[1]))
        for index,value in enumerate(BYTES):
            for index_bit,bit in enumerate(frame(value)):
                await FallingEdge(dut.clk)
                dut.dv_ps2_data.value=bit;dut.dv_ps2_clk.value=1
                await hold(HALF_BIT,index,index_bit,1)
                await FallingEdge(dut.clk);dut.dv_ps2_clk.value=0
                await hold(HALF_BIT,index,index_bit,0)
            await FallingEdge(dut.clk);dut.dv_ps2_clk.value=1;dut.dv_ps2_data.value=1
            await hold(GAP,index,11,1)
        for _ in range(EXECUTION):
            sample=await edge(dut,halt=0);active+=1
            assert active-first<EXECUTION
            consume(sample)
            if len(records)==len(wanted):break
        else:raise AssertionError('CPU consumption completion bound')
        for _ in range(HALT):
            sample=await edge(dut,halt=1);check_guard(sample['raw']);drain.append(sample)
            if sample['halted']:break
        else:raise AssertionError('final acknowledged halt bound')
        for _ in range(READ):
            sample=await edge(dut,command=1,address=SIGNATURE);responses.append(sample)
            assert sample['raw'] is None and sample['halted'] and sample['response'][0] in (0,1)
            if sample['response'][0]==1:signature=sample['response'];break
        else:raise AssertionError('coherent signature READ bound')
        sample=await edge(dut,command=0)
        assert sample['raw'] is None and sample['halted'] and sample['cycle']<MAX_CYCLES
        result=check(records,signature,paused_count)
        dut._log.info('SOFTWARE_CONSOLE PASS seed=74 cycles=%d bytes=6 source=2 retirements=%d',sample['cycle'],len(records))
    finally:
        Path('software-console.json').write_text(json.dumps(dict(seed=74,max_cycles=MAX_CYCLES,
            cycles=int(dut.cycles.value),first=first,records=records,samples=samples,pause=pause,
            serial=serial,paused_count=paused_count,drain=drain,responses=responses,
            signature=signature,witness=result),indent=2)+'\n')
