"""Two I owners, stalled acceptance and a younger demand returning first; the
MC class of each offer and the promotion of an accepted prefetch (#268)."""
import cocotb

from src.nand2linux.dv.cache.test_store_misses import save
from src.nand2linux.dv.pmon.test_pmon_cache import BASE, Cache


@cocotb.test()
async def queued_fetch_owners(d):
    class FetchMemory(Cache):
        def __init__(self, dut):
            super().__init__(dut, True)
            self.offers = []
            self.returns = []
            self.promotes = []

        def memory_delay(self, port, line):
            return 180 if port == 'line' and line == (BASE+16) >> 4 else 5

        def observe_edge(self, phase):
            if phase != 'before' or int(d.rst.value):
                return
            req = int(d.line_req.value)
            if req >> 28:
                self.offers.append(dict(cycle=self.n, line=req & ((1 << 28)-1),
                    ident=int(d.line_req_id.value), ready=int(d.line_req_ready.value),
                    demand=int(d.line_req_demand.value)))
            if int(d.line_promote_valid.value):
                self.promotes.append((self.n, int(d.line_promote_line.value)))
            if int(d.line_late.value):
                self.returns.append((self.n,int(d.line_late_id.value)))

    b = FetchMemory(d)
    try:
        await b.init()
        for _ in range(80):
            out = await b.tick(fetch_word_addr_Q100H=BASE >> 2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
            if out['ready_Q101H']:
                assert out['instruction_Q101H'] == BASE ^ 0x13579BDF
                break
        else:
            raise AssertionError('initial demand did not return')
        await b.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        for _ in range(40):
            if any(line == (BASE+16) >> 4 for _,line in b.reads):
                break
            await b.tick()
        else:
            raise AssertionError(('prefetch not accepted',b.reads))
        prefetch = next(o for o in b.offers if o['ready'] and o['line'] == (BASE+16) >> 4)
        first = next(o for o in b.offers if o['ready'] and o['line'] == BASE >> 4)
        assert first['demand'] == 1 and prefetch['demand'] == 0, (first, prefetch)
        before = len(b.offers)
        far = BASE+0x1000
        d.line_req_ready.value = 0
        for _ in range(20):
            await b.tick(fetch_word_addr_Q100H=far >> 2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
        held = b.offers[before:]
        assert len(held) >= 8 and all(not o['ready'] for o in held), held
        assert len({(o['line'],o['ident']) for o in held}) == 1, held
        assert held[0]['line'] == far >> 4 and held[0]['ident'] != prefetch['ident'], held
        assert not any(cycle > prefetch['cycle'] and ident == prefetch['ident'] for cycle,ident in b.returns)
        d.line_req_ready.value = 1
        for _ in range(40):
            out = await b.tick()
            if out['ready_Q101H']:
                assert out['instruction_Q101H'] == far ^ 0x13579BDF, out
                break
        else:
            raise AssertionError(('younger demand waited behind prefetch',b.offers,b.returns))
        # Prefetch is still owed when the newer demand has returned and served.
        assert any(due > b.n for due,port,_ in b.pending if port == 'line')
        assert b.returns[-1][1] == held[0]['ident'], b.returns
        assert all(o['demand'] for o in b.offers if o['line'] == far >> 4), b.offers
        # A demand lookup of the still-owed prefetch line promotes it at the
        # MC: exactly one promotion pulse with that line, then it is served
        assert not b.promotes, b.promotes
        for _ in range(250):
            out = await b.tick(fetch_word_addr_Q100H=(BASE+16) >> 2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
            if out['ready_Q101H']:
                assert out['instruction_Q101H'] == (BASE+16) ^ 0x13579BDF, out
                break
        else:
            raise AssertionError(('promoted prefetch not served', b.promotes))
        assert [line for _, line in b.promotes] == [(BASE+16) >> 4], b.promotes
        await b.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        await b.drain()
        assert len([o for o in b.offers if o['ready'] and o['line'] == far >> 4]) == 1
        assert not b.line_metadata
        # Bypass also retains an unaccepted offer across a PC redirect. The
        # old response cannot become the instruction at the newer address.
        await b.tick(rst=1,enable=0,fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        await b.tick(rst=0,line_req_ready=0)
        start_reads = len(b.reads)
        await b.tick(fetch_word_addr_Q100H=BASE >> 2,fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
        redirected = BASE+0x2400
        for _ in range(4):
            out = await b.tick(fetch_word_addr_Q100H=redirected >> 2)
            assert not out['ready_Q101H'] and len(b.reads) == start_reads
            assert int(d.line_req.value) & ((1 << 28)-1) == BASE >> 4
        d.line_req_ready.value = 1
        for _ in range(40):
            out = await b.tick()
            if out['ready_Q101H']:
                assert out['instruction_Q101H'] == redirected ^ 0x13579BDF, out
                break
        else:
            raise AssertionError('bypass redirect did not complete')
        assert [line for _,line in b.reads[start_reads:]] == [BASE >> 4, redirected >> 4], b.reads
        assert all(o['demand'] for o in b.offers if o['cycle'] >= b.offers[-1]['cycle'] - 8), 'bypass offer not demand'
        await b.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        await b.drain()
        d._log.info('ICACHE_QUEUED_FETCH_OWNERS PASS cycles=%d',b.n)
    finally:
        save('icache-mc-owners',dict(offers=b.offers,returns=b.returns,reads=b.reads,trace=list(b.trace)))
