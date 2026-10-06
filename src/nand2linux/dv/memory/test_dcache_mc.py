"""Real D adapter/TQ + MC, independently modeled byte-addressed backing memory."""
import json
import os
from collections import deque
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.cache.test_store_misses import issue, finish
from src.nand2linux.dv.pmon.test_pmon_cache import BASE, pattern


class MemorySystem:
    def __init__(self, d):
        self.d = d
        self.n = 0
        self.trace = deque(maxlen=32)
        self.memory = {}
        self.oracle = {}
        self.active = None
        self.run_backend = True
        self.accepted = {}
        self.fills = []
        self.operations = []
        self.max_owners = 0
        self.delay = 7

    def byte(self, address):
        return (pattern(address >> 4) >> (8*(address & 15))) & 255

    def word(self, address):
        return sum(self.oracle.get(address+i, self.byte(address+i)) << (8*i) for i in range(4))

    def store(self, address, value, mask=15):
        for lane in range(4):
            if mask & (1 << lane):
                self.oracle[address+lane] = (value >> (8*lane)) & 255

    async def tick(self, **changes):
        d = self.d
        d.clk.value = 0
        for name, value in changes.items():
            getattr(d, name).value = value
        due = self.active is not None and self.n == self.active['due']
        d.sdram_req_ready.value = self.run_backend and self.active is None and self.n % 23 >= 3
        d.sdram_idle.value = self.active is None or (due and self.active['write'])
        d.sdram_resp_valid.value = bool(due and not self.active['write']) if self.active else 0
        if due and not self.active['write']:
            address = self.active['address']
            d.sdram_resp_data.value = sum(self.memory.get(address+i,self.byte(address+i)) << (8*i) for i in range(16))
        else:
            d.sdram_resp_data.value = 0
        await Timer(20, unit='ns')
        out = {name: int(getattr(d,name).value) for name in
               ('ready_Q102H','rd_word_Q105H','mem_hold_Q105H','pte_retry_Q105H','init_done','drained','mc_drained')}
        self.trace.append(dict(cycle=self.n, **out))
        if not int(d.rst.value):
            if self.accepted:
                assert not out['drained'] and not out['mc_drained'], (
                    'drain with accepted fill owners', self.accepted, list(self.trace))
            if self.active is not None:
                assert not out['mc_drained'], ('drain with active device operation', self.active)
            if int(d.fill_late.value):
                ident = int(d.fill_late_id.value)
                assert ident in self.accepted, ('unowned fill', ident, list(self.trace))
                line = self.accepted.pop(ident)
                assert int(d.fill_late_addr.value) == line
                self.fills.append((self.n, ident, line))
            req = int(d.fill_req.value)
            if req >> 28 and int(d.fill_req_ready.value):
                ident = int(d.fill_req_id.value)
                assert ident not in self.accepted
                self.accepted[ident] = req & ((1 << 28)-1)
            self.max_owners = max(self.max_owners, len(self.accepted))
            if due:
                if self.active['write']:
                    for i in range(16):
                        if self.active['mask'] & (1 << i):
                            self.memory[self.active['address']+i] = (self.active['data'] >> (8*i)) & 255
                self.active = None
            if int(d.sdram_req_valid.value) and int(d.sdram_req_ready.value):
                op = dict(cycle=self.n, address=0x80000000+int(d.sdram_req_address.value),
                          write=int(d.sdram_req_write.value), data=int(d.sdram_req_data.value),
                          mask=int(d.sdram_req_mask.value))
                if op['write']:
                    for i in range(16):
                        if op['mask'] & (1 << i):
                            address = op['address']+i
                            expected = self.oracle.get(address,self.byte(address))
                            assert (op['data'] >> (8*i)) & 255 == expected, ('writeback byte',op,address,expected)
                self.operations.append(op)
                self.active = dict(op, due=self.n+self.delay)
        d.clk.value = 1
        await Timer(20, unit='ns')
        self.n += 1
        assert self.n < 6000
        return out

    async def init(self):
        for name,value in dict(clk=0,rst=1,enable=1,lookup_addr_Q102H=BASE,
            lookup_valid_Q102H=0,lookup_write_Q102H=0,lookup_pte_Q102H=0,lookup_atomic_Q102H=0,
            ready_Q103H=1,req_Q103H=0,read_byte_en_Q103H=15,iprobe_req=0,host_rd_req=0,
            sdram_req_ready=0,sdram_resp_valid=0,sdram_resp_data=0,sdram_idle=1,pressure_write=0).items():
            getattr(self.d,name).value=value
        await self.tick()
        await self.tick(rst=0)
        for _ in range(300):
            out = await self.tick()
            if out['init_done']:
                return
        raise AssertionError('tag initialization timeout')

    async def drain(self):
        for _ in range(700):
            out = await self.tick()
            if out['drained'] and out['mc_drained'] and self.active is None:
                assert not self.accepted
                return
        raise AssertionError(('composed drain', self.accepted, list(self.trace)))


