"""Public UART R reply + queued G: require actual observed OE and terminal park."""
from collections import deque
import json
import os
from pathlib import Path
import struct
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles,FallingEdge,RisingEdge,ReadOnly,Timer
from cocotb.utils import get_sim_time

from .loader_oe_oracle import Witness,PhaseWitness,FIELDS,ROM_SHA,check_binary
from .test_loader import ENTRY,DTB,PROGRAM


async def observe(dut,witness,now):
    while True:
        await FallingEdge(dut.clk)
        await Timer(1,unit='ns')
        await ReadOnly()
        event=None
        if not int(dut.rst.value) and int(dut.retire_valid.value):
            event={name:int(getattr(dut,'retire_'+name).value) for name in FIELDS}
        await RisingEdge(dut.clk)
        await ReadOnly()
        if event is not None and not int(dut.rst.value):
            assert not ENTRY <= event['pc'] < ENTRY+32,'queued G executed'
            witness.observe(now(),event)


async def run_observed_oe(dut,scenario='r'):
    import hashlib
    assert hashlib.sha256(Path('n2l_boot_rom.hex').read_bytes()).hexdigest()==ROM_SHA
    check_binary(Path('boot_loader.bin').read_bytes())
    assert (int(os.environ['DV_SEED']),int(os.environ['DV_MAX_CYCLES']),int(os.environ['DV_CLOCK_HZ']))==(85,6000000,12500000)
    now=lambda:int(get_sim_time(unit='ns'))//80
    witness=Witness() if scenario=='r' else PhaseWitness(scenario)
    frames=[];sent=[];rx=deque();period=[25]
    dut.clk.value=0;dut.pixel_clk.value=0;dut.rst.value=1;dut.phy_rx.value=1
    async def watchdog():
        await Timer(6000000*80,unit='ns')
        raise AssertionError('whole-case cycle bound')
    async def receive():
        while True:
            await FallingEdge(dut.phy_tx)
            start=now();bit=period[0]
            await Timer(bit*40,unit='ns')
            assert int(dut.phy_tx.value)==0
            value=0
            for i in range(8):
                await Timer(bit*80,unit='ns')
                value|=int(dut.phy_tx.value)<<i
            await Timer(bit*80,unit='ns')
            assert int(dut.phy_tx.value)==1,'bad stop midpoint'
            await Timer(bit*40-1,unit='ns')
            assert int(dut.phy_tx.value)==1,'truncated stop'
            frames.append(dict(value=value,start=start,period=bit))
            rx.append(value)
            assert len(frames)<=2000
    async def send(data):
        for value in data:
            await FallingEdge(dut.clk);start=now();dut.phy_rx.value=0
            await ClockCycles(dut.clk,period[0],edge_type=FallingEdge)
            for i in range(8):
                dut.phy_rx.value=(value>>i)&1
                await ClockCycles(dut.clk,period[0],edge_type=FallingEdge)
            dut.phy_rx.value=1
            await ClockCycles(dut.clk,period[0],edge_type=FallingEdge)
            sent.append(dict(value=value,start=start,end=now(),period=period[0]))
    async def expect(data):
        for value in data:
            end=now()+400000
            while not rx:
                assert now()<end,'expected response deadline'
                await ClockCycles(dut.clk,10)
            assert rx.popleft()==value,'unexpected protocol prefix'
    u32=lambda n:struct.pack('<I',n)
    tasks=[cocotb.start_soon(Clock(dut.clk,80,unit='ns').start(start_high=False)),
           cocotb.start_soon(Clock(dut.pixel_clk,40,unit='ns').start(start_high=False)),
           cocotb.start_soon(watchdog()),cocotb.start_soon(receive()),
           cocotb.start_soon(observe(dut,witness,now))]
    queued_end=None;summary=None
    try:
        await ClockCycles(dut.clk,5);await FallingEdge(dut.clk);dut.rst.value=0
        await expect(b'\r\nn2l-boot N2L1\r\n')
        await send(b'B\x19\x00');await expect(b'\x06')
        await ClockCycles(dut.clk,216)
        assert int(dut.console_bit_clks.value)==25;period[0]=25
        payload=struct.pack('<8I',*PROGRAM);crc=u32(zlib.crc32(payload))
        await send(b'W'+u32(ENTRY)+u32(32)+payload+crc);await expect(b'\x06'+crc)
        scratch=0x82400000
        await send(b'Z'+u32(scratch)+u32(1024));await expect(b'\x06')
        queued=b'G'+u32(ENTRY)+u32(DTB)+b'P'*23
        if scenario=='w_receive':
            # Public-PHY-qualified simulation stress: four clocks/bit; header is
            # deliberately spaced so only payload service can overflow.
            await send(b'B\x04\x00');await expect(b'\x06')
            await ClockCycles(dut.clk,216)
            assert int(dut.console_bit_clks.value)==4;period[0]=4
            header=b'W'+u32(scratch)+u32(1024)
            for byte in header:
                await send(bytes([byte]));await ClockCycles(dut.clk,2000)
            assert witness.oe_cycle is None,'OE during spaced W header'
            reply_start=len(frames)
            data=bytes(range(256))*4
            await send(data+u32(zlib.crc32(data))+queued);queued_end=now()
        else:
            await send(b'R'+u32(scratch)+u32(1024));await expect(b'\x06')
            reply_start=len(frames)-1
            if scenario=='late_r':
                # Genuine late verification READBACK, not a nonexistent V
                # certificate or a guarantee after the final G status poll.
                await expect(bytes(1000))
            assert witness.oe_cycle is None,'OE occurred before deliberate queue'
            await send(queued);queued_end=now()
        end=now()+200000
        while witness.park_cycle is None:
            assert now()<end,'no positive observed-OE/terminal witness'
            await ClockCycles(dut.clk,10)
        await ClockCycles(dut.clk,20001)
        summary=witness.finish(now(),queued_end)
        # Only a prefix of the original R response may have escaped. Already
        # queued TX is permitted; no NAK2/full-reply guarantee after loss.
        response=bytes(f['value'] for f in frames[reply_start:])
        expected=b'\x06'+bytes(1024)+u32(zlib.crc32(bytes(1024)))
        if scenario=='w_receive':
            assert not response,'unexpected W success/error reply after observed OE'
        else:
            assert response and len(response)<len(expected) and expected.startswith(response)
            if scenario=='late_r':assert len(response)>=1001
        assert int(dut.phy_frame_errors.value)==0
        assert int(dut.console_bit_clks.value)==(4 if scenario=='w_receive' else 25)
        dut._log.info('LOADER_OE_PASS seed=85 oe=%d sticky=%d park=%d commits=%d cycles=%d',
                      summary['oe'],summary['sticky'],summary['park'],summary['park_commits'],now())
    finally:
        Path('loader-oe-observed.json').write_text(json.dumps(dict(scenario=scenario,frames=frames,sent=sent,
            phase_events=getattr(witness,'phase_events',[]),
            retirement=witness.events,summary=summary,queued_end=queued_end),indent=2))
        for task in tasks:task.cancel()


@cocotb.test()
async def loader_r_observed_oe(dut):
    await run_observed_oe(dut)


@cocotb.test()
async def loader_w_observed_oe(dut):
    await run_observed_oe(dut,'w_receive')


@cocotb.test()
async def loader_late_r_observed_oe(dut):
    await run_observed_oe(dut,'late_r')
