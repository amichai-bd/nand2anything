"""Seed actual consumers, then reset at real response/refresh coincidence."""
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import struct
import zlib
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles,FallingEdge,RisingEdge,ReadOnly,Timer
from ..fpga.loader_oe_oracle import ROM_SHA,check_binary
from .warm_rom_oracle import WireReceiver,FIELDS
from .warm_consumers_oracle import (DEFAULTS,BOUNDS,BANNER,BIT_CLOCKS,PS2_HALF,
    ROM_WORK,COLD_STARTUP,HOST_OPERATIONS,WARM_BOUND,FRAME_WAIT,CASE_BUDGET,MAX_CYCLES,
    reset_defaults,seeded,pixel_step,acceptance,byte_deadline,check_byte_wait,StartupObservation,
    refresh_tx_delay)

WARM=0x20000100
UART=0x10000000
PS2=0x20000000
VGA=0x30000000
CLINT=0x02000000
PLIC=0x0c000000
EXTRA=tuple(DEFAULTS)+('pixel_meta','pixel_reset','pixel_x','pixel_y','host_status',
    'host_read_data','host_inflight','producers_stopped','refresh_wait','halted','host_command',
    'pixel_settings_meta','pixel_settings_sync','pixel_settings_active',
    'phy_enqueue_offer','host_address')
SAMPLES=tuple(dict.fromkeys(FIELDS+EXTRA))

_SAMPLE_HANDLES={}
def sample(dut,names=SAMPLES):
    # The continuous edge oracle reads 63 public signals twice per SoC edge.
    # Resolve VPI handles once; values are still read afresh on every edge.
    key=id(dut)
    entry=_SAMPLE_HANDLES.get(key)
    if entry is None or entry[0] is not dut:
        entry=(dut,{k:getattr(dut,k) for k in SAMPLES})
        _SAMPLE_HANDLES[key]=entry
    return {k:int(entry[1][k].value) for k in names}

class CaseClocks:
    """Own the actual Clock drivers, not just a coroutine awaiting a child."""
    def __init__(self,dut,offset):
        self.host=Clock(dut.clk,80,unit='ns')
        self.pixel=Clock(dut.pixel_clk,40,unit='ns')
        self.offset=offset;self.pixel_started=False;self.host_started=False
        self.starter=None

    async def start_pixel(self):
        await Timer(self.offset,unit='ns')
        self.pixel.start(start_high=False);self.pixel_started=True

    def start(self):
        self.host.start(start_high=False);self.host_started=True
        self.starter=cocotb.start_soon(self.start_pixel())

    def stop(self):
        # No await here: cancellation must propagate without another yield.
        if self.starter is not None:self.starter.cancel();self.starter=None
        if self.pixel_started:self.pixel.stop();self.pixel_started=False
        if self.host_started:self.host.stop();self.host_started=False

async def release_cold_reset(dut):
    await ClockCycles(dut.clk,5)
    await FallingEdge(dut.clk)
    # Pixel rises modulo40ns at21ns/1ns for offsets1ns/21ns. Avoid both.
    await Timer(2,unit='ns');dut.rst.value=0

async def expect_bytes(data,rx,cycle,wait,startup=None):
    for index,value in enumerate(data):
        first=startup is not None and index==0
        limit=byte_deadline(cycle[0],startup=first)
        if first:startup.update(expect_start=cycle[0],deadline=limit)
        while not rx:
            check_byte_wait(cycle[0],limit)
            await wait()
        check_byte_wait(cycle[0],limit)
        assert rx.popleft()==value

async def host_edge(dut):
    # Host stimulus is placed falling+1ns; sample one ns before consuming rise.
    await FallingEdge(dut.clk);await Timer(39,unit='ns');await ReadOnly()
    pre=sample(dut)
    await RisingEdge(dut.clk);await ReadOnly()
    return pre,sample(dut)

async def pixel_edge(dut):
    await FallingEdge(dut.pixel_clk);await Timer(19,unit='ns');await ReadOnly()
    pre=sample(dut,('rst_func','pixel_meta','pixel_reset','pixel_x','pixel_y',
        'pixel_settings_meta','pixel_settings_sync','pixel_settings_active','vga_ctrl','vga_color'))
    await RisingEdge(dut.pixel_clk);await ReadOnly()
    return pre,sample(dut,tuple(pre))

