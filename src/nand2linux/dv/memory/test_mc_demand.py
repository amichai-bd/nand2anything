"""Demand-first MC selection at the public ports (platform MAS "Writeback
forwarding and bounded arbitration"): requirement-derived order checks with a
behavioral backend, independent of the exact-selection G3 oracle.

Each request is (channel, id, line, demand). The backend accepts when idle and
`running`; a read answers `latency` cycles after acceptance, a write completes
then. Every read must be answered exactly once with its own line contents.
"""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from .test_mc_queues import contents

GUARD = 64  # MC_AGE_LIMIT


class Harness:
    def __init__(self, d):
        self.d = d
        self.cycle = 0
        self.grants = []          # (cycle, kind, line)
        self.expected = {}        # (channel, id) -> line
        self.answered = []
        self.accepted_at = {}     # line -> acceptance cycle
        self.active = None
        self.running = True
        self.latency = 3
        self.trace = []

    async def reset(self):
        d = self.d
        for name in ('clk', 'fetch_line_req', 'data_line_req', 'fill_line_req', 'fetch_req_id',
                     'fill_req_id', 'fill_req_demand', 'fill_promote_valid', 'fill_promote_line',
                     'fetch_req_demand', 'fetch_promote_valid', 'fetch_promote_line',
                     'wr_req_Q103H', 'wr_line_req', 'quiesce', 'sdram_req_ready', 'sdram_resp_valid',
                     'sdram_resp_data', 'sdram_refresh_count'):
            getattr(d, name).value = 0
        d.sdram_idle.value = 1
        d.sdram_initialized.value = 1
        d.rst.value = 1
        await self.tick()
        await self.tick()
        d.rst.value = 0

    async def tick(self, offers=(), promote=None, post=None):
        """offers: (channel, id, line, demand) presented this cycle, one per
        channel. Returns the set of (channel, id) accepted this edge."""
        d = self.d
        d.clk.value = 0
        for channel in ('fill', 'fetch', 'data'):
            getattr(d, channel + '_line_req').value = 0
        for channel, ident, line, demand in offers:
            getattr(d, channel + '_line_req').value = (1 << 28) | line
            if channel != 'data':
                getattr(d, channel + '_req_id').value = ident
                getattr(d, channel + '_req_demand').value = int(demand)
        d.fetch_promote_valid.value = promote is not None
        d.fetch_promote_line.value = promote or 0
        d.wr_line_req.value = 0 if post is None else (1 << 156) | (post << 128) | contents(post)
        due = self.active is not None and self.active[0] == self.cycle
        d.sdram_req_ready.value = int(self.running and self.active is None)
        d.sdram_idle.value = int(self.active is None or (due and self.active[2]))
        d.sdram_resp_valid.value = int(due and not self.active[2]) if self.active else 0
        d.sdram_resp_data.value = contents(self.active[1]) if due and not self.active[2] else 0
        await Timer(20, unit='ns')
        accepted = set()
        if not int(d.rst.value):
            for channel, ident, line, demand in offers:
                if int(getattr(d, channel + '_req_ready').value):
                    key = (channel, ident)
                    assert key not in self.expected, ('owner reused while owed', key)
                    self.expected[key] = line
                    self.accepted_at[line] = self.cycle
                    accepted.add(key)
            for channel in ('fill', 'fetch', 'data'):
                if int(getattr(d, channel + '_late').value):
                    ident = int(getattr(d, channel + '_late_id').value) if channel != 'data' else 0
                    key = (channel, ident)
                    assert key in self.expected, ('unowned or duplicate response', key, self.cycle)
                    line = self.expected.pop(key)
                    assert int(getattr(d, channel + '_late_line').value) == contents(line), (key, hex(line))
                    self.answered.append((self.cycle, key, line))
            if due:
                self.active = None
            if int(d.sdram_req_valid.value) and int(d.sdram_req_ready.value):
                line = (int(d.sdram_req_address.value) + 0x80000000) >> 4
                write = bool(int(d.sdram_req_write.value))
                self.grants.append((self.cycle, 'write' if write else 'read', line))
                self.active = (self.cycle + self.latency, line, write)
        self.trace.append((self.cycle, [o[:3] for o in offers], promote, post))
        d.clk.value = 1
        await Timer(20, unit='ns')
        self.cycle += 1
        return accepted

    async def offer(self, request, **kw):
        # Present one request until it is accepted
        for _ in range(64):
            if (request[0], request[1]) in await self.tick((request,), **kw):
                return
        raise AssertionError(('request never accepted', request))

    async def settle(self, limit=600):
        for _ in range(limit):
            if not self.expected and self.active is None and int(self.d.drained.value):
                return
            await self.tick()
        raise AssertionError(('MC did not drain', self.expected, self.grants[-8:]))

    def order(self, *lines):
        served = [line for _, _, line in self.grants]
        return [served.index(line) for line in lines]

    def save(self, name):
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO']) / f'{name}.json').write_text(
            json.dumps(dict(grants=self.grants, answered=self.answered), indent=1) + '\n')


