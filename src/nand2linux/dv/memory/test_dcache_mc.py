"""Real D adapter/TQ + MC, independently modeled byte-addressed backing memory."""
import json
import os
from collections import deque
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.cache.test_store_misses import issue, finish
from src.nand2linux.dv.pmon.test_pmon_cache import BASE, pattern


SET_BITS = 6  # the targets' DCACHE_SET_ADRS_WIDTH
SETS = 1 << SET_BITS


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
        self.clean_lookups = []
        self.clean_stalls = 0
        self.host_done = []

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
        # fence.i clean: every CACHE_CLEAN_LU lookup (cycle, set), sweep
        # cycles with no clean issued while the buffer is full, host answers
        clean = int(d.obs_lookup_valid.value) and int(d.obs_lookup_op.value) == 0
        if clean:
            self.clean_lookups.append((self.n, (int(d.obs_lookup_address.value) >> 4) & (SETS - 1)))
        if int(d.clean_busy.value) and self.clean_lookups and not clean and int(d.ram_wr_free.value) == 0:
            self.clean_stalls += 1
        if int(d.host_rd_done.value):
            self.host_done.append((self.n, int(d.host_rd_word.value)))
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
            sdram_req_ready=0,sdram_resp_valid=0,sdram_resp_data=0,sdram_idle=1,pressure_write=0,
            clean_start=0,clean_fetch_quiet=1).items():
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


async def fence(b, host=None, release=0, bound=3000):
    """Pulse fence.i's clean (optionally a host read arriving in DRAIN, held
    until answered; a stopped device is released `release` cycles later);
    return its clean lookups and the cycle it started."""
    first, start, answered = len(b.clean_lookups), b.n, len(b.host_done)
    await b.tick(clean_start=1)
    await b.tick(clean_start=0)
    if host is not None:
        await b.tick(host_rd_req=(1 << 69) | ((host >> 2) << 36))
    for _ in range(release):
        assert int(b.d.clean_busy.value) and len(b.host_done) == answered
        await b.tick()
    b.run_backend = True
    for _ in range(bound):
        if host is not None and len(b.host_done) > answered:
            await b.tick(host_rd_req=0)
            host = None
        if not int(b.d.clean_busy.value) and host is None:
            return b.clean_lookups[first:], start
        await b.tick()
    raise AssertionError(('clean timeout', len(b.clean_lookups) - first, list(b.trace)))


def walk_ok(lookups):
    """New sets are issued in order, every set at least once."""
    sets = [s for _, s in lookups]
    assert set(sets) == set(range(SETS)), sorted(set(range(SETS)) - set(sets))
    firsts = sorted(set(sets), key=sets.index)
    assert firsts == list(range(SETS)), firsts


