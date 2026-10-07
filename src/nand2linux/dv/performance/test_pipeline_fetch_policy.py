"""Four-line public fetch behavior and controlled admitted-speculation cost."""

import json
from pathlib import Path

import cocotb

from .test_pipeline_cache import BASE, ObservedCache


class PolicyCache(ObservedCache):
    def __init__(self, dut, label, speculative_delay=5):
        super().__init__(dut, True)
        self.label = label
        self.speculative_delay = speculative_delay
        self.owners = {}
        self.probe_owner = None
        self.ram_owners = {}
        self.admissions = []
        self.returns = []

    def memory_delay(self, port, line):
        # Only the committed first next-line prefetch changes latency between
        # paired experiments. Every demand and every byte remains identical.
        return self.speculative_delay if line == (BASE+16) >> 4 else 5

    def observe_edge(self, phase):
        super().observe_edge(phase)
        if int(self.d.rst.value) or phase != 'before':
            return
        r = self.edges[-1]
        r.update({name: int(getattr(self.d, 'obs_'+name).value) for name in
                  ('lookup_response_valid','lookup_response_line','fill_response_valid',
                   'fill_response_line','far_request','far_line')})
        r['probe_accepted'] = int(self.d.iprobe_accepted.value)
        r['fetch_lookup'] = int(self.d.fetch_lookup_Q100H.value)
        fetch_line = r['fetch_address'] >> 4
        assert len(self.owners) <= 2, (r,self.owners)
        # At most one speculative owner holds the credit (LH1: an installing,
        # returned owner has given it back)
        assert sum(o['tag'] == 6 and o['stage'] != 'returned' for o in self.owners.values()) <= 1, (r,self.owners)
        previous_stage = {line:owner['stage'] for line,owner in self.owners.items()}
        # Arbitration reads only the registered (pre-edge) demand class. A
        # current-fetch promotion and a demand admitted at this edge are
        # recorded here and reserve priority from the next edge.
        registered_demand = any(o['demand'] for o in self.owners.values())
        promote = r['fetch_lookup'] and not r['invalidate'] and fetch_line in self.owners
        completed = set()
        if r['lookup_response_valid'] and r['hit']:
            completed.add(r['lookup_response_line'])
        if r['fill_response_valid']:
            completed.add(r['fill_response_line'])
        # Credit and arbitration observe all pre-edge owners, including a
        # terminal response consumed at this edge.
        if r['accept_valid']:
            line = r['accept_address'] >> 4
            assert line not in self.owners, ('duplicate admitted identity',r,self.owners)
            assert len(self.owners) < 2, ('admission without pre-edge owner credit',r,self.owners)
            assert r['accept_tag'] in (5,6), r
            if r['accept_tag'] == 6:
                assert not (r['fetch_lookup'] and not r['fetch_ready'] and fetch_line != line), r
            if r['accept_tag'] == 6:
                # One speculative credit (platform MAS, LH1): it returns when
                # the line is delivered, so only an installing (returned)
                # speculative owner may coexist with a new speculative admission
                assert not any(o['tag'] == 6 and o['stage'] != 'returned'
                               for o in self.owners.values()), (r,self.owners)
            self.owners[line] = dict(tag=r['accept_tag'], demand=r['accept_tag'] == 5 or
                                    (r['fetch_lookup'] and fetch_line == line), stage='lookup')
            self.admissions.append((self.n,'lookup',line,r['accept_tag']))
        if r['far_request']:
            assert previous_stage.get(r['far_line']) == 'lookup', (r,self.owners)
            self.owners[r['far_line']]['stage'] = 'probe_ready'
        if r['iprobe_response']:
            assert self.probe_owner is not None and previous_stage[self.probe_owner] == 'probe', (r,self.owners)
            self.returns.append((self.n,'probe',self.probe_owner))
            self.owners[self.probe_owner]['stage'] = 'ram_ready'
            self.probe_owner = None
        if r['line_response']:
            ident = int(self.d.line_late_id.value)
            assert ident in self.ram_owners, (r,self.ram_owners)
            line = self.ram_owners.pop(ident)
            assert previous_stage[line] == 'ram', (r,self.owners)
            self.returns.append((self.n,'ram',line))
            self.owners[line]['stage'] = 'returned'
        if r['probe_accepted']:
            assert r['iprobe_request'] >> 28 and self.probe_owner is None, r
            line = r['iprobe_request'] & ((1 << 28)-1)
            owner = self.owners[line]
            assert previous_stage.get(line) == 'probe_ready', (r,self.owners)
            if not owner['demand']:
                assert not registered_demand, (r,self.owners)
            owner['stage'] = 'probe'
            self.probe_owner = line
            self.admissions.append((self.n,'probe',line,int(owner['demand'])))
        if r['line_request'] >> 28 and int(self.d.line_req_ready.value):
            line = r['line_request'] & ((1 << 28)-1)
            ident = int(self.d.line_req_id.value)
            assert ident not in self.ram_owners and line in self.owners, (r,self.owners)
            owner = self.owners[line]
            assert previous_stage.get(line) == 'ram_ready', (r,self.owners)
            if not owner['demand']:
                assert not registered_demand, (r,self.owners)
            owner['stage'] = 'ram'
            self.ram_owners[ident] = line
            self.admissions.append((self.n,'ram',line,int(owner['demand'])))
        if promote and fetch_line in self.owners:
            self.owners[fetch_line]['demand'] = True
        r['owner_lines_at_edge'] = list(self.owners)
        r['reserved_demand_lines_at_edge'] = [line for line,owner in self.owners.items() if owner['demand']]
        r['completed_lines_at_edge'] = sorted(completed)
        assert len(self.owners) <= 2, (r,self.owners)
        for line in completed:
            # A selected hit shortcuts the miss service chain. A fill must
            # have consumed this owner's RAM response on an earlier edge.
            hit = r['lookup_response_valid'] and r['hit'] and r['lookup_response_line'] == line
            assert previous_stage.get(line) == ('lookup' if hit else 'returned'), (r,self.owners)
            assert self.owners.pop(line, None) is not None, r

    async def fetch(self, address, start=None):
        if start is None:
            start = self.n
            self.fetch_metrics.begin(start,address)
        for _ in range(512):
            response = await self.tick(fetch_word_addr_Q100H=address >> 2,
                                       fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
            if response['ready_Q101H']:
                assert response['instruction_Q101H'] == (address ^ 0x13579bdf), (address,response)
                return self.n-start
        raise AssertionError(('fetch bound',self.label,hex(address),self.admissions))

    async def quiet(self):
        quiet = 0
        for _ in range(512):
            out = await self.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
            quiet = quiet+1 if out['drained'] and not self.pending and not self.owners else 0
            if quiet == 3:
                return
        raise AssertionError(('full owner drain bound',self.label,self.owners))

    def save_policy(self):
        self.save('fetch-policy-'+self.label)
        Path('fetch-policy-'+self.label+'-admissions.json').write_text(json.dumps(dict(admissions=self.admissions,returns=self.returns),indent=2)+'\n')


async def causal_run(dut, delay):
    """A committed next-line prefetch and a later demand miss.

    Both lifetime owners may wait in the memory channel independently and the
    returned ID selects the owner (platform MAS "Retained instruction lines and
    refill ownership"), so the demand's RAM admission does not wait for the
    older speculative return at the I-cache boundary; any shared-controller
    wait belongs to the memory controller, which this fixture does not model.
    """
    b = PolicyCache(dut,'committed-'+str(delay),delay)
    try:
        await b.init()
        await b.fetch(BASE)
        for _ in range(128):
            if any(kind == 'ram' and line == (BASE+16) >> 4 for _,kind,line,_ in b.admissions):
                break
            await b.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        else:
            raise AssertionError('no committed next-line prefetch')
        committed = next(c for c,k,l,_ in b.admissions if k == 'ram' and l == (BASE+16) >> 4)
        presented = b.n
        assert presented == committed+1  # identical relative demand presentation
        latency = await b.fetch(BASE+64)
        demand_grant = next(c for c,k,l,_ in b.admissions if k == 'ram' and l == (BASE+64) >> 4)
        demand_ready = next(c for c,k,l in b.returns if k == 'probe' and l == (BASE+64) >> 4)
        # The owed speculative return still completes, after the demand here
        await b.quiet()
        older_return = next(c for c,k,l in b.returns if k == 'ram' and l == (BASE+16) >> 4)
        assert older_return == committed+delay, b.returns
        assert demand_ready < demand_grant < older_return, (b.admissions,b.returns)
        return dict(delay=delay,committed=committed,presented=presented,
                    demand_ready=demand_ready,older_return=older_return,
                    demand_grant=demand_grant,latency=latency)
    finally:
        b.save_policy()


async def boundary_run(dut, boundary):
    b = PolicyCache(dut,boundary,23)
    b.probe_delay = 5
    speculative, demand = (BASE+16) >> 4, (BASE+64) >> 4
    try:
        await b.init()
        await b.fetch(BASE)
        b.probe_accept = boundary != 'probe'
        for _ in range(128):
            if boundary == 'probe':
                offered = int(dut.iprobe_req.value)
                found = offered >> 28 and (offered & ((1 << 28)-1)) == speculative
            else:
                kind = 'ram' if boundary == 'invalidate' else 'probe'
                found = any(k == kind and line == speculative for _,k,line,_ in b.admissions)
            if found:
                break
            await b.tick(fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        else:
            raise AssertionError(('missing boundary witness',boundary,b.admissions))
        start = b.n
        # Invalidate an actually committed transaction, then prove its owed
        # return drains and cannot repopulate the swept instruction cache.
        if boundary == 'invalidate':
            await b.tick(invalidate=1,fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
            await b.tick(invalidate=0)
            await b.quiet()
            old = len(b.reads)
            assert await b.fetch(BASE+16) > 1
            assert len(b.reads) > old
        else:
            b.fetch_metrics.begin(start,BASE+64)
            if boundary == 'probe':
                for _ in range(8):
                    out = await b.tick(fetch_word_addr_Q100H=(BASE+64) >> 2,
                                       fetch_lookup_Q100H=1,fetch_rd_en_Q100H=1)
                    assert not out['ready_Q101H']
                assert any(k == 'lookup' and line == demand for _,k,line,_ in b.admissions)
                b.probe_accept = True
            await b.fetch(BASE+64,start=start)
            grants = [line for cycle,kind,line,_ in b.admissions
                      if cycle >= start and kind == boundary]
            assert grants and grants[0] == demand, (boundary,b.admissions)
        await b.quiet()
    finally:
        b.save_policy()


async def held_line_run(dut):
    """The oldest line is protected by lookup alone, without a consume touch."""
    b = PolicyCache(dut,'held-line')
    try:
        await b.init()
        lines = [BASE+offset for offset in (0xfc0,0xfd0,0xfe0,0xff0)]
        for address in lines:
            await b.fetch(address)
            await b.quiet()
        # Explicit consumption order makes FC0 oldest. Admit FB0, but do not
        # consume it; then hold FC0 qualified while the distinct line inserts.
        for address in lines:
            assert await b.fetch(address) == 1
        incoming = BASE+0xfb0
        for _ in range(128):
            await b.tick(fetch_word_addr_Q100H=incoming >> 2,
                         fetch_lookup_Q100H=1,fetch_rd_en_Q100H=0)
            if any(k == 'ram' and line == incoming >> 4 for _,k,line,_ in b.admissions):
                break
        else:
            raise AssertionError('no fifth-line RAM admission')
        start = b.n
        quiet = 0
        for _ in range(256):
            response = await b.tick(fetch_word_addr_Q100H=lines[0] >> 2,
                                   fetch_lookup_Q100H=1,fetch_rd_en_Q100H=0)
            assert response['ready_Q101H'] and response['instruction_Q101H'] == (lines[0] ^ 0x13579bdf)
            quiet = quiet+1 if response['drained'] and not b.pending and not b.owners else 0
            if quiet == 3:
                break
        else:
            raise AssertionError('held-line fill completion bound')
        insertions = [r for r in b.edges if r['phase'] == 'before' and r['cycle'] >= start and
                      r['buffer_write'] and r['buffer_line'] == incoming >> 4]
        assert insertions, 'no insertion while the LRU line was held'
        assert all(r['fetch_lookup'] and not r['fetch_enable'] and
                   r['fetch_address'] == lines[0] for r in insertions)
        # Qualified lookup cannot itself make FC0 recent, but must protect it
        # from this insertion. FD0 is the oldest eligible victim instead.
        # Consume FC0 last: its legitimate one-ahead FD0 prefetch must not
        # complete before the immediate victim observation.
        assert [await b.fetch(address) for address in (lines[2],lines[3],lines[0])] == [1]*3
        assert await b.fetch(lines[1]) > 1, 'held-line protection did not evict eligible FD0'
        await b.quiet()
    finally:
        b.save_policy()


@cocotb.test(timeout_time=400000, timeout_unit="ns")
async def fetch_policy(dut):
    assert hasattr(dut,'iprobe_accepted'), 'requires the explicit Phase B probe acceptance contract'
    b = PolicyCache(dut,'sequential')
    try:
        await b.init()
        latencies = []
        for index in range(8):
            latencies.append(await b.fetch(BASE+16*index))
            await b.quiet()
        assert latencies[1:] == [1]*7, latencies
        assert {line for _,line in b.reads} == {(BASE >> 4)+i for i in range(9)}, b.reads
        assert len(b.reads) == 9, 'duplicate fill or completion-driven prefetch chain'
        assert b.fetch_metrics.counts['used_prefetch_residencies'] == 7
    finally:
        b.save_policy()
    b = PolicyCache(dut,'capacity')
    try:
        await b.init()
        lines = [BASE+offset for offset in (0xfc0,0xfd0,0xfe0,0xff0)]
        for address in lines:
            await b.fetch(address)
            await b.quiet()
        for _ in range(3):
            assert [await b.fetch(address) for address in lines] == [1]*4
        assert await b.fetch(lines[0]) == 1  # FD0 is now the exact oldest line
        await b.fetch(BASE+0xfb0)
        await b.quiet()
        assert [await b.fetch(address) for address in (lines[2],lines[3],lines[0])] == [1]*3
        assert await b.fetch(lines[1]) > 1, 'fifth distinct line did not evict the LRU FD0'
        await b.quiet()
        reads = len(b.reads)
        await b.tick(invalidate=1,fetch_lookup_Q100H=0,fetch_rd_en_Q100H=0)
        await b.tick(invalidate=0)
        await b.quiet()
        assert await b.fetch(lines[3]) > 1
        assert len(b.reads) > reads, 'invalidation retained an old cached instruction line'
        await b.quiet()
    finally:
        b.save_policy()
    await held_line_run(dut)
    for boundary in ('probe','ram','invalidate'):
        await boundary_run(dut,boundary)
    fast,slow = [await causal_run(dut,delay) for delay in (17,35)]
    assert fast['committed'] == slow['committed'] and fast['presented'] == slow['presented'], (fast,slow)
    assert fast['demand_ready'] == slow['demand_ready'], (fast,slow)
    # The speculative delay moves only its own return; the demand's RAM
    # admission and fetch latency are independent of it
    assert slow['older_return']-fast['older_return'] == 18, (fast,slow)
    assert slow['demand_grant'] == fast['demand_grant'], (fast,slow)
    assert slow['latency'] == fast['latency'], (fast,slow)
    Path('fetch-policy-causal.json').write_text(json.dumps(dict(fast=fast,slow=slow),indent=2)+'\n')
