"""Finite-window fetch accounting; observed overlap is not causal stall cost."""

from collections import Counter


class FetchMetrics:
    def __init__(self):
        self.counts = Counter()
        self.slots = {}
        self.pending = {}
        self.requests = []
        self.current = None

    def reset_epoch(self):
        self.slots.clear()
        self.pending.clear()
        self.current = None

    def begin(self, cycle, address):
        line = address >> 4
        self.current = dict(cycle=cycle, address=address,
                            buffer_miss=not any(s['line'] == line for s in self.slots.values()))
        self.requests.append(self.current)
        self.counts['fetch_requests'] += 1
        self.counts['buffer_miss_requests'] += self.current['buffer_miss']

    def edge(self, row):
        cycle = row['cycle']
        line = row['fetch_address'] >> 4
        if row['invalidate']:
            self.counts['unused_prefetch_invalidations'] += sum(s['prefetch'] and not s['used'] for s in self.slots.values())
            self.reset_epoch()
            return
        waiting = row['fetch_enable'] and not row['fetch_ready']
        self.counts['fetch_wait_cycles'] += waiting
        if waiting and self.current and any(start < self.current['cycle'] for start in self.pending.values()):
            self.counts['wait_cycles_with_previously_admitted_prefetch'] += 1
        if row['fetch_enable'] and row['fetch_ready']:
            for slot in self.slots.values():
                if slot['line'] == line and slot['prefetch'] and not slot['used']:
                    slot['used'] = True
                    self.counts['used_prefetch_residencies'] += 1
        if row['accept_valid'] and row['accept_tag'] == 6:
            self.pending[row['accept_address'] >> 4] = cycle
            self.counts['accepted_prefetches'] += 1
            self.counts['prefetch_admissions_while_fetch_waits'] += waiting
        if row['buffer_write']:
            index, line = row['buffer_slot'], row['buffer_line']
            old = self.slots.get(index)
            if old and old['line'] == line:
                # A fill response may refresh the same line after its landing.
                # It is one residency, and must not reset its use history.
                pass
            else:
                if old and old['prefetch'] and not old['used']:
                    self.counts['unused_prefetch_evictions'] += 1
                self.slots[index] = dict(line=line, prefetch=bool(row['buffer_prefetched']), used=False)
                self.counts['prefetch_residencies'] += bool(row['buffer_prefetched'])
            if row['fetch_enable'] and row['fetch_ready'] and (row['fetch_address'] >> 4) == line:
                slot = self.slots[index]
                if slot['prefetch'] and not slot['used']:
                    slot['used'] = True
                    self.counts['used_prefetch_residencies'] += 1
        if row.get('ahead_cancel'):
            self.pending.pop(row['lookup_response_line'], None)
        # Public hit/fill completion terminates the transaction even if its
        # buffer insertion loses arbitration. A residency is a separate life.
        for kind in ('hit', 'fill'):
            if row['prefetch_'+kind+'_done']:
                self.pending.pop(row['prefetch_'+kind+'_line'], None)

    def result(self):
        counts = dict(self.counts)
        counts['unused_prefetch_resident_at_end'] = sum(s['prefetch'] and not s['used'] for s in self.slots.values())
        counts['prefetch_inflight_at_end'] = len(self.pending)
        return dict(counts=counts, requests=self.requests,
                    limitation='Wait overlap with older speculation is measured, not attributed causally. Resident-at-end lines are not proven useless.')