@cocotb.test()
async def fence_clean(d):
    """fence.i writes back exactly the dirty lines and keeps them valid; it
    waits for a pending store fill, stalls (never drops) on a full write
    buffer, cleans dirty ways of one set back to back while credit remains,
    costs one lookup per set when nothing is dirty, and holds a host read
    that arrives during its drain until it is done."""
    b = MemorySystem(d)
    try:
        await b.init()
        # Fence A. Four dirty ways of set 0, one dirty line in sets 1..20,
        # clean (read-only) lines in sets 21..28
        dirty = [BASE+4096*i for i in range(4)] + [BASE+16*k for k in range(1, 21)]
        for i, address in enumerate(dirty):
            value = 0xC1EA0000+i
            out = await issue(b, address, value=value)
            b.store(address, value)
            await finish(b, out, 200)
            await b.drain()
        for k in range(21, 29):
            out = await issue(b, BASE+0x8000+16*k)
            await finish(b, out, 200)
            await b.drain()
        assert not any(op['write'] for op in b.operations), 'priming must not evict'
        # A store miss waits in its merge buffer (no device service) and the
        # write buffer is full: the clean drains the fill first and may not
        # issue without credit
        b.run_backend = False
        pending = BASE+16*60
        out = await issue(b, pending, value=0x5A5A5A5A)
        b.store(pending, 0x5A5A5A5A)
        assert not out['mem_hold_Q105H'] and len(b.accepted) == 1
        pressure = [(BASE+0x20000+16*i) >> 4 for i in range(4)]
        for line in pressure:
            await b.tick(pressure_write=(1 << 156) | (line << 128) | pattern(line))
        await b.tick(pressure_write=0)
        assert int(d.ram_wr_free.value) == 0
        start = len(b.operations)
        await b.tick(clean_start=1)
        await b.tick(clean_start=0)
        for _ in range(60):
            await b.tick()
            assert int(d.clean_busy.value) and not b.clean_lookups and len(b.operations) == start
            assert not int(d.ready_Q102H.value), 'the core is held during the clean'
        b.run_backend = True
        for _ in range(3000):
            if not int(d.clean_busy.value):
                break
            await b.tick()
        else:
            raise AssertionError(('clean timeout', len(b.clean_lookups), list(b.trace)))
        sweep = list(b.clean_lookups)
        walk_ok(sweep)
        fill_cycle = [n for n, _, line in b.fills if line == pending >> 4]
        assert fill_cycle and fill_cycle[0] < sweep[0][0], ('clean before the pending fill', fill_cycle, sweep[0])
        await b.drain()
        writes = [op['address'] >> 4 for op in b.operations[start:] if op['write']]
        expected = sorted(pressure + [a >> 4 for a in dirty] + [pending >> 4])
        assert sorted(writes) == expected, ('write-backs', [hex(w) for w in writes])
        assert b.clean_stalls > 0, 'the sweep never met a full write buffer'
        for address in dirty + [pending]:
            for i in range(16):
                assert b.memory.get(address+i, b.byte(address+i)) == b.oracle.get(address+i, b.byte(address+i))
        # Lines stay valid: every dirty line hits with no refill
        fills = len(b.fills)
        for address in dirty + [pending]:
            out = await issue(b, address)
            assert not out['mem_hold_Q105H'] and out['rd_word_Q105H'] == b.word(address), hex(address)
        assert len(b.fills) == fills and not b.accepted
        await b.drain()
        # Fence B. The empty buffer's credit lets the four dirty ways of set 0
        # issue back to back. A store miss keeps DRAIN open (device stopped);
        # a host read arrives in DRAIN and becomes issuable exactly when the
        # fill installs, the cycle DRAIN ends: it must wait for the whole
        # clean and be answered exactly once, with the stored word
        again = [BASE+4096*i for i in range(4)] + [BASE+16*k for k in range(1, 4)]
        for i, address in enumerate(again):
            value = 0xB0B00000+i
            out = await issue(b, address, value=value)
            b.store(address, value)
            assert not out['mem_hold_Q105H']
        await b.drain()
        b.run_backend = False
        late = BASE+16*61
        out = await issue(b, late, value=0x1A7E1A7E)
        b.store(late, 0x1A7E1A7E)
        assert not out['mem_hold_Q105H'] and len(b.accepted) == 1
        again.append(late)
        start, hosts = len(b.operations), len(b.host_done)
        lookups, fence_start = await fence(b, host=BASE+4096*2, release=30)
        await b.drain()
        walk_ok(lookups)
        assert len(lookups) == SETS + 3, ('one lookup per set plus a repeat per further dirty way', len(lookups))
        set0 = [n for n, s in lookups if s == 0]
        assert set0 == list(range(set0[0], set0[0]+4)), ('dirty ways of one set not back to back', set0)
        writes = [op['address'] >> 4 for op in b.operations[start:] if op['write']]
        assert sorted(writes) == sorted(a >> 4 for a in again), [hex(w) for w in writes]
        host = b.host_done[hosts:]
        assert len(host) == 1 and host[0][1] == b.word(BASE+4096*2), host
        assert host[0][0] > lookups[-1][0], ('host read answered during the clean', host, lookups[-1])
        # Fence C. Nothing dirty: one lookup per set, every cycle, no write
        start = len(b.operations)
        lookups, fence_start = await fence(b)
        await b.drain()
        assert [s for _, s in lookups] == list(range(SETS)), lookups
        assert [n for n, _ in lookups] == list(range(lookups[0][0], lookups[0][0]+SETS)), 'clean sweep not back to back'
        assert not b.operations[start:], b.operations[start:]
        d._log.info('FENCE_CLEAN PASS cycles=%d writebacks=%d stalls=%d sweepA=%d lookupsB=%d sweepC=%d',
                    b.n, len(expected) - len(pressure), b.clean_stalls, sweep[-1][0] - sweep[0][0] + 1,
                    SETS + 3, lookups[-1][0] - lookups[0][0] + 1)
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'fence-clean.json').write_text(
            json.dumps(dict(operations=b.operations, fills=b.fills, cleans=b.clean_lookups,
                            stalls=b.clean_stalls, host=b.host_done, trace=list(b.trace)), indent=2)+'\n')
