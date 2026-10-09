"""Actual-port positive and negative qualification of virtual CPU producers."""
import json
from pathlib import Path
import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from .cpu_source import SourcePhaseError, install, launch
from .linux_driver import host, initialize, load_words, retire
from .mc_edge import observe
from .test_linux_extensions import compile_program


async def prepared(d):
    await initialize(d)
    model=install(d)
    model.mc_observer=cocotb.start_soon(observe(d,model))
    await load_words(d,[0x00000013,0x0000006F,0x00000013,0x00000013])
    for _ in range(8000):
        await RisingEdge(d.clk)
        await ReadOnly()
        if int(d.sdram_initialized.value) and int(d.retire_count.value)>=2:
            break
    else:raise AssertionError('virtual producer preparation did not execute')
    return install(d)


@cocotb.test()
async def virtual_source_operations(d):
    model=await prepared(d)
    await launch(d,halt=1)
    for _ in range(1000):
        await RisingEdge(d.clk);await ReadOnly()
        if int(d.halted.value):break
    else:raise AssertionError('halt acknowledgement absent')
    frozen=int(d.retire_count.value)
    assert (await host(d,0x10000007,0x5A,1))[0]==1
    assert (await host(d,0x10000007,mask=1))[1]>>24==0x5A
    assert (await host(d,0x40000000))[0]==2
    # A RAM host read is serial auxiliary traffic, with no public ready port.
    await launch(d,host_cmd=1,host_address=0x80000000,host_mask=15)
    for _ in range(5000):
        await RisingEdge(d.clk);await ReadOnly()
        status=int(d.host_status.value)
        if status:
            assert status==1 and int(d.host_read_data.value)==0x13
            break
    else:raise AssertionError('serial auxiliary host read did not complete')
    await launch(d,host_cmd=0)
    assert int(d.retire_count.value)==frozen
    # Clear commands have full registered periods; no valid replay is hidden
    # in a second drive at the same launch edge.
    await launch(d,halt=0)
    for _ in range(1000):
        await RisingEdge(d.clk);await ReadOnly()
        if int(d.retire_count.value)>frozen:break
    else:raise AssertionError('resume failed')
    # Async cold abort is deliberately off the registered-source grid.
    await FallingEdge(d.clk);await Timer(3,unit='ns')
    d.rst.value=1
    await Timer(1,unit='ps')
    await launch(d,halt=1,host_cmd=0)
    await Timer(100,unit='ns')
    assert int(d.retire_count.value)==0
    Path('virtual-source-operations.json').write_text(json.dumps(dict(
        first_cpu_edge_ps=model.contract.first_rising_ps,
        period_ps=model.contract.period_ps,records=model.contract.records),indent=2)+'\n')
    assert model.mc_edges.read_counts[0]>0 and model.mc_edges.read_counts[1]==1
    Path('virtual-source-mc-edges.json').write_text(json.dumps(dict(
        read_counts=model.mc_edges.read_counts,write_counts=model.mc_edges.write_counts,
        held_counts=model.mc_edges.held_counts,
        preedge_rows=model.mc_edges.rows),indent=2)+'\n')


@cocotb.test()
async def virtual_source_offphase_negative(d):
    model=await prepared(d)
    await FallingEdge(d.clk)
    # A real raw-port mutation bypasses the qualified source. Await its guard
    # so only the exact checker exception, not a generic test failure, qualifies.
    d.halt.value=1
    try:
        await model.guard
    except SourcePhaseError as error:
        assert 'off-phase virtual CPU source' in str(error), error
        Path('virtual-source-negative.json').write_text(json.dumps(dict(
            rejected=True,error=str(error),records=model.contract.records),indent=2)+'\n')
        return
    raise AssertionError('off-phase raw source mutation escaped the checker')


