"""Counter boundaries and overlapping event observations."""
import unittest
from .store_miss_events import EVENTS, observe, delta, validate_counts


class EventTests(unittest.TestCase):
    def test_excludes_start_includes_end_and_preserves_overlap(self):
        counts = dict.fromkeys(EVENTS, 0)
        observe(counts, 0xfff)  # setup edge is outside the measured interval
        start = dict(counts)
        observe(counts, 0b11)   # fetch and data wait overlap on one cycle
        observe(counts, 0)
        observe(counts, 0b1010) # end edge includes data and I-queue wait
        got = delta(start, counts)
        expected = dict.fromkeys(EVENTS, 0)
        expected.update(ifetch_wait=1, data_hold=2, icache_queue_blocked=1)
        self.assertEqual(got, expected)
        validate_counts(got, 3)
        self.assertGreater(sum(got.values()), 3)  # never sum as total stalls
        observe(counts, 0b10)  # a later drain cycle does not change the ROI
        self.assertEqual(got, expected)
        self.assertEqual(delta(start, counts)['data_hold'], 3)

    def test_rejects_unknown_observation_and_impossible_count(self):
        for bits in (-1, 1 << 12):
            with self.subTest(bits=bits), self.assertRaises(AssertionError):
                observe(dict.fromkeys(EVENTS, 0), bits)
        for bad in (-1, 4, 0.5, True):
            counts = dict.fromkeys(EVENTS, 0)
            counts['data_hold'] = bad
            with self.subTest(count=bad), self.assertRaises(AssertionError):
                validate_counts(counts, 3)


if __name__ == '__main__':
    unittest.main()
