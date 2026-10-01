"""Adverse event schedules for the actual passive drain checker; no HDL."""
import unittest

from src.nand2linux.dv.reset.drain_observation import DrainObserver, FIELDS, MASK32


def sample(**bits):
    assert set(bits) <= set(FIELDS)
    return sum(int(bits.get(name, 0)) << bit for bit, name in enumerate(FIELDS))


class DrainObservationTests(unittest.TestCase):
    def test_dirty_q3_final_mc_handoff_exactly_once(self):
        observer = DrainObserver()
        observer.step(sample(busy=1, issue_q2=1, mc_drained=1), 4, 4)
        # MC has not captured this edge yet: its registered-empty is legal,
        # but producer drained/stopped must remain false until capture.
        observer.step(sample(busy=1, fill_q3=1, evict=1, post=1, write_q3=1, mc_drained=1), 4, 4)
        observer.step(sample(busy=1, dcache_drained=1), 5, 5)
        observer.step(sample(busy=1, dcache_drained=1, mc_drained=1, stopped=1), 5, 5)
        observer.require_dirty_handoff()
        self.assertEqual((observer.dirty_handoffs, observer.late_handoffs), (1, 1))

    def test_adjacent_unrelated_fill_cannot_credit_dirty_handoff(self):
        observer = DrainObserver()
        observer.step(sample(busy=1, fill_q3=1), 0, 0)
        observer.step(sample(busy=1, evict=1, post=1), 0, 0)
        observer.step(sample(), 1, 1)
        self.assertEqual(observer.dirty_handoffs, 1)
        self.assertEqual(observer.late_handoffs, 0)
        with self.assertRaisesRegex(AssertionError, 'same-edge'):
            observer.require_dirty_handoff()

    def test_clean_fill_read_write_hit_and_no_work(self):
        for first, last in (({'fill_q3': 1}, {'response_q3': 1}),
                            ({'fill_q3': 1}, {'write_q3': 1}),
                            ({'issue_q2': 1}, {'response_q3': 1}),
                            ({'issue_q2': 1}, {'write_q3': 1}), ({}, {})):
            with self.subTest(first=first, last=last):
                observer = DrainObserver()
                observer.step(sample(busy=1, **first), 0, 0)
                observer.step(sample(busy=1, **last), 0, 0)
                observer.step(sample(stopped=1, dcache_drained=1, mc_drained=1), 0, 0)
                self.assertEqual(observer.dirty_handoffs, 0)

    def test_reject_each_residue_when_cache_claims_drained(self):
        for field in ('fill_q3', 'issue_q2', 'issue_q3', 'response_q3', 'write_q3', 'evict'):
            with self.subTest(field=field), self.assertRaisesRegex(AssertionError, 'residue'):
                DrainObserver().step(sample(dcache_drained=1, **{field: 1},
                                            **({'post': 1} if field == 'evict' else {})), 0, 0)

    def test_reject_stopped_same_edge_admission(self):
        for field in ('post', 'fetch', 'data', 'fill', 'word_write'):
            with self.subTest(field=field), self.assertRaisesRegex(AssertionError, 'stopped'):
                DrainObserver().step(sample(stopped=1, **{field: 1},
                                            **({'evict': 1} if field == 'post' else {})), 0, 0)

    def test_reject_dropped_or_extra_post(self):
        for fields in ({'evict': 1}, {'post': 1}):
            with self.subTest(fields=fields), self.assertRaisesRegex(AssertionError, 'dropped/extra'):
                DrainObserver().step(sample(**fields), 0, 0)

    def test_reject_dropped_duplicated_or_early_counter_updates(self):
        for evictions, posts in ((0, 1), (1, 0), (2, 1), (1, 2), (0, 0), (2, 2)):
            observer = DrainObserver()
            observer.step(sample(evict=1, post=1), 0, 0)
            with self.subTest(evictions=evictions, posts=posts), self.assertRaises(AssertionError):
                observer.step(sample(), evictions, posts)
        observer = DrainObserver()
        observer.step(sample(), 0, 0)
        with self.assertRaises(AssertionError):
            observer.step(sample(evict=1, post=1), 1, 1)

    def test_reset_priority_and_counter_wrap(self):
        observer = DrainObserver()
        observer.step(sample(evict=1, post=1), MASK32, MASK32)
        observer.step(sample(reset=1, evict=1, post=1), 0, 0)
        observer.step(sample(reset=1), 0, 0)  # reset beats the previous valids
        observer.step(sample(), 0, 0)
        observer.step(sample(cold_reset=1, reset=1), 0, 0)
        self.assertEqual(observer.dirty_handoffs, 0)

    def test_phase_witness_miss_is_failure_not_coverage(self):
        observer = DrainObserver()
        with self.assertRaisesRegex(AssertionError, 'no dirty'):
            observer.require_dirty_handoff()
        observer.step(sample(busy=1, evict=1, post=1), 0, 0)
        with self.assertRaisesRegex(AssertionError, 'no Q3'):
            observer.require_dirty_handoff()


if __name__ == '__main__':
    unittest.main()
