import unittest
from reset_model import ResetModel


class RequirementsTests(unittest.TestCase):
    def test_constructor_requires_positive_integer_clocks(self):
        for value in (0, -1, True, False, 1.0, 0.5, float("inf"),
                      float("-inf"), float("nan"), "3", None):
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValueError):
                    ResetModel(value)
        self.assertEqual(ResetModel(1).wait_bound, 1)

    def test_exact_bound_all_waits_and_late_completion(self):
        transitions = (("quiesce", "safe", "reset"),
                       ("reset", "released", "initialize"),
                       ("initialize", "memory_ready", "ready"))
        for bound in (1, 3):
            for phase, event, destination in transitions:
                with self.subTest(bound=bound, phase=phase):
                    m = ResetModel(bound, phase=phase)
                    for _ in range(bound - 1):
                        m.tick()
                        self.assertEqual(m.phase, phase)
                    m.tick(**{event: True})
                    self.assertEqual(m.phase, destination)
                    late = ResetModel(bound, phase=phase)
                    for _ in range(bound):
                        late.tick()
                    self.assertEqual(late.phase, "fault")
                    for _ in range(3):
                        late.tick(safe=True, released=True, memory_ready=True)
                        self.assertEqual(late.phase, "fault")
                        self.assertFalse(late.completion_visible(late.epoch))

    def test_invalid_and_busy(self):
        args = dict(accepted=True, capability=True, key_matches=True,
                    full_word=True, aligned=True)
        for field in args:
            m = ResetModel(3)
            self.assertFalse(m.request(**(args | {field: False})))
            self.assertEqual(m.phase, "ready")
        m = ResetModel(3)
        self.assertTrue(m.request(**args))
        self.assertFalse(m.request(**args))

    def test_epoch_and_release(self):
        m = ResetModel(3)
        m.request(accepted=True, capability=True, key_matches=True,
                  full_word=True, aligned=True)
        self.assertFalse(m.completion_visible(0))
        m.tick(safe=True)
        m.tick(released=True)
        self.assertFalse(m.completion_visible(1))
        m.tick(memory_ready=True)
        self.assertTrue(m.completion_visible(1))
        self.assertFalse(m.completion_visible(0))

    def test_each_wait_fails_closed(self):
        for phase in ("quiesce", "reset", "initialize"):
            m = ResetModel(3, phase=phase)
            for _ in range(3):
                m.tick()
            self.assertEqual(m.phase, "fault")
            m.tick(safe=True, released=True, memory_ready=True)
            self.assertEqual(m.phase, "fault")

    def test_external_reset_wins_every_phase_and_held_reset(self):
        args = dict(accepted=True, capability=True, key_matches=True,
                    full_word=True, aligned=True)
        for phase in ("ready", "quiesce", "reset", "initialize", "fault"):
            with self.subTest(phase=phase):
                m = ResetModel(3, phase=phase, epoch=7)
                m.tick(cold_reset=True, safe=True, released=True, memory_ready=True)
                self.assertEqual((m.phase, m.epoch), ("reset", 8))
                self.assertFalse(m.request(**args))
                m.tick(cold_reset=True, released=True)
                self.assertEqual((m.phase, m.epoch, m.elapsed), ("reset", 8, 0))
                self.assertFalse(m.completion_visible(7))
                self.assertFalse(m.completion_visible(8))
                m.tick(released=True)
                m.tick(memory_ready=True)
                self.assertTrue(m.completion_visible(8))
                self.assertFalse(m.completion_visible(7))

    def test_hung_quiesce_repeated_request_and_late_safe(self):
        args = dict(accepted=True, capability=True, key_matches=True,
                    full_word=True, aligned=True)
        m = ResetModel(3)
        self.assertTrue(m.request(**args))
        for _ in range(3):
            self.assertFalse(m.request(**args))
            m.tick()
            self.assertFalse(m.completion_visible(0))
        self.assertEqual((m.phase, m.epoch), ("fault", 0))
        self.assertFalse(m.request(**args))
        m.tick(safe=True)
        self.assertEqual(m.phase, "fault")

    def test_deadline_edge_and_multiple_epochs(self):
        args = dict(accepted=True, capability=True, key_matches=True,
                    full_word=True, aligned=True)
        m = ResetModel(3)
        for epoch in range(1, 4):
            self.assertTrue(m.request(**args))
            m.tick()
            m.tick()
            m.tick(safe=True)
            self.assertEqual((m.phase, m.epoch), ("reset", epoch))
            m.tick(released=True)
            m.tick(memory_ready=True)
            for stale in range(epoch):
                self.assertFalse(m.completion_visible(stale))
            self.assertTrue(m.completion_visible(epoch))


if __name__ == "__main__":
    unittest.main()
