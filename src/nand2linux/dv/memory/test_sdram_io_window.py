import unittest
from src.nand2linux.dv.memory.sdram_io_window import window


class CaptureBudget(unittest.TestCase):
    def test_nominal_setup_and_true_next_beat_hold(self):
        for beat in range(4):
            w = window(beat=beat, internal_min_ps=2000, internal_max_ps=5000)
            self.assertEqual(w.accepted,7000)
            self.assertEqual(w.launched,17000+beat*10000)
            self.assertTrue(w.contains(30000+beat*10000,setup_ps=100,hold_ps=100))
            self.assertEqual((30000+beat*10000-w.latest_valid,
                              w.earliest_next-(30000+beat*10000)),(1000,700))

    def test_early_late_wrong_beat_and_insufficient_internal_hold_rejected(self):
        w=window(internal_min_ps=2000,internal_max_ps=5000)
        for capture in (20000,40000):
            self.assertFalse(w.contains(capture,setup_ps=100,hold_ps=100))
        w=window(internal_min_ps=1000,internal_max_ps=5000)
        self.assertFalse(w.contains(30000,setup_ps=100,hold_ps=100))
        # Removing the internal delay entirely is not a valid pin oracle:
        # it changes the beat before the real registered capture edge.
        w=window(internal_min_ps=0,internal_max_ps=0)
        self.assertFalse(w.contains(30000,setup_ps=0,hold_ps=0))

    def test_phase_and_setup_envelope_mutants(self):
        for kwargs in ({'shift_ps':-4000},{'shift_ps':0},{'internal_max_ps':7000}):
            args=dict(internal_min_ps=2000,internal_max_ps=5000,**kwargs) if 'internal_max_ps' not in kwargs else dict(internal_min_ps=2000,**kwargs)
            self.assertFalse(window(**args).contains(30000,setup_ps=100,hold_ps=100))

    def test_invalid_budget_is_not_accepted(self):
        with self.assertRaises(ValueError):window(internal_min_ps=5000,internal_max_ps=1000)
