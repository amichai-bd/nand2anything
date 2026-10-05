"""D-cache TQ Q2H admission: merges, the fill hold, credit and the merge cone.

The TQ allocates and merges from the pipe's registered Q2H lookup (platform
MAS "Data-cache transaction queue"). Requests drive n2l_cache_top directly
(no CPU admission token); every accepted store updates a byte-addressed
reference memory, and every read response, dirty eviction and final read is
checked against it. The cone check perturbs the live Q1H request between
settles and requires every entry's merge-buffer next state, allocation and
merge hits to stay unchanged.
"""

import random

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.performance.test_pipeline_tq import Transactions

BASE = 0x80020000
WAY_STRIDE = 0x1000   # one 4 KiB way: lines at this stride share a set (any geometry)


class Admission(Transactions):
    def __init__(self, dut, seed):
        super().__init__(dut)
        self.rng = random.Random(seed)
        self.num_entries = int(dut.num_entries.value)
        self.tq = dut.dut.gen_data_tq.u_rv_dcache_tq
        self.entries = [self.tq.gen_tq_entries[i].u_rv_dcache_tq_entry for i in range(self.num_entries)]
        self.holds = []          # cycles the fill hold deferred a ready fill
        self.fill_requests = []  # (cycle, line address)
        self.ready_low = 0
        self.cone_cycles = 0
        self.cone_active = 0
        self.cone_every = 0      # perturb the live request every N ticks (0: off)
        self.observers.append(self.observe)
        self.cycle_bound = 40000

    def observe(self, row):
        d = self.d
        core_q1 = int(d.request_valid.value) and int(d.ready.value)
        if int(self.tq.fill_hold.value) and int(self.tq.fill_exists.value) and not core_q1:
            self.holds.append(row['cycle'])
        mem = int(d.memory_request.value)
        if mem >> (len(d.memory_request) - 1) and (mem & 3) == 3:
            self.fill_requests.append((row['cycle'], ((mem >> 130) & 0xffffffff) & ~15))
        if row['request'] is not None and not row['ready']:
            self.ready_low += 1

    # -- the merge cone -------------------------------------------------

    def cone_snapshot(self):
        values = [int(self.tq.allocate_entry.value), int(self.tq.rd_req_hit_mb.value),
                  int(self.tq.wr_req_hit_mb.value), int(self.tq.pipe_lu_admit_Q2H.value),
                  int(self.d.merged.value), int(self.tq.rd_req_forward.value),
                  int(self.tq.next_early_rsp.value)]
        for entry in self.entries:
            values += [int(entry.next_merge_buffer_data.value),
                       int(entry.next_merge_buffer_e_modified.value),
                       int(entry.en_merge_buffer.value)]
        return values

    async def cone_check(self, request):
        """Hold the registered state and fill input; vary only the live request."""
        d = self.d
        d.clk.value = 0
        self.drive(request)
        d.fill_valid.value = 0
        if self.pending and self.pending[0][0] <= self.cycle:
            _, address, line = self.pending[0]
            d.fill_valid.value = 1
            d.fill_address.value = address
            d.fill_data.value = line
        await Timer(5, unit='ns')
        reference = self.cone_snapshot()
        self.cone_cycles += 1
        self.cone_active += int(self.tq.pipe_lu_admit_Q2H.value) >> (len(self.tq.pipe_lu_admit_Q2H) - 1)
        for _ in range(6):
            self.drive((BASE + (self.rng.getrandbits(14) << 2), self.rng.getrandbits(32),
                        self.rng.getrandbits(4), self.rng.getrandbits(1), self.rng.getrandbits(1)),
                       valid=self.rng.getrandbits(1))
            await Timer(1, unit='ns')
            assert self.cone_snapshot() == reference, ('live Q1H request reached the merge cone',
                                                       self.cycle, request)

    def drive(self, request, valid=None):
        d = self.d
        d.request_valid.value = (request is not None) if valid is None else valid
        if request is not None:
            address, data, mask, write, probe = request
            d.request_address.value = address
            d.request_data.value = data
            d.request_mask.value = mask
            d.request_write.value = write
            d.request_probe.value = probe

    async def tick(self, request=None):
        if self.cone_every and self.cycle % self.cone_every == 0:
            await self.cone_check(request)
        return await super().tick(request)

    # -- transactions ---------------------------------------------------

    async def store(self, address, data, mask):
        await self.send(address, data, mask, write=True)

    async def load(self, address, *, full_line=False):
        """A core read: nothing else issues until its response (the core holds)."""
        start = len(self.responses)
        await self.send(address)
        for _ in range(400):
            if len(self.responses) > start:
                break
            await self.tick()
        else:
            raise AssertionError(('read response timeout', hex(address)))
        rsp = self.responses[start]
        assert len(self.responses) == start + 1, self.responses[start:]
        assert not rsp['miss'] and rsp['address'] == address, (hex(address), rsp)
        assert rsp['data'] == self.oracle.read(address), (hex(address), rsp, hex(self.oracle.read(address)))
        # An ordinary load requires its word only: an early merge-buffer
        # response need not contain the other twelve bytes. Drained checks
        # below and probes retain the independent full-line obligation.
        if full_line:
            assert rsp['line'] == self.oracle.line(address), (hex(address), rsp)

    async def probe_check(self, address):
        """A drained probe: a hit returns the line, a miss leaves it in far memory."""
        start = len(self.responses)
        await self.send(address, probe=True)
        await self.drain()
        rsp = self.responses[start:]
        assert len(rsp) == 1, (hex(address), rsp)
        if rsp[0]['miss']:
            line = self.far_memory.get(address & ~15)
            assert line is not None and line == self.oracle.line(address), ('probe miss stale', hex(address))
        else:
            assert rsp[0]['line'] == self.oracle.line(address), (hex(address), rsp)

    async def fill_due(self, line):
        """The cycle the pending fill of `line` is presented (after its request)."""
        for _ in range(8):
            due = [cycle for cycle, address, _ in self.pending if address & ~15 == line]
            if due:
                return due[0]
            await self.tick()
        raise AssertionError(('no fill requested', hex(line)))

    async def fill_cycle(self, line):
        """Advance to the cycle the pending fill of `line` is presented."""
        due = await self.fill_due(line)
        while self.cycle < due:
            await self.tick()

    async def verify_lines(self, lines):
        await self.drain()
        for line in lines:
            for word in range(4):
                await self.load(line + 4 * word, full_line=True)
            await self.drain()