@cocotb.test()
async def virtual_source_short_hold_negative(d):
    model=await prepared(d)
    await launch(d,halt=1)
    await Timer(5,unit='ns')
    d.halt.value=0
    try:
        await model.guard
    except SourcePhaseError as error:
        assert 'short-held virtual CPU source' in str(error), error
        Path('virtual-source-short-held.json').write_text(json.dumps(dict(
            rejected=True,error=str(error),records=model.contract.records),indent=2)+'\n')
        return
    raise AssertionError('short-held raw source mutation escaped the checker')


@cocotb.test()
async def virtual_source_held_fill(d):
    """Warm instruction body, then six independent cold stores under backpressure."""
    d.cross_hold_backend.value=0
    await initialize(d)
    model=install(d)
    model.mc_observer=cocotb.start_soon(observe(d,model))
    body='''li s0,0x80010000
li s2,0
li s1,0x10000000
body: li t0,0x12345678
sw t0,0(s0)
sw t0,16(s0)
sw t0,32(s0)
sw t0,48(s0)
sw t0,64(s0)
sw t0,80(s0)
addi s2,s2,1
li t1,1
beq s2,t1,gate
lw t2,0(s0)
bne t2,t0,fail
lw t2,16(s0)
bne t2,t0,fail
lw t2,32(s0)
bne t2,t0,fail
lw t2,48(s0)
bne t2,t0,fail
lw t2,64(s0)
bne t2,t0,fail
lw t2,80(s0)
bne t2,t0,fail
j pass
gate: lbu t1,7(s1)
beqz t1,gate
li s0,0x80020000
j body
.org 0x10000
.zero 96
.org 0x20000
.zero 96
.org 0x20100
'''
    words,stop,marks=compile_program(body,['gate'],strict_log=Path('held-fill-compiler.log'))
    await load_words(d,words)
    rows=[]
    for _ in range(8000):
        await RisingEdge(d.clk);await ReadOnly()
        if int(d.retire_valid.value):
            row=retire(d);rows.append(row)
            if row['pc']==marks['gate'] and int(d.cross_drained.value):break
    else:raise AssertionError('warm instruction body did not reach drained gate')
    # Registered testbench control; the force changes the single ready net
    # seen by both MC and sequencer. It also delays the common published fill
    # credit conservatively, so both TQ and crossing see the same old denial.
    await RisingEdge(d.clk);await Timer(1,unit='ps')
    d.cross_hold_backend.value=1
    await Timer(1,unit='ps')
    assert (await host(d,0x10000007,1,1))[0]==1
    for _ in range(200):
        await RisingEdge(d.clk);await ReadOnly()
        if int(d.retire_valid.value):rows.append(retire(d))
        if model.mc_edges.held_counts[2]:break
    await RisingEdge(d.clk);await Timer(1,unit='ps')
    d.cross_hold_backend.value=0
    for _ in range(5000):
        await RisingEdge(d.clk);await ReadOnly()
        if int(d.retire_valid.value):
            row=retire(d);rows.append(row)
            if row['pc']==stop:break
    else:raise AssertionError('store burst did not drain after backend release')
    stores=[row for row in rows if row['mem_valid'] and row['mem_write'] and
            0x80020000 <= row['mem_addr'] < 0x80020060]
    assert [row['mem_addr'] for row in stores]==[0x80020000+16*i for i in range(6)]
    assert all(row['mem_wdata']==0x12345678 for row in stores)
    reads=[row for row in rows if row['mem_valid'] and not row['mem_write'] and
           0x80020000 <= row['mem_addr'] < 0x80020060]
    assert [row['mem_addr'] for row in reads]==[0x80020000+16*i for i in range(6)]
    assert all(row['mem_rdata']==0x12345678 for row in reads)
    Path('held-fill-mc-edges.json').write_text(json.dumps(dict(
        held=model.mc_edges.held_counts,reads=model.mc_edges.read_counts,
        preedge_rows=model.mc_edges.rows,stores=stores,loads=reads),indent=2)+'\n')
    assert model.mc_edges.held_counts[2]>0, 'legal core burst produced no held fill offer'