async def run_case(dut,offset,kind):
    assert (offset,kind) in ((1,'response'),(21,'refresh'))
    assert (int(os.environ['DV_MAX_CYCLES']),int(os.environ['DV_CLOCK_HZ']),
            int(os.environ['DV_SEED']))==(CASE_BUDGET,12500000,88)
    check_binary(Path('boot_loader.bin').read_bytes())
    assert hashlib.sha256(Path('n2l_boot_rom.hex').read_bytes()).hexdigest()==ROM_SHA
    cases=[];total=0
    try:
        for offset,kind in ((offset,kind),):
            for name,value in dict(clk=0,pixel_clk=0,rst=1,phy_rx=1,halt=0,
                ps2_clk=1,ps2_data=1,host_command=0,host_address=0,host_data=0,host_mask=15).items():
                getattr(dut,name).value=value
            cycle=[0];rx=deque();wire=WireReceiver();events=[];accepted=[]
            device={'cycle':-1,'refresh':False};reset_edges=[0];pixel_checks=[0];releases=[]
            display_commits=[]
            startup=StartupObservation()
            host_calls=[0];phase=[0,0];active=[False];record={'kind':kind,'pixel_offset_ns':offset,'startup':startup.record,
                'queue_refresh_trace':[]}

            async def monitor():
                for n in range(CASE_BUDGET):
                    pre,post=await host_edge(dut);cycle[0]=n
                    assert not post['warm_failed']
                    assert post['rst_func']==int(bool(post['rst']) or post['warm_phase']==3)
                    if not pre['rst']:assert pre['dram_cke_o'] and post['dram_cke_o']
                    if pre['host_command']==0:assert post['host_status']==0, 'stale host completion'
                    if pre['rst_func']:
                        reset_defaults(post)
                        if active[0]:reset_edges[0]+=1
                    if 'tx_setup_start' in record and not active[0]:
                        # Calibration, placement and coincidence share the
                        # original TX-search plus REFRESH-search allowance.
                        assert n-record['tx_setup_start']<2*10*BIT_CLOCKS+2*97
                    if 'calibration' in record and not record.get('calibration_done'):
                        calibration=record['calibration']
                        if pre['host_command']==2 and pre['host_address']==UART:
                            calibration['writes'].append(n)
                        if pre['phy_enqueue_offer']:calibration['offers'].append(n)
                        assert len(calibration['writes'])<=1 and len(calibration['offers'])<=1
                    if ('tx_seed_start' in record and not active[0] and
                            (pre['phy_tx_count'] != post['phy_tx_count'] or
                             (device['refresh'] and device['cycle']==n))):
                        trace=record['queue_refresh_trace'];assert len(trace)<64
                        trace.append(dict(cycle=n,refresh=device['refresh'] and device['cycle']==n,
                            pre_count=pre['phy_tx_count'],post_count=post['phy_tx_count'],
                            busy=pre['phy_tx_busy'],uart_count=pre['uart_tx_count']))
                    if pre['warm_request_accept']:
                        record['acceptance_candidate']=dict(cycle=n,pre=pre,post=post,device=dict(device))
                        assert not accepted
                        acceptance(pre,post,kind,device['refresh'] and device['cycle']==n)
                        if kind=='refresh':
                            assert n==record['tx_alignment']['acceptance_cycle']
                        accepted.append(dict(cycle=n,pre=pre,post=post,device=dict(device)))
                        active[0]=True
                    if active[0]:
                        assert post['warm_accept_count']==1
                        p=pre['warm_phase']
                        if phase[0]!=p:phase[:]=[p,n]
                        limits={1:BOUNDS['quiesce_bound'],2:BOUNDS['safe_bound'],
                                3:BOUNDS['reinit_bound'],4:BOUNDS['ready_bound']}
                        if p in limits:assert n-phase[1]<limits[p]
                    if pre['rst_func']!=post['rst_func'] or pre['warm_phase']!=post['warm_phase']:
                        events.append(dict(cycle=n,pre=pre,post=post));assert len(events)<32
                    byte=wire.step(n,post['phy_tx'],post['rst_func'],post['console_bit_clks'])
                    startup.step(n,pre,post,wire.frames[-1] if byte is not None else None)
                    if post['rst_func']:rx.clear()  # discard only pre-reset wire history
                    if byte is not None:rx.append(byte)
                raise AssertionError('consumer whole-case cycle bound')

            async def pins():
                for n in range(CASE_BUDGET):
                    await FallingEdge(dut.clk);await ReadOnly()
                    device.update(cycle=n,refresh=not int(dut.dram_cs_n.value) and
                                  int(dut.dram_command.value)==1)

            async def pixels():
                for _ in range(CASE_BUDGET*2+4):
                    pre,post=await pixel_edge(dut)
                    try:pixel_step(pre,post)
                    except AssertionError:
                        record['pixel_failure']=dict(cycle=cycle[0],pre=pre,post=post)
                        raise
                    pixel_checks[0]+=1
                    if pre['pixel_settings_active']!=0x2e and post['pixel_settings_active']==0x2e:
                        assert not pre['pixel_reset'] and pre['pixel_x']==pre['pixel_y']==0
                        display_commits.append(dict(cycle=cycle[0],pre=pre,post=post))
                        assert len(display_commits)==1
                    if active[0] and pre['pixel_reset'] and not post['pixel_reset']:
                        releases.append(dict(cycle=cycle[0],pre=pre,post=post))

            async def wait(signal,value,bound):
                for _ in range(bound):
                    await RisingEdge(dut.clk);await ReadOnly()
                    if int(getattr(dut,signal).value)==value:return
                raise AssertionError(f'finite phase miss {signal}={value}')

            async def host(address,data=None,mask=15):
                host_calls[0]+=1;assert host_calls[0]<=HOST_OPERATIONS
                await FallingEdge(dut.clk);await Timer(1,unit='ns')
                dut.host_address.value=address;dut.host_data.value=0 if data is None else data
                dut.host_mask.value=mask;dut.host_command.value=1 if data is None else 2
                await RisingEdge(dut.clk);await ReadOnly()
                result=(int(dut.host_status.value),int(dut.host_read_data.value))
                await FallingEdge(dut.clk);await Timer(1,unit='ns');dut.host_command.value=0
                assert result[0]==1,(hex(address),result)
                return result[1]

            async def serial(data, bit_clks=25):
                for value in data:
                    await FallingEdge(dut.clk);await Timer(1,unit='ns')
                    for bit in [0]+[(value>>i)&1 for i in range(8)]+[1]:
                        dut.phy_rx.value=bit
                        await ClockCycles(dut.clk,bit_clks,edge_type=FallingEdge)
                        await Timer(1,unit='ns')

            async def expect(data,first_banner=False):
                await expect_bytes(data,rx,cycle,lambda:ClockCycles(dut.clk,8),
                                   startup.record if first_banner else None)

            async def keyboard(value):
                bits=[0]+[(value>>i)&1 for i in range(8)]+[1^(value.bit_count()&1),1]
                for bit in bits:
                    await FallingEdge(dut.clk);await Timer(1,unit='ns')
                    dut.ps2_data.value=bit;dut.ps2_clk.value=1
                    await ClockCycles(dut.clk,PS2_HALF,edge_type=FallingEdge)
                    await Timer(1,unit='ns');dut.ps2_clk.value=0
                    await ClockCycles(dut.clk,PS2_HALF,edge_type=FallingEdge)
                await Timer(1,unit='ns');dut.ps2_clk.value=1;dut.ps2_data.value=1
                await ClockCycles(dut.clk,16)

            clocks=CaseClocks(dut,offset);clocks.start()
            tasks=[cocotb.start_soon(monitor()),
                   cocotb.start_soon(pins()),cocotb.start_soon(pixels())]
            try:
                await release_cold_reset(dut)
                await wait('platform_ready',1,COLD_STARTUP)
                await expect(BANNER,first_banner=True)
                payload=struct.pack('<I',1);crc=struct.pack('<I',zlib.crc32(payload))
                await serial(b'W'+struct.pack('<II',PS2+0x54,4)+payload+crc)
                await expect(b'\x06'+crc)
                assert int(dut.ps2_enabled.value)==1
                await FallingEdge(dut.clk);await Timer(1,unit='ns');dut.halt.value=1
                await wait('halted',1,512)
                # Real PS2 frame and actual serial RX bytes; CPU is halted.
                await keyboard(0x1c)
                await host(UART+2,7,1);await host(UART+1,1,1)
                await serial(b'\x96\x69')
                await host(CLINT,1);await host(CLINT+0x4000,0);await host(CLINT+0x4004,0)
                await host(CLINT+0xbff8,0x10000)
                await host(PLIC+4,2);await host(PLIC+8,3);await host(PLIC+0x2000,6)
                await host(PLIC+0x200000,1)
                await host(PLIC+0x2080,6);await host(PLIC+0x201000,1)
                assert await host(PLIC+0x200004)==2
                await host(VGA,0);await host(VGA+4,0x2e);await host(VGA+0x1000,0x6b5a4938)
                assert await host(VGA+0x1000)==0x6b5a4938
                # Real active settings latch only at frame origin. Wait before
                # TX queuing so a full raster cannot drain the required queues.
                await wait('pixel_settings_active',0x2e,FRAME_WAIT)
                assert len(display_commits)==1
                # Legal LCR5-bit timing makes the 16550 producer outrun the
                # physical8N1 shifter, establishing a nonempty PHY FIFO too.
                # This is queued-reset stimulus, not a normal8N1 mode claim.
                record['tx_setup_start']=cycle[0]
                await host(UART+3,0,1)
                if kind=='refresh':
                    # Calibrate through public MMIO and a decoded wire byte,
                    # then drain completely. No fixed boot-relative TX phase.
                    record['calibration']=dict(writes=[],offers=[])
                    await host(UART,0x3c,1)
                    await expect(b'\x3c')
                    await wait('phy_tx_busy',0,2*10*BIT_CLOCKS)
                    calibration=record['calibration']
                    assert len(calibration['writes'])==len(calibration['offers'])==1
                    latency=calibration['offers'][0]-calibration['writes'][0]
                    assert int(dut.phy_tx_count.value)==0
                    record['calibration_done']=True
                    # Measure real pin REFRESH cadence while the CPU is halted.
                    # Every candidate is still checked at actual acceptance.
                    anchors=[]
                    for _ in range(3*97):
                        await FallingEdge(dut.clk);await ReadOnly()
                        if not int(dut.dram_cs_n.value) and int(dut.dram_command.value)==1:
                            anchors.append(cycle[0]+1)
                            if len(anchors)==3:break
                    else:raise AssertionError('refresh cadence search missed')
                    assert anchors[2]-anchors[1]==anchors[1]-anchors[0], 'unstable REFRESH cadence'
                    delay=refresh_tx_delay(anchors[2]-anchors[1],latency,
                                           int(dut.console_bit_clks.value))
                    record['tx_alignment']=dict(refresh_edges=anchors,write_to_offer=latency,
                        bit_clks=int(dut.console_bit_clks.value),delay=delay,
                        acceptance_cycle=anchors[-1]+delay+latency+10*int(dut.console_bit_clks.value)+1)
                    # host() itself waits for one falling edge before writing.
                    if delay>1:await ClockCycles(dut.clk,delay-1,edge_type=FallingEdge)
                record['tx_seed_start']=cycle[0]
                for value in range(8):await host(UART,0xa0+value,1)
                if kind=='response':
                    # Arm the VGA read on a real console-to-PHY offer while
                    # the shifter is busy. The offer fills the FIFO at this
                    # read edge, leaving the byte present when WARM accepts
                    # on the next edge. No internal state is driven.
                    for _ in range(2*10*BIT_CLOCKS):
                        await FallingEdge(dut.clk);await Timer(1,unit='ns')
                        if int(dut.phy_enqueue_offer.value) and int(dut.phy_tx_busy.value):break
                    else:raise AssertionError('busy PHY enqueue offer missing')
                    record['vga_read_offer_cycle']=cycle[0]
                    host_calls[0]+=1;assert host_calls[0]<=HOST_OPERATIONS
                    dut.host_address.value=VGA+4;dut.host_data.value=0
                    dut.host_mask.value=15;dut.host_command.value=1
                    await RisingEdge(dut.clk);await ReadOnly()
                    assert (int(dut.host_status.value),int(dut.host_read_data.value))==(1,0x2e)
                    seeded(sample(dut))
                    record['seed']=sample(dut)
                    await FallingEdge(dut.clk);await Timer(1,unit='ns');dut.host_command.value=0
                else:
                    for _ in range(2*10*BIT_CLOCKS):
                        await RisingEdge(dut.clk);await ReadOnly()
                        if int(dut.phy_tx_count.value)>0:break
                    else:raise AssertionError('PHY queue never became nonempty')
                    seeded(sample(dut))
                    record['seed']=sample(dut)
                    for _ in range(2*97):
                        await FallingEdge(dut.clk);await ReadOnly()
                        if not int(dut.dram_cs_n.value) and int(dut.dram_command.value)==1:break
                    else:raise AssertionError('refresh coincidence search missed')
                    await Timer(1,unit='ns')
                # Both paths now drive before the NEXT rising edge; no extra
                # falling-edge wait that could lose the prior reply/refresh.
                dut.host_address.value=WARM+8;dut.host_data.value=0x5741524d
                dut.host_mask.value=15;dut.host_command.value=2
                await RisingEdge(dut.clk);await ReadOnly()
                assert int(dut.host_status.value)==1
                await FallingEdge(dut.clk);await Timer(1,unit='ns');dut.host_command.value=0
                await wait('rst_func',1,WARM_BOUND)
                await wait('rst_func',0,WARM_BOUND)
                await wait('platform_ready',1,BOUNDS['ready_bound'])
                await wait('warm_busy',0,BOUNDS['ready_bound'])
                await ClockCycles(dut.clk,4)
                assert len(accepted)==1 and reset_edges[0]>=BOUNDS['reset_pulse']
                assert len(releases)==1 and pixel_checks[0]>0
                for address,value in [(VGA,1),(VGA+4,0x70),(VGA+0x1000,0x6b5a4938),
                    (CLINT,0),(CLINT+0x4000,0xffffffff),(CLINT+0x4004,0xffffffff),
                    (PLIC+4,0),(PLIC+8,0),(PLIC+0x1000,0),(PLIC+0x2000,0),
                    (PLIC+0x200000,0),(PLIC+0x200004,0),(PLIC+0x2080,0),(PLIC+0x201000,0)]:
                    assert await host(address)==value,hex(address)
                assert int(dut.ps2_count.value)==0 and not int(dut.ps2_pending.value)
                assert not int(dut.ps2_enabled.value) and not int(dut.ps2_response.value)
                # History was discarded only during actual reset; any byte
                # emitted since release is stale and cannot be cleared here.
                assert not rx
                await host(UART+3,0x80,1);await host(UART,108,1);await host(UART+1,0,1)
                await host(UART+3,3,1);await host(UART+2,7,1)
                await host(UART,0x3c,1);await expect(b'\x3c')
                await serial(b'\xc3', bit_clks=BIT_CLOCKS);await ClockCycles(dut.clk,16)
                assert (await host(UART,mask=1)) & 0xff == 0xc3
                await ClockCycles(dut.clk,10*BIT_CLOCKS)
                assert not rx and int(dut.uart_rx_count.value)==0
                record.update(accepted=accepted,events=events,pixel_releases=releases,
                    display_commits=display_commits,
                    reset_edges=reset_edges[0],pixel_checks=pixel_checks[0],cycles=cycle[0],
                    host_operations=host_calls[0],passed=True)
                cases.append(record)
            finally:
                record.update(cycles=cycle[0],events=events,accepted=accepted,
                              display_commits=display_commits)
                if not record.get('passed'):cases.append(record)
                total+=cycle[0]
                clocks.stop()
                for task in tasks:task.cancel()
            # Normal case separation only. A cancelled test bypasses this await.
            await Timer(2,unit='ns')
        assert total<CASE_BUDGET and len(cases)==1 and all(c['passed'] for c in cases)
        dut._log.info('WARM_CONSUMERS PASS seed=88 case=%s pixel_offset_ns=%d cycles=%d limit=%d',kind,offset,total,CASE_BUDGET)
    finally:
        Path('warm-consumers.json').write_text(json.dumps(dict(seed=88,cycles=total,
            case_budget=CASE_BUDGET,max_cycles=CASE_BUDGET,campaign_max_cycles=MAX_CYCLES,cases=cases),indent=2)+'\n')

@cocotb.test(timeout_time=CASE_BUDGET*80,timeout_unit='ns')
async def warm_consumers_response(dut):
    await run_case(dut,1,'response')

@cocotb.test(timeout_time=CASE_BUDGET*80,timeout_unit='ns')
async def warm_consumers_refresh(dut):
    await run_case(dut,21,'refresh')
