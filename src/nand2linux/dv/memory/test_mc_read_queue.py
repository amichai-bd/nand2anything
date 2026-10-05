"""Public MC queue contract: owner conservation and bounded demand bypass."""
import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.triggers import Timer


async def exercise(d, depth):
    pending = []
    demand_grants = 0
    trace = []
    rng = random.Random(cocotb.RANDOM_SEED)
    coverage = dict(full=0, simultaneous=0, promoted=0, nonfront_take=0, store_turn=0)
    for name in ('clk', 'rst', 'enqueue_valid', 'enqueue_line', 'enqueue_owner',
                 'enqueue_demand', 'promote_valid', 'promote_line', 'take_valid', 'take_owner'):
        getattr(d, name).value = 0

    async def tick(new=None, take=None, promote=None, reset=False):
        nonlocal demand_grants
        d.clk.value = 0
        d.rst.value = reset
        d.enqueue_valid.value = new is not None
        d.enqueue_line.value = new['line'] if new else 0
        d.enqueue_owner.value = new['id'] if new else 0
        d.enqueue_demand.value = new['demand'] if new else 0
        d.take_valid.value = take is not None
        d.take_owner.value = take if take is not None else 0
        d.promote_valid.value = promote is not None
        d.promote_line.value = promote if promote is not None else 0
        await Timer(20, unit='ns')
        out = {n: int(getattr(d, n).value) for n in ('enqueue_ready', 'candidate_valid',
                'candidate_line', 'candidate_owner', 'candidate_demand', 'count')}
        trace.append(dict(cycle=len(trace), new=new, take=take, promote=promote, output=out))
        if not reset:
            assert out['count'] == len(pending), (pending, trace[-8:])
            assert bool(out['candidate_valid']) == bool(pending), trace[-8:]
            assert bool(out['enqueue_ready']) == (len(pending) < depth or take is not None), trace[-8:]
            if pending:
                urgent = [p for p in pending if p['demand']]
                stores = [p for p in pending if not p['demand']]
                coverage['store_turn'] += bool(urgent and stores and demand_grants >= 2)
                expected = (urgent[0] if urgent and (demand_grants < 2 or not stores)
                            else stores[0])
                assert (out['candidate_owner'], out['candidate_line'], out['candidate_demand']) == (
                    expected['id'], expected['line'], expected['demand']), (pending, expected, trace[-8:])
            if len(pending) == depth:
                coverage['full'] += 1
            if take is not None:
                victim = next(p for p in pending if p['id'] == take)
                coverage['nonfront_take'] += pending.index(victim) != 0
                demand_grants = min(2, demand_grants + 1) if victim['demand'] else 0
                pending.remove(victim)
            for p in pending:
                if p['line'] == promote:
                    p['demand'] = True
                    coverage['promoted'] += 1
            if new and out['enqueue_ready']:
                pending.append(dict(new, demand=new['demand'] or new['line'] == promote))
                coverage['simultaneous'] += take is not None
        else:
            pending.clear()
            demand_grants = 0
        d.clk.value = 1
        await Timer(20, unit='ns')
        return out

    try:
        await tick(reset=True)
        for i in range(depth):
            await tick(dict(id=i, line=0x8001000+i, demand=False))
        # Full must refuse a new owner. Promotion changes priority, not identity.
        await tick(dict(id=7, line=0x8002000, demand=True))
        await tick(promote=0x8001000+depth-1)
        await tick(take=depth-1, new=dict(id=7, line=0x8002000, demand=True))
        # A previously selected request may be removed by its retained ID even
        # after a younger promotion changed the current candidate.
        await tick(take=0)
        for _ in range(500):
            take = rng.choice(pending)['id'] if pending and rng.random() < .55 else None
            free = [i for i in range(8) if all(p['id'] != i for p in pending) or i == take]
            new = dict(id=rng.choice(free), line=0x8001000+rng.randrange(32),
                       demand=rng.random() < .4) if free and rng.random() < .7 else None
            promote = rng.choice(pending)['line'] if pending and rng.random() < .2 else None
            await tick(new, take, promote)
        while pending:
            out = await tick()
            await tick(take=out['candidate_owner'])
        await tick()
        assert all(coverage.values()), coverage
        d._log.info('MC_READ_QUEUE PASS depth=%d seed=%d cycles=%d coverage=%s',
                    depth, cocotb.RANDOM_SEED, len(trace), coverage)
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'read-queue.json').write_text(
            json.dumps(dict(depth=depth, seed=cocotb.RANDOM_SEED, coverage=coverage, trace=trace), indent=2)+'\n')


@cocotb.test()
async def five_slots(d):
    await exercise(d, 5)


@cocotb.test()
async def two_slots(d):
    await exercise(d, 2)
