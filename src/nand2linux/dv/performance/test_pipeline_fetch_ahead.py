"""Fixed8+2 public data/traffic/credit obligations; no RTL-derived data oracle."""
import json
from pathlib import Path

import cocotb

from .test_pipeline_cache import BASE
from .test_pipeline_fetch_policy import PolicyCache


class AheadCache(PolicyCache):
    def __init__(self, dut, label, delay=5):
        super().__init__(dut, label)
        self.delay = delay
        self.cancels = []
        self.extra = []

    def memory_delay(self, port, line):
        return self.delay

    def observe_edge(self, phase):
        super().observe_edge(phase)
        if int(self.d.rst.value) or phase != 'before':
            return
        r = self.edges[-1]
        if r['ahead_issue']:
            self.extra.append((self.n, r['accept_address'] >> 4))
        if r['ahead_cancel']:
            self.cancels.append((self.n, r['lookup_response_line']))
        # Each owned public lookup uses one TQ entry until the hit/cancel or
        # final fill. The owner remains through INSTALL, so TQ can release
        # earlier, but no occupied TQ may exist without an accepted identity.
        assert int(self.d.queue_free.value) >= 4-len(r['owner_lines_at_edge']), (r, self.owners)
        if r['fetch_lookup'] and r['fetch_ready']:
            expected = self.oracle.read(r['fetch_address'])
            # ByteMemory uses the same address pattern as external memory,
            # independently of selected array/line output and owner state.
            assert int(self.d.instruction_Q101H.value) == expected, (r, expected)

    async def lookup_only(self, address):
        for _ in range(512):
            out = await self.tick(fetch_word_addr_Q100H=address >> 2,
                                  fetch_lookup_Q100H=1, fetch_rd_en_Q100H=0)
            if out['ready_Q101H']:
                assert out['instruction_Q101H'] == address ^ 0x13579bdf
                return
        raise AssertionError(('lookup bound', address, self.owners))


async def hit_offers(d):
    b = AheadCache(d, 'ahead-hits', delay=17)
    try:
        await b.init()
        # Warm two lines in real L1, then remove their retained residency by
        # eight other demands. No consume-triggered memory prefetch is used.
        for address in (BASE+16, BASE+32):
            await b.lookup_only(address)
            await b.quiet()
        for i in range(8):
            await b.fetch(BASE+0xff0+0x1000*i)
            await b.quiet()
        start_reads, start_admissions = len(b.reads), len(b.admissions)
        await b.lookup_only(BASE)
        for _ in range(20):
            await b.tick(fetch_word_addr_Q100H=BASE >> 2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=0)
        assert int(d.obs_ahead_valid.value) == 3, (b.extra,b.cancels)
        assert await b.fetch(BASE+16) == 1
        assert await b.fetch(BASE+32) == 1
        ahead_demands = [line for _,kind,line,tag in b.admissions[start_admissions:]
                         if kind == 'lookup' and tag == 5 and line in ((BASE+16)>>4,(BASE+32)>>4)]
        assert not ahead_demands, ('ahead delivery reissued demand',ahead_demands)
        assert [line for _,line in b.reads[start_reads:]] == [BASE>>4], b.reads
        await b.quiet()
        assert int(d.queue_free.value) == 4 and not b.owners
        return dict(extra=b.extra,cancels=b.cancels,reads=b.reads)
    finally:
        b.save_policy()


