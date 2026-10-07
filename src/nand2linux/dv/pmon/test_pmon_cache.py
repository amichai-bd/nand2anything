"""Public cache transactions: independent cold/warm/memory-data witnesses."""
from collections import Counter, deque
from pathlib import Path
import json
import os
import cocotb
from cocotb.triggers import Timer

BASE = 0x80010000


def pattern(line):
    return sum((((line << 4) + 4*i) ^ 0x13579bdf) << (32*i) for i in range(4))


class Cache:
    def __init__(self, d, instruction=False):
        self.d, self.i = d, instruction
        self.n = 0
        self.count = Counter()
        self.pending = []
        self.memory = {}
        self.fill_metadata = {}
        self.line_metadata = {}
        self.response_deferrals = []
        self.reads = []
        self.writes = []
        self.delay = 5
        self.probe_delay = 1
        self.probe_accept = True
        self.queue_witnesses = []
        self.trace = deque(maxlen=24)
        self.witness_trace = None

    def observe_edge(self, phase):
        """Optional fixture-port observation; the public transaction driver owns time."""

    def memory_delay(self, port, line):
        return self.delay

    async def settled(self):
        """Optional settled pre-edge hook; it must restore every input it drives."""

    async def tick(self, **kw):
        d = self.d
        d.clk.value = 0
        for k,v in kw.items():
            getattr(d,k).value=v
        d.line_late.value = 0
        if not self.i:
            d.fill_late.value = 0
        else:
            d.iprobe_rsp_valid.value = 0
        for due, port, value in list(self.pending):
            if due == self.n:
                if port == 'probe':
                    d.iprobe_rsp_valid.value = 1
                else:
                    getattr(d,port+'_late').value=1
                    getattr(d,port+'_late_line').value=value
                    if port == 'line' and self.i:
                        d.line_late_id.value = self.line_metadata.pop(due)
                    if port == 'fill':
                        ident, line = self.fill_metadata.pop(due)
                        d.fill_late_id.value = ident
                        d.fill_late_addr.value = line
                self.pending.remove((due,port,value))
        await Timer(19,unit='ns')
        if self.i and hasattr(d, 'iprobe_accepted'):
            d.iprobe_accepted.value = int(self.probe_accept and
                (int(d.iprobe_req.value) >> 28) and not int(d.iprobe_rsp_valid.value) and
                not any(port == 'probe' for _,port,_ in self.pending))
        await Timer(1,unit='ns')
        ev=int(d.pmon_events.value)
        out={name:int(getattr(d,name).value) for name in
             (('ready_Q101H','instruction_Q101H','init_done','drained') if self.i else
              ('ready_Q102H','rd_word_Q105H','mem_hold_Q105H','pte_retry_Q105H','init_done','drained'))}
        if not int(d.rst.value):
            # External request/response timing is the duration oracle.
            wait_id = 3 if self.i else 4
            expected_wait = (int(d.fetch_rd_en_Q100H.value) and not out['ready_Q101H']) if self.i else out['mem_hold_Q105H']
            assert ((ev >> (35-wait_id)) & 1) == int(expected_wait), (self.n, out, ev)
            self.trace.append(dict(cycle=self.n, stimulus=kw, events=ev,
                queue_free=int(d.queue_free.value) if self.i else None, line_req=int(d.line_req.value),
                line_late=int(d.line_late.value), **out))
            if self.i and ev & (1 << (35-27)):
                self.queue_witnesses.append((self.n,int(d.queue_free.value)))
                if self.witness_trace is None:self.witness_trace=list(self.trace)
                assert int(d.queue_free.value) < 2
            for event in range(1,36):
                self.count[event]+=(ev>>(35-event))&1
            for port in (('line',) if self.i else ('line','fill')):
                req=int(getattr(d,'line_req' if port=='line' else 'fill_req').value)
                if req>>28 and (not self.i or int(d.line_req_ready.value)) and (port != 'fill' or int(d.fill_req_ready.value)):
                    line=req&((1<<28)-1)
                    self.reads.append((self.n,line))
                    due = self.n+self.memory_delay(port,line)
                    # Each response port can deliver once per clock. The
                    # configured delay is its earliest service opportunity;
                    # preserve colliding owners in later free opportunities.
                    booked = self.line_metadata if self.i else self.fill_metadata
                    if self.i or port == 'fill':
                        earliest = due
                        while due in booked:
                            due += 1
                        if due != earliest:
                            self.response_deferrals.append((port, earliest, due))
                    if port == 'line' and self.i:
                        self.line_metadata[due] = int(d.line_req_id.value)
                    if port == 'fill':
                        self.fill_metadata[due] = (int(d.fill_req_id.value), line)
                    self.pending.append((due,port,self.memory.get(line,pattern(line))))
            if self.i:
                accepted = (bool(int(d.iprobe_accepted.value)) if hasattr(d, 'iprobe_accepted') else
                    (int(d.iprobe_req.value)>>28 and not int(d.iprobe_rsp_valid.value)
                     and not any(port=='probe' for _,port,_ in self.pending)))
                if accepted:
                    self.pending.append((self.n+self.probe_delay,'probe',0))
            else:
                wr=int(d.wr_line_req.value)
                if wr>>156:
                    line=(wr>>128)&((1<<28)-1)
                    data=wr&((1<<128)-1)
                    self.writes.append((line,data))
                    self.memory[line]=data
        await self.settled()
        self.observe_edge('before')
        d.clk.value=1
        await Timer(20,unit='ns')
        self.observe_edge('after')
        self.n+=1
        assert self.n<10000
        return out

    async def init(self):
        d=self.d
        common=dict(clk=0,rst=1,enable=1,line_resp=0,
                    line_late=0,line_late_line=0)
        if self.i:
            common.update(line_req_ready=1,line_late_id=0,fetch_word_addr_Q100H=BASE>>2,fetch_lookup_Q100H=0,
                fetch_rd_en_Q100H=0,invalidate=0,dclean_busy=0,iprobe_rsp_valid=0,iprobe_rsp_hit=0,iprobe_rsp_line=0)
        else:
            common.update(lookup_addr_Q102H=BASE,lookup_valid_Q102H=0,
                lookup_write_Q102H=0,lookup_pte_Q102H=0,lookup_atomic_Q102H=0,
                ready_Q103H=1,req_Q103H=0,read_byte_en_Q103H=15,iprobe_req=0,host_rd_req=0,
                ram_wr_ready=1,ram_wr_free=4,fill_resp=0,fill_late=0,fill_late_line=0,
                fill_req_ready=1,fill_late_id=0,fill_late_addr=0,
                clean_start=0,clean_fetch_quiet=1)
        if self.i and hasattr(d, 'iprobe_accepted'):
            d.iprobe_accepted.value = 0
        for k,v in common.items():getattr(d,k).value=v
        await self.tick()
        await self.tick(rst=0)
        for _ in range(2048):
            o=await self.tick()
            if o['init_done']:break
        else:assert False,'tag init timeout'
        assert sum(self.count.values())==0,self.count

    async def drain(self):
        for _ in range(256):
            o=await self.tick()
            if o['drained'] and not self.pending:return
        assert False,'cache drain timeout'

    async def data(self,address,write=None,pte=False,expected_word=None):
        for _ in range(256):
            o=await self.tick(lookup_addr_Q102H=address,lookup_valid_Q102H=1,
                lookup_write_Q102H=write is not None,lookup_pte_Q102H=pte)
            if o['ready_Q102H']:break
        else:assert False,'data admission timeout'
        req=((1<<69) if write is None else (1<<68)) | ((address>>2)<<36)
        if write is not None:req|=(15<<32)|write
        await self.tick(lookup_valid_Q102H=0,req_Q103H=req)
        await self.tick(req_Q103H=0)
        o=await self.tick()  # selected data edge has completed; Q105 response
        for _ in range(256):
            if not o['mem_hold_Q105H']:break
            o=await self.tick()
        else:assert False,'data completion timeout'
        if write is None and not pte:
            line=address>>4
            expected=(self.memory.get(line,pattern(line))>>(32*((address>>2)&3)))&0xffffffff
            if expected_word is not None:expected=expected_word
            assert o['rd_word_Q105H']==expected,(hex(address),o,hex(expected))
        await self.drain()


