"""Finite directed/adversarial requirements checks; no HDL or device access."""
import itertools
import unittest

from refresh_boundary_model import RefreshBoundaryModel


# Existing source-handoff profiles, supplied to a requirements model, not new
# production constants or proof that a whole-system deadline is sufficient.
PROFILES = ((160, 195, 3), (62, 97, 3))


class RefreshBoundaryTests(unittest.TestCase):
    def test_optional_refresh_then_pending_rise_needs_fresh_offer(self):
        for args in PROFILES:
            m = RefreshBoundaryModel(*args, age=args[0])
            self.assertEqual(m.step(pending=False), "REFRESH")
            self.assertEqual((m.phase, m.age, m.memory_safe), ("WAIT", 0, False))
            for _ in range(m.trc):
                self.assertEqual(m.step(pending=True), "NONE")
                self.assertFalse(m.reset_commit)
                self.assertFalse(m.memory_safe)
            self.assertEqual((m.phase, m.age), ("SAFE_HOLD", m.trc))
            m.step(pending=True)
            self.assertTrue(m.memory_safe)
            self.assertFalse(m.reset_commit)
            m.step(pending=True)
            self.assertTrue(m.reset_commit)
            self.assertEqual(m.step(pending=True), "REINIT")

    def test_drop_before_acceptance_cancels_offer(self):
        for args in PROFILES:
            m = RefreshBoundaryModel(*args, age=args[0])
            m.step(pending=True)
            self.assertTrue(m.memory_safe)
            self.assertEqual(m.step(pending=False), "REFRESH")
            self.assertFalse(m.memory_safe)
            self.assertFalse(m.reset_commit)
            # Reassertion in WAIT must not consume the withdrawn offer.
            m.step(pending=True)
            self.assertFalse(m.reset_commit)
            self.assertFalse(m.consumed)

    def test_drop_after_acceptance_cannot_cancel_registered_commit(self):
        for args in PROFILES:
            m = RefreshBoundaryModel(*args, age=args[0])
            m.step(pending=True)
            m.step(pending=True)
            self.assertTrue(m.reset_commit)
            self.assertEqual(m.step(pending=False), "REINIT")
            self.assertTrue(m.consumed)
            self.assertFalse(m.reset_commit)
            for pending in (False, True, False, True):
                self.assertEqual(m.step(pending=pending), "NONE")
                self.assertFalse(m.reset_commit)

    def test_last_safe_age_and_first_unsafe_age(self):
        for args in PROFILES:
            m = RefreshBoundaryModel(*args)
            m.age = m.threshold - 3
            m.step(pending=True)
            self.assertTrue(m.memory_safe)
            self.assertEqual(m.age, m.threshold - 2)
            m.step(pending=True)
            self.assertTrue(m.reset_commit)
            self.assertEqual(m.age, m.threshold - 1)
            self.assertEqual(m.step(pending=True), "REINIT")
            m = RefreshBoundaryModel(*args)
            m.age = m.threshold - 2
            for _ in range(2):
                m.step(pending=True)
                self.assertFalse(m.memory_safe)
                self.assertFalse(m.reset_commit)
            self.assertEqual(m.step(pending=True), "REFRESH")
            self.assertEqual(m.age, 0)

    def test_mandatory_refresh_and_wait_age_not_reset_twice(self):
        for args in PROFILES:
            m = RefreshBoundaryModel(*args)
            m.age = m.threshold
            self.assertEqual(m.step(pending=True), "REFRESH")
            self.assertEqual(m.age, 0)
            for age in range(1, m.trc + 1):
                m.step(pending=True)
                self.assertEqual(m.age, age)
                self.assertFalse(m.memory_safe)
            self.assertEqual(m.phase, "SAFE_HOLD")
            m.step(pending=True)
            self.assertTrue(m.memory_safe)

    def test_all_initial_ages_and_six_cycle_pending_patterns(self):
        # Independent temporal oracle: any engine commit has a two-cycle-old
        # safe+pending grant and preceding supervisor acceptance, never refresh
        # in between. Enumerates pending rise/drop at every relevant pipeline edge.
        for args in PROFILES:
            for age in range(args[1] + 1):
                for pattern in itertools.product((False, True), repeat=6):
                    m = RefreshBoundaryModel(*args, age=age)
                    history = []
                    commits = 0
                    for pending in pattern:
                        before = (m.phase, m.age, pending, m.reset_commit)
                        command = m.step(pending=pending)
                        if command == "REINIT":
                            commits += 1
                            self.assertGreaterEqual(len(history), 2)
                            grant, accepted = history[-2], history[-1]
                            self.assertEqual(grant[0], "SAFE_HOLD")
                            self.assertTrue(grant[2] and accepted[2])
                            self.assertLess(grant[1] + 2, m.threshold)
                            self.assertEqual(accepted[4], "NONE")
                            self.assertEqual(before[0], "SAFE_HOLD")
                        self.assertLessEqual(commits, 1)
                        self.assertLessEqual(m.age, m.deadline)
                        history.append((*before, command))

    def test_invalid_commit_still_raises(self):
        for args in PROFILES:
            for phase in ("WAIT", "REINIT"):
                m = RefreshBoundaryModel(*args, phase=phase, wait=2, reset_commit=True)
                with self.assertRaisesRegex(AssertionError, "outside SAFE_HOLD"):
                    m.step(pending=True)
                self.assertFalse(m.consumed)
            m = RefreshBoundaryModel(*args, reset_commit=True)
            m.age = m.threshold
            with self.assertRaisesRegex(AssertionError, "mandatory refresh"):
                m.step(pending=True)

    def test_timing_input_validation(self):
        for value in (0, -1, True, 1.5, "3", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                RefreshBoundaryModel(62, 97, value)
        with self.assertRaises(ValueError):
            RefreshBoundaryModel(90, 97, 3)
        with self.assertRaises(ValueError):
            RefreshBoundaryModel(62, 97, 3, age=98)


if __name__ == "__main__":
    unittest.main()