BASE = 0x8004000


async def fetch_depth(h):
    # FETCH_QUEUE_DEPTH from the public ports: while the device is busy,
    # count fetch prefetches accepted before the first refusal
    await busy_with(h, BASE + 0x8f, 60)
    depth = 0
    for i in range(8):
        if ('fetch', i) not in await h.tick((('fetch', i, BASE + 0x700 + i, False),)):
            break
        depth += 1
    await h.settle()
    assert depth in (2, 4), ('unexpected fetch depth', depth)
    h.d._log.info('MC_DEMAND fetch queue depth %d', depth)
    return depth


async def busy_with(h, line, latency):
    # Occupy the device with one long D-demand read
    h.latency = latency
    await h.offer(('fill', 7, line, True))
    while h.active is None:
        await h.tick()
    h.latency = 3


async def demand_never_waits_behind_prefetch(d):
    """After two consecutive I demand grants (where the shared queue's D quota
    would switch to the oldest non-demand entry), a young I prefetch queued
    before an I demand must not be served before it, nor before a competing
    D demand. Depth-4 builds add more queued prefetches."""
    h = Harness(d)
    await h.reset()
    depth = await fetch_depth(h)
    # Two consecutive I demand grants arm the shared queue's quota; serving
    # anything from the fetch queue in between would reset it
    for i in range(2):
        await h.offer(('fetch', i, BASE + i, True))
    await h.settle()
    await busy_with(h, BASE + 0x80, 40)
    prefetches = [BASE + 0x10 + i for i in range(depth - 1)]
    for i, line in enumerate(prefetches):
        await h.offer(('fetch', i, line, False))
    await h.offer(('fetch', depth - 1, BASE + 0x20, True))
    await h.offer(('fill', 1, BASE + 0x30, True))
    await h.settle()
    i_demand, d_demand, first_prefetch = h.order(BASE + 0x20, BASE + 0x30, prefetches[0])
    assert i_demand < first_prefetch and d_demand < first_prefetch, ('demand behind prefetch', h.grants[-8:])
    h.save('mc-demand-prefetch')


async def held_choice_advances_its_own_cursor(d):
    """A background store fill presented while the backend refuses is held.
    A D demand and an I demand then arrive. Accepting the held store fill
    advances only the background cursor, so the demand rotation still starts
    at D fills: the D demand is served before the I demand."""
    h = Harness(d)
    await h.reset()
    h.running = False
    await h.offer(('fill', 0, BASE + 0x40, False))
    for _ in range(3):
        await h.tick()
    assert int(d.sdram_req_valid.value), 'store fill not presented'
    await h.offer(('fill', 1, BASE + 0x41, True))
    await h.offer(('fetch', 0, BASE + 0x42, True))
    h.running = True
    await h.settle()
    held, d_demand, i_demand = h.order(BASE + 0x40, BASE + 0x41, BASE + 0x42)
    assert held == 0 and d_demand < i_demand, ('held choice moved the demand cursor', h.grants)
    h.save('mc-demand-held')


async def fetch_promotion(d):
    """A queued I prefetch promoted by line overtakes an older store fill;
    a repeated promotion is idempotent, and a promotion on the line's own
    enqueue edge makes it demand. Every owner is answered exactly once."""
    h = Harness(d)
    await h.reset()
    await busy_with(h, BASE + 0x80, 30)
    await h.offer(('fill', 0, BASE + 0x50, False))           # older store fill
    await h.offer(('fetch', 0, BASE + 0x51, False))          # prefetch, later promoted
    await h.tick(promote=BASE + 0x51)
    await h.tick(promote=BASE + 0x51)                        # idempotent repeat
    await h.settle()
    promoted, store = h.order(BASE + 0x51, BASE + 0x50)
    assert promoted < store, ('promoted fetch behind store fill', h.grants)
    # Same-edge enqueue and promotion
    await busy_with(h, BASE + 0x81, 30)
    await h.offer(('fill', 2, BASE + 0x60, False))
    await h.offer(('fetch', 1, BASE + 0x61, False), promote=BASE + 0x61)
    await h.settle()
    promoted, store = h.order(BASE + 0x61, BASE + 0x60)
    assert promoted < store, ('same-edge promotion lost', h.grants)
    h.save('mc-demand-promote')


async def promotion_on_removal_edge(d):
    """A held I prefetch promoted on the very edge it is accepted is served
    as demand: it moves the demand cursor (to D fills), not the background
    one, so afterwards a D demand goes before a demand auxiliary read."""
    h = Harness(d)
    await h.reset()
    # Put the demand cursor on the auxiliary slot: serve one D demand
    await h.offer(('fill', 0, BASE + 0x70, True))
    await h.settle()
    h.running = False
    await h.offer(('fetch', 0, BASE + 0x71, False))
    for _ in range(3):
        await h.tick()
    assert int(d.sdram_req_valid.value), 'prefetch not presented'
    h.running = True
    h.latency = 20
    await h.tick(promote=BASE + 0x71)       # acceptance and promotion together
    assert h.grants and h.grants[-1][2] == BASE + 0x71, ('promotion edge missed the acceptance', h.grants)
    await h.offer(('fill', 1, BASE + 0x72, True))
    await h.offer(('data', 0, BASE + 0x73, True))
    h.latency = 3
    await h.settle()
    d_demand, aux = h.order(BASE + 0x72, BASE + 0x73)
    assert d_demand < aux, ('removal-edge promotion not classified as demand', h.grants)
    h.save('mc-demand-removal-edge')


