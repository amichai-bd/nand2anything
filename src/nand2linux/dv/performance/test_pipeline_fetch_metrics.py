"""Adversaries for duplicate fill refresh and finite-window prefetch accounting."""

import unittest
from .pipeline_fetch_metrics import FetchMetrics


def edge(cycle, **kw):
    return dict(cycle=cycle, **(dict(fetch_address=0, fetch_enable=0, fetch_ready=0,
        accept_valid=0, accept_tag=0, accept_address=0, buffer_write=0,
        buffer_slot=0, buffer_line=0, buffer_prefetched=0, invalidate=0,
        prefetch_hit_done=0, prefetch_hit_line=0, prefetch_fill_done=0, prefetch_fill_line=0) | kw))


class FetchMetricsTest(unittest.TestCase):
    def test_refresh_cannot_double_count_or_erase_use(self):
        m = FetchMetrics()
        m.edge(edge(1, buffer_write=1, buffer_line=4, buffer_prefetched=1))
        m.begin(2, 64)
        m.edge(edge(2, fetch_enable=1, fetch_ready=1, fetch_address=64))
        m.edge(edge(3, buffer_write=1, buffer_line=4, buffer_prefetched=1))
        m.edge(edge(4, buffer_write=1, buffer_line=5))
        self.assertEqual(m.counts['prefetch_residencies'], 1)
        self.assertEqual(m.counts['used_prefetch_residencies'], 1)
        self.assertEqual(m.counts['unused_prefetch_evictions'], 0)
        self.assertFalse(m.requests[0]['buffer_miss'])

    def test_only_older_admission_counts_as_existing_overlap(self):
        m = FetchMetrics()
        m.edge(edge(1, accept_valid=1, accept_tag=6, accept_address=64))
        m.begin(2, 128)
        m.edge(edge(2, fetch_enable=1, fetch_address=128))
        m.edge(edge(3, buffer_write=1, buffer_line=4, buffer_prefetched=1, prefetch_fill_done=1, prefetch_fill_line=4))
        m.edge(edge(4, fetch_enable=1, fetch_address=128))
        self.assertEqual(m.counts['wait_cycles_with_previously_admitted_prefetch'], 1)
        self.assertEqual(m.result()['counts']['unused_prefetch_resident_at_end'], 1)
        m.edge(edge(5, buffer_write=1, buffer_line=8))
        self.assertEqual(m.counts['unused_prefetch_evictions'], 1)
        self.assertEqual(m.result()['counts']['unused_prefetch_resident_at_end'], 0)

    def test_arrival_consumption_same_edge_is_used(self):
        m = FetchMetrics()
        m.edge(edge(1, buffer_write=1, buffer_line=4, buffer_prefetched=1,
                    fetch_enable=1, fetch_ready=1, fetch_address=64))
        m.edge(edge(2, buffer_write=1, buffer_line=5))
        self.assertEqual(m.counts['used_prefetch_residencies'], 1)
        self.assertEqual(m.counts['unused_prefetch_evictions'], 0)

    def test_terminal_completion_without_insertion(self):
        m = FetchMetrics()
        m.edge(edge(1, accept_valid=1, accept_tag=6, accept_address=64))
        m.edge(edge(2, prefetch_fill_done=1, prefetch_fill_line=4))
        m.begin(3, 128)
        m.edge(edge(3, fetch_enable=1, fetch_address=128))
        self.assertEqual(m.result()['counts']['prefetch_inflight_at_end'], 0)
        self.assertEqual(m.counts['wait_cycles_with_previously_admitted_prefetch'], 0)

    def test_invalidate_and_reset_end_epochs(self):
        m = FetchMetrics()
        m.edge(edge(1, buffer_write=1, buffer_line=4, buffer_prefetched=1,
                    accept_valid=1, accept_tag=6, accept_address=128))
        m.edge(edge(2, invalidate=1))
        m.begin(3, 64)
        self.assertTrue(m.requests[-1]['buffer_miss'])
        self.assertEqual(m.counts['unused_prefetch_invalidations'], 1)
        self.assertFalse(m.pending)
        m.edge(edge(4, buffer_write=1, buffer_line=4))
        m.reset_epoch()
        self.assertFalse(m.slots)


if __name__ == '__main__':
    unittest.main()