@cocotb.test()
async def composed_traffic(d):
    b = MemorySystem(d)
    try:
        await b.init()
        b.run_backend = False
        for i in range(4):
            address = BASE+16*i
            value = 0xCDEF0000+i
            out = await issue(b,address,value=value)
            b.store(address,value)
            assert not out['mem_hold_Q105H'], (i,out)
        assert len(b.accepted) == 4 and not b.operations, (b.accepted,b.operations)
        out = await issue(b,BASE)
        assert not out['mem_hold_Q105H'] and out['rd_word_Q105H'] == b.word(BASE)
        out = await issue(b,BASE+0x100)
        assert out['mem_hold_Q105H']
        for _ in range(5):
            out = await b.tick()
        assert len(b.accepted) == 5 and not b.operations
        b.run_backend = True
        out = await finish(b,out,200)
        assert out['rd_word_Q105H'] == b.word(BASE+0x100)
        await b.drain()
        assert b.max_owners == 5
        # Dirty replacements force the stored bytes through MC to backing RAM.
        # All nine addresses share a set, then reads revisit evicted lines.
        conflicts = [BASE+4096*i for i in range(1,10)]
        for i,address in enumerate(conflicts):
            value = 0xABCD1000+i
            out = await issue(b,address,value=value)
            b.store(address,value)
            await finish(b,out,200)
            await b.drain()
        assert any(op['write'] for op in b.operations)
        for address in [BASE]+conflicts:
            out = await issue(b,address)
            out = await finish(b,out,200)
            assert out['rd_word_Q105H'] == b.word(address), (hex(address),out,b.word(address))
            await b.drain()
        assert b.memory.get(BASE) == b.oracle[BASE], 'dirty first line never reached memory'
        d._log.info('DCACHE_MC_COMPOSED PASS cycles=%d max_owners=%d reads=%d writes=%d',
                    b.n,b.max_owners,sum(not o['write'] for o in b.operations),sum(o['write'] for o in b.operations))
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'dcache-mc.json').write_text(
            json.dumps(dict(operations=b.operations,fills=b.fills,max_owners=b.max_owners,trace=list(b.trace)),indent=2)+'\n')


@cocotb.test()
async def full_wb_dirty_load(d):
    b = MemorySystem(d)
    try:
        await b.init()
        for i in range(4):
            address = BASE+4096*i
            value = 0x98760000+i
            out = await issue(b,address,value=value)
            b.store(address,value)
            await finish(b,out,200)
            await b.drain()
        assert not any(op['write'] for op in b.operations), 'prime must fit four ways'
        start = len(b.operations)
        b.run_backend = False
        for i in range(4):
            line = (BASE+0x20000+16*i) >> 4
            await b.tick(pressure_write=(1 << 156) | (line << 128) | pattern(line))
        await b.tick(pressure_write=0)
        # Four distinct accepted posts with zero device service prove occupancy,
        # rather than peeking at a private WB count. Credit must now be withheld.
        assert len(b.operations) == start and int(d.writes_pending.value)
        assert not int(d.ram_wr_ready.value)
        address = BASE+4*4096
        out = await issue(b,address)
        assert out['mem_hold_Q105H'] and len(b.accepted) == 1
        for _ in range(8):
            out = await b.tick()
            assert out['mem_hold_Q105H'] and len(b.operations) == start
        b.run_backend = True
        out = await finish(b,out,200)
        assert out['rd_word_Q105H'] == b.word(address)
        await b.drain()
        serviced = b.operations[start:]
        assert sum(op['write'] for op in serviced) == 5, serviced
        assert sum(not op['write'] for op in serviced) == 1, serviced
        assert any(op['write'] and BASE <= op['address'] < BASE+4*4096 for op in serviced), serviced
        for i in range(4):
            address = BASE+4096*i
            out = await issue(b,address)
            out = await finish(b,out,200)
            assert out['rd_word_Q105H'] == b.word(address), (address,out)
            await b.drain()
        d._log.info('FULL_WB_DIRTY_LOAD PASS cycles=%d',b.n)
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'full-wb-dirty-load.json').write_text(
            json.dumps(dict(operations=b.operations,fills=b.fills,trace=list(b.trace)),indent=2)+'\n')
