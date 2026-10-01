"""Readable duration presentation never changes measured numeric evidence."""
import unittest
from durations import duration, duration_detail


class Durations(unittest.TestCase):
    def test_boundaries(self):
        for value, expected in [(None, 'N/A'), (0, '00:00:00'), (.1, '00:00:00'),
                                (.5, '00:00:01'), (59, '00:00:59'), (59.5, '00:01:00'),
                                (60, '00:01:00'), (3600, '01:00:00'),
                                (90061, '25:01:01'), (360000, '100:00:00')]:
            self.assertEqual(duration(value), expected)

    def test_exact_seconds_and_unknown(self):
        self.assertEqual(duration_detail(4.181), '00:00:04 (4.181 s exact)')
        self.assertEqual(duration_detail(None), 'N/A')
        self.assertTrue(duration(1e100).endswith(':46:40'))
