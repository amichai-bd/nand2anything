"""Concurrent public cache transactions checked against byte-addressed memory."""

import json
from collections import deque
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.cache.cache_geometry import CacheGeometry
from .pipeline_cache_oracle import ByteMemory

BASE = 0x80010000


class Transactions:
    def __init__(self, dut):
        self.d = dut
        dut.install_ready.value = 1
        self.cycle = 0
        self.oracle = ByteMemory()
        # Stores a victim line can hold: a dirty eviction in Q3 at cycle t
        # carries stores accepted by t-2; a store accepted at t-1 is in Q2,
        # misses on the evicted line and waits for its own refill
        self.settled = ByteMemory()
        self.inflight_stores = deque()
        self.far_memory = {}
        self.pending = []
        self.trace = []
        self.accepted = []
        self.responses = []
        self.writes = []
        self.evictions = []
        self.latency = 12
        self.strict_writes = False
        self.expected_writes = deque()
        self.observers = []   # called with each settled pre-edge row
        self.cycle_bound = 10000

    async def tick(self, request=None):
        d = self.d
        d.clk.value = 0
        d.request_valid.value = request is not None
        if request is not None:
            address, data, mask, write, probe = request
            for name, value in dict(request_address=address, request_data=data,
                                    request_mask=mask, request_write=write,
                                    request_probe=probe).items():
                getattr(d, name).value = value
        d.fill_valid.value = 0
        if self.pending and self.pending[0][0] <= self.cycle:
            # (own names: an accepted request's address is still in use below)
            _, fill_address, fill_line = self.pending.pop(0)
            d.fill_valid.value = 1
            d.fill_address.value = fill_address
            d.fill_data.value = fill_line
        await Timer(20, unit='ns')
        ready = int(d.ready.value)
        row = dict(cycle=self.cycle, request=request, ready=ready,
                   merged=int(d.merged.value), data_write=int(d.data_write.value),
                   data_address=int(d.data_write_address.value),
                   data_line=int(d.data_write_line.value), fill_valid=int(d.fill_valid.value),
                   fill_address=int(d.fill_address.value))
        self.trace.append(row)
        for observe in self.observers:
            observe(row)
        if not int(d.rst.value):
            if request is not None and ready:
                self.accepted.append((self.cycle, request))
                if write:
                    self.oracle.store(address, data, mask)
                    self.inflight_stores.append((self.cycle, address, data, mask))
                    if self.strict_writes:
                        self.expected_writes.append((self.cycle,address,self.oracle.line(address)))
            if row['data_write']:
                self.writes.append(row)
                if self.strict_writes:
                    assert self.expected_writes, ('unowned/duplicate RAM write',row)
                    accepted_cycle,address,expected_line = self.expected_writes.popleft()
                    assert row['data_line'] == expected_line, (row,accepted_cycle,hex(address),expected_line)
                    geometry = CacheGeometry.from_port(d.set_bits, d.way_bits)
                    assert row['data_address'] >> geometry.way_bits == geometry.set_of(address), (row,address,geometry)
            while self.inflight_stores and self.inflight_stores[0][0] <= self.cycle-2:
                _, store_address, store_data, store_mask = self.inflight_stores.popleft()
                self.settled.store(store_address, store_data, store_mask)
            mem = int(d.memory_request.value)
            # t_cache_fm_req: valid, variable-width tq_id, address32, data128, opcode2.
            if mem >> (len(d.memory_request) - 1):
                op, address = mem & 3, (mem >> 130) & 0xffffffff
                line = (mem >> 2) & ((1 << 128)-1)
                if op == 3:
                    default = ByteMemory().line(address)
                    self.pending.append((self.cycle+self.latency, address,
                                         self.far_memory.get(address & ~15, default)))
                elif op == 1:
                    assert line == self.settled.line(address), (self.cycle,hex(address),line,self.settled.line(address))
                    self.far_memory[address & ~15] = line
                    self.evictions.append((self.cycle,address,line))
                else:
                    raise AssertionError(('unexpected memory opcode',op))
            rsp = int(d.response.value)
            # t_cache_rd_rsp: valid,address32,data32,line128,tag3,probe_miss.
            if rsp >> 196:
                self.responses.append(dict(cycle=self.cycle,
                    address=(rsp >> 164) & 0xffffffff,
                    data=(rsp >> 132) & 0xffffffff,
                    line=(rsp >> 4) & ((1 << 128)-1), miss=rsp & 1))
        d.clk.value = 1
        await Timer(20, unit='ns')
        self.cycle += 1
        assert self.cycle < self.cycle_bound, 'transaction cycle bound'
        return ready

    async def send(self, address, data=0, mask=15, write=False, probe=False):
        request = (address,data,mask,int(write),int(probe))
        for _ in range(256):
            if await self.tick(request):
                return
        raise AssertionError(('admission timeout',request))

    async def drain(self):
        quiet = 0
        for _ in range(256):
            await self.tick()
            # Require quiet through every pipe stage as well as TQ ownership,
            # including writes, evictions and responses from accepted hits.
            active = (not int(self.d.idle.value) or self.pending or
                      int(self.d.data_read.value) or int(self.d.data_write.value) or
                      int(self.d.memory_request.value) >> (len(self.d.memory_request) - 1) or int(self.d.response.value) >> 196)
            quiet = 0 if active else quiet+1
            if quiet >= 3:
                assert not self.expected_writes, ('accepted store never wrote',list(self.expected_writes))
                return
        raise AssertionError('TQ drain timeout')

    async def read(self, address, probe=False):
        start = len(self.responses)
        await self.send(address, probe=probe)
        await self.drain()
        responses = self.responses[start:]
        assert len(responses) == 1, (hex(address),responses)
        rsp = responses[0]
        assert not rsp['miss'] and rsp['address'] == address, rsp
        assert rsp['data'] == self.oracle.read(address), (rsp,self.oracle.read(address))
        assert rsp['line'] == self.oracle.line(address), (rsp,self.oracle.line(address))


