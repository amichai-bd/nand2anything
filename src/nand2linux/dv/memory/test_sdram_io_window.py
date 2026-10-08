import unittest
from src.nand2linux.dv.memory.sdram_io_window import window, PAD_MIN_PS, PAD_MAX_PS


class CaptureBudget(unittest.TestCase):
    def test_nominal_setup_and_true_next_beat_hold(self):
        for beat in range(4):
            w = window(beat=beat, internal_min_ps=PAD_MIN_PS, internal_max_ps=PAD_MAX_PS)
            self.assertEqual(w.accepted,7000)
            self.assertEqual(w.launched,17000+beat*10000)
            self.assertEqual(w.margins(30000+beat*10000), (740,400))
            self.assertEqual((30000+beat*10000-w.latest_valid,
                              w.earliest_next-(30000+beat*10000)),(2000,100))

    def test_early_late_wrong_beat_and_insufficient_internal_hold_rejected(self):
        w=window(internal_min_ps=PAD_MIN_PS,internal_max_ps=PAD_MAX_PS)
        for capture in (20000,40000):
            self.assertLessEqual(min(w.margins(capture)),0)
        w=window(internal_min_ps=1000,internal_max_ps=PAD_MAX_PS)
        self.assertLessEqual(min(w.margins(30000)),0)
        # Removing the internal delay entirely is not a valid pin oracle:
        # it changes the beat before the real registered capture edge.
        w=window(internal_min_ps=0,internal_max_ps=0)
        self.assertFalse(w.contains(30000,setup_ps=0,hold_ps=0))

    def test_phase_and_setup_envelope_mutants(self):
        for kwargs in ({'shift_ps':-4000},{'shift_ps':0},{'internal_max_ps':7000}):
            args=dict(internal_min_ps=PAD_MIN_PS,internal_max_ps=PAD_MAX_PS,**kwargs) if 'internal_max_ps' not in kwargs else dict(internal_min_ps=PAD_MIN_PS,**kwargs)
            self.assertLessEqual(min(window(**args).margins(30000)),0)

    def test_old_maximum_does_not_close_with_fitted_clock_and_ff_terms(self):
        # Max5ns would cover propagation but fails conservative setup once
        # the independently fitted terminal and clock terms are included.
        w=window(internal_min_ps=1400,internal_max_ps=5000)
        self.assertEqual(w.margins(30000),(-260,400))

    def test_invalid_budget_is_not_accepted(self):
        with self.assertRaises(ValueError):window(internal_min_ps=5000,internal_max_ps=1000)