async def miss_cancel(d, promote_gap=None):
    b = AheadCache(d, 'cancel-'+str(promote_gap), delay=41)
    try:
        await b.init()
        for _ in range(20):
            await b.tick(fetch_word_addr_Q100H=BASE >> 2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=0)
            if b.extra:
                break
        else:
            raise AssertionError('extra offer not admitted')
        if promote_gap is not None:
            for _ in range(promote_gap):
                await b.tick()
            await b.fetch(BASE+16)
            if promote_gap <= 1:
                assert not any(line == (BASE+16)>>4 for _,line in b.cancels), b.cancels
            else:
                assert any(line == (BASE+16)>>4 for _,line in b.cancels), b.cancels
            assert sum(line == (BASE+16)>>4 for _,line in b.reads) == 1, b.reads
        else:
            for _ in range(15):
                await b.tick()
            assert {line for _,line in b.cancels} == {(BASE+16)>>4,(BASE+32)>>4}, b.cancels
            assert [line for _,line in b.reads] == [BASE>>4], ('extra miss reached MC',b.reads)
            # A different demand admitted before the older RAM response must
            # proceed on the released owner/TQ credits, returning its own data.
            await b.fetch(BASE+0x1ff0)
            assert sum(line == (BASE+0x1ff0)>>4 for _,line in b.reads) == 1
        await b.quiet()
        assert not b.owners and int(d.queue_free.value) == 4
        return dict(gap=promote_gap,extra=b.extra,cancels=b.cancels,reads=b.reads)
    finally:
        b.save_policy()