@cocotb.test()
async def pipeline_tq(dut):
    b = Transactions(dut)
    for name in ('request_valid','request_write','request_probe','request_address',
                 'request_data','request_mask','fill_valid','fill_address','fill_data'):
        getattr(dut,name).value = 0
    dut.rst.value = 1
    try:
        await b.tick()
        dut.rst.value = 0
        # One set per cycle: the sweep spans the configured set count
        for _ in range(1024):
            await b.tick()
            if int(dut.tags_ready.value):
                break
        else:
            raise AssertionError('tag initialization timeout')
        # Cold store plus overlapping/disjoint masks while its fill is pending.
        for lane, mask in enumerate((1, 2, 5, 10, 3, 12, 15)):
            await b.send(BASE, 0x12345678 ^ (lane*0x11111111), mask, write=True)
        # Land a younger masked store on the response edge of the pending
        # fill. The bytes from the later accepted store must win the merge.
        assert b.pending, 'fill completed before coincidence stimulus'
        while b.cycle < b.pending[0][0]:
            await b.tick()
        coincidence_cycle = b.cycle
        await b.send(BASE, 0xa1b2c3d4, 6, write=True)
        assert b.accepted[-1][0] == coincidence_cycle, 'coincident store was deferred'
        assert b.trace[-1]['fill_valid'] and b.trace[-1]['fill_address'] == BASE
        await b.drain()
        assert any(row['merged'] for row in b.trace), 'no pending-fill merge exercised'
        await b.read(BASE)
        await b.read(BASE, probe=True)
        # No CPU token: consecutive warm stores exercise real RMW forwarding.
        start = len(b.writes)
        accepted_start = len(b.accepted)
        b.strict_writes = True
        for mask in range(16):
            await b.send(BASE+4, 0x98765432 ^ (mask*0x01010101), mask, write=True)
        await b.drain()
        assert len(b.writes)-start == 16, ('duplicate/lost warm store',len(b.writes)-start)
        arrivals = [cycle for cycle,_ in b.accepted[accepted_start:]]
        assert all(right-left == 1 for left,right in zip(arrivals,arrivals[1:])), arrivals
        b.strict_writes = False
        await b.read(BASE+4)
        await b.read(BASE, probe=True)
        # Two identical transactions are two stores, not payload deduplication.
        start = len(b.writes)
        for _ in range(2):
            await b.send(BASE+8,0x55aa55aa,15,write=True)
        await b.drain()
        assert len(b.writes)-start == 2
        # Each mask also survives a cold pending-fill merge: the second store
        # touches only its complement, so neither store erases the other's
        # selected bytes. This detects mask bugs hidden by later full writes.
        for mask in range(16):
            address = BASE+0x200+16*mask
            start = len(b.accepted)
            await b.send(address,0x01234567,mask,write=True)
            await b.send(address,0x89abcdef,15^mask,write=True)
            assert b.accepted[-1][0]-b.accepted[start][0] == 1
            # The TQ admits the registered lookup: the merge is reported in
            # the accepted request's following (Q2) cycle
            await b.tick()
            assert b.trace[-1]['merged'], ('complementary store did not merge',mask)
            await b.drain()
            await b.read(address)
        # Fill one conflicting line per way (one way's span apart): the dirty
        # oldest must reach far memory.
        geometry = CacheGeometry.from_port(dut.set_bits, dut.way_bits)
        for index in range(1,geometry.ways+1):
            await b.send(BASE+geometry.way_bytes*index,0x10203040+index,15,write=True)
            await b.drain()
        assert b.evictions
        await b.read(BASE)
        await b.read(BASE+4)
        await b.read(BASE+8)
    finally:
        Path('pipeline-tq.json').write_text(json.dumps(dict(cycles=b.cycle,
            accepted=b.accepted, writes=b.writes, responses=b.responses,
            evictions=b.evictions, trace=b.trace),indent=2)+'\n')
