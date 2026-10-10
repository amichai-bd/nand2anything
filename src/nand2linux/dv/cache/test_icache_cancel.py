"""I-TQ public cancellation, merge, unrelated owner and invalid HIT cancel."""
import cocotb
from cocotb.triggers import Timer
from src.nand2linux.dv.pmon.test_pmon_cache import BASE, pattern


class Queue:
    def __init__(self,d):
        self.d=d
        self.n=0

    async def edge(self,**values):
        d=self.d
        d.clk.value=0
        for name,value in values.items():getattr(d,name).value=value
        await Timer(20,unit='ns')
        observed={name:int(getattr(d,name).value) for name in
                  ('ready','idle','free_count','hit','miss','response','memory_request','merged','line_data')}
        d.clk.value=1
        await Timer(20,unit='ns')
        self.n+=1
        assert self.n<500
        return observed

    async def init(self):
        await self.edge(rst=1,request_valid=0,request_address=BASE,cancel=0,
                        fill_valid=0,fill_address=0,fill_data=0)
        await self.edge(rst=0)
        assert int(self.d.tags_ready.value)

    async def lookup(self,address):
        assert int(self.d.ready.value)
        await self.edge(request_valid=1,request_address=address)
        await self.edge(request_valid=0)
        assert int(self.d.hit.value) or int(self.d.miss.value)

    async def fill(self,address):
        await self.edge(fill_valid=1,fill_address=address,fill_data=pattern(address>>4))
        await self.edge(fill_valid=0)
        for _ in range(8):
            r=await self.edge()
            if r['response']>>(128+32+32+3+1):
                assert (r['response']>>4)&((1<<128)-1)==pattern(address>>4),r
                return
        # Response's valid bit is the most significant declared record bit.
        raise AssertionError('fill did not respond')


@cocotb.test()
async def cancel_credit(d):
    q=Queue(d);await q.init()
    # Keep A owed while cancelling B's current Q3 miss. Only B credit returns.
    await q.lookup(BASE)
    await q.edge()
    assert int(d.free_count.value)==3
    await q.lookup(BASE+0x80)
    assert int(d.free_count.value)==2
    r=await q.edge(cancel=1)
    assert r['miss'] and not r['memory_request']>>(3+32+128+2),r
    await q.edge(cancel=0)
    assert int(d.free_count.value)==3 and not int(d.idle.value)
    # A duplicate A lookup joins its owed entry. The selected miss is marked
    # mb_hit_cancel and retains the original credit: no cancellation is sent.
    await q.edge(request_valid=1,request_address=BASE)
    await q.edge(request_valid=0)
    await q.edge()
    assert int(d.free_count.value)==3
    await q.fill(BASE)
    assert int(d.free_count.value)==4
    await q.lookup(BASE)
    r=await q.edge()
    assert r['hit'] and r['line_data']==pattern(BASE>>4),r
    assert int(d.free_count.value)==4 and int(d.idle.value)
    # A later demand-like lookup can reserve/release the cancelled credit.
    await q.lookup(BASE+0x80)
    await q.edge(cancel=1)
    await q.edge(cancel=0)
    assert int(d.free_count.value)==4 and int(d.idle.value)


@cocotb.test()
async def cancel_hit_negative(d):
    q=Queue(d);await q.init()
    await q.lookup(BASE)
    await q.edge()
    await q.fill(BASE)
    await q.lookup(BASE)
    assert int(d.hit.value) and not int(d.miss.value)
    await q.edge(cancel=1) # Must fail icache_tq_cancel_answering_miss, not timeout.
    raise AssertionError('invalid HIT cancellation was accepted')
