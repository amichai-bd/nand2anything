"""Adversarial controls for the halt placement witness classifier (no simulator)."""
import unittest

from src.nand2linux.dv.platform.halt_placement import PlacementSpec, classify, line_offset

DATA = line_offset(0x80000230)          # a dedicated data line: 0x230
MISS = PlacementSpec(pending_read_lines=(DATA,))
DRAIN = PlacementSpec(fill_read_lines=(0x3400,), victim_write_lines=(0x2000, 0x2400, 0x2800, 0x2c00))


def ev(index, cycle, write, offset):
    return (index, cycle, write, offset)


class HaltPlacementTests(unittest.TestCase):
    # request applied in cycle 100 with count0 = 5, acknowledged at 130, released at 140
    W = dict(count0=5, requested_at=100, acknowledged_at=130, released_at=140)

    def test_line_offset(self):
        self.assertEqual(line_offset(0x80002000), 0x2000)
        self.assertEqual(line_offset(0x8000341c), 0x3410)
        with self.assertRaises(ValueError):
            line_offset(0x84000000)

    def test_exact_data_read_in_pending_window_satisfies(self):
        s = classify([ev(6, 112, False, DATA)], spec=MISS, **self.W)
        self.assertTrue(s.satisfied, s.reason)
        self.assertEqual(s.matched_pending_read, (6, 112, False, DATA))

    def test_read_of_another_line_is_rejected(self):
        s = classify([ev(6, 112, False, 0x0)], spec=MISS, **self.W)     # an instruction refill of the code line
        self.assertFalse(s.satisfied)
        self.assertIn('labelled data line', s.reason)

    def test_write_to_the_data_line_is_not_a_read(self):
        s = classify([ev(6, 112, True, DATA)], spec=MISS, **self.W)
        self.assertFalse(s.satisfied)

    def test_read_after_acknowledgement_is_outside_pending(self):
        s = classify([ev(6, 130, False, DATA)], spec=MISS, **self.W)
        self.assertFalse(s.satisfied)
        self.assertEqual(len(s.held), 1)

    def test_command_sampled_in_the_request_cycle_is_before_the_window(self):
        s = classify([ev(5, 100, False, DATA)], spec=MISS, **self.W)
        self.assertFalse(s.satisfied)
        self.assertEqual(len(s.outside), 1)

    def test_command_before_request_is_outside(self):
        s = classify([ev(4, 90, False, DATA), ev(5, 95, False, DATA)], spec=MISS, **self.W)
        self.assertFalse(s.satisfied)
        self.assertEqual(len(s.outside), 2)

    def test_missed_sample_is_an_error(self):
        with self.assertRaises(ValueError):
            classify([ev(6, 112, False, DATA), ev(8, 113, False, DATA)], spec=MISS, **self.W)

    def test_drain_needs_fill_read_and_victim_write_in_disjoint_windows_once(self):
        events = [ev(6, 120, False, 0x3400), ev(7, 135, True, 0x2400)]
        s = classify(events, spec=DRAIN, **self.W)
        self.assertTrue(s.satisfied, s.reason)
        self.assertEqual(len(s.pending), 1)
        self.assertEqual(len(s.held), 1)
        self.assertEqual(len(s.pending) + len(s.held) + len(s.outside), len(events))  # no double counting

    def test_drain_rejects_write_of_a_non_candidate_line(self):
        s = classify([ev(6, 120, False, 0x3400), ev(7, 135, True, 0x3000)], spec=DRAIN, **self.W)
        self.assertFalse(s.satisfied)
        self.assertIn('dirty-victim', s.reason)

    def test_drain_rejects_an_earlier_posted_store_write(self):
        s = classify([ev(5, 99, True, 0x2000), ev(6, 120, False, 0x3400)], spec=DRAIN, **self.W)
        self.assertFalse(s.satisfied)

    def test_drain_rejects_write_after_release(self):
        s = classify([ev(6, 120, False, 0x3400), ev(7, 141, True, 0x2400)], spec=DRAIN, **self.W)
        self.assertFalse(s.satisfied)

    def test_drain_rejects_missing_fill_read(self):
        s = classify([ev(6, 135, True, 0x2400)], spec=DRAIN, **self.W)
        self.assertFalse(s.satisfied)
        self.assertIn('fill read', s.reason)

    def test_still_held_reports_progress(self):
        w = dict(self.W, released_at=None)
        s = classify([ev(6, 120, False, 0x3400)], spec=DRAIN, **w)
        self.assertFalse(s.satisfied)
        s = classify([ev(6, 120, False, 0x3400), ev(7, 150, True, 0x2c00)], spec=DRAIN, **w)
        self.assertTrue(s.satisfied)

    def test_not_acknowledged_is_unsatisfied(self):
        s = classify([ev(6, 112, False, DATA)], count0=5, requested_at=100, acknowledged_at=None, released_at=None, spec=MISS)
        self.assertFalse(s.satisfied)
        self.assertIn('not acknowledged', s.reason)


if __name__ == '__main__':
    unittest.main()
