"""Finite public-interface MC+SDRAM composition; no backdoor or CPU program."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from .mc_g3_oracle import BASE, CHANNELS, Contract
from .sdram_g3_oracle import INTERVAL, MAX_CYCLES, REFRESH, Operation, Oracle, pattern


class Driver:
    def __init__(self, dut):
        self.d = dut
        self.contract, self.pins = Contract(), Oracle()
        self.cycle = 0
        self.loaded_refreshes = 0
        self.previous_ready = True

    def value(self, name):
        return int(getattr(self.d, name).value)

    async def step(self, reads=None, post=None, *, word=False, reset=False, mc_reset=False, demand=None):
        # demand: per offered read channel, its class (fill/fetch; default demand)
        d = self.d
        d.mc_reset.value = int(mc_reset)
        reads = reads or {}
        demand = demand or {}
        d.fill_req_demand.value = int(demand.get('fill', True))
        d.fetch_req_demand.value = int(demand.get('fetch', True))
        for channel in CHANNELS:
            address = reads.get(channel)
            getattr(d, channel + '_req').value = 0 if address is None else (1 << 28) | ((BASE + address) >> 4)
        d.line_req.value = 0
        d.word_req.value = 0
        if post is not None:
            assert self.previous_ready, 'previous-edge wr_ready headroom violated'
            if word:
                # One positioned32-bit word per post; caller supplies a line mask.
                chunks = [i for i in range(4) if post.mask >> (4*i) & 15]
                assert len(chunks) == 1
                i = chunks[0]
                d.word_req.value = (1 << 68) | (((BASE + post.address + 4*i) >> 2) << 36) | ((post.mask >> (4*i) & 15) << 32) | (post.data >> (32*i) & 0xffffffff)
            else:
                assert post.mask == 0xffff
                d.line_req.value = (1 << 156) | (((BASE + post.address) >> 4) << 128) | post.data
        await Timer(19, unit='ns')
        # Observe old public values BEFORE the accepting controller edge.
        ready, idle = self.value('request_ready'), self.value('idle')
        initialized = self.value('initialized')
        valid = self.value('request_valid')
        op = Operation(self.value('request_address'), bool(self.value('request_write')),
                       self.value('request_data'), self.value('request_mask')) if valid else None
        raw = self.value('response_data') if self.value('response_valid') else None
        replies = {}
        for channel in CHANNELS:
            late = self.value(channel + '_late')
            line = self.value(channel + '_line')
            assert self.value(channel + '_resp') == (late << 128) | line
            if late:
                replies[channel] = line
        # PMON oracle uses the transaction model's old pending/owner state,
        # independently of the controller's internal arbitration signals.
        if not reset and not mc_reset:
            choice = self.contract.choice_at(raw, idle, ready)
            selected = choice[0] if choice and valid and ready else None
            expected = {29: selected == 'fetch', 30: selected == 'data',
                        31: selected == 'fill', 32: selected == 'write',
                        33: bool(valid and not ready),
                        34: self.contract.busy is not None and self.contract.busy[0] != 'write',
                        35: bool(self.contract.buffer) or (self.contract.busy is not None and self.contract.busy[0] == 'write')}
            observed = self.value('pmon_events')
            wanted = sum(int(v) << (35-k) for k, v in expected.items())
            c = self.contract
            assert observed == wanted, ('PMON owner/service edges', self.cycle, observed, expected,
                                        dict(pending=c.pending, demand=c.demand, age=c.age, drain=c.drain,
                                             cursors=(c.demand_cursor, c.background_cursor), busy=c.busy,
                                             held=c.held, buffer=len(c.buffer), raw=raw, idle=idle, ready=ready))
        due_idle = (not reset and self.value('initialized') and idle and not ready)
        if not reset:
            self.cycle += 1
            assert self.cycle <= MAX_CYCLES
            assert not self.value('resp_same_cycle')
            if self.value('initialized') and idle:
                ref = max(self.pins.mode_cycle or 0, self.pins.last_refresh or 0)
                if self.cycle - 1 - ref >= INTERVAL + 1:
                    assert not ready, 'ready when independent refresh age is due'
            if raw is not None:
                self.pins.response(raw)
            if mc_reset:
                assert not reads and post is None and not ready and raw is None and not replies
                assert not self.pins.pin_queue and self.pins.active is None
            else:
                self.contract.edge(self.cycle, reads=reads, post=post, op=op, demand=demand,
                                   initialized=bool(initialized),
                                   ready=ready, raw=raw, replies=replies, idle=idle,
                                   wr_ready=self.value('wr_ready'))
            if valid and ready:
                self.pins.accept(op)
        self.previous_ready = bool(self.value('wr_ready'))
        d.clk.value = 1
        await Timer(1, unit='ns')
        await Timer(19, unit='ns')
        d.clk.value = 0
        await Timer(1, unit='ns')
        if not reset:
            assert self.value('dram_cke') and not self.value('dram_cs_n')
            command = self.value('dram_ras_n') * 4 + self.value('dram_cas_n') * 2 + self.value('dram_we_n')
            self.pins.pins(self.cycle, command, self.value('dram_addr'), self.value('dram_bank'),
                           self.value('dram_data'), self.value('dram_dqml'), self.value('dram_dqmh'))
            if due_idle:
                assert not (valid and ready) and command == REFRESH
            if command == REFRESH and self.pins.mode_cycle is not None and self.contract.pending:
                self.loaded_refreshes += 1

    async def until(self, predicate, limit=400):
        deadline = self.cycle + limit
        while not predicate():
            assert self.cycle < deadline, ('bounded wait exhausted', self.cycle)
            await self.step()

    async def drain(self):
        await self.until(lambda: not self.contract.pending and not self.contract.buffer
                         and self.contract.busy is None and self.contract.held is None
                         and self.contract.reply_due is None)
        assert not self.value('writes_pending')


async def stream_until_held(d, fetch_address, fill_address, want=None, limit=1500):
    # Keep the fetch and fill channels loaded so every completion is also a
    # grant (the controller never idles, so no opportunistic refresh): the
    # refresh then becomes mandatory at a capture point and holds the
    # presented request. Returns the held (owner, address) with nothing busy.
    # A steady fetch/fill train can put the same owner at every refresh, so a
    # hold of the other owner lets everything finish, idles a gap one cycle
    # longer each time and restarts the train against a new refresh phase.
    deadline = d.cycle + limit
    gap = 0
    while True:
        held = d.contract.held
        if held is not None and d.contract.busy is None and want in (None, held[0]):
            return held
        assert d.cycle < deadline, ('no refresh-held request', d.cycle)
        if held is not None and d.contract.busy is None:
            await d.until(lambda: d.contract.held is None and d.contract.busy is None
                          and not d.contract.pending)
            gap += 1
            for _ in range(gap):
                await d.step()
            continue
        reads = {}
        if held is None:
            if 'fetch' not in d.contract.pending:
                reads['fetch'] = fetch_address
            if 'fill' not in d.contract.pending:
                reads['fill'] = fill_address
        await d.step(reads)


@cocotb.test(timeout_time=800, timeout_unit='us')
async def canonical_mc_composed(dut):
    assert (int(os.environ['DV_SEED']), int(os.environ['DV_CLOCK_HZ']),
            int(os.environ['DV_MAX_CYCLES'])) == (102, 25_000_000, MAX_CYCLES)
    dut.clk.value = 0
    dut.rst.value = 1
    for name in ('fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid','fill_promote_line',
                 'fetch_req_demand','fetch_promote_valid','fetch_promote_line'):
        getattr(dut,name).value = 0
    d = Driver(dut)
    for _ in range(4):
        await d.step(reset=True)
    dut.rst.value = 0

    # A held full write is older than every pending pre-initialization read.
    # All three reads forward before initialization; the posted write still drains.
    await d.step(post=Operation(0, True, pattern(1)))
    await d.step()
    assert d.contract.held == ('write', 0) and not d.value('initialized')
    await d.step(dict.fromkeys(CHANNELS, 0))
    await d.until(lambda: d.value('initialized'), 5100)
    await d.drain()
    assert [x[1] for x in d.contract.accepts] == ['write']
    assert d.contract.full_forwards == 3
    assert [x[1] for x in d.contract.responses] == ['fill', 'data', 'fetch']
    preinit = list(d.contract.accepts)

    # Establish independent known device contents by real complete writes.
    for i in range(1, 9):
        await d.step(post=Operation(16*i, True, pattern(i+1)))
        await d.drain()

    # After a completed write, rotation serves the three waiting read classes.
    start = len(d.contract.accepts)
    await d.step({'fill': 16, 'data': 32, 'fetch': 48}, Operation(64, True, pattern(20)))
    await d.drain()
    assert [x[1] for x in d.contract.accepts[start:]] == ['fill', 'data', 'fetch', 'write']

    # Two distinct posts queued while an older read owns the physical operation
    # reach the actual urgent threshold2. Younger reads remain pending.
    await d.step({'fetch': 0})
    await d.until(lambda: d.contract.busy == ('fetch', 0))
    await d.step({'fill': 16, 'data': 32}, Operation(80, True, pattern(21)))
    await d.step(post=Operation(96, True, pattern(22)))
    start = len(d.contract.accepts)
    await d.drain()
    assert [x[1] for x in d.contract.accepts[start:]] == ['write', 'write', 'fill', 'data']

    # Demand first: while a write owns the device, a store fill and an I
    # prefetch queue up with a demand auxiliary read and one buffered write;
    # the demand read goes first, then the two background reads (rotating),
    # then the write
    await d.step(post=Operation(192, True, pattern(24)))
    await d.until(lambda: d.contract.busy == ('write', 192))
    start = len(d.contract.accepts)
    await d.step({'fill': 16, 'fetch': 48}, demand={'fill': False, 'fetch': False})
    await d.step({'data': 32}, Operation(144, True, pattern(23)))
    await d.drain()
    assert [x[1] for x in d.contract.accepts[start:]] == ['data', 'fill', 'fetch', 'write'], d.contract.accepts[start:]

    # Buffered updates are younger than the accepted raw read but older than
    # its response. Overlapping byte1 must use the most recent value; bytes
    # outside mask remain the initialized device bytes.
    await d.step({'data': 112})
    await d.until(lambda: d.contract.busy == ('data', 112))
    await d.step(post=Operation(112, True, 0x0000bbaa, 3), word=True)
    await d.step(post=Operation(112, True, 0x00ddcc00, 6), word=True)
    await d.drain()
    assert d.contract.forwarded >= 1 and d.contract.overlaps >= 1
    await d.step({'fill': 112})
    await d.drain()
    assert d.contract.responses[-1][3] == d.contract.responses[-1][4]

    # Observe (do not force) a real refresh stall under continuous load: the
    # request presented at the refused capture point is held, and a younger
    # request of the other class never replaces it across not-ready.
    held = []
    for _ in range(3):
        owner, _address = await stream_until_held(d, 0, 16)
        other = 'fill' if owner == 'fetch' else 'fetch'
        start = len(d.contract.accepts)
        await d.step({} if other in d.contract.pending else {other: {'fetch': 0, 'fill': 16}[other]})
        await d.drain()
        order = [x[1] for x in d.contract.accepts[start:]]
        assert order == [owner, other], order
        held.append(d.contract.accepts[start:])
    # Exact public acceptance edge: replace the popped head with a younger
    # full-line post to that SAME line, then repeat with a distinct line.
    # No private buffer pointer or forced backend ready is used.
    concurrent = []
    for head_address, new_address in ((128, 128), (128, 144)):
        await d.step(post=Operation(head_address, True, pattern(40)))
        await d.until(lambda: d.value('request_valid') and d.value('request_write')
                      and d.value('request_ready'))
        before = d.contract.concurrent
        await d.step(post=Operation(new_address, True, pattern(41)))
        assert d.contract.concurrent == before + 1
        event = d.contract.concurrent_events[-1]
        assert event[1:3] == (head_address, new_address)
        concurrent.append(event)
        await d.drain()
        await d.step({'data': new_address})
        await d.drain()
        assert d.contract.responses[-1][3:] == (pattern(41), pattern(41))
    assert len(concurrent) == 2 and concurrent[0][1] == concurrent[0][2]
    # A read of the line a write is still bursting is granted on the exact
    # edge that write completes (the controller's PRECHARGE capture point,
    # tWR after the last beat) and returns the written bytes from the device
    await d.step(post=Operation(176, True, pattern(60)))
    await d.until(lambda: d.contract.busy == ('write', 176))
    await d.step({'data': 176})
    await d.drain()
    write_cycle = next(c for c, owner, address in reversed(d.contract.accepts) if owner == 'write' and address == 176)
    read_cycle = next(c for c, owner, address in reversed(d.contract.accepts) if owner == 'data' and address == 176)
    assert read_cycle - write_cycle == 12, ('read not granted on the write completion edge', write_cycle, read_cycle)
    assert d.contract.responses[-1][1:] == ('data', 176, pattern(60), pattern(60))
    # Reset only MC ownership while the real SDRAM refresh withholds acceptance.
    # Controller/device keep running; no model restart or RAM retention claim.
    # The MC-only reset must find exactly one waiting read: the held fetch
    for _ in range(8):
        await stream_until_held(d, 144, 16, want='fetch')
        if 'fill' not in d.contract.pending:
            break
        await d.drain()
    assert d.contract.held == ('fetch', 144) and 'fill' not in d.contract.pending
    await d.step(post=Operation(160, True, pattern(50)))
    assert d.contract.held == ('fetch', 144) and d.contract.busy is None
    assert d.value('request_valid') and not d.value('request_ready')
    assert d.value('writes_pending') and len(d.contract.buffer) == 1
    before = len(d.contract.accepts)
    await d.step(mc_reset=True)
    cancellation = d.contract.cancel_held_epoch()
    assert not d.value('request_valid') and not d.value('writes_pending')
    for channel in CHANNELS:
        assert not d.value(channel + '_late')
    await d.step()
    assert len(d.contract.accepts) == before
    # Initialize every byte by a new public write before any new-epoch read.
    await d.step(post=Operation(160, True, pattern(51)))
    await d.drain()
    await d.step({'data': 160})  # different owner, same address, different data
    await d.drain()
    assert d.contract.responses[-1][1:3] == ('data', 160)
    assert d.contract.responses[-1][3:] == (pattern(51), pattern(51))
    assert d.contract.cancelled == {'fetch': 1}
    for _ in range(400):
        await d.step()  # extra/duplicated responses and spurious pin activity still fail
    d.contract.finish()
    d.pins.finish()
    assert d.loaded_refreshes >= 3
    assert d.value('model_unwritten') == 0
    assert d.value('model_reads') == d.pins.accepted_reads
    assert d.value('model_writes') == d.pins.accepted_writes
    Path('mc-g3.json').write_text(json.dumps(dict(cycles=d.cycle, preinit=preinit,
        accepted=d.contract.accepts, responses=d.contract.responses,
        admitted=dict(d.contract.admitted), completed=dict(d.contract.completed),
        forwarded=d.contract.forwarded, full_forwards=d.contract.full_forwards, overlaps=d.contract.overlaps,
        refresh_held=held, loaded_refreshes=d.loaded_refreshes,
        concurrent=concurrent, cancellation=cancellation,
        cancelled=dict(d.contract.cancelled), reallocated=d.contract.responses[-1]), indent=2) + '\n')
    dut._log.info('MC-G3 PASS cycles=%d accepted=%d forwarded=%d loaded_refreshes=%d',
                  d.cycle, d.pins.accepted, d.contract.forwarded, d.loaded_refreshes)
