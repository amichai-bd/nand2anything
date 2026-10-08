"""Independent line-identity recency oracle for the fixed eight retained slots.

Insertion is cold; accepted consumption alone moves a line to the front.
Deferred consumed-ahead lines keep ordered obligations through other fills.
"""

class BufferModel:
    """Specified eight-line fetch buffer: exact LRU, cold insertion, a deferred
    consumption touch and a victim guard for last edge's qualified fetch line."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.slots = [None]*8
        self.recency = []  # most recent first
        self.pending_consumed = []
        self.last = None   # (line, consumed) of last edge's qualified lookup

    def edge(self, r):
        line = r['fetch_address'] >> 4
        if r['invalidate']:
            self.reset()
            return
        had_retained = line in self.slots
        lookup = bool(r['fetch_lookup'] and r.get('cache_enabled', True))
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
            if new in self.pending_consumed and not r.get('normal_response', False):
                assert self.pending_consumed[0] == new, ('owed consumption order', r, self.pending_consumed)
                self.recency.remove(new)
                self.recency.insert(0,new)
                self.pending_consumed.remove(new)
        if self.last and self.last[1] and self.last[0] in self.slots:
            self.recency.remove(self.last[0])
            self.recency.insert(0, self.last[0])
        consumed = bool(r['fetch_enable'] and r['fetch_ready'] and r.get('cache_enabled', True))
        if consumed and not had_retained and line not in self.slots:
            if line not in self.pending_consumed:
                self.pending_consumed.append(line)
        self.last = (line, consumed) if lookup else None

        if 'rank_cone' in r:
            # The existing read-only redirect probe exposes next-state ranks.
            # Expected values come from a list of consumed line identities,
            # never from RTL ranks, selected-index arithmetic or touch controls.
            cone = r['rank_cone']
            valid = (cone >> 106) & 255
            assert valid == sum(1 << i for i, held in enumerate(self.slots) if held is not None), ('retained validity', r, self.slots)
            ranks = (cone >> 114) & ((1 << 24)-1)
            for i, held in enumerate(self.slots):
                if held is not None:
                    actual = (ranks >> (3*(7-i))) & 7
                    assert actual == self.recency.index(held), ('retained LRU rank', i, held, actual, self.recency, r)

