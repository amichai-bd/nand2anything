"""Independent fixed-eight list oracle negatives and collision expectations."""
import unittest

from .pipeline_fetch_retention import BufferModel


def row(**values):
    r = dict(fetch_address=0, fetch_lookup=0, fetch_enable=0,
             fetch_ready=0, invalidate=0, buffer_write=0, buffer_line=0,
             buffer_slot=0, normal_response=False)
    r.update(values)
    return r


def full():
    model = BufferModel()
    for line in range(8):
        model.edge(row(buffer_write=1, buffer_line=line, buffer_slot=line,
                       normal_response=True))
    return model


class RetainedOracle(unittest.TestCase):
    def test_cold_refresh_and_first_invalid_ties(self):
        m = full()
        self.assertEqual(m.slots, list(range(8)))
        self.assertEqual(m.recency, list(range(8)))
        m.edge(row(buffer_write=1, buffer_line=3, buffer_slot=3,
                   normal_response=True))
        self.assertEqual(m.recency, list(range(8)))
        m.edge(row(buffer_write=1, buffer_line=8, buffer_slot=7,
                   normal_response=True))
        self.assertEqual(m.recency, [0, 1, 2, 3, 4, 5, 6, 8])
        with self.assertRaisesRegex(AssertionError, 'LRU victim'):
            BufferModel().edge(row(buffer_write=1, buffer_line=9, buffer_slot=1))

    def test_full_victim_guard_and_held_pc_is_not_touch(self):
        m = full()
        m.edge(row(fetch_lookup=1, fetch_address=7*16, fetch_ready=1))
        m.edge(row(fetch_lookup=1, fetch_address=7*16, fetch_ready=1,
                   buffer_write=1, buffer_line=8, buffer_slot=6,
                   normal_response=True))
        self.assertEqual(m.recency, [0, 1, 2, 3, 4, 5, 7, 8])
        self.assertEqual(m.slots[7], 7)
        with self.assertRaisesRegex(AssertionError, 'LRU victim'):
            full().edge(row(buffer_write=1, buffer_line=8, buffer_slot=0))

    def test_cold_insert_then_previous_consumption_wins(self):
        m = full()
        m.edge(row(fetch_lookup=1, fetch_address=3*16, fetch_ready=1, fetch_enable=1))
        m.edge(row(buffer_write=1, buffer_line=8, buffer_slot=7,
                   normal_response=True))
        self.assertEqual(m.recency, [3, 0, 1, 2, 4, 5, 6, 8])

    def test_two_consumption_orders_fill_and_newer_retained_touch(self):
        for first, second in ((100, 101), (101, 100)):
            with self.subTest(first=first):
                m = full()
                m.edge(row(fetch_lookup=1, fetch_address=first*16,
                           fetch_ready=1, fetch_enable=1))
                m.edge(row(fetch_lookup=1, fetch_address=second*16,
                           fetch_ready=1, fetch_enable=1, buffer_write=1,
                           buffer_line=200, buffer_slot=7, normal_response=True))
                self.assertEqual(m.pending_consumed, [first, second])
                m.edge(row(buffer_write=1, buffer_line=first, buffer_slot=7,
                           fetch_lookup=1, fetch_address=3*16, fetch_ready=1,
                           fetch_enable=1))
                self.assertEqual(m.pending_consumed, [second])
                m.edge(row(buffer_write=1, buffer_line=second, buffer_slot=6))
                self.assertEqual(m.recency, [3, second, first, 0, 1, 2, 4, 5])
                self.assertEqual(m.pending_consumed, [])

    def test_reordered_owed_transfer_is_rejected(self):
        m = full()
        for line in (100, 101):
            m.edge(row(fetch_lookup=1, fetch_address=line*16,
                       fetch_ready=1, fetch_enable=1))
        with self.assertRaisesRegex(AssertionError, 'owed consumption order'):
            m.edge(row(buffer_write=1, buffer_line=101, buffer_slot=7))

    def test_normal_answer_does_not_pay_owed_touch_and_fence_cancels(self):
        m = full()
        m.edge(row(fetch_lookup=1, fetch_address=100*16, fetch_ready=1, fetch_enable=1))
        m.edge(row(buffer_write=1, buffer_line=200, buffer_slot=7, normal_response=True))
        self.assertEqual(m.pending_consumed, [100])
        self.assertEqual(m.recency[-1], 200)
        m.edge(row(invalidate=1, buffer_write=1, buffer_line=100, buffer_slot=7))
        self.assertEqual(m.slots, [None]*8)
        self.assertEqual(m.pending_consumed, [])
        self.assertIsNone(m.last)

    def test_rank_probe_rejects_cold_as_mru_and_lost_entry(self):
        m = full()
        # Full validity, every packed rank zero: independent list order must
        # reject this even though all public data could still be correct.
        with self.assertRaisesRegex(AssertionError, 'retained LRU rank'):
            m.edge(row(rank_cone=255 << 106))
        with self.assertRaisesRegex(AssertionError, 'retained validity'):
            full().edge(row(rank_cone=0))


if __name__ == '__main__':
    unittest.main()