async def old_prefetch_bounded(d):
    """One I owner holds a prefetch while the other owner keeps being
    recycled for demand fetches (and D demand keeps the device busy). The
    prefetch is still served within the queue's oldest-entry limit plus the
    class guard and a few operations."""
    h = Harness(d)
    await h.reset()
    await busy_with(h, BASE + 0x3ff, 10)
    await h.offer(('fetch', 0, BASE + 0x400, False))
    queued = h.cycle
    sent = 0
    for _ in range(500):
        offers = []
        if ('fetch', 1) not in h.expected:
            offers.append(('fetch', 1, BASE + 0x500 + sent, True))
        free = next((i for i in range(2, 6) if ('fill', i) not in h.expected), None)
        if free is not None:
            offers.append(('fill', free, BASE + 0x600 + h.cycle, True))
        accepted = await h.tick(offers)
        if ('fetch', 1) in accepted:
            sent += 1
        if any(line == BASE + 0x400 for _, _, line in h.grants):
            break
    served = next((c for c, _, line in h.grants if line == BASE + 0x400), None)
    bound = 2 * GUARD + 8 * (h.latency + 2) + 8
    assert served is not None and served - queued <= bound, ('old prefetch starved', served, queued, sent)
    assert sent >= 5, ('demand owner was not recycled over the prefetch', sent)
    await h.settle()
    h.save('mc-demand-old-prefetch')


async def continuous_demand_bounds(d):
    """Continuous I and D demand: a lone buffered write (below the drain
    mark) and a store fill are each served within the starvation guard plus
    a few operations, I and D demand share service, and no owner is lost or
    answered twice."""
    h = Harness(d)
    await h.reset()
    posted_at, store_at = None, None
    sent = {'fill': 0, 'fetch': 0}
    for cycle in range(700):
        offers = []
        for channel in ('fill', 'fetch'):
            free = next((i for i in (range(2, 6) if channel == 'fill' else range(2)) if (channel, i) not in h.expected), None)
            if free is not None and sent[channel] < 60:
                offers.append((channel, free, BASE + (0x100 if channel == 'fill' else 0x200) + sent[channel], True))
        post = None
        if cycle == 40:
            post = BASE + 0x300
            posted_at = h.cycle
        if cycle == 60 and ('fill', 0) not in h.expected:
            offers = [o for o in offers if o[0] != 'fill'] + [('fill', 0, BASE + 0x301, False)]
            store_at = h.cycle
        accepted = await h.tick(offers, post=post)
        for channel, ident, line, demand in offers:
            if (channel, ident) in accepted and demand:
                sent[channel] += 1
    await h.settle()
    served = {line: cycle for cycle, _, line in h.grants}
    bound = GUARD + 6 * (h.latency + 2) + 8
    assert served[BASE + 0x300] - posted_at <= bound, ('lone write starved', served[BASE + 0x300] - posted_at)
    assert served[BASE + 0x301] - store_at <= bound, ('store fill starved', served[BASE + 0x301] - store_at)
    # Sharing while both demand classes wait: no class takes more than two
    # consecutive grants while the other has a request accepted and unserved
    granted = {line: cycle for cycle, _, line in h.grants}
    klass = lambda line: 'I' if BASE + 0x200 <= line < BASE + 0x300 else ('D' if BASE + 0x100 <= line < BASE + 0x200 else None)
    waiting = lambda k, cycle: any(klass(l) == k and h.accepted_at[l] < cycle < granted[l] for l in h.accepted_at)
    run, last, contended = 0, None, 0
    for cycle, kind, line in h.grants:
        k = klass(line)
        if k is None:
            continue
        other = 'D' if k == 'I' else 'I'
        if waiting(other, cycle):
            contended += 1
            run = run + 1 if k == last else 1
            assert run <= 2, ('demand class monopolized the device', k, cycle, h.grants[-6:])
        else:
            run = 0
        last = k
    assert contended >= 40, ('too little I/D contention to judge sharing', contended)
    h.save('mc-demand-bounds')


@cocotb.test()
async def demand_first_contract(d):
    # One target testcase; each scenario starts from reset
    for scenario in (demand_never_waits_behind_prefetch, held_choice_advances_its_own_cursor,
                     fetch_promotion, promotion_on_removal_edge, old_prefetch_bounded,
                     continuous_demand_bounds):
        d._log.info('MC_DEMAND scenario %s', scenario.__name__)
        await scenario(d)
    d._log.info('MC_DEMAND_FIRST PASS')
