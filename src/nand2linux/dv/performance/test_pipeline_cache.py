"""Addressed-memory/cache-boundary baseline; no CPU/SDRAM timing claim."""

import json
from collections import Counter
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.pmon.test_pmon_cache import BASE, Cache
from src.nand2linux.dv.cache.cache_geometry import CacheGeometry
from .pipeline_cache_oracle import ByteMemory, selected_data_address
from .pipeline_fetch_metrics import FetchMetrics


class ObservedCache(Cache):
    def __init__(self, dut, instruction=False):
        super().__init__(dut, instruction)
        self.edges = []
        self.cases = []
        self.oracle = ByteMemory()
        self.pending_array = None
        self.comb_ready = False
        self.force_stall = False
        self.kills_seen = 0
        self.kill_log, self.lookup_log, self.kill_cycles = [], [], []
        self.fetch_metrics = FetchMetrics() if instruction else None
        self.geometry = None
        # I side: an independent tree-PLRU model per set, checked against
        # every fill's data-array way (victim choice) and touched by hits
        self.plru = {}
        self.plru_fills = 0

    def observe_edge(self, phase):
        if int(self.d.rst.value):
            if self.fetch_metrics:
                self.fetch_metrics.reset_epoch()
            self.plru.clear()
            return
        names = ('tag_read_en', 'tag_address', 'data_read_en', 'data_address',
                 'lookup_valid', 'lookup_address', 'lookup_op', 'lookup_tag',
                 'lookup_probe', 'accept_valid', 'accept_address', 'accept_tag',
                 'hit', 'miss', 'word', 'tag_data', 'data_line',
                 'tag_write_en', 'tag_write_address', 'tag_write_data',
                 'data_write_en', 'data_write_address', 'data_write_line', 'result_line')
        row = dict(cycle=self.n, phase=phase,
                   **{name: int(getattr(self.d, 'obs_'+name).value) for name in names})
        if self.i:
            row.update({name: int(getattr(self.d, 'obs_'+name).value) for name in
                        ('buffer_write','buffer_prefetched','buffer_slot','buffer_line',
                         'prefetch_hit_done','prefetch_hit_line','prefetch_fill_done','prefetch_fill_line')})
            row.update(invalidate=int(self.d.invalidate.value), clear_tags=int(self.d.obs_clear_tags.value),
                       fetch_address=int(self.d.fetch_word_addr_Q100H.value) << 2,
                       fetch_enable=int(self.d.fetch_rd_en_Q100H.value),
                       fetch_ready=int(self.d.ready_Q101H.value),
                       line_request=int(self.d.line_req.value),
                       line_response=int(self.d.line_late.value))
            row['ahead_cancel'] = int(self.d.obs_ahead_cancel.value)
            row['lookup_response_line'] = int(self.d.obs_lookup_response_line.value)
            if phase == 'before':
                self.fetch_metrics.edge(row)
                self.check_plru(row)
        self.edges.append(row)
        if phase == 'before' and int(self.d.init_done.value):
            assert row['tag_read_en'] == row['lookup_valid'], row
            # A Q2H core lookup cancelled behind an older access's hold
            # (#304) reads no data and answers nothing; it is re-issued
            if self.pending_array and hasattr(self.d, 'obs_kill') and int(self.d.obs_kill.value):
                # A cancelled lookup has no sink effect (platform MAS
                # "Back-to-back admission"). Every sink below is driven only
                # by the Q2H slot, which the cancelled lookup owns this edge,
                # so no unrelated older work can legally assert them now.
                sinks = dict(tag_write=row['tag_write_en'],
                             tq_lookup=int(self.d.obs_tq_lookup.value),
                             tag_rsp=int(self.d.obs_tag_rsp.value),
                             early_rd_miss=int(self.d.obs_early_rd_miss.value),
                             req_merged=int(self.d.obs_req_merged.value))
                assert not any(sinks.values()), ('cancelled lookup reached a sink', sinks, row)
                self.pending_array = dict(self.pending_array, address=None, killed=True)
                self.kill_log.append(self.pending_array['lookup_address'])
                self.kill_cycles.append(row['cycle'])
            # A core read/write lookup (CACHE_REQ_CORE; not its fill lookup)
            if row['lookup_valid'] and row['lookup_tag'] == 0 and row['lookup_op'] in (1, 2):
                self.lookup_log.append(row['lookup_address'])
            expected = self.pending_array
            assert row['data_read_en'] == int(expected is not None and expected['address'] is not None), (row, expected)
            if row['data_read_en']:
                assert row['data_address'] == expected['address'], (row, expected)
        if phase == 'after':
            if self.geometry is None:
                self.geometry = CacheGeometry.from_port(self.d.obs_set_bits, self.d.obs_way_bits,
                                                        data_side=not self.i)
            before = self.edges[-2]
            previous = self.pending_array
            if previous and previous['op'] == 1 and previous['address'] is not None:
                assert row['hit'] and not row['miss'], (previous, row)
                assert row['word'] == previous['expected_word'], (previous, row)
                assert row['result_line'] == previous['expected_line'], (previous, row)
                # OLD_DATA on a simultaneous write/read is not the forwarded
                # architectural response. The full public line above must
                # still match the independent addressed-memory oracle.
                collision = before['data_write_en'] and before['data_write_address'] == before['data_address']
                if collision:
                    assert before['data_write_line'] == previous['expected_line'], (before,previous,row)
                else:
                    assert row['data_line'] == previous['expected_line'], (previous, row)
            # The cancelled owner's following Q3H edge answers nothing: its
            # Q3H slot is empty (no hit, no miss, no response word owner)
            if previous and previous.get('killed'):
                assert not row['hit'] and not row['miss'], ('cancelled lookup answered in Q3H', previous, row)
            self.pending_array = None
            if before['lookup_valid']:
                expected_set = self.geometry.set_of(before['lookup_address'])
                assert before['tag_address'] == expected_set, before
                tags = row['tag_data']
                # The RAM itself is OLD_DATA. The specified tag forwarding
                # makes a simultaneous write to this set visible to lookup.
                if before['tag_write_en'] and before['tag_write_address'] == expected_set:
                    tags = before['tag_write_data']
                address = before['lookup_address']
                self.pending_array = dict(lookup_address=address,
                    address=selected_data_address(address, before['lookup_op'], tags, self.geometry),
                    op=before['lookup_op'], expected_word=self.oracle.read(address & ~3),
                    expected_line=self.oracle.line(address), cycle=self.n)

    async def settled(self):
        # The core's ready_Q103H is !pipe_hold of the same cycle (n2l_ctrl):
        # while a stream runs, drive it from the settled mem_hold_Q105H so a
        # hold released by a same-cycle fill advances the pipeline (#304)
        if self.comb_ready:
            self.d.ready_Q103H.value = 0 if (int(self.d.mem_hold_Q105H.value) or self.force_stall) else 1
            await Timer(1, unit='ps')
            if hasattr(self.d, 'obs_kill'):
                self.kills_seen += int(self.d.obs_kill.value)

    def check_plru(self, row):
        """A fill writes the data array in Q3, one edge after its Q2 victim
        choice; a hit reads it in Q2. So this edge's write was chosen before
        this edge's read touched its set."""
        geometry = CacheGeometry.from_port(self.d.obs_set_bits, self.d.obs_way_bits, data_side=False)
        # fence.i clears the valid flops only after its drain (owed fills
        # still install first), on the edge clear_tags is high
        if row['clear_tags']:
            for model in self.plru.values():
                model.invalidate()
        mask = geometry.ways - 1
        if row['data_write_en']:
            index, way = row['data_write_address'] >> geometry.way_bits, row['data_write_address'] & mask
            model = self.plru.setdefault(index, geometry.tree_plru())
            assert way == model.victim(), ('tree-PLRU victim', index, way, model.victim(), model.bits, bin(model.valid))
            model.fill(way)
            self.plru_fills += 1
        if row['data_read_en']:
            index, way = row['data_address'] >> geometry.way_bits, row['data_address'] & mask
            self.plru.setdefault(index, geometry.tree_plru()).touch(way)

    def save(self, name):
        counts = Counter()
        for row in self.edges:
            if row['phase'] != 'before':
                continue
            counts['tag_read_edges'] += row['tag_read_en']
            counts['data_bank_read_edges'] += row['data_read_en'].bit_count()
            if row['lookup_valid']:
                counts[f"lookup_tag_{row['lookup_tag']}_op_{row['lookup_op']}"] += 1
        Path(name+'.json').write_text(json.dumps(dict(
            environment='real cache/TQ/arrays; addressed delayed line memory; no CPU/MMU/SDRAM',
            checkpoint='sequential single-line RAM candidate', line_latency=self.delay,
            cycles=self.n, counts=dict(counts), cases=self.cases,
            memory_reads=self.reads, memory_writes=self.writes,
            fetch_metrics=self.fetch_metrics.result() if self.i else None), indent=2)+'\n')
        Path(name+'-edges.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in self.edges))

    async def stream_reads(self, addresses, name, stalls=(), expect_kills=False):
        return await self.stream(addresses, name, stalls=stalls,
                                 expect_kills=expect_kills)

    async def stream(self, accesses, name, stalls=(), expect_kills=False, cancelled=None):
        """Model Q103/MA2/WB identities, advancing only on public release.

        Each access is a load address or ('st', address, value). Keep lookups
        offered while refused; never issue a Q103 request that was not
        admitted in Q102. Load words are checked against addressed bytes, not
        the cache's hit/valid signals. No drain between the requests.

        Per-access scoreboard (#304): every access retires exactly once in
        order; every core lookup cancelled in Q2H names an access of this
        stream and is re-issued exactly once (two core lookups for a
        cancelled access, one otherwise); `cancelled`, when given, is the
        exact set of cancelled addresses. A load answered while Q105 was held
        is delivered from the retained word on its single advancing edge.
        """
        ops = [('ld', a, None) if isinstance(a, int) else a for a in accesses]
        addresses = [a for _, a, _ in ops]
        assert len(set(addresses)) == len(addresses), 'scoreboard keys by address'
        q103 = q104 = q105 = None
        admitted, completed, blocked = [], [], 0
        kills, captures, held_deliveries = 0, 0, 0
        quota_hold_cycles = fill_wait_cycles = fill_refusals = 0
        self.comb_ready = True
        self.kills_seen = 0
        kill_start, lookup_start = len(self.kill_log), len(self.lookup_log)
        start_cycle = self.n
        index = 0
        for _ in range(1024):
            kind, address, value = ops[index] if index < len(ops) else ('ld', BASE, None)
            if q103 is None:
                request = 0
            elif q103[0] == 'st':
                request = (1 << 68) | ((q103[1] >> 2) << 36) | (15 << 32) | q103[2]
            else:
                request = (1 << 69) | ((q103[1] >> 2) << 36)
            cycle = self.n
            # A Q105 hold that is not the D-cache's (a debug halt): the core
            # holds Q103..Q105 while the cache's back-to-back lookups run on
            self.force_stall = (cycle - start_cycle) in stalls
            out = await self.tick(lookup_valid_Q102H=index < len(ops),
                lookup_addr_Q102H=address, lookup_write_Q102H=kind == 'st',
                lookup_pte_Q102H=0, lookup_atomic_Q102H=0,
                req_Q103H=request)
            if index < len(ops) and not out['ready_Q102H']:
                blocked += 1
            held = hasattr(self.d, 'obs_held_word_valid') and int(self.d.obs_held_word_valid.value)
            if hasattr(self.d, 'obs_fill_waiting'):
                quota_hold_cycles += int(self.d.obs_store_quota_hold.value)
                waiting = int(self.d.obs_fill_waiting.value)
                fill_wait_cycles += waiting
                fill_refusals += waiting and index < len(ops) and not out['ready_Q102H']
            if self.force_stall:
                captures += held
            if not out['mem_hold_Q105H'] and not self.force_stall:
                if q105 is not None:
                    if q105[0] == 'ld':
                        expected = self.oracle.read(q105[1])
                        assert out['rd_word_Q105H'] == expected, (cycle,q105,out,expected)
                        held_deliveries += held
                    completed.append((cycle,q105[1]))
                q105, q104 = q104, q103
                if index < len(ops) and out['ready_Q102H']:
                    q103 = ops[index]
                    if kind == 'st':
                        # The store's bytes are architectural from its issue;
                        # no load of this stream reads its word
                        self.oracle.store(address, value, 15)
                    admitted.append((cycle,address))
                    index += 1
                else:
                    q103 = None
            if len(completed) == len(ops):
                break
        else:
            raise AssertionError(('stream completion bound',name,admitted,completed))
        self.comb_ready = False
        self.force_stall = False
        assert [address for _,address in completed] == addresses, (admitted,completed)
        kills = self.kills_seen
        killed = self.kill_log[kill_start:]
        lookups = Counter(self.lookup_log[lookup_start:])
        assert kills == len(killed), (name, kills, killed)
        assert len(set(killed)) == len(killed) and set(killed) <= set(addresses), (name, killed)
        for address in addresses:
            assert lookups[address] == 1 + (address in killed), (
                'each access looks up once, a cancelled one exactly once more', name, hex(address), lookups[address], killed)
        if cancelled is not None:
            assert set(killed) == set(cancelled), ('cancelled set', name, [hex(a) for a in killed])
        if expect_kills:
            assert kills, ('no younger lookup was cancelled behind a Q105 hold', name)
        intervals = [b[0]-a[0] for a,b in zip(admitted,admitted[1:])]
        self.cases.append(dict(name=name, admitted=admitted, completed=completed,
                               initiation_intervals=intervals, admission_blocked_cycles=blocked,
                               stall_kills=kills, cancelled=killed, stall_captures=captures,
                               held_deliveries=held_deliveries, quota_hold_cycles=quota_hold_cycles,
                               fill_wait_cycles=fill_wait_cycles, fill_refusals=fill_refusals))
        await self.tick(lookup_valid_Q102H=0,lookup_write_Q102H=0,req_Q103H=0,ready_Q103H=1)
        await self.drain()
        return intervals


@cocotb.test()
async def pipeline_dcache(dut):
    b = ObservedCache(dut)
    try:
        await b.init()
        # Distinct set and word values prevent stale response/address agreement.
        for address in (BASE, BASE+16, BASE+4, BASE+20, BASE, BASE+16):
            start = b.n
            await b.data(address)
            b.cases.append(dict(name='cold_then_warm', address=address, cycles=b.n-start))
        intervals = await b.stream_reads([BASE,BASE+16,BASE+4,BASE+20], 'independent_warm_hits')
        # Back-to-back (II1) admission (#304): independent warm hits issue every cycle
        assert intervals == [1,1,1], ('ordinary warm-hit admission interval',intervals)
        await b.stream_reads([BASE,BASE+0x8000,BASE+16], 'hit_miss_hit')
        await b.stream_reads([BASE+0x9000,BASE+4], 'miss_hit_release')
        # #304 hold contexts. A younger lookup in Q2H when an older load miss
        # starts its hold is cancelled whatever its line and kind (it cannot
        # answer before its own Q105), then re-issued exactly once.
        # Same line as the miss: the re-issued store merges into its fill.
        await b.stream([BASE+0xC000, ('st', BASE+0xC004, 0x5a5a0001)],
                       'load_miss_store_same_line', cancelled={BASE+0xC004})
        # Different (warm) line: the re-issued store hits and completes.
        await b.stream([BASE+0xD000, ('st', BASE+20, 0x5a5a0002)],
                       'load_miss_store_other_line', cancelled={BASE+20})
        # Second miss: the cancelled load misses again on its re-issue and
        # opens a second hold context; nothing younger is admitted meanwhile.
        await b.stream([BASE+0xE000, BASE+0xF000, BASE+24],
                       'load_miss_second_miss', cancelled={BASE+0xF000})
        for address, value in ((BASE+0xC004, 0x5a5a0001), (BASE+20, 0x5a5a0002)):
            await b.data(address, expected_word=value)
        # Store quota and fill-slot competition through the adapter: five
        # distinct cold store misses (slow line memory) fill the four-line
        # quota, so the fifth holds Q105; back-to-back warm loads then compete
        # with the returning fills for the lookup slot. Both must occur.
        warm = [BASE + 0x40 + 4*i for i in range(16)]
        for address in warm[::4]:
            await b.data(address)
        delay, b.delay = b.delay, 30
        stores = [('st', BASE + 0x20000 + 0x10*i, 0x6b6b0000 + i) for i in range(5)]
        # A warm hit ahead of the fifth store lets the younger warm load be
        # admitted behind it, so it is in Q2H at the quota onset: cancelled
        # and re-issued exactly once
        await b.stream(stores[:4] + [warm[0], stores[4]] + warm[1:], 'store_quota_fill_competition',
                       cancelled={warm[1]})
        b.delay = delay
        case = b.cases[-1]
        assert case['quota_hold_cycles'] > 0, ('store quota hold not exercised', case)
        assert case['fill_refusals'] > 0, ('fill-slot competition not exercised', case)
        for _, address, value in stores:
            await b.data(address, expected_word=value)
        # #304: Q105 holds (load misses) land repeatedly while back-to-back
        # warm hits are in flight: each younger in-flight lookup is cancelled
        # and replayed, and every retired word matches the addressed-memory
        # oracle (the only other Q105 hold, a debug halt, starts only with no
        # memory instruction in Q102..Q105, n2l_ctrl host_memory_inflight)
        await b.stream_reads([BASE,BASE+16,BASE+0xA000,BASE+4,BASE+20,BASE+0xB000,BASE+8,BASE+24],
                             'b2b_hold_mix', expect_kills=True)
        # Five lines of one four-way set force a dirty victim, then revisit each.
        expected = {}
        for index in range(5):
            address = BASE + index*4096
            expected[address] = 0x10203040 + index
            await b.data(address, write=expected[address])
            b.oracle.store(address, expected[address], 15)
        for address, value in expected.items():
            await b.data(address, expected_word=value)
        assert b.writes, 'five conflicting dirty lines must evict'
        for _ in range(8):
            await b.tick()
    finally:
        b.save('pipeline-dcache')


@cocotb.test()
async def pipeline_icache(dut):
    b = ObservedCache(dut, True)

    async def fetch(address):
        start = b.n
        b.fetch_metrics.begin(start, address)
        for _ in range(256):
            response = await b.tick(fetch_word_addr_Q100H=address >> 2,
                                   fetch_lookup_Q100H=1, fetch_rd_en_Q100H=1)
            if response['ready_Q101H']:
                assert response['instruction_Q101H'] == (address ^ 0x13579bdf), (address, response)
                return b.n-start
        raise AssertionError(f'fetch timeout at {address:08x}')

    try:
        await b.init()
        # Same vectors for baseline two-line and candidate four-line buffers.
        # Nonadjacent targets avoid counting sequential prefetched lines as demand.
        for capacity in (1, 2, 4, 5):
            start = b.n
            waits = []
            for _ in range(3):
                for index in range(capacity):
                    waits.append(await fetch(BASE + index*64))
            b.cases.append(dict(name='buffer_loop', lines=capacity,
                                cycles=b.n-start, fetch_latencies=waits))
        # Last line before page edge: no unvalidated next-page prefetch.
        await b.tick(fetch_rd_en_Q100H=0, fetch_lookup_Q100H=0)
        await b.drain()
        before = len(b.reads)
        await fetch(BASE+0xff0)
        await b.tick(fetch_rd_en_Q100H=0, fetch_lookup_Q100H=0)
        await b.drain()
        assert all(line != (BASE+0x1000) >> 4 for _, line in b.reads[before:])
        await fetch(BASE+0x1000)  # Explicit demand can enter the next page.
        await b.tick(fetch_rd_en_Q100H=0, fetch_lookup_Q100H=0)
        await b.drain()
    finally:
        b.save('pipeline-icache')


@cocotb.test()
async def pipeline_icache_set_pressure(dut):
    """I-side eviction pressure, tree-PLRU order and the one-cycle invalidate.

    The fixture's I geometry (set and way counts, physically indexed, no page
    rule) comes from its constant ports. ways + 1 lines share one set and are
    fetched in forward, reverse and interleaved rounds: every line refills and
    some refill repeats. The per-edge oracle checks every tag read, selected
    data address and returned line against the addressed memory, and an
    independent tree-PLRU model checks every fill's victim way. A fence.i
    invalidate then empties the cache at once: every line refills again and
    the first refetch costs no more than the cold miss (no tag sweep).
    """
    b = ObservedCache(dut, True)
    geometry = CacheGeometry.from_port(dut.obs_set_bits, dut.obs_way_bits, data_side=False)

    async def fetch(address):
        start = b.n
        for _ in range(256):
            response = await b.tick(fetch_word_addr_Q100H=address >> 2,
                                   fetch_lookup_Q100H=1, fetch_rd_en_Q100H=1)
            if response['ready_Q101H']:
                assert response['instruction_Q101H'] == (address ^ 0x13579bdf), (address, response)
                return b.n - start
        raise AssertionError(f'fetch timeout at {address:08x}')

    async def quiet():
        await b.tick(fetch_rd_en_Q100H=0, fetch_lookup_Q100H=0)
        await b.drain()

    try:
        await b.init()
        # Congruent lines: one way's span apart. Each is followed by an idle
        # edge so the retained buffer's next-line prefetch targets the next
        # set, never this one.
        # Exceed both the four-way L1 and the fixed eight retained lines;
        # otherwise retention could hide all real L1 eviction traffic.
        lines = [BASE + k * geometry.way_bytes for k in range(max(geometry.ways, 8) + 1)]
        assert len({geometry.set_of(a) for a in lines}) == 1, (geometry, lines)
        target = {a >> 4 for a in lines}
        before = len(b.reads)
        cold = await fetch(lines[0])
        await quiet()
        retained_reads = len(b.reads)
        retained_latency = await fetch(lines[0])
        assert retained_latency == 1 and len(b.reads) == retained_reads, 'cold fill was not retained'
        await quiet()
        orders = [lines, lines[::-1], lines[0::2] + lines[1::2]]
        for order in orders:
            for address in order:
                await fetch(address)
                await quiet()
        refills = Counter(line for _, line in b.reads[before:] if line in target)
        assert set(refills) == target, (geometry, refills)
        assert sum(refills.values()) > len(lines), ('no eviction under set pressure', geometry, refills)
        assert b.plru_fills >= len(lines), ('tree-PLRU checker saw too few fills', b.plru_fills)
        # fence.i: invalidate once the cache is idle; the cache must be empty
        # and ready again without a tag sweep
        await b.tick(fetch_rd_en_Q100H=0, fetch_lookup_Q100H=0, invalidate=1)
        await b.tick(fetch_rd_en_Q100H=0, fetch_lookup_Q100H=0, invalidate=0)
        start = len(b.reads)
        after = await fetch(lines[-1])
        await quiet()
        for address in lines[:-1]:
            await fetch(address)
            await quiet()
        again = Counter(line for _, line in b.reads[start:] if line in target)
        assert set(again) == target, ('a line survived the invalidate', again)
        assert after <= cold + 4, ('invalidate costs more than one cycle', cold, after, geometry)
        b.cases.append(dict(name='set_pressure', geometry=repr(geometry), cold_latency=cold, retained_latency=retained_latency,
                            post_invalidate_latency=after, plru_fills=b.plru_fills,
                            lines=[hex(a) for a in lines], refills={hex(k << 4): v for k, v in refills.items()}))
    finally:
        b.save('pipeline-icache-set-pressure')


@cocotb.test()
async def pipeline_icache_sequential_stream(dut):
    """LH1: a cold sequential stream is fed by next-line prefetch.

    Every word of a run of consecutive lines is fetched in order with all
    lines cold, so every line comes from far memory. Once the stream starts,
    the next-line prefetch must reach far memory for each following line
    rather than leaving every other line to a demand miss: the speculative
    credit returns when a line is delivered, not after its installation.
    """
    b = ObservedCache(dut, True)
    lines = 16

    async def fetch(address):
        for _ in range(256):
            response = await b.tick(fetch_word_addr_Q100H=address >> 2,
                                   fetch_lookup_Q100H=1, fetch_rd_en_Q100H=1)
            if response['ready_Q101H']:
                assert response['instruction_Q101H'] == (address ^ 0x13579bdf), (address, response)
                return
        raise AssertionError(f'fetch timeout at {address:08x}')

    try:
        await b.init()
        start = BASE + 0x4000
        before = len(b.reads)
        for word in range(lines * 4):
            await fetch(start + 4 * word)
        await b.tick(fetch_rd_en_Q100H=0, fetch_lookup_Q100H=0)
        await b.drain()
        stream = {(start >> 4) + k for k in range(lines)}
        refilled = [line for _, line in b.reads[before:] if line in stream]
        assert set(refilled) == stream, ('every stream line comes from far memory', refilled)
        demand_misses = sum(1 for r in b.edges if r['phase'] == 'before' and r['lookup_valid']
                            and r['lookup_tag'] == 5 and (r['lookup_address'] >> 4) in stream)
        b.cases.append(dict(name='sequential_stream', lines=lines, demand_lookups=demand_misses,
                            refills=len(refilled)))
        # With the credit returned at delivery, only the stream head (and at
        # most one line where the prefetch lost a race) is demand-looked-up
        assert demand_misses <= 2, ('next-line prefetch starved in a sequential stream',
                                    demand_misses, lines)
    finally:
        b.save('pipeline-icache-sequential-stream')
