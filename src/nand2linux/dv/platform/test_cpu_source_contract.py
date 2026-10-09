"""Independent source timing/old-value examples, without an RTL oracle."""
import unittest
from .cpu_source import SourceContract, SourcePhaseError


class VirtualCpuSourceContract(unittest.TestCase):
    def contract(self):
        source=SourceContract(period_ps=40000,first_rising_ps=20000)
        source.observe(7000,(1,0,0,0,15),cold_abort=True)
        return source

    def test_complete_fields_hold_through_next_preedge(self):
        source=self.contract()
        offer=(1,1,0x80000000,0x12345678,15)
        source.observe(20001,offer)
        source.observe(59999,offer)
        self.assertEqual(source.previous,offer)
        self.assertEqual(len(source.records),2)
        # The edge consumes the old offer; the source clear is after that edge.
        sampled=source.previous
        source.observe(60001,(1,0,offer[2],offer[3],15))
        self.assertEqual(sampled,offer)
        self.assertEqual(source.previous[1],0)

    def test_falling_edge_launch_is_rejected(self):
        with self.assertRaisesRegex(SourcePhaseError,'off-phase'):
            self.contract().observe(40001,(0,1,0x80000000,0,15))

    def test_clear_and_payload_mutations_cannot_shorten_hold(self):
        for mutation in ((1,0,0x80000000,0,15),(1,1,0x80000010,0,15)):
            source=self.contract();source.observe(20001,(1,1,0x80000000,0,15))
            with self.assertRaises(SourcePhaseError):source.observe(30001,mutation)

    def test_multiple_different_launches_on_same_edge_rejected(self):
        source=self.contract();source.observe(20001,(1,1,0x80000000,0,15))
        with self.assertRaisesRegex(SourcePhaseError,'short-held'):
            source.observe(20001,(1,0,0x80000000,0,15))

    def test_async_abort_is_distinct_and_warm_is_not_exempt(self):
        source=self.contract();source.observe(20001,(1,1,0x80000000,0,15))
        source.observe(37003,(1,0,0,0,15),cold_abort=True)
        self.assertEqual(source.records[-1]['source_class'],'async_cold_seed')
        with self.assertRaises(SourcePhaseError):
            source.observe(41003,(1,2,0x90000000,1,15),cold_abort=False)

    def test_reset_only_abort_clears_hold_history_without_field_mutation(self):
        source=self.contract()
        fields=(1,1,0x80000000,0,15)
        source.observe(20001,fields)
        source.observe(23000,fields,cold_abort=True)
        self.assertIsNone(source.last_ordinary_change_ps)
        # An aborted short-held, off-phase launch is still illegal once reset
        # ends: cold abort clears hold history, not the CPU phase requirement.
        with self.assertRaisesRegex(SourcePhaseError,'off-phase'):
            source.observe(30001,(1,0,0,0,15))
        source.observe(60001,(1,0,0,0,15))


if __name__=='__main__':unittest.main()