@cocotb.test()
async def pmon_dcache(dut):
    b=Cache(dut)
    await b.init()
    await b.data(BASE)
    assert (b.count[15],b.count[16],b.count[18])==(1,1,1),b.count
    hold=b.count[4]
    assert hold>0,b.count
    await b.data(BASE)
    assert (b.count[15],b.count[16],b.count[18],b.count[4])==(2,1,1,hold),b.count
    # Four dirty conflicting ways then a fifth allocation must write back one line.
    # Geometry:64 sets of16-byte lines;4096 spacing remains conflicting.
    for i in range(5):
        await b.data(BASE+4096*i,write=0x12340000+i)
    assert b.count[17]==4 and b.count[19]>=1,(b.count,b.writes)
    assert b.count[19]==len(b.writes),b.count
    assert b.count[18]==len(b.reads),b.count
    assert all((data&0xffffffff)==0x12340000+((line*16-BASE)//4096) for line,data in b.writes)
    # Held idle request qualifiers are not occurrences and a PTE miss is separate.
    before=b.count.copy()
    for _ in range(7):await b.tick(ready_Q103H=0)
    assert b.count==before,(b.count,before)
    await b.tick(ready_Q103H=1)
    await b.data(BASE+0x20000,pte=True)
    assert b.count[16]==2,b.count
    dut._log.info('PMON_DCACHE PASS cycles=%d events=%s',b.n,dict(b.count))


@cocotb.test()
async def pmon_icache(dut):
    b=Cache(dut,True)
    await b.init()
    async def fetch(address):
        for _ in range(256):
            o=await b.tick(fetch_word_addr_Q100H=address>>2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
            if o['ready_Q101H']:
                assert o['instruction_Q101H']==((address^0x13579bdf)&0xffffffff)
                break
        else:assert False,'fetch completion timeout'
        await b.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        await b.drain()
    await fetch(BASE)
    assert b.count[12]==1 and b.count[13]==1 and b.count[3]>0,b.count
    assert b.count[14]==len(b.reads)>=1,b.count
    before=b.count.copy()
    await fetch(BASE+4)
    assert b.count==before,(b.count,before)
    await fetch(BASE+16)  # prefetched neighbor: no new demand miss
    assert b.count[13]==1,b.count
    await fetch(BASE+0x1000)
    assert b.count[13]==2,b.count
    assert b.count[14]==len(b.reads),b.count
    dut._log.info('PMON_ICACHE PASS cycles=%d events=%s',b.n,dict(b.count))


@cocotb.test()
async def pmon_icache_queue(dut):
    """Legacy event27 stays low; two lifetime owners refuse unrelated demand."""
    import random
    from src.nand2linux.dv.performance.test_pipeline_fetch_policy import PolicyCache
    rng=random.Random(101)
    class QueueCache(PolicyCache):
        def memory_delay(self, port, line):
            return self.delay
    b=QueueCache(dut,'queue')
    credit_waits=[]
    try:
        await b.init()
        for cycle in range(3000):
            address=BASE+16*rng.randrange(64)
            b.delay=1+rng.randrange(9)
            o=await b.tick(fetch_word_addr_Q100H=address>>2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
            if o['ready_Q101H']:
                assert o['instruction_Q101H']==((address^0x13579bdf)&0xffffffff)
            row=b.edges[-2]  # pre-edge lookup/admission and retained terminal ownership
            free=b.trace[-1]['queue_free']
            assert free >= 2, (row,free)
            assert b.count[27] == 0 and not b.queue_witnesses, (row,dict(b.count))
            owners=row['owner_lines_at_edge']
            if (not o['ready_Q101H'] and len(owners)==2 and address>>4 not in owners
                    and not row['accept_valid']):
                credit_waits.append(dict(cycle=row['cycle'],address=address,
                    owners=owners,queue_free=free))
        await b.quiet()
        assert b.count[27] == 0 and not b.queue_witnesses, dict(b.count)
        assert credit_waits, 'no public demand refused by two occupied lifetime credits'
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'queue-witness.json').write_text(
            json.dumps(dict(legacy_event27=0,owner_credit_waits=credit_waits),indent=2)+'\n')
        dut._log.info('PMON_IQUEUE PASS seed=101 cycles=%d event27=0 owner_credit_waits=%d',b.n,len(credit_waits))
    finally:
        b.save_policy()


@cocotb.test()
async def pmon_dcache_fill_blocked(dut):
    """Count qualified public fill windows, excluding pure admission tokens."""
    class FillCache(Cache):
        def __init__(self, d):
            super().__init__(d)
            self.edges = []

        def observe_edge(self, phase):
            if phase != 'before':
                return
            names = ('rst', 'enable', 'init_done', 'lookup_valid_Q102H',
                     'lookup_addr_Q102H', 'lookup_write_Q102H',
                     'lookup_pte_Q102H', 'lookup_atomic_Q102H',
                     'ready_Q102H', 'req_Q103H', 'fill_req', 'fill_late',
                     'fill_late_line', 'pmon_events')
            self.edges.append(dict(cycle=self.n,
                **{name: int(getattr(self.d, name).value) for name in names}))

    b = FillCache(dut)
    episodes = []
    try:
        await b.init()
        assert b.count[28] == 0  # reset/tag sweep is not fill pressure
        await b.data(BASE)
        assert b.count[28] == 0  # no younger lookup while filling this read
        # Warm-match-only refusal remains an independent negative.
        negative_start = b.count[28]
        refused = 0
        for _ in range(16):
            o = await b.tick(lookup_addr_Q102H=BASE, lookup_valid_Q102H=1,
                lookup_atomic_Q102H=1, lookup_write_Q102H=0)
            refused += not o['ready_Q102H']
            assert b.count[28] == negative_start
            if o['ready_Q102H']:
                break
        else:
            assert False, 'warm-match completion bound'
        assert refused > 0
        await b.tick(lookup_valid_Q102H=0, lookup_atomic_Q102H=0)
        await b.drain()

        a, c = BASE + 0x1000, BASE + 0x2000
        def store(address, value):
            return (1 << 68) | ((address >> 2) << 36) | (15 << 32) | value

        b.delay = 12
        begin = b.count[28]
        # Two distinct cold stores remain checked. The first response cycle
        # refuses admission; later ordinary traffic may proceed during fills.
        # PTE/atomic lookups still wait for the complete pending fill.
        for address, value in ((a, 0x11223344), (c, 0x55667788)):
            accepted = b.n
            o = await b.tick(lookup_valid_Q102H=1, lookup_write_Q102H=1,
                lookup_addr_Q102H=address)
            assert o['ready_Q102H'], (accepted, o)
            episode = dict(address=address, value=value, accepted=accepted,
                           token_only=[], qualified=[], excluded=[])
            episodes.append(episode)
            # E+1 issues the admitted Q103 request; E+2 is tag classification.
            # Both refuse a younger RAM lookup but neither has a fill yet.
            for request in (store(address, value), 0):
                o = await b.tick(lookup_addr_Q102H=BASE + 0x3000,
                                 req_Q103H=request)
                row = b.edges[-1]
                assert not o['ready_Q102H'], row
                assert not row['fill_req'] >> 28 and not row['fill_late'], row
                assert b.count[28] - begin == sum(len(e['qualified']) for e in episodes)
                episode['token_only'].append(row['cycle'])
            # E+3 is the response following tag and selected-data edges. The
            # known cold address must start exactly one public fill here.
            # A delay of12 keeps it outstanding through the consuming return
            # edge:13 sampled edges. Idle/non-RAM and one admitted ordinary
            # lookup are negatives; maintenance lookups remain fill-refused.
            for offset in range(b.delay + 1):
                kind = ('normal', 'normal', 'idle', 'nonram', 'pte', 'atomic')[offset] if offset < 6 else ('pte' if offset % 2 == 0 else 'atomic')
                o = await b.tick(lookup_valid_Q102H=kind != 'idle',
                    lookup_addr_Q102H=0 if kind == 'nonram' else BASE + 0x3000,
                    lookup_write_Q102H=kind not in ('pte', 'atomic'),
                    lookup_pte_Q102H=kind == 'pte',
                    lookup_atomic_Q102H=kind == 'atomic', req_Q103H=0)
                row = b.edges[-1]
                assert row['cycle'] == accepted + 3 + offset, row
                assert bool(row['fill_req'] >> 28) == (offset == 0), row
                if offset == 0:
                    assert row['fill_req'] & ((1 << 28) - 1) == address >> 4, row
                    episode['fill_request'] = row['cycle']
                assert bool(row['fill_late']) == (offset == b.delay), row
                if offset == b.delay:
                    assert row['fill_late_line'] == pattern(address >> 4), row
                    episode['fill_return'] = row['cycle']
                expected = offset == 0 or kind in ('pte', 'atomic')
                # Expected count comes from the fixed public lifetime and
                # independent qualifiers, never from !ready or the PMON bit.
                if expected:
                    assert not o['ready_Q102H'], row
                    episode['qualified'].append(row['cycle'])
                else:
                    if offset == 1:
                        assert o['ready_Q102H'], ('ordinary lookup should proceed during fill', row)
                    episode['excluded'].append(dict(cycle=row['cycle'], kind=kind))
                assert ((row['pmon_events'] >> (35 - 28)) & 1) == expected, (kind, row)
                assert b.count[28] - begin == sum(len(e['qualified']) for e in episodes)
            assert len(episode['qualified']) == 10, episode
            await b.tick(lookup_valid_Q102H=0, lookup_pte_Q102H=0,
                         lookup_atomic_Q102H=0)
            await b.drain()
            assert b.count[28] - begin == sum(len(e['qualified']) for e in episodes)

        assert b.count[28] - begin == 20, (episodes, b.count)
        # Both stores and every untouched word are independently visible.
        for address, value in ((a, 0x11223344), (c, 0x55667788)):
            for offset in range(0, 16, 4):
                await b.data(address + offset, expected_word=value if offset == 0
                             else (address + offset) ^ 0x13579bdf)
        assert b.count[28] - begin == 20
        # Bypass RAM lookup has no cache-fill event; change mode only drained.
        for _ in range(3):
            await b.tick(enable=0, lookup_valid_Q102H=1, lookup_addr_Q102H=BASE)
        assert b.count[28] - begin == 20
        dut._log.info('PMON_DFILL PASS cycles=%d blocked=20 token_only=4 warm_only_refused=%d', b.n, refused)
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO']) / 'dcache-fill-witness.json').write_text(
            json.dumps(dict(episodes=episodes, events=dict(b.count), edges=b.edges), indent=2) + '\n')
