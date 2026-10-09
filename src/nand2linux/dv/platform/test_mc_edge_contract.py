"""Independent missing/duplicate/off-phase/payload controls for the observer."""
import unittest
from .mc_edge import McEdgeContract


class McPreedgeContract(unittest.TestCase):
    def offer(self, **changes):
        packet=((1<<28)|0x8000000)<<321 | 3<<260
        values=dict(abort=False,aligned=True,cpu_offer=packet,fast_offer=packet,
                    cpu_reads=1,fast_reads=1,cpu_writes=0,fast_writes=0,
                    cpu_promote=0,fast_promote=0)
        values.update(changes)
        return values

    def test_old_offer_delivered_once_on_common_edge(self):
        checker=McEdgeContract(20000)
        checker.check(30000,**self.offer(aligned=False,fast_reads=0))
        checker.check(40000,**self.offer(aligned=False,fast_reads=0))
        checker.check(50000,**self.offer(aligned=False,fast_reads=0))
        checker.check(60000,**self.offer())
        self.assertEqual(checker.read_counts,[1,0,0])

    def test_missing_and_extra_fast_takes_are_rejected(self):
        with self.assertRaisesRegex(AssertionError,'enqueue mismatch'):
            McEdgeContract(20000).check(60000,**self.offer(fast_reads=0))
        checker=McEdgeContract(20000)
        checker.check(60000,**self.offer())
        with self.assertRaisesRegex(AssertionError,'enqueue mismatch'):
            checker.check(70000,**self.offer(aligned=False))

    def test_phase_owner_payload_and_hold_mutants_are_rejected(self):
        with self.assertRaisesRegex(AssertionError,'phase vs measured'):
            McEdgeContract(20000).check(30000,**self.offer())
        packet=self.offer()['cpu_offer']
        for bit in (321,260):
            with self.assertRaisesRegex(AssertionError,'owner/payload mismatch'):
                McEdgeContract(20000).check(60000,**self.offer(fast_offer=packet^(1<<bit)))
        checker=McEdgeContract(20000)
        checker.check(30000,**self.offer(aligned=False,fast_reads=0))
        with self.assertRaisesRegex(AssertionError,'changed within slow period'):
            checker.check(40000,**self.offer(aligned=False,fast_reads=0,cpu_offer=packet^(1<<321)))

    def test_cold_abort_ends_hold_without_admitting_work(self):
        checker=McEdgeContract(20000)
        checker.check(30000,**self.offer(aligned=False,fast_reads=0))
        checker.check(40000,**self.offer(abort=True,cpu_offer=0))
        checker.check(50000,**self.offer(aligned=False,fast_reads=0,cpu_offer=0,cpu_reads=0))
        self.assertEqual(checker.read_counts,[0,0,0])

    def test_new_fast_capacity_cannot_replace_old_cpu_credit(self):
        checker=McEdgeContract(20000)
        held=self.offer(cpu_reads=0,fast_reads=0,cpu_ready=0,fast_ready=1)
        checker.check(60000,**held)
        self.assertEqual(checker.held_counts,[1,0,0])
        self.assertEqual(checker.read_counts,[0,0,0])
        with self.assertRaisesRegex(AssertionError,'enqueue mismatch'):
            McEdgeContract(20000).check(60000,**dict(held,fast_reads=1))

    def test_held_fetch_cannot_change_owner_before_acceptance(self):
        checker=McEdgeContract(20000)
        held=self.offer(cpu_reads=0,fast_reads=0,cpu_ready=0,fast_ready=1)
        checker.check(60000,**held)
        packet=held['cpu_offer']^(1<<260)
        with self.assertRaisesRegex(AssertionError,'held fetch owner/address changed'):
            checker.check(100000,**self.offer(cpu_offer=packet,fast_offer=packet,cpu_ready=1))