async def page_redirect_fence(d):
    evidence=[]
    for address,allowed in ((BASE+0xff0,set()),(BASE+0xfe0,{(BASE+0xff0)>>4}),
                            (0x83fffff0,set())):
        b=AheadCache(d,'page-'+hex(address),delay=17)
        try:
            await b.init()
            await b.lookup_only(address)
            for _ in range(12):await b.tick()
            assert {line for _,line in b.extra} <= allowed, (hex(address),b.extra)
            assert [line for _,line in b.reads]==[address>>4],b.reads
            await b.quiet()
            evidence.append(dict(address=address,extra=b.extra,reads=b.reads))
        finally:b.save_policy()
    for boundary in ('redirect','fence'):
        b=AheadCache(d,boundary+'-lookup',delay=17)
        try:
            await b.init()
            for _ in range(20):
                await b.tick(fetch_word_addr_Q100H=BASE>>2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=0)
                if b.extra:break
            else:raise AssertionError('no lookup boundary witness')
            if boundary=='redirect':
                await b.fetch(BASE+0x1ff0)
                assert not any(line in ((BASE+16)>>4,(BASE+32)>>4) for _,line in b.reads),b.reads
            else:
                await b.tick(invalidate=1,fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
                await b.tick(invalidate=0)
                await b.quiet()
                assert int(d.obs_ahead_valid.value)==0
                before=len(b.reads)
                await b.fetch(BASE+0xff0)
                assert len(b.reads)>before
            await b.quiet()
            assert int(d.queue_free.value)==4 and not b.owners
            evidence.append(dict(boundary=boundary,extra=b.extra,cancels=b.cancels,reads=b.reads))
        finally:b.save_policy()
    return evidence


async def insertion_conflict(d, second=False, reverse=False, newer_retained=False, selected_hit=False):
    b=AheadCache(d,'insertion-conflict-'+str(second)+'-'+str(reverse)+'-'+str(newer_retained)+'-'+str(selected_hit),delay=41)
    try:
        await b.init()
        for address in ((BASE+16,BASE+32,BASE+48) if selected_hit else (BASE+16,BASE+32)):
            await b.lookup_only(address)
            await b.quiet()
        for i in range(8):
            await b.fetch(BASE+0xff0+0x1000*i)
            await b.quiet()
        # Admit A while its next two L1 hits complete ahead. A's externally
        # scheduled RAM return will conflict with the consumed-ahead transfer.
        for _ in range(30):
            await b.tick(fetch_word_addr_Q100H=BASE>>2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=0)
            if int(d.obs_ahead_valid.value)==3 and b.pending:break
        else:raise AssertionError(('no ahead/fill overlap',b.extra,b.pending))
        due=next(due for due,port,_ in b.pending if port=='line')
        while b.n<due:await b.tick()
        first,other=(32,16) if reverse else (16,32)
        assert await b.fetch(BASE+first)==1 # consumes on A's external return edge
        if second:
            assert await b.fetch(BASE+other)==1 # normal fill still owns insertion
        if newer_retained:
            # Both ahead consumptions are owed while a full eight-slot buffer
            # receives A's normal fill. Consume a retained line on the first
            # transfer edge; its newer touch must win on the second transfer.
            assert second
            assert await b.fetch(BASE+0x3ff0) == 1
        else:
            await b.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        await b.quiet()
        if newer_retained:
            assert b.retention_model.recency[:3] == [(BASE+0x3ff0)>>4, (BASE+other)>>4, (BASE+first)>>4], b.retention_model.recency
        if selected_hit:
            # Consuming A+32 admits the original wanted A+48 memory-prefetch.
            # Its warmed L1 hit (not an extra offer) must own insertion while
            # at least one earlier consumption remains owed. No RTL force.
            answers=[r for r in b.edges if r['phase']=='before' and
                     r.get('owed_consumed_before') and r['normal_response'] and
                     r['lookup_response_valid'] and r['hit'] and
                     r['lookup_response_line']==(BASE+48)>>4 and
                     r['buffer_write'] and r['buffer_line']==(BASE+48)>>4]
            assert answers, 'no selected-hit versus owed-transfer witness'
        conflict=[r for r in b.edges if r['phase']=='before' and r['cycle']==due+1]
        assert len(conflict)==1 and conflict[0]['buffer_write'] and conflict[0]['buffer_line']==BASE>>4,conflict
        retained=[r for r in b.edges if r['phase']=='before' and r['cycle']>due+1 and
                  r['buffer_write'] and r['buffer_line']==(BASE+first)>>4]
        assert retained,'consumed ahead line lost its pending transfer'
        transferred={r['buffer_line'] for r in b.edges if r['phase']=='before' and
                     r['cycle']>due+1 and r['buffer_write']}
        required={(BASE+first)>>4} | ({(BASE+other)>>4} if second else set())
        assert required <= transferred, ('each consumed slot owes insertion',required,transferred)
        # End-of-page redirects slide/cancel all unconsumed offers. Retained
        # A+16 must still give its correct instruction without another lookup.
        await b.fetch(BASE+0x8ff0)
        before=len(b.admissions)
        for offset in ((other,first) if second else (first,)):
            latency=await b.fetch(BASE+offset)
            assert latency==1, ('consumed ahead line not retained',offset,latency,b.admissions[before:])
        assert not any(k=='lookup' and l in required and t==5 for _,k,l,t in b.admissions[before:])
        await b.quiet()
        return dict(return_cycle=due,second=second,reverse=reverse,newer_retained=newer_retained,selected_hit=selected_hit,conflict=conflict,retained=retained,transferred=sorted(transferred),extra=b.extra,reads=b.reads)
    finally:b.save_policy()


@cocotb.test(timeout_time=4000000, timeout_unit='ns')
async def fetch_ahead(d):
    hit = await hit_offers(d)
    cancel = await miss_cancel(d)
    # Demand on Q2, on Q3 answer, and after the answer. The last case must
    # observe the cancelled extra identity followed by normal demand service.
    promotions = [await miss_cancel(d,gap) for gap in (0,1,2)]
    boundaries=await page_redirect_fence(d)
    conflict=[await insertion_conflict(d),await insertion_conflict(d,second=True),
              await insertion_conflict(d,second=True,reverse=True),
              await insertion_conflict(d,second=True,newer_retained=True),
              await insertion_conflict(d,second=True,reverse=True,newer_retained=True),
              await insertion_conflict(d,second=True,selected_hit=True),
              await insertion_conflict(d,second=True,reverse=True,selected_hit=True)]
    Path('fetch-ahead-summary.json').write_text(json.dumps(dict(hit=hit,cancel=cancel,promotions=promotions,boundaries=boundaries,conflict=conflict),indent=2)+'\n')
