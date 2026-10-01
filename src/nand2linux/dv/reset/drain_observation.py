"""Passive pre-edge posted-write conservation checks (reset MAS/DV).

The fixture samples actual producer/consumer ports and independently owned
counters before their common rising-edge consumption. No reconstructed cache
state, write suppression, or generated simulator internals are used.
"""

FIELDS = ('busy', 'stopped', 'dcache_drained', 'mc_drained', 'fill_q3',
          'issue_q2', 'issue_q3', 'response_q3', 'write_q3', 'evict', 'post',
          'fetch', 'data', 'fill', 'word_write', 'reset', 'cold_reset')
MASK32 = (1 << 32) - 1


class DrainObserver:
    def __init__(self):
        self.previous = None
        self.dirty_handoffs = 0
        self.late_handoffs = 0

    def step(self, packed, evictions, posts):
        assert 0 <= packed < 1 << len(FIELDS), 'invalid drain sample'
        assert 0 <= evictions <= MASK32 and 0 <= posts <= MASK32
        event = {name: (packed >> bit) & 1 for bit, name in enumerate(FIELDS)}
        if self.previous is not None:
            old, old_evictions, old_posts = self.previous
            expected_evictions = 0 if old['reset'] else (old_evictions + old['evict']) & MASK32
            expected_posts = 0 if old['reset'] else (old_posts + old['post']) & MASK32
            assert evictions == expected_evictions, ('eviction count', old, evictions, expected_evictions)
            assert posts == expected_posts, ('posted count', old, posts, expected_posts)
        if event['cold_reset']:
            self.dirty_handoffs = self.late_handoffs = 0
        if not event['reset']:
            assert event['evict'] == event['post'], ('dropped/extra dirty post', event)
            residue = any(event[k] for k in ('fill_q3', 'issue_q2', 'issue_q3', 'response_q3', 'write_q3', 'evict'))
            assert not (event['dcache_drained'] and residue), ('cache drained with residue', event)
            outgoing = any(event[k] for k in ('post', 'fetch', 'data', 'fill', 'word_write'))
            assert not (event['stopped'] and outgoing), ('stopped with admission', event)
            if event['busy'] and event['evict']:
                assert not event['stopped'] and not event['dcache_drained']
                self.dirty_handoffs += 1
                if event['fill_q3']:
                    self.late_handoffs += 1
        self.previous = event, evictions, posts

    def require_dirty_handoff(self):
        assert self.dirty_handoffs > 0, 'no dirty producer-to-MC handoff during warm drain'
        assert self.late_handoffs > 0, 'no Q3 fill with same-edge dirty handoff observed during warm drain'
