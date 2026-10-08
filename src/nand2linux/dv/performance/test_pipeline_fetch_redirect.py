"""Fetch redirect storms: registered-only buffer/owner cone, deferred LRU touch."""

import json
import random
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from .test_pipeline_cache import BASE
from .test_pipeline_fetch_policy import PolicyCache

# obs_cone of n2l_pmon_icache_fixture, most significant field first.
CONE_FIELDS = (('next_buf_rank', 24), ('next_buf_valid', 8), ('next_buf_prefetched', 8),
               ('buf_write', 1), ('buf_write_slot', 3), ('buf_write_line', 28),
               ('buf_touch_valid', 1), ('buf_touch_slot', 3),
               ('response_pick_valid', 1), ('response_pick', 1), ('fill_line', 28),
               ('ram_pick_valid', 1), ('ram_pick', 1),
               ('reserved_demand', 1), ('line_req', 29))
TRAP_VECTOR = BASE+0x800
STORM_CYCLES = 4000


def cone_diff(a, b):
    names, shift = [], sum(w for _, w in CONE_FIELDS)
    for name, width in CONE_FIELDS:
        shift -= width
        mask = ((1 << width)-1) << shift
        if (a ^ b) & mask:
            names.append(name)
    return names


class BufferModel:
    """Specified eight-line fetch buffer: exact LRU, cold insertion, a deferred
    consumption touch and a victim guard for last edge's qualified fetch line."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.slots = [None]*8
        self.recency = []  # most recent first
        self.pending_consumed = set()
        self.last = None   # (line, consumed) of last edge's qualified lookup

    def edge(self, r):
        line = r['fetch_address'] >> 4
        if r['invalidate']:
            self.reset()
            return
        had_retained = line in self.slots
        lookup = r['fetch_lookup']
        if lookup and line in self.slots:
            assert r['fetch_ready'], ('resident line not delivered', r)
        if r['buffer_write']:
            new = r['buffer_line']
            if new in self.slots:
                expected = self.slots.index(new)
            elif None in self.slots:
                expected = self.slots.index(None)
            else:
                guard = self.last[0] if self.last else None
                victim = [held for held in self.recency if held != guard][-1]
                expected = self.slots.index(victim)
            assert r['buffer_slot'] == expected, ('LRU victim', r, self.slots, self.recency, self.last)
            expected = r['buffer_slot']
            old = self.slots[expected]
            if old != new:
                if old is not None:
                    self.recency.remove(old)
                self.slots[expected] = new
                self.recency.append(new)
            if new in self.pending_consumed:
                self.recency.remove(new)
                self.recency.insert(0,new)
                self.pending_consumed.remove(new)
        if self.last and self.last[1] and self.last[0] in self.slots:
            self.recency.remove(self.last[0])
            self.recency.insert(0, self.last[0])
        consumed = bool(r['fetch_enable'] and r['fetch_ready'])
        if consumed and not had_retained and line not in self.slots:
            self.pending_consumed.add(line)
        self.last = (line, consumed) if lookup else None


class RedirectCache(PolicyCache):
    def __init__(self, dut, label, cone=False, **kw):
        super().__init__(dut, label, **kw)
        self.model = BufferModel()
        self.cone = cone
        self.rng = random.Random(cocotb.RANDOM_SEED)
        self.sensitive = {}
        self.reached = dict(ready=0, accept=0)
        self.cone_cycles = 0
        self.lines = set()
        self.slot_lines = {}  # pre-edge slot ownership, for victim witnesses

    def observe_edge(self, phase):
        super().observe_edge(phase)
        if int(self.d.rst.value):
            self.model.reset()
            return
        if phase == 'before':
            self.slot_lines[self.n] = dict(enumerate(self.model.slots))
            self.model.edge(self.edges[-1])

    async def settled(self):
        """Perturb fetch/invalidate inputs between edges; the cone must not move."""
        d = self.d
        if not self.cone or int(d.rst.value) or not int(d.init_done.value):
            return
        names = ('fetch_word_addr_Q100H', 'fetch_lookup_Q100H', 'fetch_rd_en_Q100H', 'invalidate')
        original = {name: int(getattr(d, name).value) for name in names}
        base, ready, accept = int(d.obs_cone.value), int(d.ready_Q101H.value), int(d.obs_accept_valid.value)
        lines = set(l for l in self.model.slots if l is not None) | set(self.owners)
        lines |= {(original['fetch_word_addr_Q100H'] >> 2)+1, self.rng.choice(sorted(self.lines))}
        trials = [('invalidate', dict(invalidate=1-original['invalidate']))]
        trials += [('fetch_lookup', dict(fetch_lookup_Q100H=0, fetch_rd_en_Q100H=0)),
                   ('fetch_rd_en', dict(fetch_lookup_Q100H=1, fetch_rd_en_Q100H=1-original['fetch_rd_en_Q100H']))]
        for line in sorted(lines):
            for enable in (0, 1):
                trials.append(('fetch_line', dict(fetch_word_addr_Q100H=(line << 2) | self.rng.randrange(4),
                                                  fetch_lookup_Q100H=1, fetch_rd_en_Q100H=enable)))
        self.cone_cycles += 1
        for knob, values in trials:
            for name, value in values.items():
                getattr(d, name).value = value
            await Timer(1, unit='ns')
            self.reached['ready'] += int(d.ready_Q101H.value) != ready
            self.reached['accept'] += int(d.obs_accept_valid.value) != accept
            moved = cone_diff(base, int(d.obs_cone.value))
            assert not moved or self.cone == 'report', ('fetch input reaches the buffer/owner cone',
                                                        self.n, knob, values, moved)
            if moved:
                entry = self.sensitive.setdefault(knob, dict(cycles=0, fields={}))
                entry['cycles'] += 1
                for field in moved:
                    entry['fields'][field] = entry['fields'].get(field, 0)+1
            for name, value in original.items():
                getattr(d, name).value = value
            await Timer(1, unit='ns')
        assert int(d.obs_cone.value) == base and int(d.ready_Q101H.value) == ready


async def storm_run(dut, cone):
    """Branch/JALR/trap/interrupt redirects and fence.i over in-flight fills."""
    b = RedirectCache(dut, 'redirect-storm', cone=cone)
    rng = random.Random(cocotb.RANDOM_SEED+1)
    starts = [BASE+16*k for k in range(12)] + [BASE+0xff0, BASE+0x1000, BASE+0x1ff8,
              BASE+0x2040, BASE+0x3300, BASE+0x40f0, TRAP_VECTOR]
    b.lines = {s >> 4 for s in starts}
    kinds = dict(branch=0, jalr=0, trap=0, interrupt=0, fence=0, hold=0, bubble=0)
    try:
        await b.init()
        pc, waited, consumed, delivered = BASE, 0, 0, 0
        for _ in range(STORM_CYCLES):
            roll = rng.random()
            invalidate = lookup = enable = 0
            if roll < 0.004:
                kind = 'fence'
                invalidate = 1
            elif roll < 0.07:
                kind = 'branch'
                pc = max(BASE, pc + 16*rng.choice((-2, -1, 1, 2)) + 4*rng.randrange(4))
            elif roll < 0.11:
                kind = 'jalr'
                pc = rng.choice(starts) + 4*rng.randrange(4)
            elif roll < 0.13:
                kind = 'trap'
                pc = TRAP_VECTOR
            elif roll < 0.15 and waited:
                kind = 'interrupt'  # taken while the current fetch still waits
                pc = TRAP_VECTOR + 4
            elif roll < 0.27:
                kind = 'hold'
            elif roll < 0.31:
                kind = 'bubble'
            else:
                kind = None
            if kind:
                kinds[kind] += 1
            if kind not in ('fence', 'bubble'):
                lookup = 1
                enable = int(kind != 'hold')
            if kind in ('branch', 'jalr', 'trap', 'interrupt'):
                b.lines.add(pc >> 4)
            out = await b.tick(fetch_word_addr_Q100H=pc >> 2, fetch_lookup_Q100H=lookup,
                               fetch_rd_en_Q100H=enable, invalidate=invalidate)
            if enable and out['ready_Q101H']:
                assert out['instruction_Q101H'] == (pc ^ 0x13579bdf), (hex(pc), out)
                consumed += 1
                waited = 0
                pc += 4
            elif enable:
                waited += 1
                delivered = max(delivered, waited)
                if waited >= 600:
                    for row in list(b.trace)[-4:]:
                        dut._log.error('trace %s', row)
                    dut._log.error('last edge %s', b.edges[-2])
                    dut._log.error('inv %s owners %s', int(dut.dut.inv_state_Q1H.value) if hasattr(dut,'dut') else None, b.owners)
                assert waited < 600, ('fetch forward progress', hex(pc), b.owners)
        await b.tick(invalidate=0, fetch_lookup_Q100H=0, fetch_rd_en_Q100H=0)
        await b.quiet()
        assert consumed > STORM_CYCLES // 8, consumed
        assert all(kinds.values()), kinds
        result = dict(consumed=consumed, longest_wait=delivered, kinds=kinds,
                      reads=len(b.reads), cone_cycles=b.cone_cycles,
                      cone_sensitive=b.sensitive, knobs_reached=b.reached)
        Path('fetch-redirect-storm.json').write_text(json.dumps(result, indent=2)+'\n')
        dut._log.info('redirect storm %s', json.dumps(result))
        if cone:
            assert b.cone_cycles > STORM_CYCLES // 4
            assert b.reached['ready'] and b.reached['accept'], b.reached
            assert not b.sensitive, ('fetch input reaches the buffer/owner cone', b.sensitive)
        return result
    finally:
        b.save_policy()


async def priority_run(dut, gap):
    """A demand admitted at a speculative owner's channel edge waits for at
    most that one committed speculative transaction."""
    b = RedirectCache(dut, 'priority-'+str(gap), speculative_delay=23)
    spec, demand = (BASE+16) >> 4, (BASE+64) >> 4
    try:
        await b.init()
        await b.fetch(BASE)
        for _ in range(gap):
            await b.tick(fetch_lookup_Q100H=0, fetch_rd_en_Q100H=0)
        start = b.n
        latency = await b.fetch(BASE+64)
        await b.quiet()
        issue = next(c for c, k, l, _ in b.admissions if k == 'lookup' and l == demand)
        grant = next(c for c, k, l, _ in b.admissions if k == 'ram' and l == demand)
        # Registered reservation: speculation may still be admitted on the
        # demand's own admission edge, never after it until the demand's RAM grant.
        late = [(c, k) for c, k, l, _ in b.admissions if l == spec and k != 'lookup' and issue <= c <= grant]
        assert all(c == issue for c, _ in late), ('speculation admitted after demand reservation', late)
        return dict(gap=gap, start=start, issue=issue, grant=grant, latency=latency,
                    same_edge=[k for _, k in late])
    finally:
        b.save_policy()


async def cold_line_run(dut, hold):
    """A redirect consuming a cold line on the edge its slot is chosen as
    victim costs one cache refill, never wrong data or a hang."""
    b = RedirectCache(dut, 'cold-line-'+str(hold))
    resident = [BASE+offset for offset in (0xf80, 0xf90, 0xfa0, 0xfb0, 0xfc0, 0xfd0, 0xfe0, 0xff0)]
    cold, other = BASE+0xf70, BASE+0xf60
    try:
        await b.init()
        for address in resident:
            await b.fetch(address)
            await b.quiet()
        assert [await b.fetch(address) for address in resident] == [1]*8
        await b.quiet()
        # Admit the cold line by lookup alone: it is resident but unconsumed.
        for _ in range(128):
            await b.tick(fetch_word_addr_Q100H=cold >> 2, fetch_lookup_Q100H=1, fetch_rd_en_Q100H=0)
            if cold >> 4 in b.model.slots:
                break
        else:
            raise AssertionError('cold line not inserted')
        await b.quiet()
        cold_reads = sum(line == cold >> 4 for _, line in b.reads)
        for _ in range(hold):
            await b.tick(fetch_word_addr_Q100H=other >> 2, fetch_lookup_Q100H=1, fetch_rd_en_Q100H=0)
        first = b.n
        latencies = [await b.fetch(cold + 4*word) for word in range(4)]
        witness = [r for r in b.edges if r['phase'] == 'before' and r['cycle'] >= first and
                   r['buffer_write'] and r['buffer_line'] == other >> 4 and
                   r['fetch_address'] >> 4 == cold >> 4 and r['fetch_enable'] and r['fetch_ready'] and
                   b.slot_lines.get(r['cycle'], {}).get(r['buffer_slot']) == cold >> 4]
        await b.quiet()
        latencies.append(await b.fetch(cold))
        await b.quiet()
        assert sum(line == cold >> 4 for _, line in b.reads) == cold_reads, 'cold line refetched from RAM'
        if witness:
            assert max(latencies[1:4]) > 1, latencies
        return dict(hold=hold, witness=bool(witness), latencies=latencies)
    finally:
        b.save_policy()


@cocotb.test(timeout_time=4000000, timeout_unit="ns")
async def fetch_redirect(dut):
    storm = await storm_run(dut, cone=True)
    priority = [await priority_run(dut, gap) for gap in range(0, 26)]
    unconstrained = [p for p in priority if p['same_edge']]
    assert unconstrained, ('no speculative admission on a demand issue edge', priority)
    bound = max(p['latency'] for p in priority if not p['same_edge'])
    worst = max(p['latency'] for p in unconstrained)
    # The one-edge window lets at most one speculative probe go ahead of a
    # demand that is otherwise served like one behind committed speculation.
    assert worst <= bound + 5, (worst, bound, priority)
    cold = [await cold_line_run(dut, hold) for hold in range(1, 25)]
    assert any(c['witness'] for c in cold), ('cold-line victim corner not reached', cold)
    Path('fetch-redirect-summary.json').write_text(json.dumps(
        dict(storm=storm, priority=priority, priority_bound=bound,
             priority_worst_same_edge=worst, cold_line=cold), indent=2)+'\n')
