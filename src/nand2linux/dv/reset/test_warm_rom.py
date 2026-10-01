"""Actual serial ROM protocol→software REQUEST→new ROM epoch, no physical IO."""
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import struct
import zlib
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, ReadOnly, Timer
from ..fpga.loader_oe_oracle import ROM_SHA, check_binary
from .warm_rom_oracle import FIELDS, EpochWitness, WireReceiver
from .warm_rom_program import ENTRY, WARM, KEY, program, check_tx_store

BANNER=b'\r\nn2l-boot N2L1\r\n'
LIMIT=6_000_000

async def sample_edge(dut):
    await FallingEdge(dut.clk);await Timer(1,unit='ns');await ReadOnly()
    pre={k:int(getattr(dut,k).value) for k in FIELDS}
    await RisingEdge(dut.clk);await ReadOnly()
    post={k:int(getattr(dut,k).value) for k in FIELDS}
    return pre,post

@cocotb.test(timeout_time=480,timeout_unit='ms')
async def warm_rom_handshake(dut):
    assert (int(os.environ['DV_MAX_CYCLES']),int(os.environ['DV_CLOCK_HZ']),
            int(os.environ['DV_SEED']))==(LIMIT,12500000,88)
    binary=Path('boot_loader.bin').read_bytes();check_binary(binary)
    assert hashlib.sha256(Path('n2l_boot_rom.hex').read_bytes()).hexdigest()==ROM_SHA
    first_word=struct.unpack_from('<I',binary)[0]
    witness=EpochWitness(first_word);wire=WireReceiver();rx=deque()
    records=[];sent=[];stores=[];cycle=[0];period=[25];result=None
    dut.clk.value=0;dut.pixel_clk.value=0;dut.rst.value=1;dut.phy_rx.value=1

    async def monitor():
        last=None
        for n in range(LIMIT):
            pre,post=await sample_edge(dut)
            store=None
            if not pre['rst_func'] and pre['retire_valid'] and pre['retire_mem_valid'] and pre['retire_mem_write']:
                address=pre['retire_mem_addr']
                if address in (WARM+8,0x10000000):
                    store=dict(cycle=n,pc=pre['retire_pc'],instruction=pre['retire_instruction'],
                        address=address,data=pre['retire_mem_wdata'],mask=pre['retire_mem_byte_en'])
            witness.step(n,pre,post);cycle[0]=n
            if store is not None:
                stores.append(store)
                assert len(stores)<2048
            byte=wire.step(n,post['phy_tx'],post['rst_func'],post['console_bit_clks'])
            if byte is not None:rx.append(byte)
            # Keep only bounded transition/first-event evidence; counters and
            # every edge are checked online, not reconstructed across gaps.
            state=tuple(post[k] for k in ('rst_func','warm_phase','warm_accept_count',
                         'epoch_first_seen','phy_frame_errors','phy_tx_busy','phy_rx_busy'))
            if state!=last or pre['warm_request_accept']:
                records.append(dict(cycle=n,pre=pre,post=post));last=state
                assert len(records)<4096
        raise AssertionError('whole warm-ROM cycle ceiling')

    async def send(data):
        for value in data:
            await FallingEdge(dut.clk);start=cycle[0];dut.phy_rx.value=0
            await ClockCycles(dut.clk,period[0],edge_type=FallingEdge)
            for bit in range(8):
                dut.phy_rx.value=(value>>bit)&1
                await ClockCycles(dut.clk,period[0],edge_type=FallingEdge)
            dut.phy_rx.value=1
            await ClockCycles(dut.clk,period[0],edge_type=FallingEdge)
            sent.append(dict(value=value,start=start,end=cycle[0],period=period[0]))
            assert len(sent)<1024

    async def expect(data):
        for value in data:
            end=cycle[0]+400000
            while not rx:
                assert cycle[0]<end, 'ROM byte deadline'
                await ClockCycles(dut.clk,10)
            assert rx.popleft()==value, 'wrong ROM protocol byte'

    u32=lambda value:struct.pack('<I',value)
    async def read_word(address,expected):
        payload=u32(expected)
        await send(b'R'+u32(address)+u32(4))
        await expect(b'\x06'+payload+u32(zlib.crc32(payload)))

    async def write(address,payload):
        crc=u32(zlib.crc32(payload))
        await send(b'W'+u32(address)+u32(len(payload))+payload+crc)
        await expect(b'\x06'+crc)

    async def ready_rom(epoch):
        end=cycle[0]+400000
        while len(witness.epochs)<epoch:
            assert cycle[0]<end, 'new first-ROM-retirement deadline'
            await ClockCycles(dut.clk,10)
        await expect(BANNER)
        assert int(dut.console_bit_clks.value)==25
        await send(b'P');await expect(b'\x06N2L1')
        await read_word(WARM+4,64)

    clocks=[cocotb.start_soon(Clock(dut.clk,80,unit='ns').start(start_high=False)),
            cocotb.start_soon(Clock(dut.pixel_clk,40,unit='ns').start(start_high=False))]
    observer=cocotb.start_soon(monitor())
    try:
        await ClockCycles(dut.clk,5);await FallingEdge(dut.clk);dut.rst.value=0
        await expect(BANNER)
        await send(b'P');await expect(b'\x06N2L1')
        await read_word(WARM,0x57520100);await read_word(WARM+4,64)
        await write(WARM+8,u32(KEY^1))
        assert int(dut.warm_accept_count.value)==0
        # One real malformed wire frame produces nonzero PHY error state.
        # It is not a byte-interface injection and never submits a valid RBR byte.
        await FallingEdge(dut.clk);dut.phy_rx.value=0
        await ClockCycles(dut.clk,25*11,edge_type=FallingEdge)
        dut.phy_rx.value=1
        await ClockCycles(dut.clk,216)
        assert int(dut.phy_frame_errors.value)>0
        # Deliberately omit CRC. The ROM issues the store before reading it;
        # reset aborts the command. Never guess where a CRC tail would land.
        await send(b'W'+u32(WARM+8)+u32(4)+u32(KEY))
        await ready_rom(1)
        assert int(dut.phy_frame_errors.value)==0

        # A literal guest program establishes active TX, then writes REQUEST.
        # Monitor requires actual tx_busy both at acceptance and reset arrival.
        words,names=program();payload=struct.pack('<'+'I'*len(words),*words)
        await write(ENTRY,payload)
        await send(b'G'+u32(ENTRY)+u32(0))
        await expect(b'\x06')
        await ready_rom(2)
        result=witness.finish()
        assert int(dut.warm_accept_count.value)==2
        request_stores=[s for s in stores if s['address']==WARM+8 and s['data']==KEY]
        assert len(request_stores)==2 and all(s['mask']==15 for s in request_stores)
        assert request_stores[1]['pc']==names['request']
        assert request_stores[1]['instruction']==words[(names['request']-ENTRY)//4]
        tx=[s for s in stores if s['pc']==names['tx']]
        assert len(tx)==1
        check_tx_store(tx[0],names)
        assert tx[0]['instruction']==words[(names['tx']-ENTRY)//4]
        assert tx[0]['cycle']<request_stores[1]['cycle']
        assert len(wire.aborted)==1, 'active TX frame must be reset, not silently consumed'
        assert not rx
        dut._log.info('WARM_ROM PASS seed=88 cycles=%d epochs=2 first_rom=2 rx_error_reset=1 active_tx_reset=1',cycle[0])
    finally:
        observer.cancel()
        for task in clocks:task.cancel()
        Path('warm-rom.json').write_text(json.dumps(dict(seed=88,cycles=cycle[0],
            summary=result,transitions=records,stores=stores,sent=sent,
            wire=wire.frames,aborted=wire.aborted),indent=2)+'\n')
