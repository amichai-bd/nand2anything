"""Transaction-level MC contract, independent byte memory and owner accounting.

No product helpers, generated internals or device storage. Edge processing uses
old admitted work first, then admits this edge's pulses/posts. Read payloads
reflect bytes posted BEFORE the response edge, not writes admitted on that edge.
"""
from collections import Counter
from .sdram_g3_oracle import Operation

CHANNELS = ('fill', 'data', 'fetch')
KINDS = ('write', 'fill', 'data', 'fetch')
READS = ('fill', 'data', 'fetch')
AGE_LIMIT, URGENT = 64, 2  # MC_AGE_LIMIT, MC_WB_URGENT
BASE = 0x80000000
MAX_WAIT = 6000  # includes one5000-cycle initialization; finite legal traffic only


def merge(old, new, mask):
    a = bytearray(old.to_bytes(16, 'little'))
    b = new.to_bytes(16, 'little')
    for i in range(16):
        if mask >> i & 1:
            a[i] = b[i]
    return int.from_bytes(a, 'little')


class Contract:
    def __init__(self):
        self.pending = {}
        self.buffer = []
        self.memory = {}
        self.busy = None
        self.held = None
        self.admitted = Counter()
        self.completed = Counter()
        self.cancelled = Counter()
        self.accepts = []
        self.responses = []
        self.reply_due = None
        self.forwarded = 0
        self.overlaps = 0
        self.concurrent = 0
        self.concurrent_events = []
        self.full_forwards = 0
        # Demand-first selection (platform MAS "Writeback forwarding and
        # bounded arbitration"): per-class head ages, the write drain flag,
        # demand and background rotation cursors over the read kinds
        self.demand = {}
        self.age = dict.fromkeys(KINDS, 0)
        self.drain = False
        self.demand_cursor = self.background_cursor = 'fill'

    def candidate(self, kind):
        if kind == 'write':
            return bool(self.buffer)
        return kind in self.pending and not (self.busy is not None and self.busy[0] == kind)

    def is_demand(self, kind):
        return kind == 'data' or self.demand.get(kind, True)

    @staticmethod
    def rotated(cursor):
        i = READS.index(cursor)
        return READS[i:] + READS[:i]

    def read_choice(self):
        # Aged reads (fixed order), demand reads, then background reads
        for kind in READS:
            if self.candidate(kind) and self.age[kind] >= AGE_LIMIT:
                return kind
        for kind in self.rotated(self.demand_cursor):
            if self.candidate(kind) and self.is_demand(kind):
                return kind
        for kind in self.rotated(self.background_cursor):
            if self.candidate(kind) and not self.is_demand(kind):
                return kind
        return None

    def grant_kind(self):
        aged = any(self.candidate(k) and self.age[k] >= AGE_LIMIT for k in KINDS)
        if aged:
            return 'write' if self.candidate('write') and self.age['write'] >= AGE_LIMIT else self.read_choice()
        if self.drain and self.buffer:
            return 'write'
        read = self.read_choice()
        if read is not None:
            return read
        return 'write' if self.buffer else None

    def choice_at(self, raw=None, idle=False, ready=False):
        # The choice of an edge that may complete the operation in flight:
        # the controller's capture point frees it for this edge's grant
        if self.busy is not None and (raw is not None or (self.busy[0] == 'write' and (idle or ready))):
            busy, self.busy = self.busy, None
            # A read completing on this edge is no longer a candidate
            done = self.pending.pop(busy[0]) if raw is not None else None
            try:
                return self.choice()
            finally:
                self.busy = busy
                if done is not None:
                    self.pending[busy[0]] = done
        return self.choice()

    def choice(self):
        if self.busy is not None:
            return None
        if self.held is not None:
            return self.held
        kind = self.grant_kind()
        if kind is None:
            return None
        return (kind, self.buffer[0].address) if kind == 'write' else (kind, self.pending[kind][0])

    def full_forward(self, was_busy):
        # A forward needs no operation in flight at the start of the cycle,
        # even one completing in it (one completion per cycle)
        if was_busy or self.busy is not None or (self.held and self.held[0] != 'write'):
            return None
        # Only the selected read class may bypass the device.
        channel = self.read_choice()
        if channel is None:
            return None
        address = self.pending[channel][0]
        for entry in self.buffer:
            if entry.address == address and entry.mask == 0xffff:
                return channel, address, entry.data
        return None

    def service(self, owner):
        self.served = owner
        if owner != 'write':
            following = READS[(READS.index(owner) + 1) % len(READS)]
            if self.is_demand(owner):
                self.demand_cursor = following
            else:
                self.background_cursor = following

    def tick(self, candidates, count, initialized=True):
        # Registered at the edge from pre-edge state: drain hysteresis from
        # MC_WB_URGENT down to empty, and head ages reset on service
        self.drain = True if count >= URGENT else (self.drain if count else False)
        for kind in KINDS:
            if not candidates[kind] or self.served == kind:
                self.age[kind] = 0
            elif initialized:
                self.age[kind] = min(self.age[kind] + 1, 255)

    def edge(self, cycle, *, reads=None, post=None, op=None, ready=False,
             raw=None, replies=None, idle=False, wr_ready=True, demand=None, initialized=True):
        # demand: per admitted read channel, its demand class (default demand)
        reads, replies = reads or {}, replies or {}
        candidates = {kind: self.candidate(kind) for kind in KINDS}
        count = len(self.buffer)
        self.served = None
        assert set(reads) <= set(CHANNELS) and set(replies) <= set(CHANNELS)
        assert not (set(reads) & set(self.pending)), ('channel still occupied at admission edge', cycle)
        assert bool(wr_ready) == (len(self.buffer) <= 2), ('ready headroom', cycle)
        # The cache response is registered one edge after the SDRAM response.
        if self.reply_due is None:
            assert not replies, ('spurious response', cycle, replies)
        else:
            owner, address, prior_raw, expected = self.reply_due
            assert replies == {owner: expected}, ('owner/forwarded bytes', cycle, replies, owner, expected)
            self.completed[owner] += 1
            self.responses.append((cycle, owner, address, prior_raw, expected))
            self.reply_due = None
        if raw is not None:
            assert self.busy is not None and self.busy[0] != 'write', ('unowned raw', cycle)
            owner, address = self.busy
            expected = int.from_bytes(bytes(self.memory[address+i] for i in range(16)), 'little')
            if raw != expected:
                self.forwarded += 1
            self.reply_due = (owner, address, raw, expected)
            del self.pending[owner]
        # The controller's capture points: a read completes in its response
        # cycle, a write once the controller is ready again (or idle), and
        # the next grant may be presented in that same cycle
        was_busy = self.busy is not None
        if raw is not None or (was_busy and self.busy[0] == 'write' and (idle or ready)):
            self.busy = None
        choice = self.choice()
        forward = self.full_forward(was_busy)
        if forward and choice[0] != 'write':
            choice = None
        assert (op is not None) == (choice is not None), ('request presence', cycle, choice, op)
        accepted_write = False
        if op is not None:
            owner, address = choice
            assert (op.write, op.address) == (owner == 'write', address), ('priority/held owner', cycle, choice, op)
            if owner == 'write':
                wanted = self.buffer[0]
                assert op.mask == wanted.mask and merge(0, op.data, op.mask) == merge(0, wanted.data, wanted.mask), ('posted payload', cycle)
            if ready:
                self.service(owner)
                self.accepts.append((cycle, owner, address))
                self.busy = choice
                self.held = None
                if owner == 'write':
                    self.buffer.pop(0)
                    accepted_write = True
            else:
                self.held = choice
        if forward and not accepted_write:
            owner, address, data = forward
            assert raw is None
            self.service(owner)
            self.reply_due = (owner, address, None, data)
            del self.pending[owner]
            self.full_forwards += 1
        self.tick(candidates, count, initialized)
        for owner, address in reads.items():
            assert owner not in self.pending, ('duplicate admitted channel', cycle, owner)
            Operation(address)
            self.pending[owner] = address, cycle
            self.demand[owner] = True if demand is None else demand.get(owner, True)
            self.admitted[owner] += 1
        if post is not None:
            assert post.write and wr_ready, ('illegal posted admission', cycle)
            if accepted_write:
                self.concurrent += 1
                self.concurrent_events.append((cycle, address, post.address, post.data, post.mask))
            for i, prior in enumerate(self.buffer):
                if prior.address == post.address:
                    if prior.mask & post.mask:
                        self.overlaps += 1
                    self.buffer[i] = Operation(post.address, True, merge(prior.data, post.data, post.mask), prior.mask | post.mask)
                    break
            else:
                self.buffer.append(post)
            for i in range(16):
                if post.mask >> i & 1:
                    self.memory[post.address+i] = post.data >> (8*i) & 255
        assert len(self.buffer) <= 4
        for owner, (_, start) in self.pending.items():
            assert cycle - start <= MAX_WAIT, ('dropped/starved request', owner, start, cycle)

    def cancel_held_epoch(self):
        # Only the explicitly witnessed MC-only reset case: no accepted device
        # operation may be discarded by this scoreboard transition.
        assert self.busy is None and self.held is not None and self.reply_due is None
        assert self.held[0] in self.pending and self.buffer
        witness = dict(held=self.held, pending=dict(self.pending),
                       buffered=[(p.address, p.data, p.mask) for p in self.buffer])
        self.cancelled.update(self.pending.keys())
        self.pending.clear(); self.buffer.clear(); self.held = None
        self.age = dict.fromkeys(KINDS, 0)
        self.drain = False
        self.demand_cursor = self.background_cursor = 'fill'
        self.memory.clear()  # No post-reset memory preservation assumption.
        return witness

    def finish(self):
        assert not self.pending and not self.buffer and self.busy is None and self.held is None and self.reply_due is None
        assert self.admitted == self.completed + self.cancelled and all(self.completed[c] for c in CHANNELS)
