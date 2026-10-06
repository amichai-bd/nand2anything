"""Queued fill offers survive stalls and responses return by retained identity."""
import cocotb

from src.nand2linux.dv.cache.test_store_misses import issue, finish, save
from src.nand2linux.dv.pmon.test_pmon_cache import BASE, Cache, pattern


@cocotb.test()
async def queued_fill_owners(d):
    class Reordered(Cache):
        def __init__(self, dut):
            super().__init__(dut)
            self.offers = []
            self.returns = []

        def memory_delay(self, port, line):
            if port == 'fill':
                index = line - (BASE >> 4)
                return 20 if index == 4 else 180 - index*24
            return 5

        def observe_edge(self, phase):
            if phase != 'before' or int(d.rst.value):
                return
            req = int(d.fill_req.value)
            if req >> 28:
                self.offers.append(dict(cycle=self.n, line=req & ((1 << 28)-1),
                    ident=int(d.fill_req_id.value), ready=int(d.fill_req_ready.value),
                    demand=int(d.fill_req_demand.value)))
            if int(d.fill_late.value):
                self.returns.append((self.n, int(d.fill_late_id.value), int(d.fill_late_addr.value)))

    b = Reordered(d)
    try:
        await b.init()
        d.fill_req_ready.value = 0
        for index in range(4):
            out = await issue(b, BASE+16*index, value=0xDA000000+index)
            assert not out['mem_hold_Q105H'], (index, out)
        # Promote an already queued store using a fully covered load; no fill
        # response is available, so its completion proves early forwarding too.
        out = await issue(b, BASE)
        assert not out['mem_hold_Q105H'] and out['rd_word_Q105H'] == 0xDA000000
        out = await issue(b, BASE+64)
        assert out['mem_hold_Q105H'] and not b.reads
        for _ in range(7):
            out = await b.tick()
            assert out['mem_hold_Q105H'] and not b.reads
        stalled = [(o['line'], o['ident']) for o in b.offers if not o['ready']]
        assert len(stalled) >= 16 and len(set(stalled)) == 1, stalled
        d.fill_req_ready.value = 1
        out = await finish(b, out, 60)
        assert out['rd_word_Q105H'] == pattern((BASE+64) >> 4) & 0xFFFFFFFF
        accepted = [o for o in b.offers if o['ready']]
        assert len(accepted) == 5 and len({o['ident'] for o in accepted}) == 5, accepted
        assert [o['demand'] for o in accepted] == [1, 0, 0, 0, 1], accepted
        assert len(b.returns) == 1 and b.returns[0][2] == (BASE+64) >> 4, b.returns
        await b.drain()
        assert [r[2] for r in b.returns] == [(BASE+16*i) >> 4 for i in (4, 3, 2, 1, 0)], b.returns
        for index in range(4):
            await b.data(BASE+16*index, expected_word=0xDA000000+index)
        assert len(b.reads) == 5
        d._log.info('DCACHE_QUEUED_FILL_OWNERS PASS cycles=%d', b.n)
    finally:
        save('dcache-fill-owners', dict(offers=b.offers, returns=b.returns, reads=b.reads, trace=list(b.trace)))