async def reset(b):
    dut = b.d
    for name in ('request_valid', 'request_write', 'request_probe', 'request_address',
                 'request_data', 'request_mask', 'fill_valid', 'fill_address', 'fill_data'):
        getattr(dut, name).value = 0
    dut.rst.value = 1
    await b.tick()
    dut.rst.value = 0
    for _ in range(1024):
        await b.tick()
        if int(dut.tags_ready.value):
            return
    raise AssertionError('tag initialization timeout')


async def back_to_back_same_line(b):
    """Consecutive stores to one cold line join one entry: one fill, all bytes."""
    line = BASE
    first = len(b.accepted)
    fills = len(b.fill_requests)
    for word, mask, data in ((0, 0x3, 0x11223344), (1, 0xf, 0x55667788), (0, 0xc, 0x99aabbcc),
                             (3, 0x5, 0xddeeff00), (2, 0xa, 0x0badf00d), (0, 0x1, 0x000000ee)):
        await b.store(line + 4 * word, data, mask)
    await b.tick()   # the last store's Q2H
    cycles = [cycle for cycle, _ in b.accepted[first:]]
    assert all(right - left == 1 for left, right in zip(cycles, cycles[1:])), cycles
    merged = {row['cycle']: row['merged'] for row in b.trace}
    assert not merged[cycles[0] + 1], 'the first store allocates'
    assert all(merged[cycle + 1] for cycle in cycles[1:]), [merged[c + 1] for c in cycles]
    assert [a for _, a in b.fill_requests[fills:]] == [line], b.fill_requests[fills:]
    await b.verify_lines([line])


async def fill_merge_race(b, read):
    """A Q2H merge into the entry whose fill is ready, with Q1H empty: hold."""
    line = BASE + 0x40 + (0x10 if read else 0)
    await b.store(line + 4, 0xcafef00d, 0xf)
    await b.fill_cycle(line)
    holds = len(b.holds)
    race_cycle = b.cycle
    if read:
        await b.load(line + 8)     # the fill answers it with the store's bytes
        await b.load(line + 4)
    else:
        await b.store(line + 8, 0x600dd00d, 0x6)
        assert b.accepted[-1][0] == race_cycle, 'the racing store was deferred'
        await b.tick()   # its Q2H
    assert race_cycle + 1 in b.holds[holds:], ('fill hold did not fire', race_cycle, b.holds[holds:])
    await b.verify_lines([line])


async def fill_with_merge(b):
    """A fill lands in the cycle a store merges: the store's bytes win."""
    line = BASE + 0x80
    await b.store(line, 0x01020304, 0xf)
    due = await b.fill_due(line)
    while b.cycle < due - 1:
        await b.tick()
    await b.store(line, 0xa0b0c0d0, 0x9)    # its Q2H is the fill cycle
    await b.store(line + 12, 0xe0f00102, 0xf)
    await b.verify_lines([line])


async def merge_into_hit(b):
    """Stores merging into an entry whose own lookup hits each write the array."""
    line = BASE + 0xc0
    await b.store(line, 0x12121212, 0xf)
    await b.drain()
    start = len(b.writes)
    b.strict_writes = True
    await b.store(line + 4, 0x34343434, 0x3)
    await b.store(line + 4, 0x56565656, 0xc)
    await b.store(line + 8, 0x78787878, 0xf)
    await b.drain()
    b.strict_writes = False
    assert len(b.writes) - start == 3, ('lost/duplicate warm write', len(b.writes) - start)
    await b.verify_lines([line])


async def credit(b):
    """More cold lines than entries back to back: admission waits, nothing lost."""
    b.latency = 30
    low = b.ready_low
    lines = [BASE + 0x400 + 16 * i for i in range(b.num_entries + 3)]
    for i, line in enumerate(lines):
        await b.store(line + 4 * (i % 4), 0x10000001 * (i + 1), 0xf)
    assert b.ready_low > low, 'the TQ never refused admission'
    b.latency = 12
    await b.verify_lines(lines)


async def merged_dirty_evictions(b):
    """Merged stores to five lines of one set; dirty victims carry them."""
    lines = [BASE + 0x100 + WAY_STRIDE * i for i in range(6)]
    evictions = len(b.evictions)
    for i, line in enumerate(lines):
        for word in range(4):
            await b.store(line + 4 * word, (i << 24) | (word << 16) | 0x5a5a, 0xf ^ (1 << word))
    await b.drain()
    assert len(b.evictions) > evictions, 'no dirty eviction'
    for line in lines:
        await b.probe_check(line)
        await b.probe_check(line + 12)
    await b.verify_lines(lines)


async def random_stress(b, operations):
    """Random stores/loads/gaps over a few same-set lines with random fill latency."""
    rng = b.rng
    lines = [BASE + 0x200 + WAY_STRIDE * i for i in range(6)] + [BASE + 0x210, BASE + 0x220]
    for index in range(operations):
        b.latency = rng.choice((0, 1, 2, 3, 5, 8, 12, 16))
        line = rng.choice(lines)
        word = rng.randrange(4)
        kind = rng.random()
        if kind < 0.6:
            await b.store(line + 4 * word, rng.getrandbits(32), rng.randrange(1, 16))
        elif kind < 0.85:
            await b.load(line + 4 * word)
        else:
            for _ in range(rng.randrange(1, 4)):
                await b.tick()
        if index % 200 == 199:
            await b.drain()
            await b.probe_check(rng.choice(lines))
    b.latency = 12
    await b.verify_lines(lines)


@cocotb.test()
async def dcache_tq_admission(dut):
    seed = cocotb.RANDOM_SEED
    dut._log.info('seed %d', seed)
    b = Admission(dut, seed)
    await reset(b)
    b.cone_every = 1
    await back_to_back_same_line(b)
    await fill_merge_race(b, read=False)
    await fill_merge_race(b, read=True)
    await fill_with_merge(b)
    await merge_into_hit(b)
    await credit(b)
    await merged_dirty_evictions(b)
    b.cone_every = 2
    await random_stress(b, 1500)
    assert b.cone_active > 100, ('cone check saw too little admission', b.cone_active)
    dut._log.info('cycles %d holds %d fill requests %d evictions %d cone cycles %d (active %d) ready-low %d',
                  b.cycle, len(b.holds), len(b.fill_requests), len(b.evictions),
                  b.cone_cycles, b.cone_active, b.ready_low)
